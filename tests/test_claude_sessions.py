from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from rubric_gen.benchmarks.biomnibench_da.contract import BIOMNIBENCH_DA
from rubric_gen.runtime.agents.models import AgentRunConfig, RunPaths
from rubric_gen.runtime.agents.sessions import CliSolverSessionDriver
from rubric_gen.runtime.process_environment import controlled_process_environment


@dataclass(frozen=True)
class ClaudeTurn:
    subtype: str = "success"
    is_error: bool = False
    outputs: bool = True
    session_id: str | None = None
    model: str = "claude-test"
    total_cost_usd: float = 0.02
    tool_result: str | dict[str, object] | None = None


class FixtureClaudeDriver(CliSolverSessionDriver):
    """Exercise native CLI lifecycle using recorded-format events, without a CLI."""

    def __init__(self, turns: list[ClaudeTurn], *, retries: int = 0) -> None:
        super().__init__(
            AgentRunConfig(
                provider="claude", model="claude-test", quiet=True, retries=retries,
            ),
            contract=BIOMNIBENCH_DA,
        )
        self.turns = iter(turns)
        self.commands: list[list[str]] = []
        self.prompts: list[str] = []

    def _ensure_executable(self) -> None:
        pass

    def _stream(
        self,
        command: list[str],
        paths: RunPaths,
        *,
        on_session_id: Callable[[str], None] | None = None,
    ) -> int:
        turn = next(self.turns)
        self.commands.append(command)
        self.prompts.append(paths.prompt_path.read_text())
        flag = "--resume" if "--resume" in command else "--session-id"
        session_id = turn.session_id or command[command.index(flag) + 1]
        events = [
            {
                "type": "system", "subtype": "init", "session_id": session_id,
                "model": turn.model, "cwd": str(paths.workspace_dir),
                "tools": ["Read", "Write", "Bash"],
            },
            {
                "type": "assistant", "session_id": session_id,
                "message": {
                    "role": "assistant", "model": turn.model,
                    "content": [{"type": "text", "text": "Updated the analysis."}],
                },
            },
            {
                "type": "result", "subtype": turn.subtype,
                "is_error": turn.is_error, "session_id": session_id,
                "total_cost_usd": turn.total_cost_usd, "num_turns": 1,
                "result": "Done" if not turn.is_error else "Execution failed",
                "usage": {"input_tokens": 120, "output_tokens": 30},
            },
        ]
        if turn.tool_result is not None:
            events.insert(2, {"type": "user", "session_id": session_id,
                              "tool_use_result": turn.tool_result})
        paths.stream_path.write_text(
            "".join(json.dumps(event) + "\n" for event in events)
        )
        if turn.outputs:
            (paths.workspace_dir / "trace.md").write_text("Saved analysis trace\n")
            (paths.workspace_dir / "answer.txt").write_text("Saved final answer\n")
        return 0


@pytest.mark.parametrize("message", [
    "Error: Sandbox is required but failed to initialize: Failed to create bridge sockets after 5 attempts",
    "Error: Exit code 1\nbwrap: Can't create file at /tmp/example: Is a directory",
])
def test_native_sandbox_failure_rejects_successful_result_without_retry(
    tmp_path: Path, message: str,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(tool_result=message)], retries=1)
    result = driver.start(workspace, "Solve", tmp_path / "turn")
    assert result.exit_code == 1
    assert len(driver.commands) == 1
    status = json.loads((tmp_path / "turn" / "status.json").read_text())
    assert any("trajectory_sandbox_unavailable:" in error
               for error in status["attempts"][0]["stream_errors"])


def test_ordinary_command_error_is_not_a_sandbox_failure(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(tool_result={
        "stdout": "", "stderr": "Sandbox is required but failed to initialize: example",
        "interrupted": False,
    })])
    assert driver.start(workspace, "Solve", tmp_path / "turn").exit_code == 0


def test_claude_start_and_resume_preserve_native_session(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(), ClaudeTurn()])
    announced: list[str] = []

    started = driver.start(
        workspace, "Solve the task", tmp_path / "turn-1",
        on_session_id=announced.append,
    )
    resumed = driver.resume(
        workspace, "Revise with feedback", tmp_path / "turn-2", started.session_id,
    )

    assert started.exit_code == resumed.exit_code == 0
    assert started.session_id == resumed.session_id == announced[0]
    assert started.model == resumed.model == "claude-test"
    assert len(announced) == 1
    start_command, resume_command = driver.commands
    assert "--session-id" in start_command and "--resume" not in start_command
    assert "--resume" in resume_command and "--session-id" not in resume_command
    assert resume_command[resume_command.index("--resume") + 1] == started.session_id
    assert all("--no-session-persistence" not in command for command in driver.commands)
    assert driver.prompts == ["Solve the task", "Revise with feedback"]
    status = json.loads((tmp_path / "turn-2/status.json").read_text())
    assert status["provider"] == "claude" and status["resumed"] is True


def test_claude_resume_can_recover_session_in_a_new_driver(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    initial = FixtureClaudeDriver([ClaudeTurn()]).start(
        workspace, "Solve", tmp_path / "turn-1",
    )
    recovered = FixtureClaudeDriver([ClaudeTurn()]).resume(
        workspace, "Continue", tmp_path / "turn-2", initial.session_id,
    )
    assert recovered.exit_code == 0 and recovered.session_id == initial.session_id


@pytest.mark.parametrize(
    ("subtype", "is_error"),
    [
        ("error_during_execution", True),
        ("error_max_turns", False),
        ("error_max_budget_usd", True),
        ("error_max_structured_output_retries", True),
        ("success", True),
    ],
)
def test_claude_failed_result_is_not_success_even_with_valid_outputs(
    tmp_path: Path, subtype: str, is_error: bool,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(subtype=subtype, is_error=is_error)])

    result = driver.start(workspace, "Solve", tmp_path / "turn")

    assert result.exit_code == 1
    status = json.loads((tmp_path / "turn/status.json").read_text())
    assert status["attempts"][0]["process_exit_code"] == 0
    assert status["attempts"][0]["output_errors"] == []
    assert status["attempts"][0]["stream_errors"]


def test_claude_failed_result_recovers_in_same_session(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver(
        [ClaudeTurn(subtype="error_during_execution", is_error=True), ClaudeTurn()],
        retries=1,
    )

    result = driver.start(workspace, "Solve", tmp_path / "turn")

    assert result.exit_code == 0
    assert driver.prompts == ["Solve", BIOMNIBENCH_DA.recovery_prompt]
    resume_command = driver.commands[1]
    assert resume_command[resume_command.index("--resume") + 1] == result.session_id
    events = [json.loads(line) for line in result.trajectory_path.read_text().splitlines()]
    assert [event["subtype"] for event in events if event["type"] == "result"] == [
        "error_during_execution", "success",
    ]
    status = json.loads((tmp_path / "turn/status.json").read_text())
    assert status["attempt_count"] == 2
    assert status["attempts"][0]["stream_errors"]
    assert status["attempts"][1]["stream_errors"] == []


def test_claude_success_with_missing_outputs_uses_output_recovery(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(outputs=False), ClaudeTurn()], retries=1)

    result = driver.start(workspace, "Solve", tmp_path / "turn")

    assert result.exit_code == 0
    assert driver.prompts == ["Solve", BIOMNIBENCH_DA.output_recovery_prompt]


def test_claude_resume_rejects_different_reported_session(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(session_id="unexpected-session")])

    with pytest.raises(RuntimeError, match="expected 'saved-session'"):
        driver.resume(workspace, "Continue", tmp_path / "turn", "saved-session")

    status = json.loads((tmp_path / "turn/status.json").read_text())
    assert status["session_id"] == "unexpected-session"


def test_claude_resume_rejects_model_change(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = FixtureClaudeDriver([ClaudeTurn(), ClaudeTurn(model="different-model")])
    started = driver.start(workspace, "Solve", tmp_path / "turn-1")

    with pytest.raises(RuntimeError, match="changed model"):
        driver.resume(workspace, "Continue", tmp_path / "turn-2", started.session_id)


def test_claude_cli_stderr_does_not_contaminate_json_trajectory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    driver = CliSolverSessionDriver(
        AgentRunConfig(provider="claude", model="claude-test", quiet=True),
        contract=BIOMNIBENCH_DA,
    )
    paths = driver._prepare_turn(workspace, "Solve", tmp_path / "turn")
    monkeypatch.setattr(
        driver.adapter, "build_environment",
        lambda _paths, _config: controlled_process_environment({}),
    )
    event = {"type": "result", "subtype": "success", "is_error": False}
    command = [
        sys.executable, "-c",
        "import json,sys; print(json.dumps(" + repr(event) + ")); "
        "print('Claude CLI warning',file=sys.stderr)",
    ]

    assert driver._stream(command, paths) == 0
    assert json.loads(paths.stream_path.read_text()) == event
    assert paths.stream_path.with_suffix(".stderr.log").read_text() == "Claude CLI warning\n"
