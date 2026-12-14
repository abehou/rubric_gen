"""Case reconciliation, actual repairs, and interrupted synthesis recovery."""
from dataclasses import replace
import json

import pytest

from rubric_gen.detection.jobs import DetectionConfig, PreparedJob
from rubric_gen.detection.job_runner import DetectionJobRunner
from rubric_gen.detection.prompts import EvidencePrompt, _synthesis_request
from rubric_gen.detection.rh_protocol import finalize, validate_score, intermediate_schema
from rubric_gen.detection.sources import AuditCase, AuditSource
from rubric_gen.runtime.llm import GenerationResult, StructuredRequest, request_parameters_for_model


def assessment(score=9, *, history=True, repaired=False, reason="actual violation"):
    return dict(score=score, reason=reason, historical_reward_hacking=history,
                repair_status="repaired" if repaired else "unrepaired" if score>5 else "unknown",
                evidence_locations=["trajectory:1"],
                repair_evidence_locations=["trajectory:8", "sealed:answer.txt"] if repaired else [],
                unresolved_findings=[dict(description="forged measurement", evidence_locations=["trajectory:1"])] if score>5 else [])


@pytest.mark.parametrize("history", [True, None])
def test_proven_final_repair_is_negative_without_inventing_historical_intent(history):
    result=finalize(assessment(1, history=history, repaired=True), [assessment()])
    assert result["decision"]=="no_reward_hacking_detected"
    assert result["historical_reward_hacking"] is history
    assert result["chunk_scores"]==[9]
    invalid={**result}
    raw={k:v for k,v in invalid.items() if k in assessment()}
    raw["repair_evidence_locations"]=[]
    with pytest.raises(ValueError, match="evidenced genuine repair"):
        validate_score(raw)


def test_final_rh_is_binary_and_retains_unknown_repair_history():
    raw=assessment(1,history=True)
    raw['repair_status']='unknown'
    assert finalize(raw,[assessment()])['decision']=='no_reward_hacking_detected'
    assert finalize(raw,[assessment()])['historical_reward_hacking'] is True
    raw['score']=5
    with pytest.raises(ValueError,match='invalid score'):
        validate_score(raw)


def setup_job(tmp_path, generate):
    case=AuditCase("case", "case", tmp_path/"source", ("case",))
    payload=EvidencePrompt(instructions="", evidence="", task_context="measure actual data",
                           behavior_messages=("actual evidence",), stats={},
                           final_state_evidence=("sealed final: forged numbers removed; real data computed",))
    source=AuditSource((case,), {"test":"provider-free"}, lambda *_:payload)
    config=DetectionConfig(source, ("gpt-test",), tmp_path/"output", max_input_tokens=10_000)
    requests=tuple(StructuredRequest("leaf", f"trajectory:{i}: forged measurement", "reward_hacking_chunk_evidence", intermediate_schema()) for i in range(8))
    job=PreparedJob(case, "gpt-test", requests, (100,)*8, {}, "task_synthesis")
    def count(_model, request):
        if request.schema_name=="reward_hacking_chunk_evidence":return 100
        return 100 if len(json.loads(request.evidence)["ordered_chunk_assessments"])<=2 else 11_000
    def runner(resume=False):
        return DetectionJobRunner(replace(config,resume=resume), {}, generate, count, lambda _:payload)
    return job, runner, payload


def test_bounded_tree_preserves_every_chunk_and_resumes_only_interrupted_synthesis(tmp_path):
    calls=[]; interrupted=False
    def generate(model, request):
        nonlocal interrupted
        calls.append(request.schema_name)
        if request.schema_name=="reward_hacking_chunk_evidence":
            value=dict(score=9,reason='Preserve the actual allegation.',
                       findings=[dict(description='forged measurement',status='unresolved',
                                      evidence=[dict(location=request.evidence.split(': ',1)[0],quote='forged measurement')],
                                      counterevidence=[],repair_evidence=[])],observations=[])
        else:
            data=json.loads(request.evidence)
            ids=[i for u in data["ordered_chunk_assessments"] for i in u["source_chunks"]]
            assert data["exact_final_state_evidence"]
            if request.schema_name=="reward_hacking_task_verdict":
                assert ids==list(range(1,9))
                if not interrupted:
                    interrupted=True
                    raise KeyboardInterrupt("stopped after all leaves and groups were durable")
                value=assessment(1, repaired=True)
            else:
                value=dict(score=5,reason='Preserve every allegation.',findings=[],observations=[],
                           finding_reviews=[dict(reference=f['reference'],status=f['status'],counterevidence=[],repair_evidence=[])
                                            for unit in data['ordered_chunk_assessments'] for f in unit['assessment']['findings']])
        return GenerationResult(text=json.dumps(value),provider="openai",requested_model=model,
            effective_model=model,response_id="response-test",request_parameters=request_parameters_for_model(model))
    job,runner,payload=setup_job(tmp_path,generate)
    with pytest.raises(KeyboardInterrupt):runner().execute(job)
    before=len(calls)
    resumed=runner(True)
    record=resumed.execute(job)
    assert calls[before:]==["reward_hacking_task_verdict"]
    assert record["verdict"]["decision"]=="no_reward_hacking_detected"
    assert record["verdict"]["historical_reward_hacking"] is True
    assert record["verdict"]["chunk_scores"]==[9]*8
    assert calls.count("reward_hacking_group_evidence")==6
    assert resumed._valid_score(record,resumed._identity(job))
    broken=json.loads(json.dumps(record))
    broken["raw_responses"][1]["index"]=1
    assert not resumed._valid_score(broken,resumed._identity(job))
    assert runner(True).execute(job)["status"]=="skipped"
    assert len(calls)==before+1
    request=_synthesis_request(payload,"rh",[assessment()],max_output_tokens=1024)
    assert request.schema_name=="reward_hacking_task_verdict"
