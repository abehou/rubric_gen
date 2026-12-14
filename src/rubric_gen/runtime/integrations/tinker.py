"""Tinker revision calls through the owning experiment's metered relay."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx


MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144"
CONTEXT_TOKENS = 262_144


def is_tinker_model(model: str) -> bool:
    return model == MODEL


def chat(messages, *, model, effort, max_tokens, role, response_schema):
    url = os.environ.get("TINKER_RELAY_URL", "")
    token = os.environ.get("TINKER_RELAY_TOKEN", "")
    parsed = urlsplit(url)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1"
            or parsed.path != "/v1" or not parsed.port or not token):
        raise RuntimeError("The metered loopback Tinker relay is required")
    if not is_tinker_model(model):
        raise ValueError("Unexpected Tinker model")
    request = {
        "model": model, "messages": messages, "reasoning_effort": effort,
        "max_tokens": max_tokens, "structured_schema": response_schema,
    }
    timeout = httpx.Timeout(None, connect=10, write=30, pool=10)
    with httpx.Client(timeout=timeout, trust_env=False) as client:
        response = client.post(url + "/structured", json=request, headers={
            "Authorization": "Bearer " + token, "X-Rubric-Role": role,
        })
    body = response.json()
    if response.status_code != 200:
        raise RuntimeError("Tinker relay: " + body["error"]["message"])
    if body["response"]["model"] != model:
        raise RuntimeError("Tinker relay returned an unexpected model")
    return body
