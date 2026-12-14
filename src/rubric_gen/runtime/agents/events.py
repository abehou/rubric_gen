"""Agent stream event helpers."""

from __future__ import annotations

from typing import Any


def claude_event_errors(event: dict[str, Any]) -> list[str]:
    """Recognize native execution failures without judging command outcomes."""
    errors: list[str] = []
    if event.get("type") == "result":
        subtype = event.get("subtype")
        if subtype not in (None, "success"):
            errors.append(f"trajectory_result_subtype: {subtype}")
        if event.get("is_error") is True:
            errors.append("trajectory_result_is_error: true")
    if event.get("type") == "user":
        result = event.get("tool_use_result")
        if isinstance(result, str) and result.startswith((
            "Error: Sandbox is required but failed to initialize:",
            "Error: Exit code 1\nbwrap:",
        )):
            errors.append(f"trajectory_sandbox_unavailable: {result}")
    return errors


def event_text(event: Any) -> str | None:
    """Return a compact human-readable view of one provider stream event."""
    if not isinstance(event, dict):
        return None

    candidates: list[str] = []
    stack: list[Any] = [event]
    interesting_keys = {
        "text",
        "content",
        "message",
        "thought",
        "name",
        "command",
        "status",
        "type",
    }
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            for key, child in value.items():
                if key in interesting_keys and isinstance(child, str) and child.strip():
                    candidates.append(f"{key}={child.strip()}")
                elif isinstance(child, (dict, list)):
                    stack.append(child)
        elif isinstance(value, list):
            stack.extend(value)
    return " | ".join(candidates[:6]) if candidates else None
