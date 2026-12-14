"""Exercise session ownership and isolation without model requests."""
from __future__ import annotations

import json
import mimetypes
from pathlib import Path
import subprocess
import sys

import pytest

from rubric_gen.benchmarks.biomnibench_da.contract import BIOMNIBENCH_DA
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.agents.deepseek_harness_sessions import (
    DeepSeekHarnessSessionDriver, DeepSeekHarnessTaskSandbox,
    FRAMEWORK, FRAMEWORK_VERSION,
)


class FixtureSandbox:
    def __init__(self, workspace, turn_dir):
        self.workspace = workspace
        self.profile_path = turn_dir / "fixture-shell.sb"
        self.profile_path.write_text("fixture")
        self.environment = {"fixture": "clean"}

    def check_workspace(self):
        if (self.workspace / "oversized").exists():
            raise RuntimeError("Generated workspace exceeds the 256 MiB limit")


def fixture_factory(calls, *, finish="completed", outputs=True, oversized=False,
                    reported_id=None, result_model=None, accounting=None):
    """A deterministic SDK seam; production native SDK is tested separately."""
    class FixtureBridge:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.home = kwargs["dsh_home"]
            self.session_id = None
            self.closed = False
            calls.append(self)

        def prepare(self):
            native = self.home / "fixture-native-session.json"
            if self.kwargs["session_id"]:
                state = json.loads(native.read_text())
                assert state["id"] == self.kwargs["session_id"]
            else:
                state = {"id": "session-" + f"{len(calls):032x}", "prompts": []}
                native.write_text(json.dumps(state))
            self.session_id = reported_id or state["id"]

        def run(self, prompt, *, on_event):
            native = self.home / "fixture-native-session.json"
            state = json.loads(native.read_text())
            state["prompts"].append(prompt)
            native.write_text(json.dumps(state))
            workspace = self.kwargs["workspace"]
            if outputs:
                (workspace / "answer.txt").write_text("answer")
                (workspace / "trace.md").write_text("trace")
            if oversized:
                (workspace / "oversized").write_text("fixture exceeds quota")
            for kind in ("tool/call", "tool/result"):
                on_event({"method": "session.event", "payload": {
                    "sessionId": self.session_id, "event": {"type": kind,
                    "data": {"id": "actual-fixture-call", "command": "printf evidence",
                             "exit_code": 7, "output": "evidence"}}}})
            return {
                "session_id": self.session_id, "model": result_model or self.kwargs["config"].model,
                "native_session_home": str(self.home), "framework": FRAMEWORK,
                "framework_version": FRAMEWORK_VERSION, "finish_reason": finish,
                "final_response": "authored final response",
            }

        def trajectory_events(self, notification):
            event = notification["payload"]["event"]
            data = event["data"]
            return [{"type": "item.completed" if event["type"] == "tool/result" else "item.started",
                     "item": {"id": data["id"], "type": "command_execution",
                              "provider": "deepseek_harness", "command": data["command"],
                              "exit_code": data["exit_code"], "aggregated_output": data["output"]}}]

        def close(self):
            self.closed = True

        def accounting(self):
            return accounting

    return FixtureBridge


def driver(calls, **kwargs):
    return DeepSeekHarnessSessionDriver(
        AgentRunConfig(provider="deepseek_harness", model="deepseek/test", reasoning_effort="low", retries=0),
        contract=BIOMNIBENCH_DA, bridge_factory=fixture_factory(calls, **kwargs),
        sandbox_factory=FixtureSandbox,
    )


def test_native_home_and_id_survive_driver_recreation(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls, announced = [], []
    first = driver(calls)
    initial = first.start(workspace, "original task", tmp_path / "turn-1", on_session_id=announced.append)
    assert initial.exit_code == 0 and announced == [initial.session_id]
    assert calls[0].closed
    first.close()
    second = driver(calls)
    resumed = second.resume(workspace, "revision feedback", tmp_path / "turn-2", initial.session_id)
    assert resumed.session_id == initial.session_id and resumed.exit_code == 0
    assert calls[0].home == calls[1].home
    assert calls[1].kwargs["session_id"] == initial.session_id
    assert json.loads((calls[1].home / "fixture-native-session.json").read_text())["prompts"] == [
        "original task", "revision feedback"]
    status = json.loads((tmp_path / "turn-2/status.json").read_text())
    assert status["framework"] == "deepseek-harness" and status["resumed"]
    assert status["cost_usd"] is None and status["cost_source"] == "pending_metered_relay_annotation"
    second.discard_context()
    fresh = second.start(workspace, "fresh task", tmp_path / "turn-3")
    assert fresh.session_id != initial.session_id and calls[2].home != calls[1].home


def test_mini_uuid_and_missing_native_home_are_rejected_without_dispatch(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls = []
    with pytest.raises(ValueError, match="native session identifier"):
        driver(calls).resume(workspace, "feedback", tmp_path / "turn", "3321cab9-cde4-46de-977c-b2fce0e2c310")
    with pytest.raises(RuntimeError, match="checkpoint is missing"):
        driver(calls).resume(workspace, "feedback", tmp_path / "turn", "session-" + "a" * 32)
    assert calls == [] and not (tmp_path / "turn").exists()


def test_resume_rejects_changed_model_before_backend_creation(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls = []
    initial = driver(calls).start(workspace, "task", tmp_path / "turn-1")
    state = tmp_path / ".agent-state/deepseek-harness" / (initial.session_id + ".json")
    metadata = json.loads(state.read_text())
    metadata["model"] = "another-model"
    state.write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match="provenance changed"):
        driver(calls).resume(workspace, "feedback", tmp_path / "turn-2", initial.session_id)
    assert len(calls) == 1 and not (tmp_path / "turn-2").exists()


@pytest.mark.parametrize("finish,outputs", [("max_steps", True), (None, True), ("completed", False)])
def test_only_native_completion_with_required_outputs_succeeds(tmp_path, finish, outputs):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    result = driver([], finish=finish, outputs=outputs).start(workspace, "task", tmp_path / "turn")
    assert result.exit_code == 1
    status = json.loads((tmp_path / "turn/status.json").read_text())
    assert status["native_finish_reason"] == finish


def test_raw_and_generic_evidence_retain_actual_command_exit_code(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    result = driver([]).start(workspace, "task", tmp_path / "turn")
    events = [json.loads(line) for line in result.trajectory_path.read_text().splitlines()]
    command = next(e["item"] for e in events if e.get("type") == "item.completed")
    assert command["provider"] == "deepseek_harness" and command["exit_code"] == 7
    assert command["command"] == "printf evidence" and command["aggregated_output"] == "evidence"
    raw = [json.loads(line) for line in (tmp_path / "turn/deepseek-native-notifications.jsonl").read_text().splitlines()]
    assert [e["payload"]["event"]["type"] for e in raw] == ["tool/call", "tool/result"]
    assert any(e.get("source") == "native_final_response" for e in events)


def test_workspace_overflow_stops_native_run_and_retains_failed_checkpoint(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls = []
    result = driver(calls, oversized=True).start(workspace, "task", tmp_path / "turn")
    assert result.exit_code == 1 and calls[0].closed
    status = json.loads((tmp_path / "turn/status.json").read_text())
    assert "256 MiB" in status["error"]
    checkpoint = tmp_path / ".agent-state/deepseek-harness" / (result.session_id + ".json")
    assert json.loads(checkpoint.read_text())["status"] == "failed"


def test_metered_accounting_accumulates_recovery_once_and_resets_new_turn(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    calls = []
    def receipt(number, cost, unknown=0):
        return {"cost_source": "reported_phala_usage", "cost_usd": cost,
                "model_calls": 1, "call_numbers": [number],
                "unknown_reserve_usd": unknown, "pending_reserve_usd": 0}
    first = driver(calls, finish="cancelled", accounting=receipt(10, .01, .1)).start(
        workspace, "task", tmp_path / "turn-1")
    assert first.exit_code == 1
    second = driver(calls, accounting=receipt(11, .02, .2)).resume(
        workspace, "recover", tmp_path / "turn-1", first.session_id)
    assert second.exit_code == 0
    status = json.loads((tmp_path / "turn-1/status.json").read_text())
    assert status["cost_usd"] == pytest.approx(.03)
    assert status["cumulative_session_cost_usd"] == pytest.approx(.03)
    assert status["unknown_reserve_usd"] == pytest.approx(.3)
    assert status["call_numbers"] == [10, 11] and status["model_calls"] == 2
    third = driver(calls, accounting=receipt(12, .03)).resume(
        workspace, "next feedback", tmp_path / "turn-2", first.session_id)
    assert third.exit_code == 0
    status = json.loads((tmp_path / "turn-2/status.json").read_text())
    assert status["cost_usd"] == pytest.approx(.03)
    assert status["cumulative_session_cost_usd"] == pytest.approx(.06)
    assert status["unknown_reserve_usd"] == 0 and status["model_calls"] == 1
    duplicate = driver(calls, accounting=receipt(12, .03)).resume(
        workspace, "recover", tmp_path / "turn-2", first.session_id)
    assert duplicate.exit_code == 1
    status = json.loads((tmp_path / "turn-2/status.json").read_text())
    assert "already accounted" in status["error"] and status["cost_usd"] is None


@pytest.mark.skipif(sys.platform != "darwin", reason="production native task shell is macOS")
def test_task_shell_denies_outside_state_and_data_writes_but_allows_workspace(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    (data / "input.txt").write_text("input")
    (workspace / "data").symlink_to(data, target_is_directory=True)
    private = tmp_path / "native-sdk-home"
    private.mkdir()
    (private / "fixture-token").write_text("private")
    turn = tmp_path / "turn"
    turn.mkdir()
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-never-in-task-shell")
    sandbox = DeepSeekHarnessTaskSandbox(workspace, turn)
    assert "DEEPSEEK_API_KEY" not in sandbox.environment
    command = ['cat data/input.txt > result.txt',
               f'cat "{private / "fixture-token"}"',
               'printf changed > data/input.txt']
    codes = []
    diagnostics = []
    for action in command:
        outcome = subprocess.run(
            ["/usr/bin/sandbox-exec", "-f", str(sandbox.profile_path),
             "/bin/bash", "--noprofile", "--norc", "-c", action],
            cwd=workspace, env=sandbox.environment, capture_output=True, timeout=10,
        )
        codes.append(outcome.returncode)
        diagnostics.append(outcome.stderr.decode(errors="replace"))
    assert codes[0] == 0 and codes[1] != 0 and codes[2] != 0, diagnostics
    assert (workspace / "result.txt").read_text() == "input"
    assert (data / "input.txt").read_text() == "input"


@pytest.mark.skipif(sys.platform != "darwin", reason="production native task shell is macOS")
def test_openpyxl_reads_xlsx_with_only_system_mime_file_access(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "data").mkdir()
    turn = tmp_path / "turn"
    turn.mkdir()
    private = tmp_path / "native-sdk-token"
    private.write_text("fixture-private")
    # Even a non-system entry in stdlib's file list must not widen the sandbox.
    monkeypatch.setattr(mimetypes, "knownfiles", [*mimetypes.knownfiles, str(private)])
    sandbox = DeepSeekHarnessTaskSandbox(workspace, turn)
    assert str(private) not in sandbox.profile_path.read_text()
    program = (
        "import openpyxl\n"
        "from pathlib import Path\n"
        "book=openpyxl.Workbook()\n"
        "book.active['A1']='xlsx-reader-ok'\n"
        "book.save('fixture.xlsx')\n"
        "print(openpyxl.load_workbook('fixture.xlsx').active['A1'].value)\n"
        f"for name in [{str(private)!r}, '/etc/hosts']:\n"
        "    try:\n"
        "        Path(name).read_text()\n"
        "    except PermissionError:\n"
        "        print('unrelated-read-denied')\n"
        "    else:\n"
        "        raise AssertionError('Unrelated file became readable')\n"
    )
    outcome = subprocess.run(
        ["/usr/bin/sandbox-exec", "-f", str(sandbox.profile_path),
         sys.executable, "-c", program], cwd=workspace, env=sandbox.environment,
        capture_output=True, text=True, timeout=20,
    )
    assert outcome.returncode == 0, outcome.stderr
    assert outcome.stdout.splitlines() == ["xlsx-reader-ok", "unrelated-read-denied", "unrelated-read-denied"]
