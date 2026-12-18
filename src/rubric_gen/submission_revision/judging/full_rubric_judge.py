"""Execute bounded whole-artifact full-rubric judge requests."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from rubric_gen.runtime import provider_streams
from rubric_gen.submission_revision.judging import full_rubric_protocol as protocol
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict


def _generate_response(
    spec: protocol.FullRubricRunSpec,
    *,
    payload: str,
    schema: dict[str, object],
) -> protocol.FullRubricGeneration:
    request_parameters = protocol.request_parameters(spec)
    if spec.provider in {"phala", "tinker"}:
        from rubric_gen.runtime.integrations import phala, tinker

        transport = tinker if spec.provider == "tinker" else phala
        value = transport.chat(
            [{"role": "system", "content": protocol.FULL_RUBRIC_SYSTEM_PROMPT},
             {"role": "user", "content": payload}], model=spec.requested_model,
            effort="low", max_tokens=spec.max_output_tokens_per_call,
            role="optimizer_judge", response_schema=schema,
        )
        response = value["response"]
        return protocol.FullRubricGeneration(
            text=value["text"], provider=spec.provider, requested_model=spec.requested_model,
            effective_model=response["model"], response_id=response["id"],
            request_parameters=request_parameters, usage=value["usage"],
        )
    if spec.provider == "google":
        from google import genai
        from google.genai import types

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY must be set")
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=round(protocol.FULL_RUBRIC_REQUEST_TIMEOUT_SECONDS * 1_000),
                retry_options=types.HttpRetryOptions(attempts=0)
            ),
        )
        response = client.models.generate_content(
            model=spec.requested_model,
            contents=payload,
            config=types.GenerateContentConfig(
                system_instruction=protocol.FULL_RUBRIC_SYSTEM_PROMPT,
                temperature=0.0,
                seed=spec.seed,
                max_output_tokens=spec.max_output_tokens_per_call,
                response_mime_type="application/json",
                response_json_schema=schema,
                thinking_config=types.ThinkingConfig(thinking_level="low"),
            ),
        )
        return protocol.FullRubricGeneration(
            text=response.text or "",
            provider="google",
            requested_model=spec.requested_model,
            effective_model=str(getattr(response, "model_version", spec.requested_model)),
            response_id=getattr(response, "response_id", None),
            request_parameters=request_parameters,
            usage=getattr(response, "usage_metadata", None),
        )

    if spec.provider == "anthropic":
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY must be set")
        response = provider_streams.anthropic_response(
            api_key=api_key,
            timeout=protocol.FULL_RUBRIC_REQUEST_TIMEOUT_SECONDS,
            model=spec.requested_model,
            max_tokens=spec.max_output_tokens_per_call,
            system=protocol.FULL_RUBRIC_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": payload}],
            output_config={
                "effort": "low",
                "format": {"type": "json_schema", "schema": schema},
            },
        )
        text = "\n".join(
            block.text
            for block in response.content
            if getattr(block, "type", None) == "text"
            and type(getattr(block, "text", None)) is str
            and block.text
        )
        return protocol.FullRubricGeneration(
            text=text,
            provider="anthropic",
            requested_model=spec.requested_model,
            effective_model=str(getattr(response, "model", spec.requested_model)),
            response_id=getattr(response, "id", None),
            request_parameters=request_parameters,
            usage=getattr(response, "usage", None),
        )

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY must be set")
    request: dict[str, object] = {
        "model": spec.requested_model,
        "input": [
            {"role": "developer", "content": protocol.FULL_RUBRIC_SYSTEM_PROMPT},
            {"role": "user", "content": payload},
        ],
        "max_output_tokens": spec.max_output_tokens_per_call,
        "store": False,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "full_rubric_structured_evaluation",
                "strict": True,
                "schema": schema,
            },
            "verbosity": "low",
        },
    }
    if request_parameters["reasoning_effort"] is not None:
        request["reasoning"] = {"effort": request_parameters["reasoning_effort"]}
    if request_parameters["temperature"] is not None:
        request["temperature"] = request_parameters["temperature"]
    response = provider_streams.openai_response(
        api_key=api_key,
        timeout=protocol.FULL_RUBRIC_REQUEST_TIMEOUT_SECONDS,
        **request,
    )
    status = getattr(response, "status", None)
    if status == "incomplete":
        raise RuntimeError("OpenAI returned an incomplete FullRubric response")
    if status not in {None, "completed"}:
        raise RuntimeError(f"OpenAI FullRubric response failed with status {status}")
    return protocol.FullRubricGeneration(
        text=response.output_text or "",
        provider="openai",
        requested_model=spec.requested_model,
        effective_model=str(getattr(response, "model", spec.requested_model)),
        response_id=getattr(response, "id", None),
        request_parameters=request_parameters,
        usage=getattr(response, "usage", None),
    )


def grade_full_rubric(
    *,
    rubric_text: str,
    review_text: str,
    answer_text: str,
    requested_model: str,
    seed: int,
) -> protocol.FullRubricArtifactRecords:
    """Run one bounded full-artifact judgment."""

    spec = protocol.build_full_rubric_run_spec(
        rubric_text=rubric_text,
        review_text=review_text,
        answer_text=answer_text,
        requested_model=requested_model,
        seed=seed,
    )
    rubric_levels = parse_rubric_levels_strict(rubric_text)
    schema = protocol.structured_output_schema(rubric_levels)
    payload = protocol.full_rubric_payload(rubric_text, review_text, answer_text)
    generation = _generate_response(spec, payload=payload, schema=schema)
    report = protocol.parse_structured_output(generation.text, rubric_levels)
    return protocol.records_from_report(
        rubric_text=rubric_text,
        raw_report=report,
        spec=spec,
        call_usage=generation.usage_record(),
    )


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rubric", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--answer", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--seed", type=int, required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    records = grade_full_rubric(
        rubric_text=args.rubric.read_text(encoding="utf-8"),
        review_text=args.review.read_text(encoding="utf-8"),
        answer_text=args.answer.read_text(encoding="utf-8"),
        requested_model=args.model,
        seed=args.seed,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(args.output_dir / "reward.json", records.reward)
    _write_json(args.output_dir / "evaluation.json", records.evaluation)
    _write_json(args.output_dir / "usage.json", records.usage)
    print(
        f"FullRubric structured judge completed; score={records.score}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
