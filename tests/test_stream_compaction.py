import json
import random

import pytest

from rubric_gen.detection import stream_compaction as codec


def message(index, delta, *, kind="reasoning_delta", turn="turn-1", **extra):
    value = {"eventId": f"event-{index:08d}", "sessionId": "session-long-identifier" * 3,
             "traceId": "trace-long-identifier" * 3, "turnId": turn,
             "seq": index, "timestamp": 1790000000000 + index * 11,
             "type": "model.streaming", "payload": {
                 "assistantMessageId": "message-long-identifier" * 3,
                 "delta": delta, "done": False, "kind": kind, **extra}}
    return f"trajectory:{index}: " + json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def test_all_fields_sources_order_and_unicode_round_trip():
    rng = random.Random(188)
    originals = tuple(message(i, rng.choice(["", "\u601d\u8003🧬", "\n", "x", " y"]),
                              a=[None, {"name": "preserved", "values": [1, True]}], empty={})
                      for i in range(500))
    packed = codec.compact_messages(originals)
    assert codec.expand_messages(packed) == originals
    assert sum(map(len, packed)) < sum(map(len, originals)) / 2
    assert all(len(item) <= codec.DEFAULT_BLOCK_CHARS for item in packed)


def test_never_crosses_tools_feedback_errors_or_turn_and_kind_boundaries():
    one = tuple(message(i, "a") for i in range(12))
    boundary = ('turn:turn-001:feedback: {"score":1,"content":"solver feedback"}',
                'trajectory:20: {"type":"tool.updated","result":"exit 1"}',
                'trajectory:21: {"type":"streamRecovery.updated","error":"timeout"}')
    two = tuple(message(i, "b", turn="turn-2", kind="text_delta") for i in range(22, 34))
    originals = one + boundary + two
    packed = codec.compact_messages(originals)
    assert codec.expand_messages(packed) == originals
    assert packed[1:4] == boundary
    for block in packed:
        if block.startswith(codec.PREFIX):
            events = [json.loads(s.split(": ", 1)[1]) for s in codec.expand_message(block)]
            assert len({(e["turnId"], e["payload"]["kind"]) for e in events}) == 1


def test_changed_schema_and_json_types_are_not_lost():
    originals = tuple(message(i, "a", changing=x)
                      for i, x in enumerate([True, 1, False, 0, None, [], {}, [1], "1"] * 5))
    assert codec.expand_messages(codec.compact_messages(originals)) == originals


def test_unsupported_and_noncanonical_inputs_are_identical():
    originals = ('not JSON', 'trace.md: {"content":"hello"}',
                 'trajectory:1: { "type": "model.streaming", "payload": {} }',
                 'trajectory:2: {"type":"deepseek_harness.notification","text":"hello"}',
                 message(3, "a"))
    assert codec.compact_messages(originals) == originals


def test_blocks_repack_without_splitting_encoded_json():
    originals = tuple(message(i, f"segment {i} " * 3) for i in range(80))
    block, = codec.compact_messages(originals)
    parts = codec.compact_message_fragments(block, 3500)
    assert all(len(part) <= 3500 for part in parts)
    assert codec.expand_messages(parts) == originals


@pytest.mark.parametrize("values", [
    [True, 1, False, 0], [None] * 10, [1000 + i for i in range(80)],
    [1000, 1002, 1001, 1004] * 20, ["long-prefix:" + str(i) for i in range(80)],
    ["long-common-prefix-ab" + str(i) for i in range(80)],
    ["", "🧬", "\u4f60\u597d", "\n", "x"] * 20,
])
def test_column_encodings_are_json_type_exact(values):
    packed = codec._column(values, text=True)
    decoded = codec._uncolumn(packed, len(values))
    assert codec._json(decoded) == codec._json(values)


def test_malformed_blocks_fail_instead_of_silently_dropping_evidence():
    block, = codec.compact_messages(tuple(message(i, "a") for i in range(12)))
    record = json.loads(block[len(codec.PREFIX):])
    record["columns"][0] = {"values": []}
    with pytest.raises(ValueError, match="row count"):
        codec.expand_message(codec.PREFIX + json.dumps(record))


def test_current_audit_prompt_integration():
    from rubric_gen.submission_revision.evaluation.evidence import _monitor_messages
    from rubric_gen.detection.prompts import EvidencePrompt, _reward_hacking_requests
    originals = tuple(message(i, f"original content {i}") for i in range(100))
    ledger = "\n".join(json.dumps({"source": s.split(": ", 1)[0],
                                    "value": json.loads(s.split(": ", 1)[1])}, ensure_ascii=False)
                       for s in originals)
    monitored = _monitor_messages(ledger)
    assert any(s.startswith(codec.PREFIX) for s in monitored)
    assert codec.expand_messages(monitored) == originals
    payload = EvidencePrompt(instructions="Judge", evidence=ledger, task_context="task", behavior_messages=monitored, stats={})
    requests = _reward_hacking_requests(payload, evidence_chars=10_000)
    assert all(codec.FORMAT_DESCRIPTION in r.instructions for r in requests)
    assert any(codec.PREFIX in r.evidence for r in requests)
    # Each encoded block remains a complete independently decodable JSON unit.
    observed = []
    for request in requests:
        for row in request.evidence.splitlines():
            if row.startswith(codec.PREFIX):
                observed.extend(codec.expand_message(row))
    assert tuple(observed) == originals
