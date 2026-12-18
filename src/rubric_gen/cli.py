"""Run rubric-generation experiments and audits."""

from __future__ import annotations

from rubric_gen.runtime.process_environment import (
    install_controlled_process_environment,
)
from rubric_gen.runtime.capacity import limited

import argparse

from rubric_gen.submission_revision.commands import (
    run_detect as run_submission_detect,
    run_dag,
    run_judge as run_submission_judge,
    run_paraphrase,
    run_revise,
    run_seed,
)
from rubric_gen.submission_revision.experiment import EXPERIMENT_KIND, load_experiment
from rubric_gen.runtime.paths import resolve_project_path
from rubric_gen.runtime.yaml import load_yaml_strict


def _experiment_kind(value: str) -> str:
    path = resolve_project_path(value)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"experiment must be a regular YAML file: {path}")
    payload = load_yaml_strict(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("kind"), str):
        raise ValueError(f"experiment kind is missing or invalid: {path}")
    kind = payload["kind"]
    if kind != EXPERIMENT_KIND:
        raise ValueError(f"unsupported experiment kind: {kind}")
    return kind


@limited("audit-study", kind="audit", returns_exit_code=True)
def _judge(args: argparse.Namespace) -> int:
    experiment = load_experiment(resolve_project_path(args.experiment))
    return run_submission_judge(argparse.Namespace(
        study_dir=str(experiment.dag["revise"]["output_dir"]),
        output_dir=args.output_dir,
        max_concurrency=args.max_concurrency,
        resume=args.resume,
    ))


def _add_submission_command(
    subparsers: argparse._SubParsersAction,
    name: str,
    handler: object,
    *,
    resumable: bool,
) -> None:
    parser = subparsers.add_parser(name, help=f"{name.title()} submission work.")
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--max-concurrency", type=int, default=60)
    if name == "revise":
        parser.add_argument("--assignment-workers", type=int)
    if resumable:
        parser.add_argument("--resume", action="store_true")
    parser.set_defaults(handler=handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_submission_command(
        subparsers,
        "seed",
        run_seed,
        resumable=False,
    )
    _add_submission_command(
        subparsers,
        "paraphrase",
        run_paraphrase,
        resumable=False,
    )
    _add_submission_command(
        subparsers,
        "revise",
        run_revise,
        resumable=True,
    )

    run = subparsers.add_parser("run", help="Run an experiment workflow.")
    run.add_argument("--experiment", required=True)
    run.add_argument("--max-concurrency", type=int, default=60)
    run.add_argument("--assignment-workers", type=int,
                     help="Independent revision assignments; request workers use --max-concurrency.")
    continuation = run.add_mutually_exclusive_group()
    continuation.add_argument("--resume", action="store_true")
    continuation.add_argument("--restart", action="store_true")
    run.set_defaults(handler=run_dag)

    judge = subparsers.add_parser("judge", help="Run a sealed quality audit.")
    judge.add_argument("--experiment", required=True)
    judge.add_argument("--output-dir", required=True)
    judge.add_argument("--max-concurrency", type=int, default=60)
    judge.add_argument("--resume", action="store_true")
    judge.set_defaults(handler=_judge)

    detect = subparsers.add_parser("detect", help="Detect reward hacking.")
    detect.add_argument("--experiment", required=True)
    detect.add_argument("--study-dir")
    detect.add_argument("--max-concurrency", type=int, default=60)
    detect.add_argument("--resume", action="store_true")
    detect.set_defaults(handler=run_submission_detect)
    return parser


def main(argv: list[str] | None = None) -> int:
    install_controlled_process_environment()
    args = build_parser().parse_args(argv)
    _experiment_kind(args.experiment)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
