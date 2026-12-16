"""Build the five Harvey inputs on Babel, without calling any model."""
from pathlib import Path
import json
import os
import shutil
import tempfile

from rubric_gen.runtime.process_environment import install_controlled_process_environment
install_controlled_process_environment()
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.paraphrase_protocol import wording_template
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict
from rubric_gen.benchmarks import get_submission_benchmark

HERE = Path(__file__).resolve().parent
DATA = Path("/data/user_data/aydanh/rubric_gen/data/harvey-firm-knowledge-1f5ec53c")
COUNTS = {"011": 19, "021": 24, "041": 23, "121": 18, "141": 29}


def render(task):
    rows = task["criteria"]
    parts = [f"Harvey LAB — {task['title']}", "Scoring protocol: harvey-firm-knowledge-binary",
             f"Score normalization maximum: {len(rows)}"]
    for i, row in enumerate(rows, 1):
        if row["id"] != f"C-{i:03d}" or row["deliverables"] != ["response.md"]:
            raise ValueError(f"unexpected criterion scope: {row['id']}")
        parts.append(f"Criterion {i}: {row['title']}\n"
                     f"Levels: A=1 B=0\n[A]: {row['match_criteria']}\n"
                     "[B]: The response does not satisfy the requirement.")
    return "\n\n".join(parts) + "\n"


def build_inputs(dms, target):
    for task_id, count in COUNTS.items():
        src = HERE / "original" / f"{task_id}.json"
        task = json.loads(src.read_text())
        if task["id"] != task_id or len(task["criteria"]) != count:
            raise ValueError(task_id)
        directory = target / task_id
        (directory / "tests").mkdir(parents=True)
        (directory / "instruction.md").write_text(task["instructions"] + "\n")
        (directory / "tests/rubric.txt").write_text(render(task))
        # All source files are immutable, and live solver workspaces are private copies.
        shutil.copytree(dms, directory / "environment/data", copy_function=os.link)


def check(config):
    exp = load_experiment(config)
    native = get_submission_benchmark(exp.benchmark)
    if set(exp.task_ids) != set(COUNTS) or len(exp.execution_assignments) != 15:
        raise ValueError("Expected 15 task/replicate pairs")
    if any(a.condition_id != "full-static" for a in exp.execution_assignments):
        raise ValueError("Unexpected condition")
    for task_id, count in COUNTS.items():
        task = json.loads((HERE / "original" / f"{task_id}.json").read_text())
        task_dir = exp.task_dir(task_id)
        text = (task_dir / "tests/rubric.txt").read_text()
        levels = parse_rubric_levels_strict(text)
        template = wording_template(text)
        if (text != render(task) or len(levels) != count
                or not all(x == {"A": 1, "B": 0} for x in levels.values())
                or text != template.render({slot.key: slot.text for slot in template.slots})):
            raise ValueError(f"rubric conversion failed: {task_id}")
        instruction = (task_dir / "instruction.md").read_text().strip()
        if instruction != task["instructions"].strip():
            raise ValueError(f"instruction changed: {task_id}")
        if not (task_dir / "environment/data/matters").is_dir():
            raise ValueError("missing firm archive")
        native.render_initial_solver_prompt(instruction)
    return dict(experiment=exp.experiment_id, assignments=len(exp.execution_assignments),
                criteria=COUNTS, variants_per_task=exp.rubric_paraphrases["count"],
                first_stop=exp.protocol["min_revisions"], max_turns=exp.protocol["max_revisions"])


if __name__ == "__main__":
    dms = DATA / "dms"
    files = [p for p in dms.rglob("*") if p.is_file()]
    if (len(files), sum(p.stat().st_size for p in files)) != (9288, 519418354):
        raise SystemExit("Incomplete firm archive")
    target = DATA / "pilot5"
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=DATA) as temp:
            candidate = Path(temp) / "pilot5"
            build_inputs(dms, candidate)
            candidate.rename(target)
    for task_id in COUNTS:
        view = target / task_id / "environment/data"
        if not all((view / f.relative_to(dms)).samefile(f) for f in files):
            raise SystemExit(f"Corpus mismatch for {task_id}")
    print(json.dumps(check(HERE / "pilot.yaml"), indent=2))
