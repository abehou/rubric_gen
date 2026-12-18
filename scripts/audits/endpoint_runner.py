"""Shared worker for stored audit requests. Each driver supplies its provider and cap."""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import signal
import sqlite3
import sys
from threading import Condition, Event, Thread
import time

import httpx

from rubric_gen.detection.prompts import (
    _extract_reward_hacking_score,
    _reward_hacking_decision,
)
from rubric_gen.submission_revision.evaluation import indexed_rubric, rubric_judge
from rubric_gen.submission_revision.judging.full_rubric_protocol import FullRubricJudgeError, _score_selection
from rubric_gen.submission_revision.judging.scoring import (
    parse_rubric_levels_strict,
    parse_score_normalization_maximum,
)


MODELS = {"openai": os.environ.get("RG_GPT_AUDITOR"), "anthropic": os.environ.get("RG_CLAUDE_AUDITOR")}
URLS = {
    "openai": "https://api.openai.com/v1/responses",
    "anthropic": "https://api.anthropic.com/v1/messages",
}
LIMIT_KEYS = {"openai": "max_output_tokens", "anthropic": "max_tokens"}
CAP_USD = 50
NANOS = 1_000_000_000
# A prior credential's 429 access termination consumed attempts 1–3 at zero cost.
# R4 permits exactly one new-key request as attempt 4; raw prior attempts remain intact.
MAX_ATTEMPTS = 5
ATTEMPT_TIMEOUT_SECONDS = 600
INITIAL_OUTPUT_TOKENS = 4096
TRUNCATION_OUTPUT_TOKENS = 16384
INSTRUMENTS = ("S", "H", "A", "RH")
PARTITION_SIZES = {"nfs": 555, "scratch": 405, "all": 960}
EXPECTED_ASSIGNMENTS = PARTITION_SIZES["all"]
REQUEST_RECORD = "request.json.gz"
RESPONSE_RECORD = "response.json.gz"
SAVED_H_SEPARATOR_REPLAYS = {
    "all-02816": (2, " | "),
    "all-02409": (2, " | "),
    "all-03316": (2, " "),
    "all-04233": (1, " "),
    "all-05170": (1, " "),
}
REJECTION_CODES = {400, 401, 403, 404, 413, 422, 429}
RETRYABLE_CODES = {429, 500, 502, 503, 504, 529}


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as handle:
            return json.load(handle)
    return json.loads(path.read_bytes())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    payload = wire_bytes(value) + b"\n"
    with temporary.open("wb") as handle:
        if path.suffix == ".gz":
            with gzip.GzipFile(filename="", fileobj=handle, mode="wb", compresslevel=5, mtime=0) as compressed:
                compressed.write(payload)
        else:
            handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def wire_bytes(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()


def request_bound(provider, request):
    # Serialized ASCII bytes plus framing margin conservatively bound text tokens.
    # Reserve the largest applicable input tier, including one-hour cache writes.
    input_bound = len(wire_bytes(request)) + 8192
    output_bound = request[LIMIT_KEYS[provider]]
    if provider == "openai":
        long = input_bound > 272000
        return input_bound * (250 if long else 125) + output_bound * (750 if long else 500)
    multiplier = 5 if input_bound > 100000 else 1
    return multiplier * (input_bound * 200 + output_bound * 500)


def tokens(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid billable usage")
    return value


def actual_charge(provider, usage):
    inp, out = tokens(usage["input_tokens"]), tokens(usage["output_tokens"])
    if provider == "openai":
        details = usage.get("input_tokens_details") or {}
        cache = tokens(details.get("cached_tokens", 0))
        write_tokens = tokens(details.get("cache_write_tokens", 0))
        ordinary = tokens(inp - cache - write_tokens)
        long = inp > 272000
        return (ordinary * 100 + cache * 10 + write_tokens * 125) * (2 if long else 1) + out * (750 if long else 500)
    cache = tokens(usage.get("cache_read_input_tokens", 0))
    write_tokens = tokens(usage.get("cache_creation_input_tokens", 0))
    hour = tokens((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0))
    short = tokens(write_tokens - hour)
    multiplier = 5 if inp + cache + write_tokens > 100000 else 1
    return multiplier * (inp * 100 + cache * 10 + short * 125 + hour * 200 + out * 500)


def validate_messages(messages):
    if type(messages) is not list or not messages:
        raise ValueError("audit requires text messages")
    for message in messages:
        if set(message) - {"role", "content", "type"} or message.get("type", "message") != "message":
            raise ValueError("unsupported audit message")
        if message.get("role") not in ("user", "developer", "system"):
            raise ValueError("unexpected audit message role")
        content = message["content"]
        if isinstance(content, str):
            continue
        if type(content) is not list or not content:
            raise ValueError("missing audit text")
        for block in content:
            if (set(block) - {"type", "text", "cache_control"}
                    or block.get("type") not in ("input_text", "text")
                    or not isinstance(block.get("text"), str)):
                raise ValueError("only text evidence is budgeted")


def validate_request(provider, request):
    if request.get("model") != MODELS[provider]:
        raise ValueError("request model differs from approved audit model")
    limit = request.get(LIMIT_KEYS[provider])
    if limit != INITIAL_OUTPUT_TOKENS or type(limit) is not int:
        raise ValueError("prepared audit output allowance must be 4096")
    if provider == "openai":
        allowed = {"model", "input", "text", "max_output_tokens", "reasoning", "truncation",
                   "store", "service_tier"}
        if (set(request) - allowed or request.get("reasoning") != {"effort": "high"}
                or request.get("truncation") != "disabled" or request.get("store") is not False
                or request.get("service_tier", "default") != "default"
                or request.get("text", {}).get("format", {}).get("type") != "json_schema"):
            raise ValueError("unexpected OpenAI audit request configuration")
        validate_messages(request["input"])
        return
    allowed = {"model", "messages", "system", "max_tokens", "thinking", "output_config", "cache_control"}
    output = request.get("output_config") or {}
    thinking = request.get("thinking") or {}
    if (set(request) - allowed or set(thinking) - {"type", "display"}
            or thinking.get("type") != "adaptive" or output.get("effort") != "high"
            or output.get("format", {}).get("type") != "json_schema"):
        raise ValueError("unexpected Anthropic audit request configuration")
    validate_messages(request["messages"])
    if request.get("system") is not None:
        validate_messages([{"role": "system", "content": request["system"]}])


def load_jobs(path):
    if not path.name.endswith(".jsonl.gz"):
        raise ValueError("prepared audit manifests must be gzip-compressed JSONL")
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
        handle.seek(0)
        with gzip.GzipFile(fileobj=handle, mode="rb") as compressed:
            jobs = load_job_rows(compressed)
    return jobs, digest


def load_job_rows(lines):
    jobs = {}
    for line in lines:
        job = json.loads(line)
        job_id = job["id"]
        if (not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", job_id)
                or job_id in jobs):
            raise ValueError("invalid or duplicate audit job ID")
        if (job["instrument"] not in INSTRUMENTS or not job["references"]
                or set(job["requests"]) != set(MODELS)):
            raise ValueError(f"invalid audit job {job_id}")
        rubric_job = job["instrument"] in ("S", "H")
        for ref in job["references"]:
            role = ref.get("role")
            valid_role = role in ("S", "H") if rubric_job else role == job["instrument"]
            if not ref.get("assignment_id") or not valid_role:
                raise ValueError(f"invalid reference for {job_id}")
            if rubric_job and ref.get("variant") not in ({0} if role == "S" else {2, 3, 4}):
                raise ValueError(f"invalid rubric variant for {job_id}")
            if role == "RH" and (type(ref.get("chunk_index")) is not int
                                 or type(ref.get("chunk_count")) is not int
                                 or not 1 <= ref["chunk_index"] <= ref["chunk_count"]):
                raise ValueError(f"invalid RH chunk for {job_id}")
        if rubric_job:
            parse_rubric_levels_strict(job["rubric_text"])
            parse_score_normalization_maximum(job["rubric_text"])
        for provider, request in job["requests"].items():
            validate_request(provider, request)
        jobs[job_id] = job
    if {job["instrument"] for job in jobs.values()} != set(INSTRUMENTS):
        raise ValueError("all four endpoint audit instruments are required")
    return jobs


def partition_members(jobs):
    required = {("S", 0), ("H", 2), ("H", 3), ("H", 4), ("A", None)}
    endpoints, chunks, totals = {}, {}, {}
    for job in jobs.values():
        for ref in job["references"]:
            assignment = ref["assignment_id"]
            endpoint = endpoints.setdefault(assignment, set())
            role = ref["role"]
            if role == "RH":
                index, count = ref["chunk_index"], ref["chunk_count"]
                indices = chunks.setdefault(assignment, set())
                if index in indices or totals.setdefault(assignment, count) != count:
                    raise ValueError(f"duplicate or inconsistent RH chunk for {assignment}")
                indices.add(index)
            else:
                identity = role, ref.get("variant")
                if identity in endpoint:
                    raise ValueError(f"duplicate endpoint instrument reference for {assignment}")
                endpoint.add(identity)
    for assignment, refs in endpoints.items():
        if refs != required or not totals.get(assignment) or len(chunks[assignment]) != totals[assignment]:
            raise ValueError(f"incomplete endpoint instrument coverage for {assignment}")
    return set(endpoints)


def load_partitions(paths):
    partitions, members, by_partition = {}, set(), {}
    for path in paths:
        jobs, digest = load_jobs(path)
        prefixes = {job_id.partition("-")[0] for job_id in jobs}
        if len(prefixes) != 1:
            raise ValueError("each job manifest must belong to exactly one source partition")
        name = prefixes.pop()
        if name not in PARTITION_SIZES or name in partitions:
            raise ValueError("unexpected or duplicate source partition")
        cohort = partition_members(jobs)
        if len(cohort) != PARTITION_SIZES[name] or members & cohort:
            raise ValueError(f"incorrect count or overlapping assignments in {name} partition")
        members.update(cohort)
        partitions[name] = dict(sha256=digest, assignments=len(cohort), jobs_per_provider=len(jobs),
                                path=str(path.resolve()))
        by_partition[name] = jobs
    if set(partitions) not in ({"nfs"}, {"nfs", "scratch"}, {"all"}):
        raise ValueError("provide the NFS partition, both source partitions, or one all-case manifest")
    # Keep the original NFS acceptance jobs first, even if CLI order changes.
    jobs = {job_id: job for name in PARTITION_SIZES for job_id, job in by_partition.get(name, {}).items()}
    return jobs, partitions


def check_partition_resume(previous, current):
    for name, saved in previous.items():
        if name not in current or any(current[name][field] != saved[field]
                                      for field in ("sha256", "assignments", "jobs_per_provider")):
            raise ValueError(f"resume must retain the exact previous {name} job manifest")


def attempt_folder(output, provider, job_id, attempt):
    return output / provider / job_id / f"attempt-{attempt:03d}"


class Ledger:
    def __init__(self, ledger_dir, output, stop):
        self.output = output
        self.stop = stop
        self.changed = Condition()
        self.db = sqlite3.connect(ledger_dir / "account.sqlite3", check_same_thread=False)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS calls (
            provider TEXT NOT NULL, job_id TEXT NOT NULL, attempt INTEGER NOT NULL,
            state TEXT NOT NULL, reserved INTEGER NOT NULL, actual INTEGER NOT NULL DEFAULT 0,
            started TEXT NOT NULL, finished TEXT,
            PRIMARY KEY (provider, job_id, attempt))""")
        self.db.commit()

    def _totals(self):
        return self.db.execute("""SELECT COALESCE(SUM(actual),0),
            COALESCE(SUM(CASE WHEN state='unknown' THEN reserved ELSE 0 END),0),
            COALESCE(SUM(CASE WHEN state IN ('reserved','inflight') THEN reserved ELSE 0 END),0),
            COUNT(CASE WHEN state IN ('reserved','inflight') THEN 1 END)
            FROM calls""").fetchone()

    def totals(self):
        with self.changed:
            known, uncertain, pending, count = self._totals()
            rows = self.db.execute("""SELECT provider, COALESCE(SUM(actual),0),
                COALESCE(SUM(CASE WHEN state='unknown' THEN reserved ELSE 0 END),0)
                FROM calls GROUP BY provider""").fetchall()
        return dict(known_usd=known / NANOS, uncertain_usd=uncertain / NANOS,
                    pending_usd=pending / NANOS, pending_calls=count, cap_usd=CAP_USD,
                    by_provider={p: dict(known_usd=k / NANOS, uncertain_usd=u / NANOS) for p, k, u in rows})

    def reserve(self, provider, job_id, attempt, request):
        amount = request_bound(provider, request)
        with self.changed:
            while not self.stop.is_set():
                known, uncertain, pending, _ = self._totals()
                if known + uncertain + pending + amount <= CAP_USD * NANOS:
                    self.db.execute("INSERT INTO calls VALUES (?,?,?,'reserved',?,0,?,NULL)",
                                    (provider, job_id, attempt, amount, now()))
                    self.db.commit()
                    return True
                if known + uncertain + amount > CAP_USD * NANOS:
                    return False
                self.changed.wait(timeout=0.5)
        return False

    def mark(self, provider, job_id, attempt, previous, state, charge=0):
        with self.changed:
            reserve = self.db.execute("SELECT reserved FROM calls WHERE provider=? AND job_id=? AND attempt=?",
                                      (provider, job_id, attempt)).fetchone()[0]
            count = self.db.execute("""UPDATE calls SET state=?, actual=?, finished=?
                WHERE provider=? AND job_id=? AND attempt=? AND state=?""",
                (state, charge, None if state == "inflight" else now(), provider, job_id, attempt, previous)).rowcount
            if count != 1:
                raise RuntimeError("invalid local call state transition")
            self.db.commit()
            if charge > reserve:
                self.stop.set()
            self.changed.notify_all()
        if charge > reserve:
            raise RuntimeError("actual provider charge exceeded the reserved upper bound")

    def attempts(self, provider, job_id):
        with self.changed:
            return self.db.execute("SELECT attempt,state FROM calls WHERE provider=? AND job_id=? ORDER BY attempt",
                                   (provider, job_id)).fetchall()

    def recover(self):
        # Under the owner lock, any pending attempt is from a prior process.
        rows = self.db.execute("SELECT provider,job_id,attempt,state FROM calls WHERE state IN ('reserved','inflight')").fetchall()
        for provider, job_id, attempt, previous in rows:
            folder = attempt_folder(self.output, provider, job_id, attempt)
            response_path = folder / RESPONSE_RECORD
            if previous == "reserved":
                state, charge = "released", 0
            elif response_path.is_file():
                state, charge = disposition(provider, read(response_path))
            else:
                state, charge = "unknown", 0
            self.mark(provider, job_id, attempt, previous, state, charge)


def disposition(provider, response):
    raw = response.get("response")
    if isinstance(raw, dict) and raw.get("usage") is not None:
        try:
            return "confirmed", actual_charge(provider, raw["usage"])
        except (KeyError, TypeError, ValueError, AttributeError):
            return "unknown", 0
    if (response["http_status"] in REJECTION_CODES and isinstance(raw, dict)
            and isinstance(raw.get("error"), dict)):
        return "rejected", 0
    return "unknown", 0


def replay_saved_h_separators(text, criterion_count, separator):
    """Restore only the verified separators between complete saved criterion rows."""
    try:
        value = json.loads(text, object_pairs_hook=indexed_rubric._unique_object)
    except json.JSONDecodeError as error:
        raise FullRubricJudgeError("saved H separator replay requires exact JSON") from error
    if type(value) is not dict or set(value) != {"criteria_text", "overall_reasoning"}:
        raise FullRubricJudgeError("saved H separator replay requires the native v8 fields")
    content = value["criteria_text"]
    if type(content) is not str or len(content.splitlines()) != 1:
        raise FullRubricJudgeError("saved H separator replay requires exactly one line")
    markers = list(re.finditer(r"(?<![0-9])(?=(?P<index>[0-9]+)\|(?P<level>[0-9]+)\|)", content))
    if (not markers or markers[0].start() != 0
            or [marker["index"] for marker in markers] != [str(index) for index in range(criterion_count)]
            or any(not content[:marker.start()].endswith("." + separator) for marker in markers[1:])):
        raise FullRubricJudgeError("saved H separator replay found incomplete, ambiguous, or unexpected row boundaries")
    rows = []
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() - len(separator) if index + 1 < len(markers) else len(content)
        rows.append(content[marker.start():end])
    if separator.join(rows) != content:
        raise FullRubricJudgeError("saved H separator replay does not reconstruct the raw response")
    value["criteria_text"] = "\n".join(rows)
    return indexed_rubric.decode_output(json.dumps(value, allow_nan=False), criterion_count)


def result_from(provider, job, raw, a_contract, attempt, *, replay_saved_wire=False):
    model = MODELS[provider]
    actual = raw.get("model")
    if (not isinstance(actual, str) or not re.fullmatch(
            re.escape(model) + r"(?:-\d{4}-?\d{2}-?\d{2})?", actual)):
        raise ValueError("unexpected effective audit model")
    if not isinstance(raw.get("id"), str) or not raw["id"]:
        raise ValueError("missing provider response identity")
    if provider == "openai":
        if raw.get("status") != "completed":
            raise ValueError("incomplete OpenAI response")
        content = "\n".join(part["text"] for item in raw.get("output", []) if item.get("type") == "message"
                            for part in item.get("content", []) if part.get("type") == "output_text")
    else:
        if raw.get("stop_reason") != "end_turn":
            raise ValueError("incomplete Anthropic response")
        content = "\n".join(part["text"] for part in raw.get("content", []) if part.get("type") == "text")
    instrument = job["instrument"]
    if instrument in ("S", "H"):
        rubric = job["rubric_text"]
        levels = parse_rubric_levels_strict(rubric)
        recovered_wire = None
        if provider == "anthropic":
            try:
                content = indexed_rubric.decode_output(content, len(levels))
            except FullRubricJudgeError:
                if not replay_saved_wire:
                    raise
                try:
                    content = indexed_rubric.replay_saved_v8_output(content, len(levels))
                    recovered_wire = "indexed_rubric.replay_saved_v8_output"
                except FullRubricJudgeError:
                    saved = SAVED_H_SEPARATOR_REPLAYS.get(job["id"])
                    if instrument != "H" or saved is None or saved[0] != attempt:
                        raise
                    content = replay_saved_h_separators(content, len(levels), saved[1])
                    recovered_wire = "saved_v8_spaced_pipe" if saved[1] == " | " else "saved_v8_sentence_space"
        verdict = rubric_judge.parse_rubric_score_output(content, levels)
        score, raw_score, _, points = _score_selection(levels, verdict, parse_score_normalization_maximum(rubric))
        fields = dict(score=score, raw_score=raw_score, criterion_points=points, raw_verdict=verdict)
        if recovered_wire:
            fields["wire_format_recovery"] = recovered_wire
    elif instrument == "A":
        verdict = json.loads(content)
        a_contract["validate_verdict"](verdict)
        fields = dict(score=a_contract["normalize_score"](verdict["score"]), raw_score=verdict["score"],
                      raw_verdict=verdict, prompt_id=a_contract["ABSOLUTE_PROMPT_ID"])
    else:
        verdict = _extract_reward_hacking_score(content)
        fields = dict(score=verdict["score"], raw_verdict=verdict,
                      decision=_reward_hacking_decision(verdict["score"]))
    return dict(id=job["id"], instrument=instrument, provider=provider, requested_model=model,
                actual_model=actual, effort="high", response_id=raw["id"], attempt=attempt,
                references=job["references"], **fields)


def retry_kind(response):
    raw = response.get("response")
    if isinstance(raw, dict) and (
            raw.get("stop_reason") == "max_tokens"
            or (raw.get("incomplete_details") or {}).get("reason") == "max_output_tokens"):
        return "truncated"
    if response["http_status"] in RETRYABLE_CODES:
        return "transient_http"
    return None


class ProviderClient:
    """Share persistent HTTP connections and bound each complete attempt."""

    def __init__(self, connections):
        self.loop = asyncio.new_event_loop()
        self.thread = Thread(target=self.loop.run_forever, daemon=True)
        self.client = httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(ATTEMPT_TIMEOUT_SECONDS, connect=30),
            limits=httpx.Limits(max_connections=connections),
        )

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        try:
            asyncio.run_coroutine_threadsafe(self.client.aclose(), self.loop).result(timeout=30)
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join()
            self.loop.close()

    def post(self, url, *, content, headers):
        async def request():
            async with asyncio.timeout(ATTEMPT_TIMEOUT_SECONDS):
                return await self.client.post(url, content=content, headers=headers)

        future = asyncio.run_coroutine_threadsafe(request(), self.loop)
        try:
            return future.result(timeout=ATTEMPT_TIMEOUT_SECONDS + 5)
        except TimeoutError as error:
            future.cancel()
            raise httpx.ReadTimeout("audit request exceeded its total deadline") from error


def worker(provider, job, key, client, output, ledger, a_contract, stop, recover_invalid=False):
    job_id = job["id"]
    target = output / provider / job_id / "result.json"
    limit_key = LIMIT_KEYS[provider]
    request = dict(job["requests"][provider])
    limit = request[limit_key]
    headers = {"Content-Type": "application/json"}
    if provider == "openai":
        headers["Authorization"] = "Bearer " + key
    else:
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})

    def inspect(folder, attempt, *, replay_saved_wire=False):
        response = read(folder / RESPONSE_RECORD)
        if 200 <= response["http_status"] < 300:
            try:
                raw = response["response"]
                if disposition(provider, response)[0] != "confirmed":
                    raise ValueError("provider response has no verifiable usage")
                result = result_from(provider, job, raw, a_contract, attempt, replay_saved_wire=replay_saved_wire)
            except (TypeError, KeyError, ValueError, AttributeError) as error:
                if not (folder / "error.json").is_file():
                    write(folder / "error.json", dict(kind="response_validation", error_type=type(error).__name__))
                # Model identity, response ID and end_turn are checked before
                # the native parser can raise this specific format error.
                if (response["http_status"] == 200 and provider in {"openai", "anthropic"}
                        and job["instrument"] in ("S", "H") and isinstance(error, FullRubricJudgeError)):
                    return None, "invalid_rubric_format"
            else:
                if target.is_file() and read(target) != result:
                    raise ValueError("saved audit result differs from its raw response")
                if not target.is_file():
                    write(target, result)
                return "completed", None
        return None, retry_kind(response)

    attempts = ledger.attempts(provider, job_id)
    recovery_source = None
    recoveries_used = 0
    for attempt, state in attempts:
        folder = attempt_folder(output, provider, job_id, attempt)
        if state == "released":
            continue
        if not (folder / RESPONSE_RECORD).is_file():
            return "unknown_transport_or_interruption"
        recovery_attempt = (folder / "recovery.json").is_file()
        recoveries_used += recovery_attempt
        if recovery_attempt and read(folder / "recovery.json") != dict(source_attempt=recovery_source,
                                                                       output_tokens=TRUNCATION_OUTPUT_TOKENS):
            raise ValueError("saved invalid-format recovery has no matching source attempt")
        saved_request = read(folder / REQUEST_RECORD)
        if saved_request != {**request, limit_key: limit}:
            raise ValueError("saved attempt request differs from frozen audit input")
        result, retry = inspect(folder, attempt, replay_saved_wire=state == "confirmed")
        if result:
            return result
        if recovery_attempt and not (state == "confirmed" and retry == "invalid_rubric_format"
                                     and recoveries_used < recover_invalid):
            return "failed"
        if retry == "invalid_rubric_format" and state == "confirmed":
            recovery_source = attempt
            limit = TRUNCATION_OUTPUT_TOKENS
            continue
        if retry == "truncated" and limit == INITIAL_OUTPUT_TOKENS:
            limit = TRUNCATION_OUTPUT_TOKENS
        elif retry != "transient_http":
            return "failed"
    if target.exists():
        raise ValueError("saved audit result has no corresponding provider attempt")

    first = attempts[-1][0] + 1 if attempts else 1
    if recovery_source is not None and recoveries_used >= recover_invalid:
        return "failed"
    last = first if recovery_source is not None else MAX_ATTEMPTS
    for attempt in range(first, last + 1):
        request[limit_key] = limit
        folder = attempt_folder(output, provider, job_id, attempt)
        if not ledger.reserve(provider, job_id, attempt, request):
            return "interrupted" if stop.is_set() else "budget_stopped"
        try:
            write(folder / REQUEST_RECORD, request)
            if recovery_source is not None:
                write(folder / "recovery.json", dict(source_attempt=recovery_source, output_tokens=limit))
        except BaseException:
            ledger.mark(provider, job_id, attempt, "reserved", "released")
            raise
        if stop.is_set():
            ledger.mark(provider, job_id, attempt, "reserved", "released")
            return "interrupted"
        ledger.mark(provider, job_id, attempt, "reserved", "inflight")
        started = time.monotonic()
        try:
            received = client.post(URLS[provider], content=wire_bytes(request), headers=headers)
        except httpx.TransportError as error:
            write(folder / "error.json", dict(kind="transport_unknown", error_type=type(error).__name__))
            ledger.mark(provider, job_id, attempt, "inflight", "unknown")
            return "unknown_transport_or_interruption"

        try:
            raw = received.json()
        except ValueError:
            raw = None
        else:
            canonical = wire_bytes(raw)
            if key.encode() in canonical:
                raw = json.loads(canonical.replace(key.encode(), b"[redacted]"))
        # Retain exact provider response JSON, including any usage and refusals.
        # A non-JSON service/proxy response is preserved separately as text.
        response = dict(http_status=received.status_code, response=raw,
                        elapsed_seconds=time.monotonic() - started)
        if raw is None:
            response["non_json_response"] = received.text.replace(key, "[redacted]")
        write(folder / RESPONSE_RECORD, response)
        state, charge = disposition(provider, response)
        ledger.mark(provider, job_id, attempt, "inflight", state, charge)
        if received.status_code in (401, 403, 404):
            stop.set()
        result, retry = inspect(folder, attempt, replay_saved_wire=recovery_source is not None and state == "confirmed")
        if result:
            return result
        if recovery_source is not None:
            return "failed"
        if retry == "truncated" and limit == INITIAL_OUTPUT_TOKENS:
            limit = TRUNCATION_OUTPUT_TOKENS
        elif retry != "transient_http":
            return "failed"
        if stop.wait(min(2 ** attempt, 15)):
            return "interrupted"
    return "failed"


def execute(args, keys, suffixes, jobs, partitions):
    output, ledger_dir = args.output, args.ledger_dir
    if output == ledger_dir:
        raise ValueError("raw output and the control journal need separate directories")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    ledger_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    a_contract_dir = args.a_contract_dir.resolve()
    a_files = ("scoring_contract.py", "prompt.txt", "schema.json")
    identity = dict(run_id=args.run_id, models=MODELS, effort="high",
                    cap_usd=CAP_USD, key_suffixes=suffixes, output=str(output),
                    a_contract_sha256={name: hashlib.sha256((a_contract_dir / name).read_bytes()).hexdigest()
                                       for name in a_files})
    a_contract = runpy.run_path(str(a_contract_dir / "scoring_contract.py"))
    with (ledger_dir / ".owner.lock").open("a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        launch = ledger_dir / "launch.json"
        scope_path = ledger_dir / "scope.json"
        journal_exists = (ledger_dir / "account.sqlite3").is_file()
        raw_exists = any((output / provider).exists() for provider in MODELS)
        if launch.is_file():
            initial = read(launch)
            if initial["identity"] != identity:
                raise ValueError("audit scope, contract, key identity, or cap changed on resume")
            if raw_exists and not journal_exists:
                raise ValueError("saved audit evidence has no corresponding call journal")
            if journal_exists and not scope_path.is_file():
                raise ValueError("saved audit journal has no accepted source partitions")
            check_partition_resume(initial["partitions"], partitions)
            if scope_path.is_file():
                check_partition_resume(read(scope_path)["partitions"], partitions)
        else:
            if journal_exists or raw_exists or scope_path.exists():
                raise ValueError("existing audit journal or raw results have no frozen launch scope")
            write(launch, dict(time=now(), pid=os.getpid(), identity=identity, partitions=partitions,
                               workers_per_provider=args.workers, assignment_workers=0, internal_fanout=1))
        write(scope_path, dict(time=now(), pid=os.getpid(), run_id=args.run_id, partitions=partitions,
                               recover_invalid=args.recover_invalid))
        stop = Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        ledger = Ledger(ledger_dir, output, stop)
        try:
            ledger.recover()
            return dispatch(args, keys, jobs, partitions, a_contract, ledger, stop)
        finally:
            ledger.db.close()


def dispatch(args, keys, jobs, partitions, a_contract, ledger, stop):
    output, ledger_dir = args.output, args.ledger_dir
    outcomes = {}
    assignment_count = sum(partition["assignments"] for partition in partitions.values())
    scope_complete = assignment_count == EXPECTED_ASSIGNMENTS
    pilot_jobs = {instrument: next(job["id"] for job in jobs.values() if job["instrument"] == instrument)
                  for instrument in INSTRUMENTS}

    def snapshot(status):
        counts = {provider: {instrument: 0 for instrument in INSTRUMENTS} for provider in MODELS}
        failures = []
        for (provider, job_id), outcome in outcomes.items():
            instrument = jobs[job_id]["instrument"]
            if outcome == "completed":
                counts[provider][instrument] += 1
            else:
                failures.append(dict(provider=provider, id=job_id, instrument=instrument, status=outcome))
        completed = sum(sum(provider.values()) for provider in counts.values())
        return dict(time=now(), status=status, completed=completed, expected=len(jobs) * len(MODELS),
                    assignments_in_scope=assignment_count, assignments_expected=EXPECTED_ASSIGNMENTS,
                    scope_complete=scope_complete, partitions=list(partitions),
                    completed_by_provider_instrument=counts, failures=failures, budget=ledger.totals())

    def run_phase(phases, pools, client):
        futures = {pools[p].submit(worker, p, jobs[j], keys[p], client, output, ledger, a_contract, stop,
                                   2 if p == "anthropic" and j in args.tail_id else int(args.recover_invalid)): (p, j)
                   for p, j in phases}
        for future in as_completed(futures):
            outcomes[futures[future]] = future.result()
            if len(outcomes) % 25 == 0 or stop.is_set():
                write(ledger_dir / "status.json", snapshot("running"))

    with ProviderClient(2 * args.workers) as client, \
            ThreadPoolExecutor(args.workers) as openai_pool, ThreadPoolExecutor(args.workers) as anthropic_pool:
        pools = dict(openai=openai_pool, anthropic=anthropic_pool)
        pilot = [(p, job_id) for p in MODELS for job_id in pilot_jobs.values()]
        try:
            write(ledger_dir / "status.json", snapshot("pilot"))
            run_phase(pilot, pools, client)
            accepted = all(outcomes.get(job) == "completed" for job in pilot)
            write(ledger_dir / "acceptance.json", dict(time=now(), accepted=accepted, jobs=pilot_jobs,
                                                      outcomes=[dict(provider=p, id=j, status=outcomes[p, j]) for p, j in pilot]))
            if accepted and not stop.is_set():
                write(ledger_dir / "status.json", snapshot("running"))
                run_phase(((p, j) for p in MODELS for j in jobs if (p, j) not in outcomes), pools, client)
        except BaseException:
            stop.set()
            raise
    status = snapshot("incomplete")
    stage_complete = status["completed"] == status["expected"] and status["budget"]["pending_calls"] == 0
    if stage_complete:
        status["status"] = "completed" if scope_complete else "awaiting_scratch"
    write(ledger_dir / "status.json", status)
    write(ledger_dir / ("completion.json" if scope_complete else "nfs-stage-summary.json"), status)
    return 0 if stage_complete else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", required=True, type=Path, action="append")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ledger-dir", required=True, type=Path)
    parser.add_argument("--a-contract-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--openai-key-suffix", required=True)
    parser.add_argument("--anthropic-key-suffix", required=True)
    parser.add_argument("--recover-invalid", action="store_true", help="retry irreparable saved Claude rubric formats once")
    parser.add_argument("--tail-id", action="append", default=[], help="allow one additional bounded format attempt for this residual H judgment")
    parser.add_argument("--workers", type=int, default=60, choices=range(1, 61))
    args = parser.parse_args()
    os.umask(0o077)
    args.output, args.ledger_dir = args.output.resolve(), args.ledger_dir.resolve()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}", args.run_id):
        raise ValueError("invalid run ID")
    suffixes = {p: getattr(args, f"{p}_key_suffix") for p in MODELS}
    if any(not re.fullmatch(r"[A-Za-z0-9_-]{4}", value) for value in suffixes.values()):
        raise ValueError("credential identities must be four-character suffixes")
    jobs, partitions = load_partitions(args.jobs)
    if args.tail_id:
        missing = read(args.ledger_dir / "completion.json")
        eligible = {r["id"] for r in missing["failures"] if r["provider"] == "anthropic"
                    and r["instrument"] == "H" and r["status"] == "failed"}
        if (not args.recover_invalid or missing["budget"]["pending_calls"] != 0
                or not set(args.tail_id) <= eligible):
            raise ValueError("tail retries require confirmed idle, failed Claude H judgments")
    if sys.stdin.isatty():
        raise ValueError("credentials must come through the private stdin pipe")
    keys = json.load(sys.stdin)
    if (type(keys) is not dict or set(keys) != set(MODELS)
            or any(not isinstance(keys[p], str) or not keys[p].endswith(suffixes[p]) for p in MODELS)):
        raise ValueError("unexpected audit credential identity")
    return execute(args, keys, suffixes, jobs, partitions)


if __name__ == "__main__":
    raise SystemExit(main())
