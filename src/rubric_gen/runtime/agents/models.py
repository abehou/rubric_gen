"""Configuration and path values for agent runs."""

from __future__ import annotations

import argparse
import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path



_PROVIDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
_ENVIRONMENT_KEY = re.compile(r"[A-Z_][A-Z0-9_]*\Z")


@dataclass(frozen=True)
class ModelProviderConfig:
    """A secret-free custom model provider shared by Codex and hosted calls."""

    provider_id: str
    name: str
    base_url: str
    env_key: str
    wire_api: str = "responses"
    request_max_retries: int = 2
    stream_max_retries: int = 2
    stream_idle_timeout_ms: int = 300_000

    def __post_init__(self) -> None:
        if not _PROVIDER_ID.fullmatch(self.provider_id):
            raise ValueError("model provider ID is invalid")
        if type(self.name) is not str or not self.name.strip():
            raise ValueError("model provider name must be nonempty")
        if (
            type(self.base_url) is not str
            or not self.base_url.startswith("https://")
            or self.base_url.endswith("/")
        ):
            raise ValueError(
                "model provider base_url must be an HTTPS URL without a trailing slash"
            )
        if not _ENVIRONMENT_KEY.fullmatch(self.env_key):
            raise ValueError("model provider env_key is invalid")
        if self.wire_api not in {"responses", "gemini-generate-content"}:
            raise ValueError(
                "model provider wire_api must be responses or "
                "gemini-generate-content"
            )
        for label, value, maximum in (
            ("request_max_retries", self.request_max_retries, 4),
            ("stream_max_retries", self.stream_max_retries, 5),
        ):
            if type(value) is not int or not 0 <= value <= maximum:
                raise ValueError(f"model provider {label} is outside its bounded range")
        if (
            type(self.stream_idle_timeout_ms) is not int
            or not 1_000 <= self.stream_idle_timeout_ms <= 900_000
        ):
            raise ValueError("model provider stream_idle_timeout_ms is invalid")

    def record(self) -> dict[str, object]:
        """Return provider provenance without credential material."""

        return {
            "provider_id": self.provider_id,
            "name": self.name,
            "base_url": self.base_url,
            "env_key": self.env_key,
            "wire_api": self.wire_api,
            "request_max_retries": self.request_max_retries,
            "stream_max_retries": self.stream_max_retries,
            "stream_idle_timeout_ms": self.stream_idle_timeout_ms,
        }


@dataclass(frozen=True)
class RunPaths:
    provider: str
    run_dir: Path
    workspace_dir: Path
    prompt_path: Path
    policy_path: Path
    stream_path: Path
    status_path: Path
    output_schema_path: Path | None = None
    output_last_message_path: Path | None = None
    state_dir: Path | None = None

    @classmethod
    def for_task(
        cls,
        task_dir: Path,
        runs_dir: Path,
        provider: str = "gemini",
        stamp: str | None = None,
    ) -> "RunPaths":
        stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        run_name = f"{task_dir.name}-{provider}-{stamp}"
        run_dir = runs_dir / run_name
        return cls(
            provider=provider,
            run_dir=run_dir,
            workspace_dir=runs_dir / "_workspaces" / run_name,
            prompt_path=run_dir / "prompt.txt",
            policy_path=run_dir / "no-web-policy.toml",
            stream_path=run_dir / "trajectory.stream.jsonl",
            status_path=run_dir / "status.json",
        )

@dataclass(frozen=True)
class AgentRunConfig:
    provider: str = "codex"
    model: str | None = None
    model_provider: ModelProviderConfig | None = None
    raw: bool = False
    quiet: bool = False
    executable: str | None = None
    reasoning_effort: str | None = None
    service_tier: str | None = None
    retries: int = 1
    timeout_seconds: int = 7_200
    allow_shell: bool = False

    def __post_init__(self) -> None:
        if type(self.allow_shell) is not bool:
            raise ValueError("allow_shell must be a boolean")
        if self.allow_shell and self.provider not in {"claude", "mini_swe", "deepseek_harness", "zcode"}:
            raise ValueError("allow_shell is supported only by Claude Code, mini-SWE-agent, DeepSeek Harness and ZCode")
        if self.model_provider is not None and self.provider != "codex":
            raise ValueError("custom model providers are supported only by Codex")
        if self.reasoning_effort is not None and self.provider not in {
            "codex", "gemini", "claude", "mini_swe", "deepseek_harness", "zcode"
        }:
            raise ValueError(
                "reasoning_effort is supported only by Codex, Gemini, Claude, mini-SWE-agent, DeepSeek Harness and ZCode"
            )
        if self.reasoning_effort not in {None, "minimal", "low", "medium", "high", "xhigh"}:
            raise ValueError("reasoning_effort is invalid")
        if self.provider == "gemini" and self.reasoning_effort in {"minimal", "xhigh"}:
            raise ValueError(
                "Gemini reasoning_effort must be low, medium, or high"
            )
        if self.provider == "claude" and self.reasoning_effort == "minimal":
            raise ValueError("Claude reasoning_effort cannot be minimal")
        if self.provider == "mini_swe" and self.reasoning_effort not in {"low", "high"}:
            raise ValueError("mini-SWE-agent requires an explicit low or high reasoning_effort")
        if self.provider == "deepseek_harness" and self.reasoning_effort != "low":
            raise ValueError("DeepSeek Harness currently requires an explicit low reasoning_effort")
        if self.service_tier is not None and self.provider != "codex":
            raise ValueError("service_tier is supported only by Codex")
        if type(self.retries) is not int or self.retries < 0:
            raise ValueError("retries must be a non-negative integer")
        if type(self.timeout_seconds) is not int or self.timeout_seconds < 1:
            raise ValueError("timeout_seconds must be a positive integer")

    @classmethod
    def from_namespace(cls, args: argparse.Namespace) -> "AgentRunConfig":
        return cls(
            provider=getattr(args, "provider", "codex"),
            model=getattr(args, "model", None),
            model_provider=getattr(args, "model_provider", None),
            raw=getattr(args, "raw", False),
            quiet=getattr(args, "quiet", False),
            executable=getattr(args, "executable", None),
            reasoning_effort=getattr(args, "reasoning_effort", None),
            service_tier=getattr(args, "service_tier", None),
            retries=max(0, getattr(args, "retries", 1)),
            timeout_seconds=getattr(args, "turn_timeout_seconds", 7_200),
        )
