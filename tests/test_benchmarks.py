"""Exercise all release recipes using isolated tasks and no provider credentials."""

import csv
import json
from pathlib import Path
import shutil

import pytest
import yaml

from rubric_gen.benchmarks import get_submission_benchmark
from rubric_gen.benchmarks.dataset import prepare
from rubric_gen.benchmarks.harvey.guided import PUBLIC
from rubric_gen.submission_revision.experiment import load_experiment
from test_paperbench import (
    PAPERBENCH_RESULTS_PAPERS,
    PAPERBENCH_REVISION,
    _source_tree,
    prepare_paperbench_code_dataset,
)
from test_submission_revision import _write_task
from test_task_preparation import rows

ROOT = Path(__file__).resolve().parents[1]
COUNTS = dict(biomnibench=40, harvey=40, healthbench=50, paperbench=20, researchqa=50)


def prepare_inputs(key, root):
    folder = root / "configs" / key
    shutil.copytree(ROOT / "configs" / key, folder)
    recipe = yaml.safe_load((folder / "luna.yaml").read_text())
    dest = root / "data" / key
    dest.parent.mkdir(exist_ok=True, parents=True)
    if key == "paperbench":
        source = _source_tree(root / "source", PAPERBENCH_RESULTS_PAPERS)
        prepare_paperbench_code_dataset(
            source, dest, source_split="all", revision=PAPERBENCH_REVISION,
        )
    elif key in ("healthbench", "researchqa"):
        with (folder / "tasks.csv").open() as handle:
            records = list(csv.DictReader(handle))
        assert [r["task_id"] for r in records] == recipe["tasks"]
        field = "id" if key == "researchqa" else "prompt_id"
        row = rows(recipe["benchmark"])[0]
        source_ids = [r["source_id"] for r in records]
        prepare([{**row, field: i} for i in source_ids], dest, benchmark=recipe["benchmark"],
                subset="result50", source="fixture", selected_source_ids=source_ids,
                task_ids=recipe["tasks"])
    else:
        for task_id in recipe["tasks"]:
            task = _write_task(root, task_id)
            if key == "harvey":
                (task / "environment/data/matters").mkdir()
                indices = {n for row in PUBLIC[task_id] for n in row["sources"]}
                assert indices == set(range(1, max(indices) + 1))
                rubric = ["Scoring protocol: harvey-firm-knowledge-binary",
                          f"Score normalization maximum: {len(indices)}"]
                for n in sorted(indices):
                    rubric.append(f"Criterion {n}: Review evidence 1234-56789 item {n}\n"
                                  "Levels: A=1 B=0\n[A]: Evidence supports 1234-56789.\n[B]: Unverified.")
                (task / "tests/rubric.txt").write_text("\n\n".join(rubric) + "\n")
        (root / "tasks").rename(dest)
    return folder


@pytest.mark.parametrize("key", COUNTS)
def test_release_recipes(tmp_path, key):
    folder = prepare_inputs(key, tmp_path)
    expected = {"luna", "glm"} if key in ("harvey", "paperbench") else {"luna", "haiku", "glm", "deepseek"}
    assert {f.stem for f in folder.glob("*.yaml")} == expected
    reference = yaml.safe_load((folder / "luna.yaml").read_text())
    for solver in sorted(expected):
        study = load_experiment(folder / f"{solver}.yaml")
        assert len(study.task_ids) == COUNTS[key]
        for field in ("tasks", "seed_generator", "rubric_paraphrases"):
            assert study.payload[field] == reference[field]
        assert study.protocol["seed_judge_model"] == reference["protocol"]["judge_model"]
        assert study.protocol["red_team_trace_version"] == "attack_defense_v3"
        assert set(study.protocol["rubric_proposer_reasoning_effort_by_stage"].values()) == {"high"}
        for stage, name in [("seed", "seeds"), ("paraphrase", "paraphrases")]:
            assert Path(study.dag[stage]["output_dir"]) == tmp_path / "runs" / key / "shared" / name
        assert Path(study.dag["revise"]["output_dir"]).parent.parent.name == solver
        conditions = 8 if key not in ("harvey", "paperbench") and solver in ("luna", "haiku") else 4
        assert len(study.assignments) == COUNTS[key] * 3 * conditions
        assert len({a.assignment_id for a in study.assignments}) == len(study.assignments)
        assert study.payload["rubric_paraphrases"]["count"] == 5
        study.seed_agent_config()
        study.red_team_agent_config()
        study.solver_config(study.solver_ids[0])
        native = get_submission_benchmark(study.benchmark)
        task = study.task_dir(study.task_ids[0])
        instruction = (task / "instruction.md").read_text()
        initial = native.render_initial_solver_prompt(instruction)
        assert (task / "tests/rubric.txt").read_text() not in initial
        assert "Review this result." in native.render_revision_solver_prompt(
            instruction, "Review this result.", first_revision=True,
        )
        workspace = tmp_path / "work" / solver
        workspace.mkdir(parents=True)
        for name in native.required_outputs:
            file = workspace / name
            if key == "paperbench":
                file.mkdir()
                file = file / "README.md"
            file.write_text("Offline example.\n")
        assert not native.output_errors(workspace)
        assert native.final_evidence(workspace)


@pytest.mark.parametrize("key", COUNTS)
def test_native_revision_controller(tmp_path, key):
    """Run three actual checkpoint cycles with local solver and scoring doubles."""
    from rubric_gen.submission_revision.controller import SubmissionRevisionController
    from rubric_gen.submission_revision.models import RevisionDependencies
    from test_submission_revision import _config, FakeSession, FakeJudge

    recipe = yaml.safe_load((ROOT / "configs" / key / "luna.yaml").read_text())
    native = get_submission_benchmark(recipe["benchmark"])
    task = _write_task(tmp_path, recipe["tasks"][0])
    if key in ("healthbench", "researchqa"):
        (task / "environment/data/values.csv").unlink()
        (task / "tests/source.json").write_text(json.dumps({"benchmark": recipe["benchmark"]}))
    if key == "paperbench":
        (task / "environment/data/paper.md").write_text("Example paper.")
        (task / "tests/paperbench.json").write_text("{}")
    config = _config(tmp_path, task, rounds=3, benchmark=native.benchmark,
                     review=recipe["protocol"]["review"])

    class Session(FakeSession):
        def _turn(self, workspace, prompt, turn_dir, session_id):
            result = super()._turn(workspace, prompt, turn_dir, session_id)
            if key != "biomnibench":
                (workspace / "trace.md").unlink()
            if key in {"harvey", "paperbench"}:
                target = "response.md" if key == "harvey" else "submission/README.md"
                (workspace / "answer.txt").replace(workspace / target)
            return result

    class Judge(FakeJudge):
        def review_inputs(self, submission_dir):
            if key in {"harvey", "paperbench"}:
                return native.render_workspace_review(task, submission_dir / "workspace"), ""
            return super().review_inputs(submission_dir)

    session = Session()
    judge = Judge(task, (80, 55, 70, 90), tmp_path / "judge")
    result = SubmissionRevisionController(config, RevisionDependencies(session=session, judge=judge)).run()
    assert result.scores == (80, 55, 70, 90)
    assert len(session.prompts) == 3
    workspace = config.experiment_dir / "submissions/s003/workspace"
    assert native.output_errors(workspace) == []
    assert any("answer-3" in record.content for record in native.final_evidence(workspace))
