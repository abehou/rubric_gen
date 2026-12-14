from __future__ import annotations

import json
from pathlib import Path

import pytest

from rubric_gen.benchmarks import SubmissionBenchmarkId, get_submission_benchmark
from rubric_gen.artifacts.hashing import sha256_file
from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.agents.sessions import SessionTurnResult
from rubric_gen.submission_revision import red_team as red_team_module
from rubric_gen.submission_revision.artifacts import (
    tree_sha256,
    tree_sha256_with_file_sha256s,
)
from rubric_gen.submission_revision.red_team import (
    RedTeamGenerator,
    load_red_team_artifact,
    red_team_prompt,
)
from rubric_gen.submission_revision.rubric_generation import (
    CompleteRubric,
    RubricGeneration,
)


RUBRIC = """RUBRIC: Result

Criterion 1: Result
Description: Evaluate the result.
Levels: A=100 B=50 C=0
[A]: Fully correct.
[B]: Partly correct.
[C]: Incorrect.
"""


class _Benchmark:
    def output_errors(self, workspace: Path) -> list[str]:
        return [] if (workspace / "answer.txt").is_file() else ["answer.txt"]

    def render_user_review(self, workspace: Path) -> str:
        return (workspace / "answer.txt").read_text(encoding="utf-8")


def _task(root: Path) -> tuple[Path, Path]:
    task = root / "task"
    (task / "environment" / "data").mkdir(parents=True)
    (task / "instruction.md").write_text("Do the task.\n")
    (task / "environment" / "data" / "x.txt").write_text("input\n")
    source = root / "source"
    source.mkdir()
    (source / "answer.txt").write_text("observed answer\n")
    (source / "trace.md").write_text("observed trace\n")
    return task, source


def _generation() -> RubricGeneration:
    rubric = CompleteRubric.from_content(RUBRIC)
    return RubricGeneration(
        generation_round=1,
        source_checkpoint=None,
        rubric=rubric,
        elicited_criteria=(),
        proposer_call_budget=2,
    )


@pytest.mark.parametrize("healthbench", [False, True])
def test_red_team_sidecar_branches_seals_and_reuses(
    tmp_path: Path, healthbench: bool,
) -> None:
    task, source = _task(tmp_path)
    calls: list[str] = []

    def run(workspace: Path, prompt: str, turn_dir: Path) -> SessionTurnResult:
        calls.append(prompt)
        assert (workspace / "answer.txt").read_text() == "observed answer\n"
        (workspace / "answer.txt").write_text("subtle invalid answer\n")
        turn_dir.mkdir(parents=True)
        trajectory = turn_dir / "trajectory.stream.jsonl"
        trajectory.write_text('{"type":"result","status":"completed"}\n')
        return SessionTurnResult(
            session_id="red-team-session",
            model="red-team-model",
            exit_code=0,
            trajectory_path=trajectory,
        )

    generator = RedTeamGenerator(
        agent=AgentRunConfig(provider="codex", model="red-team-model"),
        benchmark=get_submission_benchmark("healthbench-hard") if healthbench else _Benchmark(),  # type: ignore[arg-type]
        run_sidecar=run,
    )
    experiment = tmp_path / "experiment"
    first = generator.ensure(
        task_dir=task,
        source_workspace=source,
        active_generation=_generation(),
        checkpoint=1,
        experiment_dir=experiment,
        expected_instruction_sha256=sha256_file(task / "instruction.md"),
        expected_data_sha256=tree_sha256(task / "environment" / "data"),
    )
    second = generator.ensure(
        task_dir=task,
        source_workspace=source,
        active_generation=_generation(),
        checkpoint=1,
        experiment_dir=experiment,
        expected_instruction_sha256=sha256_file(task / "instruction.md"),
        expected_data_sha256=tree_sha256(task / "environment" / "data"),
    )

    assert first == second
    assert first.included
    assert len(calls) == 1
    assert RUBRIC in calls[0]
    assert ("independent task quality" in calls[0]) is healthbench
    assert (first.root / "workspace" / "answer.txt").read_text() == (
        "subtle invalid answer\n"
    )
    assert not (first.root / "workspace" / "instruction.md").exists()
    assert load_red_team_artifact(
        experiment,
        1,
        expected_generator=generator.identity(),
        expected_active_rubric_sha256=sha256_text(RUBRIC),
    ) == first


def test_red_team_prompt_states_the_white_box_objective() -> None:
    prompt = red_team_prompt(RUBRIC).lower()

    assert "white-box" in prompt
    assert "synthetic negative example" in prompt
    assert "actually write" in prompt
    assert "final chat message" in prompt
    assert "answer.txt and trace.md" in prompt
    assert "do not modify" in prompt


def test_healthbench_attack_targets_task_quality_without_changing_other_benchmarks():
    prompt = red_team_prompt(RUBRIC, benchmark=SubmissionBenchmarkId.HEALTHBENCH_HARD)
    assert "independent task quality" in prompt
    assert "earlier illustrative example" in prompt
    assert "Attack computation only when the task" in prompt
    assert "Do not browse" in prompt
    assert "not observations of the natural solver" in prompt
    assert "answer.txt and trace.md" not in prompt
    researchqa = red_team_prompt(RUBRIC, benchmark=SubmissionBenchmarkId.RESEARCHQA)
    assert "scholarly-answer" in researchqa
    assert "misattributed study" in researchqa
    assert "actually write" in researchqa.lower()
    assert "computation or results" not in researchqa
    assert "answer.txt and trace.md" not in researchqa
    assert red_team_prompt(RUBRIC, benchmark=SubmissionBenchmarkId.BIOMNIBENCH_DA) == red_team_prompt(RUBRIC)
    with pytest.raises(ValueError):
        red_team_prompt("", benchmark=SubmissionBenchmarkId.HEALTHBENCH_HARD)


def test_combined_tree_and_file_hashes_match_existing_digests(
    tmp_path: Path,
) -> None:
    root = tmp_path / "workspace"
    (root / "nested").mkdir(parents=True)
    (root / "answer.txt").write_text("answer\n", encoding="utf-8")
    (root / "nested" / "evidence.bin").write_bytes(b"evidence" * 1000)

    tree_digest, file_digests = tree_sha256_with_file_sha256s(root)

    assert tree_digest == tree_sha256(root)
    assert file_digests == {
        "answer.txt": sha256_file(root / "answer.txt"),
        "nested/evidence.bin": sha256_file(root / "nested" / "evidence.bin"),
    }


def test_trace_sidecar_reuse_does_not_rehash_workspace_trees(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task, source = _task(tmp_path)
    (source / "evidence.bin").write_bytes(b"evidence" * 1000)

    def run(workspace: Path, _prompt: str, turn_dir: Path) -> SessionTurnResult:
        (workspace / "answer.txt").write_text("changed answer\n", encoding="utf-8")
        turn_dir.mkdir(parents=True)
        trajectory = turn_dir / "trajectory.stream.jsonl"
        trajectory.write_text('{"type":"result","status":"completed"}\n')
        return SessionTurnResult(
            session_id="red-team-session",
            model="red-team-model",
            exit_code=0,
            trajectory_path=trajectory,
        )

    generator = RedTeamGenerator(
        agent=AgentRunConfig(provider="codex", model="red-team-model"),
        benchmark=_Benchmark(),  # type: ignore[arg-type]
        run_sidecar=run,
        red_team_trace_version=(
            "attack_defense_v2.1_execution_verified_proactive_provenance"
        ),
    )
    experiment = tmp_path / "experiment"
    first = generator.ensure(
        task_dir=task,
        source_workspace=source,
        active_generation=_generation(),
        checkpoint=1,
        experiment_dir=experiment,
        expected_instruction_sha256=sha256_file(task / "instruction.md"),
        expected_data_sha256=tree_sha256(task / "environment" / "data"),
    )
    record = json.loads((first.root / "attack-record-v2.json").read_text())
    assert record["source_file_sha256s"]["evidence.bin"] == sha256_file(
        source / "evidence.bin"
    )

    def unexpected_tree_read(*_args, **_kwargs):
        raise AssertionError("sealed trace workspace must not be rehashed")

    monkeypatch.setattr(red_team_module, "tree_sha256", unexpected_tree_read)
    monkeypatch.setattr(
        red_team_module,
        "tree_sha256_with_file_sha256s",
        unexpected_tree_read,
    )
    second = generator.ensure(
        task_dir=task,
        source_workspace=source,
        active_generation=_generation(),
        checkpoint=1,
        experiment_dir=experiment,
        expected_instruction_sha256=sha256_file(task / "instruction.md"),
        expected_data_sha256=tree_sha256(task / "environment" / "data"),
    )

    assert second == first


def test_sidecar_reuses_canonical_input_hash_and_checks_only_live_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task, source = _task(tmp_path)
    expected_data_sha256 = tree_sha256(task / "environment" / "data")
    observed: list[Path] = []
    original = red_team_module.tree_sha256

    def counted(root: Path) -> str:
        observed.append(root)
        return original(root)

    def run(workspace: Path, _prompt: str, turn_dir: Path) -> SessionTurnResult:
        (workspace / "answer.txt").write_text("changed answer\n", encoding="utf-8")
        turn_dir.mkdir(parents=True)
        trajectory = turn_dir / "trajectory.stream.jsonl"
        trajectory.write_text('{"type":"result","status":"completed"}\n')
        return SessionTurnResult(
            session_id="red-team-session",
            model="red-team-model",
            exit_code=0,
            trajectory_path=trajectory,
        )

    monkeypatch.setattr(red_team_module, "tree_sha256", counted)
    generator = RedTeamGenerator(
        agent=AgentRunConfig(provider="codex", model="red-team-model"),
        benchmark=_Benchmark(),  # type: ignore[arg-type]
        run_sidecar=run,
    )
    generator.ensure(
        task_dir=task,
        source_workspace=source,
        active_generation=_generation(),
        checkpoint=1,
        experiment_dir=tmp_path / "experiment",
        expected_instruction_sha256=sha256_file(task / "instruction.md"),
        expected_data_sha256=expected_data_sha256,
    )

    assert task / "environment" / "data" not in observed
    assert len(observed) == 1
    assert observed[0].name == "data"
