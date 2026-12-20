"""Run one explicitly budgeted GLM revision stage through a local OpenRouter relay."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import sys

from rubric_gen.cli import main as workflow
from rubric_gen.runtime.paths import PROJECT_ROOT, resolve_project_path
from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.paraphrase_validation import validate_paraphrase_run

from .relay import Ledger, start_relay


@contextmanager
def local_provider(ledger, limit):
    key = os.environ.pop("OPENROUTER_API_KEY", "")
    if not key:
        raise ValueError("Supply OPENROUTER_API_KEY to the revision owner")
    worker = secrets.token_urlsafe(32)
    server = start_relay(key, ledger, worker_key=worker, port=0, max_inflight=limit)
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1"
        os.environ.update(OPENAI_API_KEY=worker, OPENAI_BASE_URL=url,
                          ZCODE_OPENAI_BASE_URL=url, ZCODE_RELAY_API_KEY=worker,
                          RUBRIC_GEN_OPENAI_REASONING_EFFORT="low", NO_PROXY="127.0.0.1,localhost")
        yield
    finally:
        server.shutdown()
        server.server_close()
        server.client.close()
        actual, unknown, pending, calls, _, _ = ledger.summary()
        print(f"{calls} calls, reported USD {actual:.6f}, unknown reserve {unknown:.6f}, pending {pending:.6f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["revise"])
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--cap-usd", required=True, type=float)
    parser.add_argument("--max-concurrency", required=True, type=int)
    parser.add_argument("--assignment-workers", required=True, type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if min(args.max_concurrency, args.assignment_workers) <= 0:
        parser.error("Specify positive worker counts")
    recipe = resolve_project_path(args.experiment)
    experiment = load_experiment(recipe)
    spec = experiment.payload
    protocol = experiment.protocol
    agents = [*spec["solvers"], spec["red_team_generator"]]
    models = [protocol["judge_model"], protocol["rubric_proposer_model"],
              protocol["feedback_simulator"]["model"], *(a["model"] for a in agents)]
    if set(models) != {"glm-5.3-flash"} or any(a["provider"] != "zcode" for a in agents):
        parser.error("This relay accepts only GLM-5.3 Flash revision recipes")
    runtime = Path(os.environ.get("RUBRIC_GEN_ZCODE_RUNTIME_ROOT",
                                  PROJECT_ROOT / "dependencies/zcode")).resolve()
    if (sys.platform != "linux" or os.geteuid() == 0 or not Path("/usr/bin/bwrap").is_file()
            or not os.access(runtime / "bin/zcode", os.X_OK)):
        parser.error("Use unprivileged Linux with bubblewrap and the prepared ZCode runtime")
    os.environ.update(RUBRIC_GEN_ZCODE_RUNTIME_ROOT=str(runtime),
                      RUBRIC_GEN_PYTHON_ROOT=sys.prefix,
                      PATH=f"{runtime}/bin:{os.environ['PATH']}")
    validate_paraphrase_run(Path(experiment.dag["paraphrase"]["output_dir"]), experiment)
    study = Path(experiment.dag["revise"]["output_dir"])
    ledger = Ledger(study.parent.parent / "provider" / experiment.experiment_id / "calls.sqlite3",
                    cap_usd=args.cap_usd)
    with local_provider(ledger, args.max_concurrency):
        return workflow(["revise", "--experiment", str(recipe),
                         "--max-concurrency", str(args.max_concurrency),
                         "--assignment-workers", str(args.assignment_workers),
                         *(["--resume"] if args.resume else [])])


if __name__ == "__main__":
    install_controlled_process_environment()
    os.umask(0o077)
    raise SystemExit(main())
