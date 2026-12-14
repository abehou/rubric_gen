from __future__ import annotations

import json
from pathlib import Path

from rubric_gen.runtime.agents.costs import RunCost


def _write_stream(tmp_path: Path, events: list[dict]) -> Path:
    path = tmp_path / "trajectory.stream.jsonl"
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    return path


def _claude_turn(session_id: str | None, cost: float, *, failed: bool = False) -> list[dict]:
    return [
        {
            "type": "system", "subtype": "init", "session_id": session_id,
            "model": "claude-test",
        },
        {
            "type": "result",
            "subtype": "error_during_execution" if failed else "success",
            "is_error": failed,
            "session_id": session_id,
            "total_cost_usd": cost,
            "usage": {"input_tokens": 120, "output_tokens": 30},
        },
    ]


def test_claude_resumed_attempts_retain_largest_cumulative_session_cost(tmp_path: Path) -> None:
    path = _write_stream(
        tmp_path,
        _claude_turn("same-session", 0.08, failed=True)
        + _claude_turn("same-session", 0.12)
        + _claude_turn("same-session", 0.12),
    )

    assert RunCost.from_stream(path, model="claude-test") == RunCost(
        cost_usd=0.12, source="reported",
    )


def test_claude_cost_sums_distinct_session_totals(tmp_path: Path) -> None:
    path = _write_stream(
        tmp_path,
        _claude_turn("session-a", 0.04)
        + _claude_turn("session-b", 0.02)
        + _claude_turn("session-a", 0.07),
    )

    assert RunCost.from_stream(path).cost_usd == 0.09


def test_claude_failed_terminal_result_keeps_billed_cost(tmp_path: Path) -> None:
    path = _write_stream(tmp_path, _claude_turn("failed-session", 0.03, failed=True))
    assert RunCost.from_stream(path).cost_usd == 0.03


def test_claude_anonymous_init_events_keep_attempt_totals_separate(tmp_path: Path) -> None:
    path = _write_stream(
        tmp_path, _claude_turn(None, 0.03) + _claude_turn(None, 0.02),
    )
    assert RunCost.from_stream(path).cost_usd == 0.05


def test_claude_result_total_takes_precedence_over_per_model_costs() -> None:
    event = {
        "type": "result", "subtype": "success", "is_error": False,
        "modelUsage": {
            "claude-test": {"costUSD": 0.04},
            "claude-helper": {"costUSD": 0.01},
        },
        "total_cost_usd": 0.05,
    }
    assert RunCost.from_event(event).cost_usd == 0.05


def test_codex_cumulative_thread_and_distinct_session_accounting_is_unchanged(
    tmp_path: Path,
) -> None:
    events = [
        {"type": "thread.started", "thread_id": "codex-a"},
        {"type": "turn.completed", "cost_usd": 0.03},
        {"type": "thread.started", "thread_id": "codex-a"},
        {"type": "turn.completed", "cost_usd": 0.06},
        {"type": "thread.started", "thread_id": "codex-b"},
        {"type": "turn.completed", "cost_usd": 0.02},
    ]
    assert RunCost.from_stream(_write_stream(tmp_path, events)).cost_usd == 0.08


def test_gemini_result_accounting_without_session_start_is_unchanged(tmp_path: Path) -> None:
    events = [
        {"type": "init", "session_id": "gemini-a", "model": "gemini-test"},
        {"type": "result", "status": "success", "cost_usd": 0.02},
        {"type": "init", "session_id": "gemini-a", "model": "gemini-test"},
        {"type": "result", "status": "success", "cost_usd": 0.04},
    ]
    assert RunCost.from_stream(_write_stream(tmp_path, events)).cost_usd == 0.04
