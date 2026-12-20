"""Exercise the actual proposal dispatch without contacting a provider."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml

from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.benchmarks import SubmissionBenchmarkId
from rubric_gen.runtime.agents.adapters import _zcode_prompt
from rubric_gen.submission_revision import evolution_provider, feedback, user_simulator
from rubric_gen.submission_revision.evolution import RubricProposer
from rubric_gen.submission_revision.reconciliation import final_review, stage_context, user_review
from rubric_gen.submission_revision.trace_defense_v2_prompts import STAGES
from rubric_gen.submission_revision.trace_defense_v2_stage import TraceStagesV2
from scripts.providers.glm import relay

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("key", ["harvey", "paperbench", "healthbench", "researchqa", "biomnibench"])
def test_proposal_and_review(key, tmp_path):
    spec = yaml.safe_load((ROOT / "configs" / key / "glm.yaml").read_text())
    benchmark = SubmissionBenchmarkId(spec["benchmark"])
    protocol = spec["protocol"]
    version = protocol["red_team_trace_version"]
    proposer = RubricProposer(
        benchmark=benchmark, model=protocol["rubric_proposer_model"],
        red_team_trace_version=version,
        reasoning_effort_by_stage=protocol["rubric_proposer_reasoning_effort_by_stage"],
    )
    assert proposer.proposer_contract.reasoning_effort == "high"
    stages = TraceStagesV2(proposer, tmp_path)
    stop = evolution_provider.RubricProposerInputLimitError
    for stage in STAGES:
        contract = SimpleNamespace(stage=stage, schema={}, identity=lambda: {})
        request = stages.request(stage, {}, contract)
        extra = stage_context(benchmark, stage)
        assert bool(extra) == (stage in {"diagnosis", "compilation"})
        assert request["prompt"] == STAGES[stage] + ("\n" + extra if extra else "")
        assert request["prompt_sha256"] == sha256_text(request["prompt"])
        with patch.object(evolution_provider, "generate_structured", side_effect=stop("offline")) as call:
            with pytest.raises(stop):
                stages.call(stage, {}, contract)
            call.assert_called_once()
            params = call.call_args.kwargs
            assert params["instructions"] == request["prompt"]
            assert params["model"] == request["provider"]["model"] == "glm-5.3-flash"
            assert params["reasoning_effort"] == request["provider"]["reasoning_effort"] == "high"

    if key == "harvey":  # Public projection is tested through the scorer and replay.
        return
    payload = dict(rubric_text="native criteria", criteria={}, score=50, overall_reasoning="review")
    render = dict(task_instruction="Task", first_revision=True, benchmark=benchmark)
    full = feedback.render_revision_prompt("full", payload, **render, red_team_trace_version=version)
    assert final_review(benchmark) in full and payload["rubric_text"] in full
    assert final_review(benchmark) not in feedback.render_revision_prompt("full", payload, **render)
    private = user_simulator._feedback_request_v3(
        instruction="Task", full_feedback_text="private review", current_artifact="draft",
        history_context="", max_concerns=3, max_output_tokens=1024, focused_dynamic_check=None,
        base_requirement_status=[], trace_version=version, private_review=user_review(benchmark),
    )
    assert user_review(benchmark) in private.instructions
    user = feedback.render_revision_prompt(
        "user_simulator", {"decision": "accept", "concerns": []},
        **render, red_team_trace_version=version,
    )
    assert all(s not in user for s in (final_review(benchmark), "private review", payload["rubric_text"]))


def test_glm_transport(tmp_path):
    ledger = relay.Ledger(tmp_path / "fake.sqlite3", cap_usd=0.1)
    ident, _ = ledger.admit("/v1/chat/completions", {"max_tokens": 128000})
    with pytest.raises(RuntimeError, match="cannot admit"):
        ledger.admit("/v1/chat/completions", {"max_tokens": 128000})
    ledger.finish(ident, actual=None, provider=None, usage=None)
    assert ledger.summary()[1] > 0 and ledger.summary()[5] == 1
    with pytest.raises(ValueError, match="Only GLM"):
        relay._chat_payload("/v1/chat/completions", {"model": "other"})
    body = relay._chat_payload("/v1/responses", {
        "input": "Review", "model": "glm-5.3-flash", "reasoning": {"effort": "high"},
    })
    assert body["reasoning"] == {"effort": "high"}
    text = "large prompt " * 12000
    args = _zcode_prompt([str(tmp_path / "bin/zcode"), "--prompt", text], tmp_path)
    assert max(len(arg.encode()) for arg in args) < 131072
    assert "".join(args[args.index("--prompt") + 1:]) == text


def test_pilot_transfer_preserves_empty_workspace_and_refuses_mixed_inputs(tmp_path, monkeypatch):
    import io
    import tarfile
    from scripts.data import harvey

    dest = tmp_path / "private" / "shared"
    monkeypatch.setattr(harvey, "SHARED", dest)
    # Actual seed and wording integrity is verified separately on private data.
    monkeypatch.setattr(harvey, "verify_pilot", lambda *_: None)
    package = tmp_path / "pilot.tar.gz"
    with tarfile.open(package, "w:gz") as archive:
        empty = tarfile.TarInfo("seeds/tasks/011/workspace/artifacts")
        empty.type = tarfile.DIRTYPE
        archive.addfile(empty)
        item = tarfile.TarInfo("paraphrases/tasks/011/variant-000.txt")
        item.size = 5
        archive.addfile(item, io.BytesIO(b"pilot"))
    harvey.import_pilot(package, None)
    assert (dest / empty.name).is_dir()
    harvey.import_pilot(package, None)
    (dest / item.name).write_text("other")
    with pytest.raises(ValueError, match="differs"):
        harvey.import_pilot(package, None)
    assert (dest / item.name).read_text() == "other"
    with tarfile.open(package, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo("seeds/../../outside"))
    with pytest.raises(ValueError, match="Unexpected"):
        harvey.import_pilot(package, None)
