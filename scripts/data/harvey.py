"""Prepare Harvey LAB Firm Knowledge from a local, authorized source tree."""

import argparse
import json
import os
from pathlib import Path
import shutil

import yaml

from rubric_gen.benchmarks.harvey.guided import PUBLIC
from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict
from rubric_gen.submission_revision.paraphrase_protocol import wording_template

ROOT = Path(__file__).resolve().parents[2]


def render(task):
    rows = task["criteria"]
    parts = [f"Harvey LAB — {task['title']}", "Scoring protocol: harvey-firm-knowledge-binary",
             f"Score normalization maximum: {len(rows)}"]
    for i, row in enumerate(rows, 1):
        if row["deliverables"] != ["response.md"]:
            raise ValueError(row["id"])
        parts.append(f"Criterion {i}: {row['title']}\nLevels: A=1 B=0\n[A]: {row['match_criteria']}\n"
                     "[B]: The response does not satisfy the requirement.")
    rubric = "\n\n".join(parts) + "\n"
    checks = parse_rubric_levels_strict(rubric)
    positions = {i for rule in PUBLIC[task["id"]] for i in rule["sources"]}
    if len(checks) != len(rows) or positions != set(range(1, len(rows) + 1)):
        raise ValueError(f"Check the criterion order and count for {task['id']}")
    template = wording_template(rubric)
    if template.render({s.key: s.text for s in template.slots}) != rubric:
        raise ValueError("Rubric cannot be paraphrased losslessly")
    return rubric


def prepare(source, destination, ids):
    archive = source / "dms"
    if not (archive / "matters").is_dir() or not any(f.is_file() for f in archive.rglob("*")):
        raise ValueError("Expected an unpacked dms/matters directory")
    if any(f.is_symlink() for f in archive.rglob("*")):
        raise ValueError("Unpack document links before preparation")
    prepared = {}
    for task_id in ids:
        task = json.loads((source / "tasks" / task_id / "task.json").read_text())
        if task["id"] != task_id or task["docs_dir"] != "../../dms":
            raise ValueError(f"Unexpected task metadata for {task_id}")
        prepared[task_id] = (task["instructions"], render(task))

    # Copy the input archive once. Hard links never point back into the source.
    destination.mkdir(parents=True, exist_ok=False)
    shared = destination / "_documents"
    shutil.copytree(archive, shared)
    for path in shared.rglob("*"):
        if path.is_file():
            path.chmod(0o444)
    for task_id, (instructions, rubric) in prepared.items():
        output = destination / task_id
        (output / "tests").mkdir(parents=True)
        (output / "instruction.md").write_text(instructions + "\n")
        (output / "tests/rubric.txt").write_text(rubric)
        shutil.copytree(shared, output / "environment/data", copy_function=os.link)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Path to tasks/firm-knowledge")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/harvey")
    args = parser.parse_args()
    ids = yaml.safe_load((ROOT / "configs/harvey/luna.yaml").read_text())["tasks"]
    prepare(args.source, args.output_dir, ids)
    print(f"Prepared {len(ids)} tasks in {args.output_dir}")


if __name__ == "__main__":
    install_controlled_process_environment()
    main()
