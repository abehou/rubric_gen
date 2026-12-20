"""Download one pinned PaperBench paper set in Code-Dev task format."""

import argparse
import json
from pathlib import Path

from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.benchmarks.paperbench import dataset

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_split", choices=("dev", "all"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    destination = args.output
    if not destination.exists():
        dataset.download_paperbench_code_dataset(destination, source_split=args.source_split)
    dataset.validate_paperbench_code_dataset(destination, source_split=args.source_split)
    if args.source_split == "all":
        check_assets(destination)
        manifest = json.loads((destination / "manifest.json").read_text())
        if sum(p["code_development_leaf_count"] for p in manifest["papers"]) != 3671:
            raise ValueError("Incomplete PaperBench Code-Dev criteria")
    print(f"Loaded PaperBench Code-Dev tasks at {destination}")
    return 0


if __name__ == "__main__":
    install_controlled_process_environment()
    raise SystemExit(main())
