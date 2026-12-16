"""Offline native loader, scoring and workspace checks."""
from pathlib import Path
import yaml

from rubric_gen.benchmarks import get_submission_benchmark
from rubric_gen.runtime.agents.workspaces import TaskWorkspace
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.prompts import solver_prompt
from rubric_gen.submission_revision.seeds import SeedSetConfig, SeedSetRunner
from rubric_gen.submission_revision.judging.scoring import (
    parse_rubric_levels_strict, parse_score_normalization_maximum, validate_judge_score,
)
from prepare import HERE, COUNTS, build_inputs, check


def test_pilot(tmp_path: Path):
    dms = tmp_path / "dms"
    (dms/"matters").mkdir(parents=True)
    (dms/"matters"/"note").write_text("Evidence")
    inputs = tmp_path / "inputs"
    build_inputs(dms, inputs)
    cfg = yaml.safe_load((HERE/"pilot.yaml").read_text())
    cfg["tasks_dir"] = str(inputs)
    config = tmp_path/"pilot.yaml"
    config.write_text(yaml.safe_dump(cfg))
    assert check(config)["assignments"] == 15
    exp = load_experiment(config)
    assert len(SeedSetRunner(SeedSetConfig(exp,tmp_path/"seeds",1))._jobs()) == 15
    native = get_submission_benchmark(exp.benchmark)
    for task, count in COUNTS.items():
        src = exp.task_dir(task)
        ws = tmp_path / "private" / task
        TaskWorkspace(src, ws).create()
        assert not (ws/"tests").exists()
        assert "Criterion 1:" not in solver_prompt(src, "base", exp.benchmark)
        assert (ws/"data/matters/note").read_text() == "Evidence"
        assert native.output_errors(ws)
        (ws/"response.md").write_text("My response")
        assert not native.output_errors(ws)
        assert "My response" in native.render_workspace_review(src,ws)
        text = (src/"tests/rubric.txt").read_text()
        levels = parse_rubric_levels_strict(text)
        for passed in (0,1,count):
            result = validate_judge_score(
                rubric_levels=levels, normalization_maximum=parse_score_normalization_maximum(text),
                evaluation={"criteria": {key: {"level": "A" if i < passed else "B",
                                               "points": int(i < passed)}
                                         for i,key in enumerate(levels)}},
                reward={"score": 100*passed/count})
            assert result.score_matches_reported
