"""Download the 40 selected BiomniBench tasks from the pinned dataset."""

import argparse
from pathlib import Path

from huggingface_hub import snapshot_download
import yaml

from rubric_gen.benchmarks import get_submission_benchmark
from rubric_gen.runtime.process_environment import install_controlled_process_environment

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/biomnibench")
    args = parser.parse_args()
    config = yaml.safe_load((ROOT / "configs/biomnibench/luna.yaml").read_text())
    tasks = config["tasks"]
    snapshot_download(
        repo_id="phylobio/BiomniBench-DA",
        repo_type="dataset",
        revision="e1c8ca5e11a620087bc48d97888eb69176a1f235",
        allow_patterns=[f"{task}/**" for task in tasks],
        local_dir=args.output_dir,
    )
    get_submission_benchmark(config["benchmark"]).validate_experiment(args.output_dir, tuple(tasks))
    print(f"Prepared {len(tasks)} tasks in {args.output_dir}")


if __name__ == "__main__":
    install_controlled_process_environment()
    main()
