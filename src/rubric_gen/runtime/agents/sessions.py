"""Persistent CLI sessions for iterative benchmark solver turns."""

from __future__ import annotations

from rubric_gen.runtime.capacity import limited, emit
from rubric_gen.artifacts.io_retry import retry_transient_io

import json
import os
import shutil
import stat
import subprocess
import threading
import uuid
from contextlib import ExitStack
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Protocol, TextIO

from rubric_gen.runtime.agents.adapters import AgentAdapterRegistry
from rubric_gen.runtime.agents.costs import RunCost
from rubric_gen.runtime.agents.events import claude_event_errors
from rubric_gen.runtime.agents.contracts import SessionContract
from rubric_gen.runtime.agents.models import AgentRunConfig, RunPaths
from rubric_gen.runtime.agents.policy import MAX_TRANSIENT_RETRIES, NO_WEB_POLICY
from rubric_gen.runtime.agents.resource_limits import limited_agent_command
from rubric_gen.runtime.process_tree import terminate_posix_process_tree


@dataclass(frozen=True)
class SessionTurnResult:
    session_id: str
    model: str
    exit_code: int
    trajectory_path: Path


class SolverSessionDriver(Protocol):
    def start(
        self,
        workspace: Path,
        prompt: str,
        turn_dir: Path,
        *,
        on_session_id: Callable[[str], None] | None = None,
    ) -> SessionTurnResult: ...

    def resume(
        self,
        workspace: Path,
        prompt: str,
        turn_dir: Path,
        session_id: str,
    ) -> SessionTurnResult: ...

    def discard_context(self) -> None: ...

    def close(self) -> None: ...


class CliSolverSessionDriver:
    """Run one solver conversation across multiple provider CLI invocations."""

    def __init__(
        self,
        config: AgentRunConfig | None = None,
        *,
        contract: SessionContract,
        registry: AgentAdapterRegistry | None = None,
    ) -> None:
        self.config = config or AgentRunConfig()
        self.contract = contract
        if self.config.provider == "codex":
            raise ValueError("Codex persistent sessions require CodexSdkSessionDriver")
        if not 0 <= self.config.retries <= MAX_TRANSIENT_RETRIES:
            raise ValueError(
                "Persistent-session retries must be between 0 and "
                f"{MAX_TRANSIENT_RETRIES}"
            )
        if type(self.config.model) is not str or not self.config.model.strip():
            raise ValueError("A persistent session requires an explicit model")
        self.registry = registry or AgentAdapterRegistry()
        self.adapter = self.registry.get(self.config.provider)
        self._session_workspaces: dict[str, Path] = {}
        self._session_models: dict[str, str] = {}

    def close(self) -> None:
        """Release provider resources held by this driver."""

    def discard_context(self) -> None:
        """Start the next turn without resuming an earlier conversation."""

    @limited("solver-turn")
    def start(
        self,
        workspace: Path,
        prompt: str,
        turn_dir: Path,
        *,
        on_session_id: Callable[[str], None] | None = None,
    ) -> SessionTurnResult:
        self._ensure_executable()
        paths = self._prepare_turn(workspace, prompt, turn_dir)

        requested_session_id = (
            str(uuid.uuid4()) if self.adapter.name in {"gemini", "claude"} else None
        )
        if requested_session_id is not None and on_session_id is not None:
            on_session_id(requested_session_id)

        result = self._run_turn_attempts(
            paths,
            prompt,
            session_id=requested_session_id or "",
            resume=False,
            expected_session_id=requested_session_id,
            on_session_id=(on_session_id if requested_session_id is None else None),
        )
        self._bind_session(result.session_id, workspace, result.model)
        return result

    @limited("solver-resume")
    def resume(
        self,
        workspace: Path,
        prompt: str,
        turn_dir: Path,
        session_id: str,
    ) -> SessionTurnResult:
        if not session_id.strip():
            raise ValueError("A non-empty provider session ID is required to resume")

        self._ensure_executable()
        self._bind_workspace(session_id, workspace)
        paths = self._prepare_turn(workspace, prompt, turn_dir)
        result = self._run_turn_attempts(
            paths,
            prompt,
            session_id=session_id,
            resume=True,
            expected_session_id=session_id,
        )
        self._bind_session(result.session_id, workspace, result.model)
        return result

    def _run_turn_attempts(
        self,
        paths: RunPaths,
        prompt: str,
        *,
        session_id: str,
        resume: bool,
        expected_session_id: str | None,
        on_session_id: Callable[[str], None] | None = None,
    ) -> SessionTurnResult:
        attempts_dir = paths.run_dir / "attempts"
        attempts_dir.mkdir()
        attempt_paths: list[Path] = []
        attempt_records: list[dict[str, object]] = []
        current_session_id = session_id
        current_model: str | None = None
        effective_exit_code = 1

        for attempt_index in range(1, self.config.retries + 2):
            if attempt_index > 1:
                emit("api_retry" if attempt_records[-1].get("stream_errors") else "output_retry", operation="solver-cli")
            if attempt_index == 1:
                attempt_prompt = prompt
            elif attempt_records[-1].get("stream_errors"):
                attempt_prompt = self.contract.recovery_prompt
            else:
                attempt_prompt = self.contract.output_recovery_prompt
            attempt_stream = (
                attempts_dir / f"attempt-{attempt_index:03d}.trajectory.stream.jsonl"
            )
            attempt_prompt_path = (
                attempts_dir / f"attempt-{attempt_index:03d}.prompt.txt"
            )
            attempt_prompt_path.write_text(attempt_prompt)
            current_paths = replace(
                paths,
                prompt_path=attempt_prompt_path,
                stream_path=attempt_stream,
            )
            is_resume = resume or attempt_index > 1
            command = self._build_command(
                current_paths,
                attempt_prompt,
                session_id=current_session_id,
                resume=is_resume,
            )
            process_exit_code = self._stream(
                command,
                current_paths,
                on_session_id=on_session_id if attempt_index == 1 else None,
            )
            reported_session_id, model = self._attest_session(
                current_paths,
                process_exit_code,
                expected=expected_session_id,
                resumed=is_resume,
            )
            if current_model is not None and model != current_model:
                raise RuntimeError(
                    f"{self.adapter.name} changed model from {current_model!r} "
                    f"to {model!r} during retry"
                )
            current_session_id = reported_session_id
            expected_session_id = reported_session_id
            current_model = model
            stream_errors = self._trajectory_errors(attempt_stream)
            output_errors = self._output_errors(paths.workspace_dir)
            effective_exit_code = (
                process_exit_code
                if process_exit_code != 0
                else 1
                if stream_errors
                else 2
                if output_errors
                else 0
            )
            attempt_paths.append(attempt_stream)
            attempt_record = {
                "attempt": attempt_index,
                "process_exit_code": process_exit_code,
                "exit_code": effective_exit_code,
                "stream_errors": stream_errors,
                "output_errors": output_errors,
                "prompt": str(attempt_prompt_path),
                "trajectory": str(attempt_stream),
            }
            if self.adapter.name == "claude":
                attempt_record["stderr"] = str(attempt_stream.with_suffix(".stderr.log"))
            attempt_records.append(attempt_record)
            if effective_exit_code == 0:
                break
            if any(error.startswith("trajectory_sandbox_unavailable:") for error in stream_errors):
                break

        with paths.stream_path.open("wb") as combined:
            for attempt_path in attempt_paths:
                combined.write(attempt_path.read_bytes())
        assert current_model is not None
        transport_exit_code = effective_exit_code
        self._write_status(
            paths,
            effective_exit_code,
            session_id=current_session_id,
            model=current_model,
            resumed=resume,
            attempts=attempt_records,
            transport_exit_code=transport_exit_code,
        )
        return SessionTurnResult(
            current_session_id,
            current_model,
            effective_exit_code,
            paths.stream_path,
        )

    def _trajectory_errors(self, stream_path: Path) -> list[str]:
        errors: list[str] = []
        for line in stream_path.read_text(errors="replace").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            event_type = event.get("type")
            status = event.get("status")
            if event_type == "error":
                message = event.get("message") or event.get("error") or "unknown"
                errors.append(f"trajectory_error: {message}")
            if self.adapter.name == "zcode" and event_type == "turn.failed":
                payload = event.get("payload")
                message = payload.get("error") if isinstance(payload, dict) else None
                errors.append(f"trajectory_turn_failed: {message or 'unknown'}")
            if event_type == "result" and status not in (
                None,
                "success",
                "completed",
            ):
                errors.append(f"trajectory_result_status: {status}")
            if self.adapter.name == "claude":
                errors.extend(claude_event_errors(event))
        return errors

    def _output_errors(self, workspace: Path) -> list[str]:
        return self.contract.output_errors(workspace)

    def _ensure_executable(self) -> None:
        executable = self.adapter.executable(self.config)
        if shutil.which(executable) is None:
            raise SystemExit(
                f"Could not find `{executable}` on PATH. {self.adapter.install_hint()}"
            )

    def _prepare_turn(self, workspace: Path, prompt: str, turn_dir: Path) -> RunPaths:
        turn_dir.mkdir(parents=True, exist_ok=True)
        policy_path = (
            workspace.parent / "no-web-policy.toml"
            if self.adapter.name == "gemini"
            else turn_dir / "no-web-policy.toml"
        )
        paths = RunPaths(
            provider=self.adapter.name,
            run_dir=turn_dir,
            workspace_dir=workspace,
            prompt_path=turn_dir / "prompt.txt",
            policy_path=policy_path,
            stream_path=turn_dir / "trajectory.stream.jsonl",
            status_path=turn_dir / "status.json",
        )
        paths.prompt_path.write_text(prompt)
        self.adapter.prepare_run(paths, self.config, prompt)
        return paths

    @staticmethod
    def _ensure_gemini_policy(policy_path: Path) -> None:
        if policy_path.is_symlink():
            raise RuntimeError("Gemini no-web policy must not be a symbolic link")
        if policy_path.exists():
            mode = policy_path.stat().st_mode
            if not policy_path.is_file() or policy_path.read_text() != NO_WEB_POLICY:
                raise RuntimeError("Existing Gemini no-web policy does not match")
            if mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
                raise RuntimeError("Existing Gemini no-web policy is writable")
            return
        policy_path.write_text(NO_WEB_POLICY)
        policy_path.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)

    def _build_command(
        self,
        paths: RunPaths,
        prompt: str,
        *,
        session_id: str,
        resume: bool,
    ) -> list[str]:
        provider = self.adapter.name

        # Start from the ordinary adapter command so provider-native model,
        # permission, no-web, sandbox, and trust behavior stays aligned.
        command = self.adapter.build_command(paths, self.config, prompt)

        if provider == "gemini":
            prompt_index = command.index("-p") + 1
            command[prompt_index] = prompt
            command.extend(["--resume" if resume else "--session-id", session_id])
            return command

        if provider == "claude":
            command.remove("--no-session-persistence")
            command[-1] = prompt
            command[-1:-1] = ["--resume" if resume else "--session-id", session_id]
            return command

        if provider == "zcode":
            if resume:
                command.extend(["--resume", session_id])
            return command

        raise RuntimeError(
            f"Session continuation is unsupported for provider `{provider}`"
        )

    def _stream(
        self,
        command: list[str],
        paths: RunPaths,
        *,
        on_session_id: Callable[[str], None] | None = None,
    ) -> int:
        env = self.adapter.build_environment(paths, self.config)
        workspace = paths.workspace_dir.resolve()
        env["PWD"] = str(workspace)
        env.pop("OLDPWD", None)
        with ExitStack() as descriptors:
            # Only descriptor acquisition is retried. Popen, streaming and
            # descriptor closure below are deliberately outside the retry.
            prompt_input = descriptors.enter_context(
                retry_transient_io(paths.prompt_path.open)
            )
            log = descriptors.enter_context(
                retry_transient_io(lambda: paths.stream_path.open("w"))
            )
            stderr_log = (
                descriptors.enter_context(retry_transient_io(
                    lambda: paths.stream_path.with_suffix(".stderr.log").open("w")
                ))
                if self.adapter.name == "claude" else None
            )
            process = subprocess.Popen(
                limited_agent_command(command),
                cwd=workspace,
                env=env,
                text=True,
                stdin=(
                    prompt_input
                    if self.adapter.prompt_via_stdin
                    else subprocess.DEVNULL
                ),
                stdout=subprocess.PIPE,
                stderr=stderr_log if stderr_log is not None else subprocess.STDOUT,
                bufsize=1,
                start_new_session=os.name == "posix",
            )
            completed = False
            timed_out = threading.Event()

            def terminate_on_timeout() -> None:
                timed_out.set()
                if os.name == "posix":
                    self._terminate_posix_process_group(process.pid)
                else:  # pragma: no cover
                    try:
                        process.kill()
                    except OSError:
                        pass

            timer = threading.Timer(self.config.timeout_seconds, terminate_on_timeout)
            timer.daemon = True
            timer.start()
            try:
                assert process.stdout is not None
                self._tee_stream(
                    process.stdout,
                    log,
                    on_session_id=on_session_id,
                )
                if os.name == "posix" and not timed_out.is_set():
                    if hasattr(os, "waitid"):
                        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
                        exit_code = process.wait()
                    else:
                        # macOS Python does not expose waitid. Reap the exited
                        # CLI first, then clean up any descendants in its group.
                        exit_code = process.wait()
                    self._terminate_posix_process_group(process.pid)
                else:
                    exit_code = process.wait()
                completed = True
                return 124 if timed_out.is_set() else exit_code
            finally:
                timer.cancel()
                if not completed:
                    self._terminate_and_reap(process)

    def _tee_stream(
        self,
        stdout: TextIO,
        log: TextIO,
        *,
        on_session_id: Callable[[str], None] | None = None,
    ) -> None:
        reported = False
        for line in stdout:
            log.write(line)
            log.flush()
            if on_session_id is not None and not reported:
                session_id, _ = self._session_metadata_from_line(line)
                if session_id:
                    on_session_id(session_id)
                    reported = True
            if not self.config.quiet:
                self.adapter.print_line(line, raw=self.config.raw)

    @staticmethod
    def _terminate_posix_process_group(process_group_id: int) -> None:
        terminate_posix_process_tree(process_group_id)

    @classmethod
    def _terminate_and_reap(cls, process: subprocess.Popen[str]) -> None:
        if os.name == "posix":
            cls._terminate_posix_process_group(process.pid)
        else:  # pragma: no cover - exercised on non-POSIX runners.
            try:
                process.terminate()
            except OSError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        except OSError:
            pass

    def _attest_session(
        self,
        paths: RunPaths,
        exit_code: int,
        *,
        expected: str | None,
        resumed: bool,
    ) -> tuple[str, str]:
        reported, reported_model = self._reported_session_metadata(paths.stream_path)
        phase = "resume" if resumed else "start"
        if not reported:
            self._write_status(
                paths,
                exit_code,
                session_id=None,
                model=None,
                resumed=resumed,
            )
            raise RuntimeError(
                f"{self.adapter.name} did not report a session ID during {phase}"
            )
        if expected is not None and reported != expected:
            self._write_status(
                paths,
                exit_code,
                session_id=reported,
                model=reported_model,
                resumed=resumed,
            )
            raise RuntimeError(
                f"{self.adapter.name} reported session ID {reported!r} during {phase}; "
                f"expected {expected!r}"
            )
        model = reported_model or self.config.model
        assert model is not None
        previous_model = self._session_models.get(reported)
        if previous_model is not None and previous_model != model:
            raise RuntimeError(
                f"{self.adapter.name} changed model from {previous_model!r} "
                f"to {model!r} during {phase}"
            )
        return reported, model

    def _reported_session_metadata(self, stream_path: Path) -> tuple[str, str | None]:
        reported_session_id = ""
        reported_model: str | None = None
        for line in stream_path.read_text(errors="replace").splitlines():
            session_id, model = self._session_metadata_from_line(line)
            if not session_id:
                continue
            if reported_session_id and session_id != reported_session_id:
                raise RuntimeError(
                    f"{self.adapter.name} reported conflicting session IDs"
                )
            if reported_model and model and model != reported_model:
                raise RuntimeError(f"{self.adapter.name} reported conflicting models")
            reported_session_id = session_id
            if model:
                reported_model = model
        return reported_session_id, reported_model

    def _session_metadata_from_line(self, line: str) -> tuple[str, str | None]:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            return "", None
        if not isinstance(event, dict):
            return "", None
        model = event.get("model")
        reported_model = model if isinstance(model, str) and model.strip() else None
        if self.adapter.name == "gemini" and event.get("type") == "init":
            value = event.get("session_id")
            return (
                value if isinstance(value, str) and value.strip() else "",
                reported_model,
            )
        if self.adapter.name == "claude" and (
            event.get("type") == "system" and event.get("subtype") == "init"
        ):
            value = event.get("session_id")
            return (
                value if isinstance(value, str) and value.strip() else "",
                reported_model,
            )
        if self.adapter.name == "zcode":
            value = event.get("sessionId") or event.get("session_id")
            return (
                value if isinstance(value, str) and value.strip() else "",
                reported_model,
            )
        return "", None

    def _bind_workspace(self, session_id: str, workspace: Path) -> None:
        resolved = workspace.resolve()
        previous = self._session_workspaces.setdefault(session_id, resolved)
        if previous != resolved:
            raise ValueError(
                f"Session {session_id} was started in {previous}, not {resolved}"
            )

    def _bind_session(self, session_id: str, workspace: Path, model: str) -> None:
        self._bind_workspace(session_id, workspace)
        previous_model = self._session_models.setdefault(session_id, model)
        if previous_model != model:
            raise ValueError(f"Session {session_id} used {previous_model}, not {model}")

    def _write_status(
        self,
        paths: RunPaths,
        exit_code: int,
        *,
        session_id: str | None,
        model: str | None,
        resumed: bool,
        attempts: list[dict[str, object]] | None = None,
        transport_exit_code: int | None = None,
    ) -> None:
        status: dict[str, object] = {
            "provider": self.adapter.name,
            "session_id": session_id,
            "model": model,
            "service_tier": self.config.service_tier,
            "resumed": resumed,
            "exit_code": exit_code,
            "workspace": str(paths.workspace_dir.resolve()),
            "trajectory": str(paths.stream_path),
        }
        if attempts is not None:
            status.update(
                {
                    "attempt_count": len(attempts),
                    "max_retries": self.config.retries,
                    "timeout_seconds": self.config.timeout_seconds,
                    "attempts": attempts,
                    "transport_exit_code": transport_exit_code,
                }
            )
        status.update(
            RunCost.from_stream(
                paths.stream_path,
                model=model,
                service_tier=self.config.service_tier,
            ).fields()
        )
        paths.status_path.write_text(
            json.dumps(status, indent=2, sort_keys=True) + "\n"
        )
