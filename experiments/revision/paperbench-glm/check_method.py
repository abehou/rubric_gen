"""Exercise the PC prompt and transport paths with in-memory inputs only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import yaml

from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.benchmarks import SubmissionBenchmarkId
from rubric_gen.submission_revision import evolution_provider, feedback, user_simulator
from rubric_gen.submission_revision.evolution import RubricProposer
from rubric_gen.submission_revision.paperbench_reconciliation import (
    FINAL_REVIEW, STAGE_CONTEXT, USER_REVIEW,
)
from rubric_gen.submission_revision.trace_defense_v2_prompts import STAGES
from rubric_gen.submission_revision.trace_defense_v2_stage import TraceStagesV2

import large_requests
import long_prompt
import relay


def check_method() -> None:
    install_controlled_process_environment()
    spec = yaml.safe_load(Path(__file__).with_name("rubricon.yaml.in").read_text())
    protocol = spec["protocol"]
    benchmark = SubmissionBenchmarkId(spec["benchmark"])
    version = protocol["red_team_trace_version"]
    assert version == "attack_defense_v3"
    assert (protocol["min_revisions"], protocol["max_revisions"]) == (5, 10)
    assert protocol["feedback_simulator"]["max_concerns"] == 3
    assert spec["solvers"][0]["reasoning_effort"] == "low"
    proposer = RubricProposer(
        benchmark=benchmark, model=protocol["rubric_proposer_model"],
        red_team_trace_version=version,
        reasoning_effort_by_stage=protocol["rubric_proposer_reasoning_effort_by_stage"],
    )
    assert proposer.proposer_contract.reasoning_effort == "high"
    with TemporaryDirectory() as temp:
        root = Path(temp)
        stages = TraceStagesV2(proposer, root)
        stop = evolution_provider.RubricProposerInputLimitError
        for stage in STAGES:
            contract = SimpleNamespace(stage=stage, schema={}, identity=lambda: {})
            request = stages.request(stage, {}, contract)
            expected = STAGES[stage]
            if stage in STAGE_CONTEXT:
                expected += "\n" + STAGE_CONTEXT[stage]
            assert request["prompt"] == expected
            with patch.object(evolution_provider, "generate_structured", side_effect=stop("offline")) as call:
                try:
                    stages.call(stage, {}, contract)
                except stop:
                    pass
                call.assert_called_once()
                params = call.call_args.kwargs
                assert params["instructions"] == request["prompt"]
                assert params["model"] == request["provider"]["model"] == "glm-5.3-flash"
                assert params["reasoning_effort"] == request["provider"]["reasoning_effort"] == "high"
        ledger = relay.Ledger(root / "fake.sqlite3", cap_usd=0.1)
        ident, _ = ledger.admit("/v1/chat/completions", {"max_tokens": 128000})
        try:
            ledger.admit("/v1/chat/completions", {"max_tokens": 128000})
        except RuntimeError as exc:
            assert "cannot admit" in str(exc)
        else:
            raise AssertionError("Pending reservations were ignored")
        ledger.finish(ident, actual=None, provider=None, usage=None)
        assert ledger.summary()[1] > 0 and ledger.summary()[5] == 1
        text = "large prompt " * 12000
        args = long_prompt.transport([str(root / "bin/zcode"), "--prompt", text], root)
        assert max(len(arg.encode()) for arg in args) < 131072
        assert "".join(args[args.index("--prompt") + 1:]) == text

    large_requests.install()
    payload = dict(rubric_text="base and dynamic checks", criteria={},
                   score=50, overall_reasoning="review")
    render = dict(task_instruction="Task", first_revision=True, benchmark=benchmark)
    full = feedback.render_revision_prompt("full", payload, **render, red_team_trace_version=version)
    assert FINAL_REVIEW in full and payload["rubric_text"] in full
    assert FINAL_REVIEW not in feedback.render_revision_prompt("full", payload, **render)
    private = user_simulator._feedback_request_v3(
        instruction="Task", full_feedback_text="private review", current_artifact="draft",
        history_context="", max_concerns=3, max_output_tokens=1024, focused_dynamic_check=None,
        base_requirement_status=[], trace_version=version, paperbench_review=True,
    )
    assert USER_REVIEW in private.instructions
    user = feedback.render_revision_prompt(
        "user_simulator", {"decision": "accept", "concerns": []},
        **render, red_team_trace_version=version,
    )
    assert all(s not in user for s in (FINAL_REVIEW, "private review", payload["rubric_text"]))
    print(f"Offline checks passed for {len(STAGES)} proposal stages, feedback and local transport.")


if __name__ == "__main__":
    check_method()
