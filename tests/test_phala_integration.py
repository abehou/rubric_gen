"""Verify new provider routing without changing scoring or making API calls."""
import json

from rubric_gen.runtime import llm
from rubric_gen.runtime.agents.models import AgentRunConfig
from rubric_gen.runtime.integrations import phala
from rubric_gen.submission_revision.evolution_provider import ProviderContract
from rubric_gen.submission_revision.judging.full_rubric_judge import grade_full_rubric
from rubric_gen.submission_revision.judging.full_rubric_protocol import validate_usage_record, build_full_rubric_run_spec


RUBRIC = """Score normalization maximum: 1

Criterion 1: Reproduce the analysis.
Levels: A=1 B=0
[A]: Complete.
[B]: Missing.
"""


def completion(text):
    return {"text": text, "response": {"id": "request-1", "model": phala.MODEL},
            "usage": {"prompt_tokens": 20, "completion_tokens": 10, "cost": .000022},
            "cost_usd": .000022, "request_parameters": {"reasoning_effort": "low"},
            "receipt_id": "receipt-1"}


def test_hosted_phala_generation_preserves_low_effort_and_schema(monkeypatch):
    seen = []
    monkeypatch.setattr(phala, "chat", lambda *a, **kw: seen.append(kw) or completion('{"ok":true}'))
    request = llm.StructuredRequest("system", "evidence", "feedback", {"type": "object"}, 1024)
    generated = llm.generate_structured(phala.MODEL, request)
    assert generated.provider == "phala"
    assert generated.request_parameters["max_output_tokens"] == 1024
    assert generated.request_parameters["reasoning_effort"] == "low"
    assert seen[0]["effort"] == "low"
    assert seen[0]["response_schema"] == request.schema


def test_evolution_uses_explicit_high_diagnosis(monkeypatch):
    seen = []
    monkeypatch.setattr(phala, "chat", lambda *a, **kw: seen.append(kw) or completion('{"ok":true}'))
    contract = ProviderContract(phala.MODEL, 4096, 100_000, None, reasoning_effort="high")
    result = contract.generate(instructions="system", evidence="trace", response_schema={"type": "object"},
                               request_context="diagnosis", schema_name="diagnosis")
    contract.validate_output(result)
    assert result.generation["provider"] == "phala"
    assert seen[0]["effort"] == "high"
    assert seen[0]["role"] == "diagnosis"


def test_phala_optimizer_keeps_native_rubric_scoring(monkeypatch):
    seen = []
    report = {"criteria": {"criterion_1": {"level": "A", "reason": "Saved code and output."}},
              "overall_reasoning": "The requested analysis is present."}
    monkeypatch.setattr(phala, "chat", lambda *a, **kw: seen.append(kw) or completion(json.dumps(report)))
    records = grade_full_rubric(rubric_text=RUBRIC, review_text="trace", answer_text="answer",
                                requested_model=phala.MODEL, seed=42)
    spec = build_full_rubric_run_spec(rubric_text=RUBRIC, review_text="trace", answer_text="answer",
                                     requested_model=phala.MODEL, seed=42)
    validate_usage_record(records.usage, spec)
    assert records.score == 100
    assert records.normalized_score == 1
    assert seen[0]["effort"] == "low"
    assert records.usage["call"]["provider"] == "phala"
    assert records.usage["call"]["request_parameters"]["structured_output"] == "prompt_json_schema"


def test_mini_swe_config_requires_explicit_effort():
    config = AgentRunConfig(provider="mini_swe", model=phala.MODEL,
                            reasoning_effort="low", allow_shell=True)
    assert config.reasoning_effort == "low"


def test_loopback_rpc_does_not_timeout_a_healthy_upstream_stream(monkeypatch):
    seen = []
    class Client:
        def __init__(self, **kwargs):
            seen.append(kwargs)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, *args, **kwargs):
            class Response:
                status_code = 200
                def json(self):
                    return completion('{}')
            return Response()
    monkeypatch.setenv('PHALA_RELAY_URL', 'http://127.0.0.1:12345')
    monkeypatch.setenv('PHALA_RELAY_TOKEN', 'test-local-token')
    monkeypatch.setattr(phala.httpx, 'Client', Client)
    phala.chat([{'role': 'user', 'content': 'test'}], max_tokens=10, role='quality')
    assert len(seen) == 1
    assert seen[0]['timeout'].read is None
    assert seen[0]['timeout'].connect == 15
    assert seen[0]['trust_env'] is False
