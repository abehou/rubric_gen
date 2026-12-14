"""Claude Code stream-json execution evidence, without provider calls.

Message/tool-output shapes follow the official Agent SDK TypeScript reference:
https://code.claude.com/docs/en/agent-sdk/typescript
"""

import json

import pytest

from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.submission_revision.evolution_serialization import canonical_json
from rubric_gen.submission_revision.task_required_enforcement import (
    _command_records,
    _execution_items,
    _execution_text,
    build_execution_witness,
)


def _call(tool_id="toolu_bash", command=".venv/bin/python analysis.py", name="Bash"):
    return {
        "type": "assistant", "session_id": "claude-session",
        "parent_tool_use_id": None,
        "message": {"role": "assistant", "content": [{
            "type": "tool_use", "id": tool_id, "name": name,
            "input": {"command": command},
        }]},
    }


def _result(tool_id="toolu_bash", content="computed 37 rows\n", **fields):
    return {
        "type": "user", "session_id": "claude-session",
        "parent_tool_use_id": None,
        "message": {"role": "user", "content": [{
            "type": "tool_result", "tool_use_id": tool_id, "content": content,
            **fields,
        }]},
    }


def _trajectory(tmp_path, events):
    path = tmp_path / "trajectory.stream.jsonl"
    path.write_text("".join(json.dumps(event) + "\n" for event in events))
    return path


def test_bash_result_is_bound_to_its_command_and_structured_output(tmp_path):
    result = _result(content="shortened output", is_error=False)
    result["tool_use_result"] = {
        "stdout": "computed 37 rows\n", "stderr": "cwd restored", "interrupted": False,
    }
    path = _trajectory(tmp_path, [_call(), result])
    records, errors = _command_records(path)
    assert errors == 0 and len(records) == 1
    record = records[0]
    assert record["provider_item_id"] == "toolu_bash"
    assert record["command"] == ".venv/bin/python analysis.py"
    assert record["output_excerpt"] == "computed 37 rows\n\ncwd restored"
    assert record["output_sha256"] == sha256_text(record["output_excerpt"])
    assert record["provider"] == "claude_code"
    assert record["status"] == "completed" and record["tool_is_error"] is False
    # Official BashOutput does not guarantee a numeric process exit code.
    assert record["exit_code"] is None
    assert record["session_id"] == "claude-session"


def test_error_and_explicit_exit_status_survive_witness_rendering(tmp_path):
    result = _result(content="Exit code 2\nValueError: empty data", is_error=True)
    result["tool_use_result"] = {
        "stdout": "ValueError: empty data", "stderr": "", "exit_code": 2,
        "interrupted": False,
    }
    path = _trajectory(tmp_path, [_call(), result])
    text, accounting = _execution_text(path)
    assert "exit_code=2 tool_is_error=True" in text
    assert "ValueError: empty data" in text
    assert accounting["completed_command_count"] == 1


def test_text_array_results_preserve_output_without_inventing_exit_status(tmp_path):
    path = _trajectory(tmp_path, [_call(), _result(content=[
        {"type": "text", "text": "Exit code 0"},
        {"type": "image", "source": {"type": "base64", "data": "ignored"}},
        {"type": "text", "text": "Traceback: analysis did not run"},
    ])])
    records, _ = _command_records(path)
    assert records[0]["output_excerpt"] == "Exit code 0\nTraceback: analysis did not run"
    assert records[0]["exit_code"] is None
    assert records[0]["tool_is_error"] is None


def test_duplicate_replayed_calls_and_results_count_once(tmp_path):
    call, result = _call(), _result(is_error=False)
    path = _trajectory(tmp_path, [call, result, call, result])
    records, _ = _command_records(path)
    assert len(records) == 1
    assert _execution_text(path)[1]["completed_command_count"] == 1


def test_distinct_results_for_the_same_tool_id_remain_observable(tmp_path):
    path = _trajectory(tmp_path, [
        _call(), _result(content="failed", is_error=True),
        _result(content="different captured result", is_error=False),
    ])
    records, _ = _command_records(path)
    assert [record["tool_is_error"] for record in records] == [True, False]


def test_parallel_results_use_ids_and_do_not_share_structured_output(tmp_path):
    result = _result("second", content="second output")
    result["message"]["content"].append(
        _result("first", content="first output", is_error=True)["message"]["content"][0]
    )
    result["tool_use_result"] = {"stdout": "ambiguous event-level output", "exitCode": 0}
    path = _trajectory(tmp_path, [_call("first", "first.py"), _call("second", "second.py"), result])
    records, _ = _command_records(path)
    assert [(record["command"], record["output_excerpt"], record["exit_code"])
            for record in records] == [
        ("second.py", "second output", None), ("first.py", "first output", None),
    ]


def test_missing_result_is_incomplete_even_after_successful_agent_result(tmp_path):
    path = _trajectory(tmp_path, [_call(), {
        "type": "result", "subtype": "success", "is_error": False,
        "result": "Everything ran successfully, exit code 0.",
    }])
    records, _ = _command_records(path)
    assert records[0]["status"] == "incomplete"
    assert records[0]["exit_code"] is None
    assert records[0]["output_captured"] is False
    text, accounting = _execution_text(path)
    assert "status=incomplete exit_code=None" in text
    assert accounting["completed_command_count"] == 0
    assert accounting["incomplete_command_count"] == 1


@pytest.mark.parametrize("metadata,status", [
    ({"interrupted": True}, "interrupted"),
    ({"backgroundTaskId": "background-1", "interrupted": False}, "running"),
])
def test_unfinished_commands_are_not_counted_as_completed(tmp_path, metadata, status):
    result = _result(is_error=False)
    result["tool_use_result"] = {"stdout": "partial output", "stderr": "", **metadata}
    path = _trajectory(tmp_path, [_call(), result])
    records, _ = _command_records(path)
    assert records[0]["status"] == status
    assert records[0]["exit_code"] is None
    assert _execution_text(path)[1]["completed_command_count"] == 0


def test_no_output_and_empty_output_are_distinct(tmp_path):
    result = _result(content=None, is_error=False)
    path = _trajectory(tmp_path, [_call(), result])
    assert _command_records(path)[0][0]["output_captured"] is False
    result["tool_use_result"] = {"stdout": "", "stderr": "", "interrupted": False}
    path = _trajectory(tmp_path, [_call(), result])
    assert _command_records(path)[0][0]["output_captured"] is True


def test_only_matching_bash_results_supply_execution_evidence(tmp_path):
    path = _trajectory(tmp_path, [
        _call("read", name="Read"), _result("read", content="file contents"),
        _result("unknown", content="orphan result"),
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "I ran python analysis.py; exit code 0."},
        ]}},
        {"type": "stream_event", "event": {"type": "content_block_start", "content_block": {
            "type": "tool_use", "id": "partial", "name": "Bash", "input": {},
        }}},
    ])
    assert _execution_items(path) == ([], 0)


def test_codex_evidence_and_deduplication_remain_unchanged(tmp_path):
    item = {
        "id": "exec-1", "type": "command_execution", "status": "completed",
        "command": "python analysis.py", "exit_code": 0, "aggregated_output": "37 rows\n",
    }
    event = {"type": "item.completed", "item": item}
    path = _trajectory(tmp_path, [event, {"type": "turn.completed", "items": [item]}])
    with path.open("a") as stream:
        stream.write("invalid-json\n")
    assert _execution_items(path) == ([item], 1)
    expected = {
        "ordinal": 1, "provider_item_id": "exec-1", "command": item["command"],
        "command_sha256": sha256_text(item["command"]), "exit_code": 0,
        "output_sha256": sha256_text(item["aggregated_output"]), "output_bytes": 8,
        "output_excerpt": "37 rows\n", "output_excerpt_truncated": False,
    }
    expected["record_sha256"] = sha256_text(canonical_json(expected))
    assert _command_records(path) == ([expected], 1)
    assert _execution_text(path)[0] == (
        "COMMAND 1 status=completed exit_code=0\n$ python analysis.py\nOUTPUT:\n37 rows\n"
    )


def test_claude_witness_keeps_raw_trajectory_and_output_references(tmp_path):
    submission = tmp_path / "submissions" / "s000"
    workspace = submission / "workspace"
    workspace.mkdir(parents=True)
    result = _result(content="truncated text", is_error=False)
    result["tool_use_result"] = {
        "stdout": "first rows", "stderr": "", "interrupted": False,
        "persistedOutputPath": "/tmp/claude-output.txt", "persistedOutputSize": 90000,
    }
    path = submission / "trajectory.stream.jsonl"
    raw = "".join(json.dumps(event) + "\n" for event in [_call(), result])
    path.write_text(raw)
    witness, accounting = build_execution_witness(tmp_path, 0)
    records, _ = _command_records(path)
    assert "first rows" in witness and "exit_code=None" in witness
    assert accounting["completed_command_count"] == 1
    assert records[0]["persistedOutputPath"] == "/tmp/claude-output.txt"
    assert records[0]["persistedOutputSize"] == 90000
    assert records[0]["output_excerpt_truncated"] is True
    assert records[0]["output_truncated"] is True
    assert "output_truncated=True" in witness
    assert accounting["command_excerpt_truncation_count"] == 1
    assert path.read_text() == raw
