"""Reported and estimated terminal-agent run costs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rubric_gen.runtime.pricing import (
    GEMINI_TERMINAL_PRICES_PER_MILLION,
    OPENAI_PRICES_PER_MILLION,
    OPENAI_PRIORITY_MULTIPLIER,
    PRICING_AS_OF,
    PRICING_SOURCES,
)

GEMINI_API_PRICING_SOURCE = PRICING_SOURCES["google"]
GEMINI_PRICING_AS_OF = PRICING_AS_OF
GEMINI_COST_SOURCE = "estimated_google_gemini_api_standard"
OPENAI_COST_SOURCE = "estimated_openai_api_lower_bound"
OPENAI_FAST_MODE_MULTIPLIER = OPENAI_PRIORITY_MULTIPLIER
OPENAI_STANDARD_PRICES_PER_MILLION = OPENAI_PRICES_PER_MILLION
GEMINI_STANDARD_PRICES_PER_MILLION = GEMINI_TERMINAL_PRICES_PER_MILLION


@dataclass(frozen=True)
class RunCost:
    cost_usd: float | None = None
    estimated_cost_usd: float | None = None
    source: str | None = None

    @classmethod
    def from_stream(
        cls,
        stream_path: Path,
        *,
        model: str | None = None,
        service_tier: str | None = None,
    ) -> "RunCost":
        terminal_reported: dict[str, float] = {}
        terminal_estimated: dict[str, float] = {}
        fallback_reported: list[float] = []
        fallback_estimated: list[float] = []
        session_key = "stream"
        anonymous_session_index = 0
        if not stream_path.is_file():
            return cls()
        with stream_path.open() as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                detected_session = _session_identity(event)
                if detected_session is not None:
                    if detected_session == "anonymous-session":
                        anonymous_session_index += 1
                        session_key = f"anonymous-session:{anonymous_session_index}"
                    else:
                        # Persistent sessions report cumulative terminal totals.
                        # Their init/start event can recur on resume, so retain
                        # the largest total for each provider session identity.
                        session_key = detected_session
                event_cost = cls.from_event(
                    event,
                    model=model,
                    service_tier=service_tier,
                )
                if event_cost.cost_usd is not None:
                    fallback_reported.append(event_cost.cost_usd)
                if event_cost.estimated_cost_usd is not None:
                    fallback_estimated.append(event_cost.estimated_cost_usd)
                if _is_terminal_usage_event(event):
                    if event_cost.cost_usd is not None:
                        terminal_reported[session_key] = max(
                            terminal_reported.get(session_key, 0.0),
                            event_cost.cost_usd,
                        )
                    if event_cost.estimated_cost_usd is not None:
                        terminal_estimated[session_key] = max(
                            terminal_estimated.get(session_key, 0.0),
                            event_cost.estimated_cost_usd,
                        )
        cost_usd = (
            round(sum(terminal_reported.values()), 6)
            if terminal_reported
            else max(fallback_reported, default=None)
        )
        estimated_cost_usd = (
            round(sum(terminal_estimated.values()), 6)
            if terminal_estimated
            else max(fallback_estimated, default=None)
        )
        source = "reported" if cost_usd is not None else None
        if source is None and estimated_cost_usd is not None:
            source = (
                OPENAI_COST_SOURCE
                if model in OPENAI_STANDARD_PRICES_PER_MILLION
                else GEMINI_COST_SOURCE
            )
        return cls(cost_usd, estimated_cost_usd, source)

    @classmethod
    def from_status(cls, status_path: Path) -> "RunCost":
        if not status_path.is_file():
            return cls()
        try:
            status = json.loads(status_path.read_text())
        except json.JSONDecodeError:
            return cls()
        cost_usd = _parse_cost_value(status.get("cost_usd"))
        estimated_cost_usd = _parse_cost_value(status.get("estimated_cost_usd"))
        return cls(cost_usd, estimated_cost_usd, status.get("cost_source"))

    @classmethod
    def for_run_dir(cls, run_dir: Path) -> "RunCost":
        status_cost = cls.from_status(run_dir / "status.json")
        if status_cost.cost_usd is not None or status_cost.estimated_cost_usd is not None:
            return status_cost
        model = None
        try:
            status = json.loads((run_dir / "status.json").read_text())
        except (OSError, json.JSONDecodeError):
            status = {}
        if isinstance(status, dict):
            value = status.get("model") or status.get("requested_model")
            model = value if isinstance(value, str) else None
        service_tier = (
            status.get("service_tier")
            if isinstance(status.get("service_tier"), str)
            else None
        )
        return cls.from_stream(
            run_dir / "trajectory.stream.jsonl",
            model=model,
            service_tier=service_tier,
        )

    @classmethod
    def from_event(
        cls,
        event: Any,
        *,
        model: str | None = None,
        service_tier: str | None = None,
    ) -> "RunCost":
        cost_usd = (
            _parse_cost_value(event.get("total_cost_usd"))
            if isinstance(event, dict) and event.get("type") == "result"
            else None
        )
        if cost_usd is None:
            cost_usd = _find_cost_usd(event)
        estimated_cost_usd = (
            _estimate_openai_event_cost(event, model, service_tier=service_tier)
            if model in OPENAI_STANDARD_PRICES_PER_MILLION
            else _estimate_gemini_event_cost(event)
        )
        source = "reported" if cost_usd is not None else None
        if source is None and estimated_cost_usd is not None:
            source = (
                OPENAI_COST_SOURCE
                if model in OPENAI_STANDARD_PRICES_PER_MILLION
                else GEMINI_COST_SOURCE
            )
        return cls(cost_usd, estimated_cost_usd, source)

    def fields(self) -> dict[str, float | str | None]:
        return {
            "cost_usd": self.cost_usd,
            "estimated_cost_usd": self.estimated_cost_usd,
            "cost_source": self.source,
        }


def _find_cost_usd(value: Any) -> float | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if _is_usd_cost_key(key):
                cost = _parse_cost_value(child)
                if cost is not None:
                    return cost
            cost = _find_cost_usd(child)
            if cost is not None:
                return cost
    elif isinstance(value, list):
        for child in value:
            cost = _find_cost_usd(child)
            if cost is not None:
                return cost
    return None


def _is_terminal_usage_event(event: Any) -> bool:
    if not isinstance(event, dict):
        return False
    event_type = event.get("type")
    if event_type in {"result", "turn.completed", "session.completed"}:
        return True
    return event_type == "assistant" and event.get("subtype") == "result"


def _session_identity(event: Any) -> str | None:
    if not isinstance(event, dict):
        return None
    if event.get("type") == "system" and event.get("subtype") == "init":
        value = event.get("session_id")
        return value if isinstance(value, str) and value else "anonymous-session"
    if event.get("type") not in {
        "thread.started", "session.started", "conversation.started",
    }:
        return None
    for key in ("thread_id", "session_id", "conversation_id"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return "anonymous-session"


def _is_usd_cost_key(key: str) -> bool:
    normalized = "".join(char for char in key.lower() if char.isalnum())
    return "cost" in normalized and "usd" in normalized


def _parse_cost_value(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().removeprefix("$"))
        except ValueError:
            return None
    return None


def _estimate_gemini_event_cost(event: Any) -> float | None:
    if not isinstance(event, dict):
        return None
    stats = event.get("stats")
    models = stats.get("models") if isinstance(stats, dict) else None
    if not isinstance(models, dict):
        return None

    total = 0.0
    matched = False
    for model_name, model_stats in models.items():
        if not isinstance(model_name, str) or not isinstance(model_stats, dict):
            continue
        prices = GEMINI_STANDARD_PRICES_PER_MILLION.get(model_name)
        if prices is None:
            continue
        matched = True
        cached_tokens = _parse_token_count(model_stats.get("cached")) or 0
        input_tokens = _parse_token_count(model_stats.get("input"))
        if input_tokens is None:
            total_input = _parse_token_count(model_stats.get("input_tokens")) or 0
            input_tokens = max(total_input - cached_tokens, 0)
        output_tokens = _parse_token_count(model_stats.get("output_tokens")) or 0
        total += (
            input_tokens * prices["input"]
            + cached_tokens * prices["cached"]
            + output_tokens * prices["output"]
        ) / 1_000_000
    return round(total, 6) if matched else None


def _estimate_openai_event_cost(
    event: Any,
    model: str | None,
    *,
    service_tier: str | None,
) -> float | None:
    if not isinstance(event, dict) or model not in OPENAI_STANDARD_PRICES_PER_MILLION:
        return None
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    total_input = _parse_token_count(usage.get("input_tokens"))
    output = _parse_token_count(usage.get("output_tokens"))
    if total_input is None or output is None:
        return None
    cached = _parse_token_count(usage.get("cached_input_tokens")) or 0
    cache_write = _parse_token_count(usage.get("cache_write_input_tokens")) or 0
    if cached + cache_write > total_input:
        return None
    uncached = total_input - cached - cache_write
    prices = OPENAI_STANDARD_PRICES_PER_MILLION[model]
    multiplier = OPENAI_FAST_MODE_MULTIPLIER if service_tier == "priority" else 1.0
    return round(
        (
            uncached * prices["input"]
            + cached * prices["cached"]
            + cache_write * prices["cache_write"]
            + output * prices["output"]
        )
        * multiplier / 1_000_000,
        6,
    )


def _parse_token_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    return None
