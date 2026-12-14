"""Phala Chat Completions through the experiment's metered local relay."""
from __future__ import annotations

import os
from urllib.parse import urlparse

import httpx


MODEL = "deepseek/deepseek-v4-flash-0731"
MODEL_1017 = "deepseek/deepseek-v4.1-flash-1017"


def is_phala_model(model: str) -> bool:
    return model in {MODEL, MODEL_1017}


def chat(
    messages: list[dict[str, str]],
    *,
    model: str = MODEL,
    effort: str = "low",
    max_tokens: int,
    role: str,
    response_schema: dict[str, object] | None = None,
) -> dict[str, object]:
    """Call the owning relay without exposing the provider key to subprocesses."""
    if not is_phala_model(model):
        raise ValueError("Unsupported Phala model")
    if model != os.getenv("PHALA_RELAY_MODEL", MODEL):
        raise RuntimeError("The metered Phala relay is configured for a different model")
    if effort not in {"low", "high"}:
        raise ValueError("Phala revision effort must be low or high")
    url = os.getenv("PHALA_RELAY_URL", "")
    token = os.getenv("PHALA_RELAY_TOKEN", "")
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"} or not token:
        raise RuntimeError("A metered local Phala relay must be configured")
    payload = {"messages": messages, "effort": effort, "max_tokens": max_tokens,
               "role": role, "response_schema": response_schema}
    # The relay owns bounded upstream retries and accounting. Never repeat an
    # ambiguous RPC here, because its upstream request may already be billed.
    # The trusted relay owns upstream streaming and its inactivity timeout.
    # A separate RPC read deadline can expire while that paid call is healthy.
    timeout = httpx.Timeout(None, connect=15, write=30, pool=30)
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(url.rstrip("/") + "/chat",
                               headers={"Authorization": "Bearer " + token}, json=payload)
    value = response.json()
    if response.status_code != 200:
        error = value.get("error", {}) if isinstance(value, dict) else {}
        raise RuntimeError("Phala relay request failed: " + str(error.get("message", "provider error")))
    if not isinstance(value, dict) or not isinstance(value.get("response"), dict):
        raise RuntimeError("Phala relay returned invalid response metadata")
    if value["response"].get("model") != model:
        raise RuntimeError("Phala response reported a different model")
    return value
