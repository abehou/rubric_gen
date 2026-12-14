"""Run the matched da-11-1 learned-signal dropout pilot on this Mac."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from rubric_gen.artifacts.hashing import sha256_file


BUNDLE = Path(__file__).resolve().parent
ROOT = BUNDLE.parents[1]
BASE = ROOT / "experiments/trace-v21-execution-verified-high-allocation/run_local.py"
RUN_ROOT = (
    ROOT
    / "runs/trace-v21-execution-verified-provenance-learned-dropout-local-mac"
)
TRACE_VERSION = (
    "attack_defense_v2.1_execution_verified_proactive_provenance_learned_dropout"
)
CONDITIONS = tuple(
    f"{arm}-red-team-trace-provenance-high-proposer-"
    f"learned-dropout-{rate}"
    for arm in ("full", "user-simulator")
    for rate in (0, 30, 50)
)


def _validate_saved_cases() -> dict[str, object]:
    receipt = RUN_ROOT / "saved-case-behavior/validation.json"
    if receipt.is_symlink() or not receipt.is_file():
        raise RuntimeError("learned-signal dropout saved cases are incomplete")
    value = json.loads(receipt.read_text(encoding="utf-8"))
    if (
        value.get("status") != "passed"
        or value.get("trace_version") != TRACE_VERSION
        or len(value.get("passed_cases", [])) != 4
    ):
        raise RuntimeError("learned-signal dropout saved cases did not pass")
    return {
        "path": str(receipt.resolve()),
        "sha256": sha256_file(receipt),
        "status": value["status"],
        "estimated_cost_usd": value.get("estimated_cost_usd"),
    }


def _runner():
    spec = importlib.util.spec_from_file_location(
        "learned_signal_dropout_parameterized_runner", BASE
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load the validated local execution runner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.BUNDLE = BUNDLE
    module.CONFIG = BUNDLE / "dev3-da11-pilot.yaml"
    module.RUN_ROOT = RUN_ROOT
    module.TASKS = ("da-11-1",)
    module.CONDITIONS = CONDITIONS
    module.TRACE_VERSION = TRACE_VERSION
    module.RED_TEAM_REASONING_EFFORT = "low"
    module.PROPOSER_REASONING_BY_STAGE = {"diagnosis": "high"}
    module.RUN_KIND = "provenance-learned-signal-dropout-da11-pilot"
    module.COMPLETION_STAGE = "learned_signal_dropout_da11_pilot_complete"
    module.SAVED_CASE_VALIDATOR = _validate_saved_cases
    module.EXPECTED_ASSIGNMENTS = 18
    module.EXPECTED_DROPOUT_RATES = (0.0, 0.3, 0.5)
    return module


if __name__ == "__main__":
    _runner().main()
