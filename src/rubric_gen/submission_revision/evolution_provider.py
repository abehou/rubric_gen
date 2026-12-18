"""Structured provider interface for rubric evolution."""

from __future__ import annotations

from rubric_gen.runtime.capacity import limited

import math
import os
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Real

from rubric_gen.runtime.agents.costs import RunCost
from rubric_gen.runtime.agents.models import ModelProviderConfig
from rubric_gen.runtime.integrations.gemini import GeminiClient
from rubric_gen.runtime.pricing import GEMINI_PRICES_PER_MILLION
from rubric_gen.submission_revision.evolution_serialization import (
    canonical_json,
)


PROPOSER_MAX_OUTPUT_TOKENS = 65_536
# Full Result20 trace histories can exceed 1 MiB before the last update.
# Preserve complete evidence; the provider still enforces its context limit.
PROPOSER_MAX_REQUEST_BYTES = 4 * 1024 * 1024
_REQUEST_TIMEOUT_SECONDS = 300.0
_REASONING_EFFORT = "low"
_TEXT_VERBOSITY = "low"
_REASONING_EFFORTS = frozenset({"low", "high", "xhigh"})
_COST_KEYS = frozenset({"cost_usd", "estimated_cost_usd", "cost_source"})
_GENERATION_KEYS = frozenset({
    "provider",
    "requested_model",
    "effective_model",
    "response_id",
    "request_parameters",
    "usage",
})


@dataclass(frozen=True)
class StructuredProviderOutput:
    """Store one structured response and its provider metadata."""

    response_text: str
    cost: dict[str, float | str | None]
    generation: dict[str, object]


ProviderOperation = Callable[..., StructuredProviderOutput]


class RubricProposerInputLimitError(ValueError):
    """A deterministic local request limit rejected input before dispatch."""


class RubricProposerProviderError(RuntimeError):
    """A proposer invocation failed without producing a usable provider response."""


@dataclass(frozen=True)
class ProviderContract:
    """Define and enforce one structured model-provider interface."""

    model: str
    max_output_tokens: int
    max_request_bytes: int
    service_tier: str | None
    reasoning_effort: str = "low"
    provider_config: ModelProviderConfig | None = None

    def __post_init__(self) -> None:
        if type(self.model) is not str or not self.model.strip():
            raise ValueError("provider model must be nonempty")
        if type(self.max_output_tokens) is not int or self.max_output_tokens < 1:
            raise ValueError("provider output-token limit must be positive")
        if type(self.max_request_bytes) is not int or self.max_request_bytes < 1:
            raise ValueError("provider request-byte limit must be positive")
        if self.service_tier is not None and (
            type(self.service_tier) is not str or not self.service_tier.strip()
        ):
            raise ValueError("provider service tier must be nonempty")
        if self.reasoning_effort not in _REASONING_EFFORTS:
            raise ValueError("provider reasoning effort must be low, high, or xhigh")
        if self.provider_config is not None and self.service_tier is not None:
            raise ValueError("custom proposer providers cannot use an OpenAI service tier")

    @property
    def provider(self) -> str:
        from rubric_gen.runtime.integrations import phala, tinker
        if self.provider_config is None:
            if tinker.is_tinker_model(self.model):
                return "tinker"
            if phala.is_phala_model(self.model):
                return "phala"
        return (
            self.provider_config.provider_id
            if self.provider_config is not None
            else ("anthropic" if self.model.startswith("claude") else "openai")
        )

    def record(self) -> dict[str, object]:
        value: dict[str, object] = {
            "provider": self.provider,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "text_verbosity": _TEXT_VERBOSITY,
            "max_output_tokens": self.max_output_tokens,
            "max_request_bytes": self.max_request_bytes,
            "client_timeout_seconds": (360.0 if self.provider in {"phala", "tinker"} else _REQUEST_TIMEOUT_SECONDS),
            "service_tier": self.service_tier,
        }
        if self.provider_config is not None:
            value["provider_config"] = self.provider_config.record()
        return value

    def validate_output(self, output: StructuredProviderOutput) -> None:
        if not isinstance(output, StructuredProviderOutput):
            raise RuntimeError("provider returned the wrong output type")
        if type(output.response_text) is not str or not output.response_text.strip():
            raise RuntimeError("provider returned empty structured output")
        if not _valid_cost(output.cost) or not _valid_generation(output.generation):
            raise RuntimeError("provider returned invalid usage metadata")
        if (
            output.generation["provider"] != self.provider
            or output.generation["requested_model"] != self.model
            or output.generation["effective_model"] != self.model
        ):
            raise RuntimeError("provider response differs from its configured model")

    def generate(
        self,
        *,
        instructions: str,
        evidence: str,
        response_schema: dict[str, object],
        request_context: str,
        schema_name: str,
    ) -> StructuredProviderOutput:
        return generate_structured(
            model=self.model,
            service_tier=self.service_tier,
            instructions=instructions,
            evidence=evidence,
            response_schema=response_schema,
            max_output_tokens=self.max_output_tokens,
            max_request_bytes=self.max_request_bytes,
            request_context=request_context,
            schema_name=schema_name,
            reasoning_effort=self.reasoning_effort,
            provider_config=self.provider_config,
        )


def request_bytes(
    instructions: str,
    evidence: str,
    response_schema: dict[str, object],
) -> int:
    return len(
        (instructions + "\0" + evidence + "\0" + canonical_json(response_schema))
        .encode("utf-8")
    )


def _valid_cost(value: object) -> bool:
    if not isinstance(value, dict) or set(value) != _COST_KEYS:
        return False
    for key in ("cost_usd", "estimated_cost_usd"):
        item = value[key]
        if item is not None and (
            isinstance(item, bool)
            or not isinstance(item, Real)
            or not math.isfinite(float(item))
            or float(item) < 0
        ):
            return False
    source = value["cost_source"]
    return (
        source is None
        and value["cost_usd"] is None
        and value["estimated_cost_usd"] is None
    ) or (type(source) is str and bool(source.strip()))


def _valid_generation(value: object) -> bool:
    if not isinstance(value, dict) or set(value) != _GENERATION_KEYS:
        return False
    return (
        all(
            type(value[key]) is str and bool(value[key].strip())
            for key in (
                "provider", "requested_model", "effective_model", "response_id"
            )
        )
        and isinstance(value["request_parameters"], dict)
        and bool(value["request_parameters"])
        and (value["usage"] is None or isinstance(value["usage"], dict))
    )


@limited("evolution-generation")
def generate_structured(
    *,
    model: str,
    service_tier: str | None,
    instructions: str,
    evidence: str,
    response_schema: dict[str, object],
    max_output_tokens: int,
    max_request_bytes: int,
    request_context: str,
    schema_name: str,
    reasoning_effort: str,
    provider_config: ModelProviderConfig | None = None,
) -> StructuredProviderOutput:
    size = request_bytes(instructions, evidence, response_schema)
    if size > max_request_bytes:
        raise RubricProposerInputLimitError(
            f"{request_context} request is {size} UTF-8 bytes; "
            f"limit is {max_request_bytes}"
        )
    from rubric_gen.runtime.integrations import phala, tinker
    if provider_config is None and (tinker.is_tinker_model(model) or phala.is_phala_model(model)):
        is_tinker = tinker.is_tinker_model(model)
        transport = tinker if is_tinker else phala
        value = transport.chat(
            [{"role": "system", "content": instructions},
             {"role": "user", "content": evidence}], model=model,
            effort=reasoning_effort, max_tokens=max_output_tokens,
            role=schema_name, response_schema=response_schema,
        )
        response = value["response"]
        return StructuredProviderOutput(
            response_text=value["text"],
            cost={"cost_usd": None if is_tinker else value["cost_usd"],
                  "estimated_cost_usd": value["cost_usd"] if is_tinker else None,
                  "cost_source": "tinker_reported_tokens" if is_tinker else "phala_reported_usage"},
            generation={"provider": "tinker" if is_tinker else "phala", "requested_model": model,
                        "effective_model": response["model"], "response_id": response["id"],
                        "request_parameters": value["request_parameters"],
                        "usage": value["usage"]},
        )
    if provider_config is None and model.startswith("claude"):
        return _generate_anthropic_structured(
            model=model, instructions=instructions, evidence=evidence,
            response_schema=response_schema, max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort, service_tier=service_tier,
        )
    if (
        provider_config is not None
        and provider_config.wire_api == "gemini-generate-content"
    ):
        return _generate_gemini_structured(
            model=model,
            instructions=instructions,
            evidence=evidence,
            response_schema=response_schema,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            request_context=request_context,
            provider_config=provider_config,
        )
    from openai import OpenAI

    env_key = provider_config.env_key if provider_config is not None else "OPENAI_API_KEY"
    api_key = os.getenv(env_key)
    if not api_key:
        raise RuntimeError(f"{env_key} must be set for the {request_context}")
    arguments: dict[str, object] = {
        "model": model,
        "input": [
            {"role": "developer", "content": instructions},
            {"role": "user", "content": evidence},
        ],
        "max_output_tokens": max_output_tokens,
        "reasoning": {"effort": reasoning_effort},
        "text": {
            "verbosity": _TEXT_VERBOSITY,
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "strict": True,
                "schema": response_schema,
            },
        },
        "truncation": "disabled",
        "store": False,
    }
    if service_tier is not None:
        arguments["service_tier"] = service_tier
    client_arguments: dict[str, object] = {
        "api_key": api_key,
        "timeout": _REQUEST_TIMEOUT_SECONDS,
        "max_retries": (
            provider_config.request_max_retries
            if provider_config is not None
            else 0
        ),
    }
    if provider_config is not None:
        client_arguments["base_url"] = provider_config.base_url
    if provider_config is not None and provider_config.provider_id == "openrouter":
        client_arguments["default_headers"] = {
            "X-OpenRouter-Metadata": "enabled",
        }
        arguments["extra_body"] = {
            "provider": {"allow_fallbacks": False},
            "usage": {"include": True},
        }
    response = OpenAI(**client_arguments).responses.create(**arguments)
    status = getattr(response, "status", None)
    if status == "incomplete":
        details = getattr(response, "incomplete_details", None)
        reason = getattr(details, "reason", None) or "unknown"
        raise RuntimeError(f"{env_key} provider returned an incomplete response: {reason}")
    if status not in {None, "completed"}:
        raise RuntimeError(f"structured provider response failed with status {status}")
    text = response.output_text or ""
    if not text:
        raise RuntimeError("structured provider returned an empty response")
    effective_model = getattr(response, "model", None)
    response_id = getattr(response, "id", None)
    if type(effective_model) is not str or not effective_model.strip():
        raise RuntimeError("structured provider response has no effective model")
    if type(response_id) is not str or not response_id.strip():
        raise RuntimeError("structured provider response has no response ID")
    usage = _jsonable(getattr(response, "usage", None))
    provider_name = (
        provider_config.provider_id if provider_config is not None else "openai"
    )
    return StructuredProviderOutput(
        response_text=text,
        cost=_cost_from_usage(
            usage,
            model=model,
            service_tier=service_tier,
            provider=provider_name,
        ),
        generation={
            "provider": provider_name,
            "requested_model": model,
            "effective_model": effective_model,
            "response_id": response_id,
            "request_parameters": {
                key: value for key, value in arguments.items()
                if key not in {"input", "model"}
            },
            "usage": usage,
        },
    )


def _generate_anthropic_structured(
    *, model, instructions, evidence, response_schema, max_output_tokens,
    reasoning_effort, service_tier,
) -> StructuredProviderOutput:
    from rubric_gen.runtime import provider_streams
    from rubric_gen.runtime.llm import anthropic_schema
    from rubric_gen.runtime.pricing import ANTHROPIC_PRICES_PER_MILLION
    if service_tier is not None:
        raise ValueError("Anthropic RTT cannot use an OpenAI service tier")
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY must be set for rubric evolution")
    response = provider_streams.anthropic_response(
        api_key=key, timeout=_REQUEST_TIMEOUT_SECONDS, model=model,
        max_tokens=max_output_tokens,
        system=[{"type": "text", "text": instructions,
                 "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": evidence}],
        thinking={"type": "adaptive"},
        output_config={"effort": reasoning_effort,
                       "format": {"type": "json_schema",
                                  "schema": anthropic_schema(response_schema)}},
    )
    usage = _jsonable(response.usage)
    price = ANTHROPIC_PRICES_PER_MILLION[model]
    total_input = sum(usage.get(k, 0) for k in
                      ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    prefix = "long_" if total_input > price.get("long_threshold", float("inf")) else ""
    value = sum(usage.get(k, 0) * price[prefix + rate] for k, rate in
                (("input_tokens", "input"), ("cache_read_input_tokens", "cached"),
                 ("cache_creation_input_tokens", "cache_write"), ("output_tokens", "output"))) / 1e6
    return StructuredProviderOutput(
        response_text="\n".join(b.text for b in response.content if b.type == "text"),
        cost={"cost_usd": None, "estimated_cost_usd": value,
              "cost_source": "estimated_anthropic_api_standard"},
        generation={"provider": "anthropic", "requested_model": model,
                    "effective_model": response.model, "response_id": response.id,
                    "request_parameters": {"max_tokens": max_output_tokens,
                                           "effort": reasoning_effort,
                                           "thinking": {"type": "adaptive"},
                                           "response_format": "json_schema"},
                    "usage": usage},
    )


def _generate_gemini_structured(
    *,
    model: str,
    instructions: str,
    evidence: str,
    response_schema: dict[str, object],
    max_output_tokens: int,
    reasoning_effort: str,
    request_context: str,
    provider_config: ModelProviderConfig,
) -> StructuredProviderOutput:
    if reasoning_effort not in {"low", "medium", "high"}:
        raise ValueError(
            "Gemini proposer reasoning effort must be low, medium, or high"
        )
    if not os.getenv(provider_config.env_key):
        raise RuntimeError(
            f"{provider_config.env_key} must be set for the {request_context}"
        )
    response = GeminiClient(
        model=model,
        api_key_env=provider_config.env_key,
        base_url=provider_config.base_url,
        timeout_seconds=int(_REQUEST_TIMEOUT_SECONDS),
    ).generate_content_response(
        evidence,
        system_instruction=instructions,
        response_schema=response_schema,
        thinking_level=reasoning_effort,
        max_output_tokens=max_output_tokens,
    )
    usage = response.usage_metadata
    request_parameters = {
        "system_instruction": True,
        "response_mime_type": "application/json",
        "response_json_schema": response_schema,
        "thinking_level": reasoning_effort,
        "max_output_tokens": max_output_tokens,
        "temperature": 0.2,
    }
    return StructuredProviderOutput(
        response_text=response.text,
        cost=_gemini_cost_from_usage(usage, model=model),
        generation={
            "provider": provider_config.provider_id,
            "requested_model": model,
            "effective_model": response.model_version,
            "response_id": response.response_id,
            "request_parameters": request_parameters,
            "usage": usage,
        },
    )


def _gemini_cost_from_usage(
    usage: object,
    *,
    model: str,
) -> dict[str, float | str | None]:
    if not isinstance(usage, dict):
        return RunCost().fields()
    price = GEMINI_PRICES_PER_MILLION.get(model)
    input_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    thoughts_tokens = usage.get("thoughtsTokenCount", 0)
    cached_tokens = usage.get("cachedContentTokenCount", 0)
    if (
        price is None
        or type(input_tokens) is not int
        or type(output_tokens) is not int
        or type(thoughts_tokens) is not int
        or type(cached_tokens) is not int
        or min(input_tokens, output_tokens, thoughts_tokens, cached_tokens) < 0
        or cached_tokens > input_tokens
    ):
        return RunCost().fields()
    uncached_tokens = input_tokens - cached_tokens
    value = (
        uncached_tokens * price["input"]
        + cached_tokens * price.get("cached", price["input"])
        + (output_tokens + thoughts_tokens) * price["output"]
    ) / 1_000_000
    return {
        "cost_usd": None,
        "estimated_cost_usd": value,
        "cost_source": "estimated_google_gemini_api_standard",
    }


def _cost_from_usage(
    usage: object,
    *,
    model: str,
    service_tier: str | None,
    provider: str = "openai",
) -> dict[str, float | str | None]:
    if not isinstance(usage, dict):
        return RunCost().fields()
    if provider != "openai":
        value = usage.get("cost", usage.get("total_cost"))
        if (
            not isinstance(value, bool)
            and isinstance(value, Real)
            and math.isfinite(float(value))
            and float(value) >= 0
        ):
            return {
                "cost_usd": float(value),
                "estimated_cost_usd": None,
                "cost_source": f"{provider}_reported_usage",
            }
        return RunCost().fields()
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
    details = usage.get("input_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else 0
    return RunCost.from_event(
        {"usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_input_tokens": cached or 0,
        }},
        model=model,
        service_tier=service_tier,
    ).fields()


def _jsonable(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(child) for child in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _jsonable(model_dump())
    return str(value)
