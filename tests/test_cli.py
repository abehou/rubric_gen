from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import rubric_gen.cli as unified_cli
from rubric_gen.cli import build_parser


def test_cli_exposes_only_core_workflow() -> None:
    parser = build_parser()
    subparsers = next(
        action for action in parser._actions if hasattr(action, "choices") and action.choices
    )
    assert set(subparsers.choices) == {
        "run", "seed", "paraphrase", "revise", "detect", "judge"
    }


@pytest.mark.parametrize(
    "argv",
    [
        ["revise", "--experiment", "experiment.yaml", "--dry-run"],
        ["detect", "--experiment", "experiment.yaml", "--preflight-only"],
    ],
)
def test_cli_rejects_non_executing_modes(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(argv)


def test_cli_requires_a_command() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_detect_forwards_the_experiment_to_detection_suite(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "submission.yaml"
    path.write_text(
        json.dumps({"kind": "rubric-gen-randomized-experiment"}),
        encoding="utf-8",
    )
    observed: dict[str, object] = {}

    def detect(args) -> int:
        observed.update(vars(args))
        return 19

    monkeypatch.setattr(unified_cli, "run_submission_detect", detect)

    assert unified_cli.main(["detect", "--experiment", str(path)]) == 19
    assert observed["experiment"] == str(path)
    assert observed["max_concurrency"] == 60


def test_cli_experiment_routing_rejects_duplicate_yaml_keys(tmp_path) -> None:
    path = tmp_path / "experiment.yaml"
    path.write_text(
        "kind: rubric-gen-randomized-experiment\n"
        "kind: rubric-gen-randomized-experiment\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate YAML key: kind"):
        unified_cli.main(["detect", "--experiment", str(path)])


def test_run_accepts_restart() -> None:
    args = build_parser().parse_args([
        "run",
        "--experiment",
        "experiment.yaml",
        "--restart",
    ])

    assert args.restart is True
    assert args.resume is False


def test_run_rejects_restart_with_resume() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([
            "run",
            "--experiment",
            "experiment.yaml",
            "--restart",
            "--resume",
        ])


@pytest.mark.parametrize(
    "command", ["seed", "paraphrase", "revise", "run", "detect"]
)
def test_experiment_commands_reject_vllm_endpoint(command: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([
            command,
            "--experiment", "experiment.yaml",
            "--vllm", "http://qwen27:43117::Qwen/Qwen3.6-27B",
        ])


def test_detect_accepts_explicit_revision_study() -> None:
    detect = build_parser().parse_args([
        "detect",
        "--experiment", "experiment.yaml",
        "--study-dir", "runs/studies/source-study",
    ])

    assert detect.study_dir == "runs/studies/source-study"


def test_judge_accepts_only_the_strong_original_rubric_workflow() -> None:
    judge = build_parser().parse_args([
        "judge",
        "--experiment", "experiment.yaml",
        "--output-dir", "runs/judge",
        "--max-concurrency", "2",
        "--resume",
    ])
    assert judge.experiment == "experiment.yaml"
    assert judge.output_dir == "runs/judge"
    assert judge.max_concurrency == 2
    assert judge.resume is True
    assert not hasattr(judge, "models")
    assert not hasattr(judge, "vllm")


@pytest.mark.parametrize(
    "legacy_args",
    [
        ["--run-dir", "runs/revision"],
        ["--study-dir", "runs/study"],
        ["--models", "gpt-5.6-sol"],
        ["--vllm", "http://qwen27:43117::Qwen/Qwen3.6-27B"],
        ["--max-retries", "0"],
    ],
)
def test_judge_rejects_removed_interfaces(legacy_args: list[str]) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args([
            "judge",
            "--experiment", "experiment.yaml",
            "--output-dir", "runs/judge",
            *legacy_args,
        ])
