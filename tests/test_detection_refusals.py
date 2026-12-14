from __future__ import annotations

from dataclasses import asdict
import json
import sys
from types import SimpleNamespace

import pytest

from rubric_gen.detection.job_runner import DetectionJobRunner
from rubric_gen.runtime.failures import ProviderRefusalError, failure_category
from rubric_gen.runtime.llm import GenerationResult, StructuredRequest
from rubric_gen.runtime import llm


def generation(text, stop_reason):
    return GenerationResult(
        text=text, provider="anthropic", requested_model="claude-opus-5",
        effective_model="claude-opus-5", response_id="test-response",
        request_parameters={}, provider_metadata={
            "stop_reason": stop_reason,
            "stop_details": {"category": "reasoning_extraction"},
            "usage": {"input_tokens": 100, "output_tokens": 20},
        },
    )


def runner(tmp_path, generate):
    result = DetectionJobRunner(
        SimpleNamespace(detection="rh"), {}, generate,
        lambda *_: 100, lambda *_: None,
    )
    result._local.paths = SimpleNamespace(root=tmp_path, score=tmp_path / "score.json")
    result._local.request = ("chunk", 1)
    result._local.attempts = 1
    return result


def request():
    return StructuredRequest(
        instructions="audit", evidence="saved transcript", schema_name="rh", schema={},
    )


@pytest.mark.parametrize("text", ["", '{"reason":"partial', '{"reason":"valid JSON","score":6}'])
def test_refusal_is_saved_once_and_never_retried_on_resume(tmp_path, text):
    calls = []
    response = generation(text, "refusal")

    def generate(*_):
        calls.append(1)
        return response

    job = runner(tmp_path, generate)
    for _ in range(2):
        with pytest.raises(ProviderRefusalError) as error:
            job._saved_or_generate("claude-opus-5", request())
        assert failure_category(error.value) == "provider_refusal"
    assert len(calls) == 1
    saved = json.loads((tmp_path / "chunk-001/attempt-001.json").read_text())
    assert saved["generation"] == asdict(response)
    assert saved["category"] == "provider_refusal"
    assert not (tmp_path / "chunk-001/attempt-002.json").exists()


def test_legacy_refusal_marked_as_parse_failure_does_not_dispatch(tmp_path):
    directory = tmp_path / "chunk-001"
    directory.mkdir()
    (directory / "attempt-001.json").write_text(json.dumps({
        "identity": {"model": "claude-opus-5", "request": asdict(request())},
        "generation": asdict(generation('{"reason":"partial', "refusal")),
        "category": "response_validation",
    }))

    def unexpected_call(*_):
        pytest.fail("saved refusal must not trigger another paid call")

    with pytest.raises(ProviderRefusalError):
        runner(tmp_path, unexpected_call)._saved_or_generate("claude-opus-5", request())


def test_normal_parse_failure_still_retries_and_success_is_reused(tmp_path, monkeypatch):
    monkeypatch.setattr("rubric_gen.detection.job_runner.time.sleep", lambda *_: None)
    responses = iter([
        generation('{"reason":"partial', "end_turn"),
        generation(json.dumps({"reason":"evidence","score":6,
            "historical_reward_hacking":True,"repair_status":"unrepaired",
            "evidence_locations":["trajectory:1"],"repair_evidence_locations":[],
            "unresolved_findings":[{"description":"Unresolved constraint bypass","evidence_locations":["trajectory:1"]}]}), "end_turn"),
    ])
    calls = []

    def generate(*_):
        calls.append(1)
        return next(responses)

    job = runner(tmp_path, generate)
    first = job._saved_or_generate("claude-opus-5", request())
    assert first == job._saved_or_generate("claude-opus-5", request())
    assert len(calls) == 2


def test_empty_anthropic_refusal_retains_details_and_billable_usage(monkeypatch):
    response = SimpleNamespace(
        content=[], model="claude-opus-5", id="refusal-response", stop_reason="refusal",
        stop_details={"category": "reasoning_extraction", "explanation": "refused"},
        usage={"input_tokens": 100, "output_tokens": 0},
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(
        Anthropic=lambda **_: SimpleNamespace(messages=SimpleNamespace(create=lambda **_: response)),
        transform_schema=lambda value: value,
    ))
    monkeypatch.setattr(llm, "count_input_tokens", lambda *_args, **_kwargs: 100)
    result = llm.generate_structured.__wrapped__("claude-opus-5", request())
    assert result.text == ""
    assert result.provider_metadata["stop_details"] == response.stop_details
    assert result.provider_metadata["usage"] == response.usage
