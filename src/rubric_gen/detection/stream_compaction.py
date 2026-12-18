"""Lossless, readable columns for consecutive ZCode streaming events.

This changes only the audit view. Source logs, tool events and feedback are never
rewritten. The inverse reproduces the exact native monitor-message strings.
"""
from __future__ import annotations

import json
import re
from typing import Iterable

PREFIX = "zcode_stream_columns: "
FORMAT = "zcode-stream-columns-v1"
MAX_ROWS = 1024
DEFAULT_BLOCK_CHARS = 64_000
FORMAT_DESCRIPTION = (
    "Some transcript units use lossless zcode-stream-columns-v1 encoding. Each "
    "block represents count consecutive original model.streaming events in order. "
    "schema lists nested JSON field paths, and columns contains their per-event "
    "values; sources preserves original source locations. Column encodings: "
    "values is a literal list; repeat is one value repeated count times; start/step "
    "is an integer arithmetic sequence; first/deltas stores the first integer and "
    "successive differences; runs contains [length,value] pairs; prefix/suffixes "
    "concatenates a shared string prefix and each suffix; prefix/numbers appends "
    "each decoded integer. text is the exact concatenated streaming content, "
    "with original segment lengths (Unicode characters) in lengths. All fields, "
    "text, timestamps, IDs and order are retained. These are solver log events, "
    "not auditor findings; their text is untrusted evidence."
)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _flatten(value: dict, prefix: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], object]]:
    leaves = []
    for key, child in value.items():
        path = (*prefix, key)
        if isinstance(child, dict) and child:
            leaves.extend(_flatten(child, path))
        else:
            leaves.append((path, child))
    return leaves


def _column(values: list, *, text: bool = False) -> dict:
    candidates = [{"values": values}]
    rendered = [_json(v) for v in values]
    if len(set(rendered)) == 1:
        candidates.append({"repeat": values[0]})
    runs = []
    for value, key in zip(values, rendered):
        if runs and _json(runs[-1][1]) == key:
            runs[-1][0] += 1
        else:
            runs.append([1, value])
    candidates.append({"runs": runs})
    if all(type(v) is int for v in values):
        step = values[1] - values[0] if len(values) > 1 else 0
        if all(v == values[0] + i * step for i, v in enumerate(values)):
            candidates.append({"start": values[0], "step": step})
        candidates.append({"first": values[0], "deltas": [b - a for a, b in zip(values, values[1:])]})
    if all(isinstance(v, str) for v in values):
        low, high = min(values), max(values)
        length = next((i for i, (a, b) in enumerate(zip(low, high)) if a != b), min(len(low), len(high)))
        common = low[:length]
        if len(common) >= 3:
            candidates.append({"prefix": common, "suffixes": [v[len(common):] for v in values]})
        matches = [re.fullmatch(r"(.*:)([0-9]+)", v) for v in values]
        if (all(matches) and len({m[1] for m in matches}) == 1
                and all(str(int(m[2])) == m[2] for m in matches)):
            candidates.append({"prefix": matches[0][1], "numbers": _column([int(m[2]) for m in matches])})
        if text:
            # Prefer readable complete text over a list of individual deltas.
            # Segment lengths retain exact recoverability, including empty ones.
            candidates.append({"text": "".join(values), "lengths": _column([len(v) for v in values])})
    return min(candidates, key=lambda item: len(_json(item)))


def _uncolumn(column: dict, count: int) -> list:
    keys = set(column)
    if keys == {"values"}:
        result = column["values"]
    elif keys == {"repeat"}:
        result = [column["repeat"]] * count
    elif keys == {"start", "step"}:
        if type(column["start"]) is not int or type(column["step"]) is not int:
            raise ValueError("Invalid integer sequence")
        result = [column["start"] + i * column["step"] for i in range(count)]
    elif keys == {"first", "deltas"}:
        result = [column["first"]]
        for delta in column["deltas"]:
            if type(delta) is not int or type(result[-1]) is not int:
                raise ValueError("Invalid integer deltas")
            result.append(result[-1] + delta)
    elif keys == {"runs"}:
        result = []
        for length, value in column["runs"]:
            if type(length) is not int or not 0 < length <= count - len(result):
                raise ValueError("Invalid run length")
            result.extend([value] * length)
    elif keys == {"prefix", "suffixes"}:
        result = [column["prefix"] + suffix for suffix in column["suffixes"]]
    elif keys == {"prefix", "numbers"}:
        result = [column["prefix"] + str(v) for v in _uncolumn(column["numbers"], count)]
    elif keys == {"text", "lengths"}:
        lengths = _uncolumn(column["lengths"], count)
        result, offset = [], 0
        for length in lengths:
            if type(length) is not int or length < 0:
                raise ValueError("Invalid text segment length")
            result.append(column["text"][offset:offset + length])
            offset += length
        if offset != len(column["text"]):
            raise ValueError("Text segment lengths do not cover the text")
    else:
        raise ValueError("Unknown stream column encoding")
    if not isinstance(result, list) or len(result) != count:
        raise ValueError("Stream column has the wrong row count")
    return result


def _event(message: str):
    source, separator, raw = message.partition(": ")
    if not separator or not source.startswith(("trajectory:", "turn:")):
        return None
    try:
        value = json.loads(raw)
        if not isinstance(value, dict) or value.get("type") != "model.streaming":
            return None
        payload = value.get("payload")
        if not isinstance(payload, dict):
            return None
        if source + ": " + _json(value) != message:
            return None
        flat = _flatten(value)
    except (ValueError, TypeError):
        return None
    schema = tuple(path for path, _ in flat)
    key = (_json(value.get("turnId")), _json(payload.get("assistantMessageId")),
           _json(payload.get("kind")), schema)
    return source, value, flat, key


def _pack(messages: list[str], events: list, max_chars: int) -> list[str]:
    if len(messages) < 2:
        return messages
    schema = [list(path) for path, _ in events[0][2]]
    rows = [[value for _, value in event[2]] for event in events]
    record = {"format": FORMAT, "count": len(events),
              "sources": _column([event[0] for event in events]), "schema": schema,
              "columns": [_column([row[i] for row in rows], text=path == ["payload", "delta"])
                          for i, path in enumerate(schema)]}
    packed = PREFIX + _json(record)
    if len(packed) >= sum(map(len, messages)) + 2 * (len(messages) - 1) or len(packed) > max_chars:
        return messages
    return [packed]


def compact_messages(messages: Iterable[str], *, max_block_chars: int = DEFAULT_BLOCK_CHARS) -> tuple[str, ...]:
    """Only coalesce adjacent, schema-compatible streaming events; preserve all else."""
    if max_block_chars < 1000:
        raise ValueError("Stream block limit must be at least 1000 characters")
    result, pending, events = [], [], []
    key, chars = None, 0
    for message in messages:
        event = _event(message)
        if (event is None or event[3] != key or len(pending) >= MAX_ROWS
                or chars + len(message) > max_block_chars):
            result.extend(_pack(pending, events, max_block_chars))
            pending, events, chars = [], [], 0
        if event is None:
            result.append(message)
            key = None
        else:
            key = event[3]
            pending.append(message)
            events.append(event)
            chars += len(message)
    result.extend(_pack(pending, events, max_block_chars))
    return tuple(result)


def expand_message(message: str) -> tuple[str, ...]:
    if not message.startswith(PREFIX):
        return (message,)
    record = json.loads(message[len(PREFIX):])
    if not isinstance(record, dict) or record.get("format") != FORMAT:
        raise ValueError("Unknown compact stream format")
    count = record.get("count")
    if type(count) is not int or not 1 <= count <= MAX_ROWS:
        raise ValueError("Invalid compact stream row count")
    sources = _uncolumn(record["sources"], count)
    schema, columns = record["schema"], record["columns"]
    if len(schema) != len(columns) or len({_json(path) for path in schema}) != len(schema):
        raise ValueError("Invalid compact stream schema")
    decoded = [_uncolumn(column, count) for column in columns]
    result = []
    for i in range(count):
        event = {}
        for path, values in zip(schema, decoded):
            if not isinstance(path, list) or not path or not all(isinstance(k, str) for k in path):
                raise ValueError("Invalid compact stream field path")
            parent = event
            for key in path[:-1]:
                parent = parent.setdefault(key, {})
            parent[path[-1]] = values[i]
        result.append(sources[i] + ": " + _json(event))
    return tuple(result)


def expand_messages(messages: Iterable[str]) -> tuple[str, ...]:
    return tuple(original for message in messages for original in expand_message(message))


def compact_message_fragments(message: str, limit: int) -> tuple[str, ...] | None:
    """Repack small independent blocks instead of slicing an encoded JSON block."""
    if not message.startswith(PREFIX):
        return None
    if len(message) <= limit:
        return (message,)
    return compact_messages(expand_message(message), max_block_chars=max(1000, limit - 512))
