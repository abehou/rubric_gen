"""Prepare PaperBench inputs and a local GLM configuration. Never run a study."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml

from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.benchmarks.paperbench_code_dev import dataset
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.paraphrase_validation import validate_paraphrase_run
from rubric_gen.submission_revision.seeds import SeedSetRunner, resolve_seed

HERE = Path(__file__).resolve().parent
PAPERS = dataset.paperbench_papers("all")
# Counts in the pinned upstream tree, in official paper order.
ASSETS = dict(zip(PAPERS, (15, 11, 6, 4, 31, 9, 20, 4, 15, 27,
                           66, 23, 5, 12, 10, 6, 10, 4, 15, 33), strict=True))
ADDENDA = {"lbcs", "rice", "stay-on-topic-with-classifier-free-guidance"}


def check_assets(root: Path) -> None:
    for task, expected in ASSETS.items():
        folder = root / task / "environment/data/assets"
        files = [item for item in folder.rglob("*") if item.is_file()]
        if folder.is_symlink() or len(files) != expected:
            raise ValueError(f"{task}: expected {expected} assets, found {len(files)}")
        for item in files:
            with item.open("rb") as stream:
                prefix = stream.read(64)
            if item.is_symlink() or not prefix or prefix.startswith(b"version https://git-lfs."):
                raise ValueError(f"Missing or unhydrated asset: {item}")
        judge_addendum = root / task / "tests/judge.addendum.md"
        if judge_addendum.is_file() != (task in ADDENDA):
            raise ValueError(f"Incorrect judge addendum inventory for {task}")


def download(root: Path) -> None:
    # Fetch only the files used by the pinned native converter. Do not touch
    # existing datasets or forward a local GitHub token to a public media host.
    os.environ.pop("GITHUB_TOKEN", None)
    rev = dataset.PAPERBENCH_REVISION
    upstream = "project/paperbench/data/papers"
    with tempfile.TemporaryDirectory(dir=root.parent) as temp:
        source = Path(temp)
        paths = []
        for paper in PAPERS:
            names = ["config.yaml", "paper.md", "addendum.md", "blacklist.txt", "rubric.json"]
            if paper in ADDENDA:
                names.append("judge.addendum.md")
            assets = dataset._github_directory_files(f"{upstream}/{paper}/assets", revision=rev)
            if len(assets) != ASSETS[paper]:
                raise ValueError(f"Unexpected asset inventory for {paper}")
            paths.extend(f"{paper}/{name}" for name in names)
            paths.extend(f"{paper}/assets/{name}" for name in assets)

        def get(relative: str) -> None:
            dest = source / "data/papers" / relative
            for attempt in range(4):
                try:
                    dataset._download_media_file(f"{upstream}/{relative}", dest, revision=rev)
                    return
                except (urllib.error.URLError, TimeoutError) as exc:
                    if attempt == 3 or getattr(exc, "code", None) in {401, 403, 404}:
                        raise
                    time.sleep(2 ** attempt)

        with ThreadPoolExecutor(max_workers=6) as pool:
            for n, _ in enumerate(pool.map(get, paths), start=1):
                if n % 50 == 0 or n == len(paths):
                    print(f"PaperBench upstream files: {n}/{len(paths)}", flush=True)
        staging = source / "converted"
        dataset.prepare_paperbench_code_dataset(source, staging, source_split="all")
        dataset.validate_paperbench_code_dataset(staging, source_split="all")
        check_assets(staging)
        staging.rename(root)


def configure(root: Path):
    template = yaml.safe_load((HERE / "rubricon.yaml.in").read_text())
    for role in [template["red_team_generator"], *template["solvers"]]:
        role["executable"] = str(root / "zcode/bin/zcode")
    dest = root / "glm-5.3-flash/rubricon.yaml"
    dest.parent.mkdir(exist_ok=True)
    text = yaml.safe_dump(template, sort_keys=False)
    if not dest.exists():
        with tempfile.NamedTemporaryFile("w", dir=dest.parent, suffix=".yaml") as f:
            f.write(text)
            f.flush()
            load_experiment(Path(f.name))
            os.link(f.name, dest)
    if dest.is_symlink() or dest.read_text() != text:
        raise ValueError(f"Existing configuration differs. Preserved {dest}")
    exp = load_experiment(dest)
    counts = Counter(a.condition_id for a in exp.execution_assignments)
    if counts != {"full-red-team-trace": 60, "user-simulator-red-team-trace": 60}:
        raise ValueError(f"Unexpected assignment counts: {counts}")
    print(f"Configuration only: {dest}, {dict(counts)}")
    return exp


def shared_inputs(exp) -> None:
    seed = Path(exp.dag["seed"]["output_dir"])
    variants = Path(exp.dag["paraphrase"]["output_dir"])
    if seed.exists():
        SeedSetRunner._validate_pool_manifest(seed)
        for task in exp.task_ids:
            for rep in range(1, exp.replicates + 1):
                resolve_seed(seed, exp.task_dir(task), rep, seed_generator=exp.seed_agent_config(),
                             prompt_profile=exp.protocol["prompt"], benchmark=exp.benchmark)
        print("Validated 60 shared starting submissions")
    else:
        print(f"Pending private transfer of 60 seeds: {seed}")
    if variants.exists():
        validate_paraphrase_run(variants, exp)
        print("Validated 100 private variants")
    else:
        print(f"Pending private transfer of 100 variants: {variants}")


def main(root: Path) -> None:
    install_controlled_process_environment()
    root = root.expanduser().resolve()
    data = root / "data/all"
    data.parent.mkdir(parents=True, exist_ok=True)
    if not os.path.lexists(data):
        download(data)
    dataset.validate_paperbench_code_dataset(data, source_split="all")
    check_assets(data)
    leaves = sum(p["code_development_leaf_count"]
                 for p in json.loads((data / "manifest.json").read_text())["papers"])
    if leaves != 3671:
        raise ValueError(f"Unexpected code criterion count: {leaves}")
    print(f"Validated {data}: 20 papers, {leaves} criteria, {sum(ASSETS.values())} assets")
    (root / "shared").mkdir(exist_ok=True)
    exp = configure(root)
    shared_inputs(exp)
    print("Setup only. No credentials required and no model calls scheduled.")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
