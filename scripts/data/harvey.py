"""Prepare the pinned Harvey tasks and, optionally, the original private pilot inputs."""

import argparse
import csv
import subprocess
import tarfile
import tempfile
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil

import yaml

from rubric_gen.benchmarks.harvey.guided import PUBLIC
from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.paraphrase_validation import validate_paraphrase_run
from rubric_gen.submission_revision.seeds import SeedSetRunner, resolve_seed
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict
from rubric_gen.submission_revision.paraphrase_protocol import wording_template

ROOT = Path(__file__).resolve().parents[2]
REVISION = "1f5ec53c71016e34ce1cefac3eea570dbc932293"
SOURCE = "https://github.com/harveyai/harvey-labs.git"
CONFIG = ROOT / "configs/harvey/glm.yaml"
SHARED = ROOT / "runs/harvey/shared"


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


def prepare(source, destination, tasks):
    archive = source / "dms"
    if not (archive / "matters").is_dir() or not any(f.is_file() for f in archive.rglob("*")):
        raise ValueError("Expected an unpacked dms/matters directory")
    if any(f.is_symlink() for f in archive.rglob("*")):
        raise ValueError("Unpack document links before preparation")
    prepared = {}
    for task_id, row in tasks.items():
        task = json.loads((source / "tasks" / task_id / "task.json").read_text())
        if task["id"] != task_id or task["title"] != row["title"] or task["docs_dir"] != "../../dms":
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


def download(target):
    """Fetch just the upstream subtree. Never depend on the current default branch."""
    def git(*args):
        subprocess.run(["git", "-C", str(target), *args], check=True,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})

    target.mkdir()
    git("init", "-q")
    git("remote", "add", "origin", SOURCE)
    git("config", "remote.origin.promisor", "true")
    git("config", "remote.origin.partialclonefilter", "blob:none")
    git("fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", REVISION)
    git("checkout", "-q", REVISION, "--", "tasks/firm-knowledge")
    return target / "tasks/firm-knowledge"


def check_data(destination, tasks):
    shared = destination / "_documents"
    files = {p.relative_to(shared): p.stat() for p in shared.rglob("*") if p.is_file()}
    if (len(files), sum(s.st_size for s in files.values())) != (9288, 519418354):
        raise ValueError("Incomplete Firm Knowledge document archive")
    for task in tasks:
        data = destination / task / "environment/data"
        if any(not os.path.samestat((data / name).lstat(), state) for name, state in files.items()):
            raise ValueError(f"Document set differs for {task}")
        if not (destination / task / "instruction.md").is_file():
            raise ValueError(f"Missing instructions for {task}")
        levels = parse_rubric_levels_strict((destination / task / "tests/rubric.txt").read_text())
        if len(levels) != max(n for rule in PUBLIC[task] for n in rule["sources"]):
            raise ValueError(f"Unexpected criterion count for {task}")
    print(f"Validated {len(tasks)} tasks with {len(files)} shared documents")


def prepare_data(source, destination, tasks):
    if destination.is_symlink():
        raise ValueError("Use a regular dataset directory")
    if destination.exists():
        check_data(destination, tasks)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        temp = Path(tmp)
        source = source or download(temp / "upstream")
        staged = temp / "prepared"
        prepare(source, staged, tasks)
        check_data(staged, tasks)
        staged.rename(destination)


def recipes(pilot):
    """Use separate study IDs so Static and Rubricon can be scheduled independently."""
    full = yaml.safe_load(CONFIG.read_text())
    folder = ROOT / "runs/harvey/glm/recipes"
    folder.mkdir(parents=True, exist_ok=True)
    for group, selected in (("pilot", pilot), ("remaining", set(full["tasks"]) - pilot)):
        for method, policy in (("static", "fixed"), ("rubricon", "red_team_trace")):
            spec = deepcopy(full)
            spec["tasks"] = [t for t in full["tasks"] if t in selected]
            spec["conditions"] = [c for c in full["conditions"] if c["rubric_policy"] == policy]
            spec["tasks_dir"] = os.path.relpath(ROOT / "data/harvey", folder)
            for stage in spec["dag"].values():
                stage["output_dir"] = os.path.relpath(CONFIG.parent / stage["output_dir"], folder)
            path = folder / f"{group}-{method}.yaml"
            text = yaml.safe_dump(spec, sort_keys=False, width=160)
            if path.is_symlink() or (path.exists() and path.read_text() != text):
                raise ValueError(f"Existing local recipe differs. Preserved {path}")
            if not path.exists():
                with path.open("x") as f:
                    f.write(text)
            experiment = load_experiment(path)
            counts = Counter(a.condition_id for a in experiment.execution_assignments)
            if len(counts) != 2 or set(counts.values()) != {3 * len(selected)}:
                raise ValueError(f"Unexpected assignment counts for {path}")
            print(f"{path.name}: {dict(counts)}")
            if group == "pilot" and method == "static":
                pilot_static = experiment
    return pilot_static


def verify_pilot(root, exp):
    seeds = root / "seeds"
    if seeds.is_symlink() or (root / "paraphrases").is_symlink():
        raise ValueError("Use regular pool directories")
    SeedSetRunner._validate_pool_manifest(seeds)
    validate_paraphrase_run(root / "paraphrases", exp)
    for task in exp.task_ids:
        for rep in range(1, exp.replicates + 1):
            resolve_seed(seeds, exp.task_dir(task), rep, seed_generator=exp.seed_agent_config(),
                         prompt_profile=exp.protocol["prompt"], benchmark=exp.benchmark)


def import_pilot(archive, exp):
    """Verify in a private staging directory. Never overwrite a previously imported pool."""
    if SHARED.is_symlink():
        raise ValueError("Refusing a linked shared directory")
    SHARED.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=SHARED.parent) as tmp:
        staged = Path(tmp) / "inputs"
        staged.mkdir(mode=0o700)
        with tarfile.open(archive, "r:gz") as package:
            for entry in package:
                path = Path(entry.name)
                if (not (entry.isfile() or entry.isdir()) or path.is_absolute() or ".." in path.parts
                        or not path.parts or path.parts[0] not in {"seeds", "paraphrases"}):
                    raise ValueError("Unexpected pilot archive entry")
                dest = staged / path
                if entry.isdir():
                    # Empty workspace directories are part of the original submission identity.
                    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with dest.open("xb") as output, package.extractfile(entry) as source:
                    shutil.copyfileobj(source, output)
                dest.chmod(entry.mode & 0o600)
        verify_pilot(staged, exp)
        if SHARED.exists():
            # A local pool may already include later tasks. Validate its index
            # and compare the original pilot payloads, leaving both untouched.
            verify_pilot(SHARED, exp)
            for folder in ("seeds", "paraphrases"):
                for file in (staged / folder / "tasks").rglob("*"):
                    if file.is_file():
                        local = SHARED / file.relative_to(staged)
                        if local.is_symlink() or local.read_bytes() != file.read_bytes():
                            raise ValueError(f"Pilot differs from the private archive at {local}")
        else:
            staged.rename(SHARED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Optional local tasks/firm-knowledge directory")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/harvey")
    parser.add_argument("--pilot-archive", type=Path, help="Private harvey-pilot.tar.gz for GLM")
    args = parser.parse_args()
    if args.pilot_archive and args.output_dir.resolve() != ROOT / "data/harvey":
        parser.error("Use the standard data directory for the configured pilot recipes")
    with CONFIG.with_name("tasks.csv").open() as f:
        tasks = {r["task_id"]: r for r in csv.DictReader(f)}
    pilot = {k for k, r in tasks.items() if r["pilot"] == "true"}
    if (list(tasks) != yaml.safe_load(CONFIG.read_text())["tasks"]
            or len(tasks) != 40 or len(pilot) != 5):
        raise ValueError("Check the Harvey selection and pilot membership")
    prepare_data(args.source, args.output_dir, tasks)
    if args.pilot_archive:
        exp = recipes(pilot)
        import_pilot(args.pilot_archive, exp)
        print("Validated 15 pilot seeds and 25 wordings. No model calls or study launch.")


if __name__ == "__main__":
    install_controlled_process_environment()
    os.umask(0o077)
    main()
