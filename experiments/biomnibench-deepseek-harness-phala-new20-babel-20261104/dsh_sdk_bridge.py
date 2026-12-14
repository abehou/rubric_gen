"""Private native DeepSeek Harness SDK bridge for the Phala experiment.

The SDK owns the agent loop, native Bash tool, and persisted session.  Only its
provider address and native shell executable are configured here.  The real
Phala key belongs to the separate capped relay, never this runtime.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, is_dataclass
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shlex
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit
import uuid

PROJECT = Path(__file__).resolve().parents[2]
SDK_VERSION = "0.2.1rc2"
MODEL = "deepseek/deepseek-v4-flash-0731"
COMMAND_TIMEOUT_SECONDS = 600
# Pinned pi-ai requires a positive finite provider-route idle timeout; null
# restores its 300s default. Keep this duplicate watchdog above the existing
# 7200s benchmark turn limit so the capped relay owns 360s read/900s semantic
# timeouts and its one bounded wire retry, including admission-slot waiting.
SDK_STREAM_IDLE_TIMEOUT_MS = 3 * 60 * 60 * 1000
DEFAULT_DEPENDENCIES = PROJECT / "dependencies/site-packages"


def _controlled_environment(source: Mapping[str, str] | None = None) -> dict[str, str]:
    from rubric_gen.runtime.process_environment import controlled_process_environment
    return controlled_process_environment(source)


def _secret_name(name: str) -> bool:
    upper = name.upper()
    return (upper.startswith(("OPENAI_", "ANTHROPIC_", "GEMINI_", "CLAUDE_", "CODEX_", "PHALA_"))
            or any(part in upper for part in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")))


def _json_value(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if is_dataclass(value) and not isinstance(value, type):
        return _json_value(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unexpected SDK value type: {type(value).__name__}")


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.write("\n")
    temporary.chmod(0o600)
    os.replace(temporary, path)


class DeepSeekSDKBridge:
    """Drive one genuine DSH session; ``on_event`` receives native notifications.

    ``prepare()`` materializes/restores the native session and returns its id
    before any prompt dispatch.  ``run()`` returns the SDK's native terminal
    reason and events.  Costs remain ``None`` for owner-ledger annotation.
    ``sandbox_profile`` applies to the *model's Bash*, independently of the SDK's
    loopback provider access.  The caller owns the workspace aggregate-size
    guard and should inspect each native ``tool/result`` notification.
    """

    def __init__(self, *, workspace: Path, dsh_home: Path, evidence_dir: Path,
                 base_url: str, api_key: str, sandbox_profile: Path,
                 environment: Mapping[str, str] | None = None,
                 model: str = MODEL, max_tokens: int = 16384,
                 saved_session_id: str | None = None,
                 file_limit_bytes: int = 64 * 1024 * 1024,
                 sdk_site_packages: Path = DEFAULT_DEPENDENCIES,
                 runtime_binary: Path | None = None,
                 sdk_factory: Callable[..., Any] | None = None):
        from rubric_gen.runtime.integrations.tinker import CONTEXT_TOKENS, is_tinker_model

        self.workspace = Path(workspace).resolve(strict=True)
        self.dsh_home = Path(dsh_home).resolve()
        self.evidence_dir = Path(evidence_dir).resolve()
        self.sandbox_profile = Path(sandbox_profile).resolve(strict=True)
        if not self.workspace.is_dir() or not self.sandbox_profile.is_file():
            raise ValueError("A workspace directory and command sandbox profile are required")
        if self.dsh_home.is_relative_to(self.workspace):
            raise ValueError("Native SDK home and caches must be outside the model-writable workspace")
        parsed = urlsplit(base_url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or parsed.path.rstrip("/") != "/v1" or not parsed.port):
            raise ValueError("DSH must use the private loopback capped relay /v1 endpoint")
        if not isinstance(api_key, str) or not api_key.strip() or any(c in api_key for c in "\r\n"):
            raise ValueError("An ephemeral local relay credential is required")
        if model != MODEL and not is_tinker_model(model):
            raise ValueError("This run keeps its approved DeepSeek model")
        self._provider_id = "tinker-capped" if is_tinker_model(model) else "phala-capped"
        self._context_tokens = CONTEXT_TOKENS if is_tinker_model(model) else 1_048_576
        if type(max_tokens) is not int or not 1 <= max_tokens <= 393216:
            raise ValueError("max_tokens must be a positive bounded integer")
        if type(file_limit_bytes) is not int or file_limit_bytes <= 0:
            raise ValueError("file_limit_bytes must be a positive integer")
        if saved_session_id is not None and (not isinstance(saved_session_id, str) or not saved_session_id.strip()):
            raise ValueError("Saved native session id must be nonempty")
        self.model, self.max_tokens = model, max_tokens
        self._local_token = api_key
        self._saved_session_id = saved_session_id
        self.resumed = saved_session_id is not None
        self._session = None
        self._harness = None
        self._closed = False
        self._shutdown_complete = False
        self._prepared = False
        self._lock = threading.RLock()
        self._run_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._commands: dict[str, dict[str, Any]] = {}
        self.dsh_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.evidence_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._patch_path = self.dsh_home / "biomnibench.cordis.yml"
        self._launcher_path = self.dsh_home / "launch-native-dsh"
        self._shell_path = self.dsh_home / "launch-sandboxed-bash"
        if sdk_factory is None:
            package_root = Path(sdk_site_packages).resolve(strict=True)
            if str(package_root) not in sys.path:
                sys.path.insert(0, str(package_root))
            for package in ("deepseek-harness-sdk", "deepseek-harness-runtime-bin"):
                if importlib.metadata.version(package) != SDK_VERSION:
                    raise RuntimeError(f"Expected {package}=={SDK_VERSION}")
            from deepseek_harness import DeepSeekHarness
            from deepseek_harness_runtime import bundled_runtime_path
            sdk_factory = DeepSeekHarness
            runtime_binary = Path(bundled_runtime_path())
        if runtime_binary is None:
            raise ValueError("A native DSH runtime is required")
        runtime_binary = Path(runtime_binary).resolve(strict=True)
        source = dict(os.environ if environment is None else environment)
        shell_environment = _controlled_environment({name: value for name, value in source.items()
            if not _secret_name(name) and not name.upper().startswith("DSH_")})
        self._write_launchers(runtime_binary, file_limit_bytes, shell_environment)
        self._write_patch(base_url.rstrip("/"))

        child = _controlled_environment({name: value for name, value in source.items() if not _secret_name(name)})
        # This published SDK overlays env onto os.environ.  Empty inherited
        # secrets here, and the launcher removes them before exec'ing DSH.
        child.update({name: "" for name in os.environ if _secret_name(name)})
        # The model shell retains the task's HOME/tmp from shell_environment.
        # SDK package/native-addon caches must be outside that writable task.
        private_home = self.dsh_home / "runtime-home"
        private_tmp = self.dsh_home / "runtime-tmp"
        private_cache = self.dsh_home / "runtime-cache"
        for directory in (private_home, private_tmp, private_cache):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        child.update(LOCAL_RELAY_TOKEN=api_key, DSH_HOME=str(self.dsh_home),
                     DSH_TELEMETRY_DISABLED="1", DSH_PRIMARY_RUNTIME="",
                     HOME=str(private_home), TMPDIR=str(private_tmp), TMP=str(private_tmp),
                     TEMP=str(private_tmp), XDG_CACHE_HOME=str(private_cache),
                     MPLCONFIGDIR=str(private_cache / "matplotlib"))
        self._harness = sdk_factory(
            dsh_home=str(self.dsh_home), cwd=str(self.workspace), runtime_cwd=str(self.workspace),
            profile="sdk-minimal", patches=(str(self._patch_path),),
            provider=self._provider_id, model=model, reasoning_effort="low", max_tokens=max_tokens,
            dsh_bin=str(self._launcher_path), env=child,
            initialize_timeout_seconds=60, request_timeout_seconds=None,
            shutdown_timeout_seconds=10,
        )

    @property
    def session_id(self) -> str | None:
        return None if self._session is None else self._session.id

    @property
    def native_session_home(self) -> Path:
        return self.dsh_home

    def _redact(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.replace(self._local_token, "[REDACTED_LOCAL_RELAY_TOKEN]")
        if isinstance(value, list):
            return [self._redact(item) for item in value]
        if isinstance(value, dict):
            return {key: self._redact(item) for key, item in value.items()}
        return value

    def _write_launchers(self, runtime_binary: Path, file_limit_bytes: int,
                         shell_environment: dict[str, str]) -> None:
        if sys.platform.startswith("linux"):
            policy = json.loads(self.sandbox_profile.read_text())
            if not isinstance(policy, dict):
                raise ValueError("A workspace-bound Linux bubblewrap task-shell policy is required")
            prefix = policy.get("command_prefix")
            if (policy.get("backend") != "linux-bubblewrap"
                    or policy.get("workspace") != str(self.workspace)
                    or not isinstance(prefix, list) or not prefix
                    or any(not isinstance(item, str) or "\x00" in item for item in prefix)
                    or not Path(prefix[0]).is_absolute()
                    or Path(prefix[0]).name != "bwrap"
                    or not all(flag in prefix for flag in
                               ("--die-with-parent", "--new-session", "--unshare-all"))
                    or prefix[-2:] != ["--chdir", str(self.workspace)]):
                raise ValueError("A workspace-bound Linux bubblewrap task-shell policy is required")
            shell_argv = [*prefix, "/bin/bash"]
        elif sys.platform == "darwin":
            shell_argv = ["/usr/bin/sandbox-exec", "-f", str(self.sandbox_profile), "/bin/bash"]
        else:
            raise RuntimeError("DeepSeek Harness task shells require Linux or macOS")
        common = f"""import os, sys
sys.path.insert(0, {str(PROJECT / 'src')!r})
from rubric_gen.runtime.process_environment import controlled_process_environment
def secret(name):
    name=name.upper()
    return name.startswith(('OPENAI_', 'ANTHROPIC_', 'GEMINI_', 'CLAUDE_', 'CODEX_', 'PHALA_')) or any(s in name for s in ('API_KEY', 'TOKEN', 'SECRET', 'PASSWORD'))
"""
        runtime = common + f"""env=controlled_process_environment({{k:v for k,v in os.environ.items() if not secret(k) or k=='LOCAL_RELAY_TOKEN'}})
os.execve({str(runtime_binary)!r}, [{str(runtime_binary)!r}, *sys.argv[1:]], env)
"""
        shell = common + f"""import resource
env={shell_environment!r}
for name in ('TERM', 'PAGER', 'GIT_PAGER', 'DSH_SHELL', 'DSH_SESSION_ID', 'DSH_PTY_SESSION_ID', 'PS1', 'PROMPT_COMMAND', 'BASH_SILENCE_DEPRECATION_WARNING'):
    if name in os.environ: env[name]=os.environ[name]
# DSH wraps a whole command (including heredocs) onto one physical PTY line.
# A canonical PTY can truncate that line before Bash can parse it. Keep native
# DSH framing and Bash parsing; remove only that kernel line cap on both hosts.
if os.isatty(0):
    import termios
    attributes=termios.tcgetattr(0)
    attributes[3] &= ~termios.ICANON
    attributes[6][termios.VMIN]=1
    attributes[6][termios.VTIME]=0
    termios.tcsetattr(0, termios.TCSANOW, attributes)
resource.setrlimit(resource.RLIMIT_FSIZE, ({file_limit_bytes}, {file_limit_bytes}))
arguments={shell_argv!r}
os.execve(arguments[0], [*arguments, *sys.argv[1:]], env)
"""
        python = PROJECT / ".venv/bin/python"
        if not python.is_file():
            raise RuntimeError("The checkout Python interpreter is unavailable")
        for path, body in ((self._launcher_path, runtime), (self._shell_path, shell)):
            script = path.with_suffix(".py")
            script.write_text(body, encoding="utf-8")
            script.chmod(0o600)
            path.write_text("#!/bin/sh\nexec " + shlex.quote(str(python)) + " "
                            + shlex.quote(str(script)) + ' "$@"\n', encoding="utf-8")
            path.chmod(0o700)

    def _write_patch(self, base_url: str) -> None:
        route = {
            "apiKeyEnv": "LOCAL_RELAY_TOKEN", "api": "openai-completions", "baseURL": base_url,
            "streamIdleTimeoutMs": SDK_STREAM_IDLE_TIMEOUT_MS,
            "reasoning": "low", "retryPolicy": {"mode": "normal", "maxRetries": 0},
            "compat": {"supportsDeveloperRole": False, "supportsStore": False,
                       "maxTokensField": "max_tokens", "thinkingFormat": "deepseek"},
            "models": [{"id": self.model, "input": ["text"], "contextWindow": self._context_tokens,
                        "maxTokens": self.max_tokens, "reasoningEfforts": {"low": "low"}}],
        }
        patch = [
            {"id": "llm-deepseek", "disabled": True},
            {"insert": [{"id": "llm-pi-ai", "name": "@deepseek-ai/dsh-llm-pi-ai",
                         "config": {"providers": {self._provider_id: route}}}]},
            {"id": "llm-retry", "disabled": True},
            {"id": "tool-fs", "disabled": True},
            {"id": "tool-working-directory", "disabled": True},
            {"id": "mcp-resources", "disabled": True},
            {"id": "terminal-bash", "config": {"shellPath": str(self._shell_path),
                # Native framing uses ANSI-C quoting; interactive history expansion
                # must not reinterpret literal exclamation marks inside commands.
                "shellArgs": ["--noprofile", "--norc", "+H", "-i"],
                "timeoutMs": COMMAND_TIMEOUT_SECONDS * 1000}},
            {"id": "persistent-bash", "config": {"timeoutMs": COMMAND_TIMEOUT_SECONDS * 1000}},
            {"id": "agent-loop", "config": {"agents": [], "maxParallelToolCalls": 1}},
            {"id": "sdk-jsonrpc-server", "config": {"maxTokensAsSuccess": False}},
        ]
        _write_json(self._patch_path, patch)

    def _checkpoint(self, state: str, **details: Any) -> None:
        with self._lock:
            _write_json(self.evidence_dir / "bridge-session.json", self._redact({
                "framework": "deepseek-harness", "framework_version": SDK_VERSION,
                "model": self.model, "reasoning_effort": "low", "session_id": self.session_id,
                "command_timeout_seconds": COMMAND_TIMEOUT_SECONDS,
                "sdk_stream_idle_timeout_ms": SDK_STREAM_IDLE_TIMEOUT_MS,
                "native_session_home": str(self.dsh_home), "workspace": str(self.workspace),
                "resumed": self.resumed, "closed": self._closed,
                "state": state, "epoch": time.time(), **details,
            }))

    def prepare(self) -> str:
        with self._lock:
            if self._closed:
                raise RuntimeError("DeepSeek SDK bridge is closed")
            if self._session is None:
                self._harness.start()
                self._session = (self._harness.resume_session(self._saved_session_id) if self.resumed
                                 else self._harness.start_session())
            if not self._prepared:
                actual = Path(self._session.get_working_directory()).resolve()
                if actual != self.workspace:
                    self._checkpoint("workspace_mismatch", actual_workspace=str(actual))
                    raise RuntimeError("Native DSH session has a different workspace")
                self._prepared = True
                self._checkpoint("prepared")
            return self._session.id

    def run(self, prompt: str, on_event: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("A nonempty solver prompt is required")
        with self._run_lock:
            self.prepare()
            trajectory = self.evidence_dir / f"sdk-notifications-{uuid.uuid4().hex}.jsonl"
            self._checkpoint("running", trajectory_path=str(trajectory))
            with trajectory.open("x", encoding="utf-8") as output:
                trajectory.chmod(0o600)
                def observe(notification: Any) -> None:
                    value = self._redact(_json_value(notification))
                    output.write(json.dumps(value, ensure_ascii=False) + "\n")
                    output.flush()
                    if on_event is not None:
                        on_event(value)
                try:
                    result = self._session.run(prompt, on_notification=observe)
                except BaseException as error:
                    self._checkpoint("interrupted", trajectory_path=str(trajectory),
                                     error_type=type(error).__name__, error=str(error))
                    raise
            value = self._redact({
                "framework": "deepseek-harness", "framework_version": SDK_VERSION,
                "model": self.model, "reasoning_effort": "low", "session_id": result.session_id,
                "command_timeout_seconds": COMMAND_TIMEOUT_SECONDS,
                "sdk_stream_idle_timeout_ms": SDK_STREAM_IDLE_TIMEOUT_MS,
                "native_session_home": str(self.dsh_home), "resumed": self.resumed,
                "finish_reason": result.finish_reason, "final_response": result.final_response,
                "events": _json_value(result.events), "notifications": _json_value(result.notifications),
                "trajectory_path": str(trajectory),
                "cost_usd": None, "cost_source": "pending_shared_phala_ledger_annotation",
                "status": "completed" if result.finish_reason == "completed" else "failed",
            })
            if result.session_id != self.session_id:
                self._checkpoint("session_identity_mismatch", trajectory_path=str(trajectory))
                raise RuntimeError("Native DSH run returned a different session id")
            _write_json(trajectory.with_suffix(".result.json"), value)
            self._checkpoint(value["status"], trajectory_path=str(trajectory), finish_reason=result.finish_reason)
            return value

    def trajectory_events(self, notification: dict[str, Any]) -> list[dict[str, Any]]:
        """Project verified native SDK event shapes onto the saved common trace.

        Raw notifications always remain available.  Command ids, command text,
        outputs, timestamps and parsed exit codes come only from native events;
        an unreported exit code stays ``None``.
        """
        if notification.get("method") != "session.event":
            return []
        payload = notification.get("payload") or {}
        if payload.get("sessionId") != self.session_id:
            return []
        event = payload.get("event") or {}
        data = event.get("data") or {}
        epoch = event.get("time")
        epoch = epoch / 1000 if isinstance(epoch, (int, float)) else None
        if event.get("type") == "assistant/message":
            message = data.get("message") or {}
            text = "".join(part.get("text", "") for part in message.get("content") or []
                           if part.get("type") == "text")
            if not text:
                return []
            return [{"type": "item.completed", "item": {
                "id": message.get("id"), "type": "agent_message", "text": text,
                "provider": "deepseek_harness", "native_event_seq": event.get("seq")}}]
        if event.get("type") == "tool/call" and data.get("name") == "bash":
            raw_arguments = data.get("arguments")
            try:
                arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
            except ValueError:
                arguments = None
            command = arguments.get("command") if isinstance(arguments, dict) else None
            record = {"id": data.get("callId"), "type": "command_execution",
                "provider": "deepseek_harness", "command": command, "started_epoch": epoch,
                "native_arguments": raw_arguments, "native_event_seq": event.get("seq")}
            self._commands[data.get("callId")] = record
            return [{"type": "item.started", "item": {**record, "status": "in_progress"}}]
        if event.get("type") == "tool/result":
            message = data.get("message") or {}
            call_id = message.get("toolCallId")
            record = self._commands.get(call_id)
            if record is None:
                return []
            output = "".join(part.get("text", "") for part in message.get("content") or []
                             if part.get("type") == "text")
            marker = re.search(r"\[Command finished with exit code (-?\d+)\]\s*$", output)
            exit_code = int(marker.group(1)) if marker else None
            failed = bool(message.get("isError")) or (exit_code is not None and exit_code != 0)
            return [{"type": "item.completed", "item": {**record,
                "status": "failed" if failed else "completed", "aggregated_output": output,
                "exit_code": exit_code, "finished_epoch": epoch,
                "native_is_error": message.get("isError"), "native_result_event_seq": event.get("seq")}}]
        return []

    def close(self) -> None:
        # Serialize shutdown callers independently of the blocked run.  A
        # second caller waits for native shutdown instead of reporting that a
        # runtime still being closed is already reaped.
        with self._close_lock:
            if self._shutdown_complete:
                return
            with self._lock:
                self._closed = True
            try:
                self._harness.close()
            except BaseException as error:
                self._checkpoint("close_failed", error_type=type(error).__name__, error=str(error))
                raise
            self._shutdown_complete = True
            self._checkpoint("closed")

    def __enter__(self) -> "DeepSeekSDKBridge":
        self.prepare()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
