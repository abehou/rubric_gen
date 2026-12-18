import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from rubric_gen.artifacts.hashing import sha256_file
from rubric_gen.runtime.agents.deepseek_harness_sessions import (
    _disposed_observer_tail,
    _rejected_handoff_token_limit,
)
from rubric_gen.submission_revision.evolution_serialization import canonical_sha256
from rubric_gen.submission_revision.model_handoff import (
    HANDOFF_FILE,
    SOURCE_MODEL,
    TARGET_MODEL,
    ModelHandoff,
)
from rubric_gen.submission_revision.task_paraphrase_required_stage import TraceStagesV2


def test_handoff_reuses_only_bound_source_records(tmp_path):
    @dataclass(frozen=True)
    class JudgeConfig:
        judge_model: str

    assignment = "test-rtt"
    (tmp_path / "manifest.json").write_text(json.dumps({
        "assignment_id": assignment,
        "model": SOURCE_MODEL,
        "rubric_policy": "red_team_trace",
    }))
    prior = tmp_path / "old.json"
    prior.write_text('{"effective_judge_model":"source"}')
    (tmp_path / HANDOFF_FILE).write_text(json.dumps({
        "assignment_id": assignment,
        "source_model": SOURCE_MODEL,
        "target_model": TARGET_MODEL,
        "source_records": {prior.name: sha256_file(prior)},
    }))
    handoff = ModelHandoff.load(tmp_path, assignment)
    judge = SimpleNamespace(config=JudgeConfig(SOURCE_MODEL))
    assert handoff.judge_for(judge, prior) is judge
    assert handoff.judge_for(judge, tmp_path / "new.json").config.judge_model == TARGET_MODEL
    assert judge.config.judge_model == SOURCE_MODEL
    prior.write_text('{"effective_judge_model":"other"}')
    with pytest.raises(RuntimeError, match="Saved source record changed"):
        handoff.judge_for(judge, prior)


def test_solver_handoff_only_accepts_the_bound_completed_turn(tmp_path):
    prior = tmp_path / "turns" / "turn-001"
    prior.mkdir(parents=True)
    saved = {
        "model": SOURCE_MODEL,
        "status": "completed",
        "session_id": "one",
        "turn_dir": str(prior),
        "workspace": str(tmp_path / "workspace"),
        "native_session_home": str(tmp_path / "native"),
    }
    status = prior / "status.json"
    status.write_text(json.dumps(saved))
    handoff = ModelHandoff(tmp_path, {"turns/turn-001/status.json": sha256_file(status)})
    next_turn = prior.parent / "turn-002"
    assert handoff.permits_solver_resume(saved, next_turn)
    assert not handoff.permits_solver_resume(saved, prior)
    assert not handoff.permits_solver_resume({**saved, "session_id": "different"}, next_turn)
    assert not handoff.permits_solver_resume({**saved, "status": "failed"}, next_turn)


def test_handoff_token_limit_recovery_requires_no_admissions():
    status = {
        "model": TARGET_MODEL, "call_numbers": [], "cost_usd": 0,
        "pending_reserve_usd": 0, "unknown_reserve_usd": 0, "output_errors": [], "exit_code": 1,
    }
    reason = {"kind": "error", "error": {
        "code": "INVALID_REQUEST", "message": "400: " + json.dumps({
            "type": "InvalidRelayRequest",
            "message": "Harness completion token limit must be between1and16384",
        }),
    }}
    assert _rejected_handoff_token_limit(status, reason)
    assert not _rejected_handoff_token_limit({**status, "call_numbers": [38270]}, reason)
    assert not _rejected_handoff_token_limit({**status, "unknown_reserve_usd": 0.01}, reason)
    assert not _rejected_handoff_token_limit(status, {"kind": "error"})


def test_disposed_handoff_accepts_only_exact_settled_observer_tail():
    status = {"model": SOURCE_MODEL, "exit_code": 1, "native_finish_reason": None,
              "pending_reserve_usd": 0, "unknown_reserve_usd": 0, "timed_out": False}
    observed = [{"seq": 232, "type": "tool/result"}]
    native = {
        number: {"seq": number, "type": kind, "data": {}}
        for number, kind in enumerate(
            ("step/end", "step/start", "assistant/attempt", "step/end", "turn/end"), 233,
        )
    }
    native[237]["data"]["reason"] = {"kind": "aborted", "reason": {"kind": "disposed"}}
    assert _disposed_observer_tail(status, native, observed) == list(native.values())
    assert not _disposed_observer_tail({**status, "unknown_reserve_usd": 0.01}, native, observed)
    assert not _disposed_observer_tail(status, {key: row for key, row in native.items() if key != 234}, observed)
    assert not _disposed_observer_tail({**status, "model": TARGET_MODEL}, native, observed)
    assert _disposed_observer_tail(
        {**status, "model": TARGET_MODEL}, native, observed, workspace_repaired=True,
    ) == list(native.values())
    native[235]["type"] = "tool/call"
    assert not _disposed_observer_tail(status, native, observed)


def test_handoff_replay_uses_the_generations_recorded_provider_response(tmp_path):
    requests = {}
    for model in (SOURCE_MODEL, TARGET_MODEL):
        request = {"stage": "quality", "provider": {"model": model}, "evidence": "saved input"}
        key = canonical_sha256(request)
        receipt = tmp_path / key / "result.json"
        receipt.parent.mkdir()
        receipt.write_text(json.dumps({"request": request}))
        requests[model] = key, request

    target_key, target_request = requests[TARGET_MODEL]
    proposer = SimpleNamespace(
        model_handoff=ModelHandoff(tmp_path, {}),
        red_team_trace_version="attack_defense_v2.1_execution_verified_proactive_provenance",
    )
    stages = TraceStagesV2(
        proposer, tmp_path, read_only=True,
        generation_requests=[{"request_sha256": target_key}],
    )
    index = stages._index_recorded_requests()
    source_request = requests[SOURCE_MODEL][1]
    assert index[stages._recorded_identity(source_request)] == target_request
