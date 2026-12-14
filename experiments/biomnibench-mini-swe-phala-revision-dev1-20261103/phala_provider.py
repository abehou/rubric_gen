"""Private Phala Chat Completions transport, capped ledger and local relay.

The provider key stays in the owning transport. Trusted judge subprocesses use
the loopback relay; model-controlled commands receive neither credential.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from typing import Any

import httpx

MODEL = "deepseek/deepseek-v4-flash-0731"
BASE_URL = "https://inference.phala.com/v1"
INPUT_RATE = .44 / 1_000_000
CACHE_RATE = .028 / 1_000_000
OUTPUT_RATE = 1.32 / 1_000_000
CONTEXT_LIMIT = 1_048_576
MAX_REQUEST_BYTES = 8 * 1024 * 1024


class PhalaProviderError(RuntimeError):
    def __init__(self, message: str, *, http_status: int | None = None,
                 retryable: bool = False):
        super().__init__(message)
        self.http_status = http_status
        self.retryable = retryable


class PhalaBudgetExceeded(PhalaProviderError):
    pass


@dataclass(frozen=True)
class PhalaResponse:
    response: dict[str, Any]
    text: str
    cost_usd: float
    usage: dict[str, Any]
    request_parameters: dict[str, Any]
    call_number: int
    receipt_id: str | None

    def record(self) -> dict[str, Any]:
        return dict(self.__dict__)


class PhalaLedger:
    """Cross-process budget admission using ordinary SQLite transactions."""

    def __init__(self, path: Path, *, cap_usd: float, max_concurrency: int):
        if not math.isfinite(cap_usd) or cap_usd <= 0:
            raise ValueError("Phala cap must be positive")
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError("Phala concurrency must be positive")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_concurrency = max_concurrency
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode=DELETE")
            connection.execute("CREATE TABLE IF NOT EXISTS budget (id INTEGER PRIMARY KEY CHECK(id=1), cap_usd REAL NOT NULL)")
            connection.execute("""CREATE TABLE IF NOT EXISTS calls (
                number INTEGER PRIMARY KEY, role TEXT NOT NULL, effort TEXT NOT NULL,
                status TEXT NOT NULL, started REAL NOT NULL, ended REAL,
                reserved_usd REAL NOT NULL, actual_usd REAL,
                input_token_upper_estimate INTEGER NOT NULL, max_output_tokens INTEGER NOT NULL,
                http_status INTEGER, error_type TEXT, error TEXT, usage_json TEXT,
                response_id TEXT, receipt_id TEXT)""")
            connection.execute("INSERT OR IGNORE INTO budget VALUES (1, ?)", (cap_usd,))
            stored = connection.execute("SELECT cap_usd FROM budget WHERE id=1").fetchone()[0]
            if stored != cap_usd:
                raise ValueError("Existing Phala ledger has a different cap")

    @contextmanager
    def connection(self):
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA synchronous=FULL")
        try:
            yield connection
        finally:
            connection.close()

    @staticmethod
    def _totals(connection) -> dict[str, Any]:
        row = connection.execute("""SELECT
            COALESCE(SUM(CASE WHEN status='completed' THEN actual_usd ELSE 0 END),0) known_usd,
            COALESCE(SUM(CASE WHEN status='unknown' THEN reserved_usd ELSE 0 END),0) unknown_usd,
            COALESCE(SUM(CASE WHEN status='pending' THEN reserved_usd ELSE 0 END),0) pending_usd,
            SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) pending_calls,
            COUNT(*) calls FROM calls""").fetchone()
        result = dict(row)
        result['pending_calls'] = result['pending_calls'] or 0
        result['cap_usd'] = connection.execute("SELECT cap_usd FROM budget WHERE id=1").fetchone()[0]
        result['accounted_usd'] = result['known_usd'] + result['unknown_usd'] + result['pending_usd']
        result['available_usd'] = result['cap_usd'] - result['accounted_usd']
        return result

    def summary(self) -> dict[str, Any]:
        with self.connection() as connection:
            return self._totals(connection)

    def admit(self, payload: dict[str, Any], *, role: str, effort: str,
              wait_seconds: float = 7200) -> int:
        size = len(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
        input_bound = size + 2048
        output_bound = payload['max_tokens']
        if size > MAX_REQUEST_BYTES or input_bound + output_bound > CONTEXT_LIMIT:
            raise PhalaProviderError("Conservative request estimate exceeds the model context limit")
        reserve = input_bound * INPUT_RATE + output_bound * OUTPUT_RATE
        deadline = time.monotonic() + wait_seconds
        while True:
            with self.connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                totals = self._totals(connection)
                if totals['accounted_usd'] + reserve > totals['cap_usd'] + 1e-12:
                    connection.rollback()
                    raise PhalaBudgetExceeded("Phala run cap cannot admit this request")
                if totals['pending_calls'] < self.max_concurrency:
                    cursor = connection.execute(
                        """INSERT INTO calls(role,effort,status,started,reserved_usd,
                           input_token_upper_estimate,max_output_tokens)
                           VALUES (?,?,'pending',?,?,?,?)""",
                        (role, effort, time.time(), reserve, input_bound, output_bound))
                    connection.commit()
                    return cursor.lastrowid
                connection.rollback()
            if time.monotonic() >= deadline:
                raise PhalaProviderError("Timed out waiting for a Phala concurrency slot")
            time.sleep(.05)

    def complete(self, number: int, body: dict[str, Any], receipt_id: str | None) -> float:
        usage = body.get('usage')
        if not isinstance(usage, dict):
            self.fail(number, "MissingUsage", "Provider response omitted usage", rejected=False)
            raise PhalaProviderError("Phala response omitted usage; maximum reservation retained")
        inputs, outputs = usage.get('prompt_tokens'), usage.get('completion_tokens')
        details = usage.get('prompt_tokens_details') or {}
        cached = details.get('cached_tokens') or usage.get('prompt_cache_hit_tokens') or 0
        if any(type(x) is not int or x < 0 for x in (inputs, outputs, cached)) or cached > inputs:
            self.fail(number, "InvalidUsage", "Provider returned invalid token counts", rejected=False)
            raise PhalaProviderError("Phala returned invalid usage; maximum reservation retained")
        # completion_tokens already includes thinking; never add it a second time.
        calculated = (inputs-cached)*INPUT_RATE + cached*CACHE_RATE + outputs*OUTPUT_RATE
        reported = usage.get('cost')
        if reported is not None and (isinstance(reported, bool) or not isinstance(reported, (int, float))
                                     or not math.isfinite(reported) or reported < 0):
            self.fail(number, "InvalidCost", "Provider returned invalid cost", rejected=False)
            raise PhalaProviderError("Phala returned invalid cost; maximum reservation retained")
        cost = float(reported) if reported is not None else calculated
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM calls WHERE number=?", (number,)).fetchone()
            if row is None or row['status'] != 'pending':
                connection.rollback()
                raise PhalaProviderError("Request no longer owns a pending reservation")
            connection.execute("""UPDATE calls SET status='completed',ended=?,actual_usd=?,
                usage_json=?,response_id=?,receipt_id=?,http_status=200 WHERE number=?""",
                (time.time(), cost, json.dumps(usage), body.get('id'), receipt_id, number))
            connection.commit()
        if cost > row['reserved_usd'] + 1e-9:
            raise PhalaProviderError("Provider cost exceeded its admitted reservation; calls stopped")
        if reported is not None and abs(cost-calculated) > 1e-8:
            raise PhalaProviderError("Provider-reported charge differs from configured prices; calls stopped")
        return cost

    def fail(self, number: int, error_type: str, error: str, *, rejected: bool,
             http_status: int | None = None):
        with self.connection() as connection:
            connection.execute("UPDATE calls SET status=?,ended=?,actual_usd=?,http_status=?,error_type=?,error=? WHERE number=? AND status='pending'",
                               ('rejected' if rejected else 'unknown', time.time(), 0 if rejected else None,
                                http_status, error_type, error[:2000], number))

    def recover_pending_after_owner_idle(self, *, evidence: str) -> int:
        """Caller must first establish that all former owners/calls are idle."""
        if not evidence.strip():
            raise ValueError("Interrupted-call recovery needs its idle-owner evidence path")
        with self.connection() as connection:
            cursor = connection.execute("""UPDATE calls SET status='unknown',ended=?,error_type='InterruptedOwner',
                error=? WHERE status='pending'""", (time.time(), evidence))
            return cursor.rowcount


def _write_private_json(path: Path, value: Any):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(4) + '.tmp')
    descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, 'w') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


class PhalaTransport:
    def __init__(self, api_key: str, ledger_path: Path, evidence_root: Path,
                 *, cap_usd: float = 10, max_concurrency: int = 1,
                 read_timeout_seconds: float = 360, transport_retries: int = 1,
                 client: Any = None, streaming: bool = True,
                 semantic_timeout_seconds: float = 900, high_encoder: Any = None,
                 role_output_token_floors: dict[str, int] | None = None):
        expected_suffix = os.environ.get("RG_PHALA_KEY_SUFFIX", "")
        if len(expected_suffix) != 4 or not api_key or not api_key.endswith(expected_suffix):
            raise ValueError("Phala key must match the configured four-character suffix")
        if not 0 <= transport_retries <= 2:
            raise ValueError("Transport retries must be between zero and two")
        if not math.isfinite(semantic_timeout_seconds) or semantic_timeout_seconds <= 0:
            raise ValueError("Semantic inactivity timeout must be positive")
        if role_output_token_floors is not None and not isinstance(role_output_token_floors, dict):
            raise ValueError("Role output token floors must be a mapping")
        floors = role_output_token_floors or {}
        if any(not isinstance(role, str) or not role.strip()
               or type(limit) is not int or not 1 <= limit <= 393216
               for role, limit in floors.items()):
            raise ValueError("Role output token floors need nonempty roles and valid integer limits")
        self._api_key = api_key
        self.role_output_token_floors = dict(floors)
        self.ledger = PhalaLedger(ledger_path, cap_usd=cap_usd, max_concurrency=max_concurrency)
        self.evidence_root = Path(evidence_root)
        self.read_timeout_seconds = read_timeout_seconds
        self.transport_retries = transport_retries
        self.streaming = streaming
        self.semantic_timeout_seconds = semantic_timeout_seconds
        self.high_encoder = high_encoder
        self._client = client or httpx.Client(timeout=httpx.Timeout(read_timeout_seconds, connect=15),
                                              trust_env=False)

    def _redact(self, value: Any) -> Any:
        return json.loads(json.dumps(value, ensure_ascii=False).replace(self._api_key, '[REDACTED]'))

    def _stream_response(self, payload: dict[str, Any], directory: Path) -> httpx.Response:
        """Aggregate one SSE response; the read timeout measures inactivity."""
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        progress = {'status': 'connecting', 'started_epoch': time.time(), 'chunks': 0,
                    'content_characters': 0, 'reasoning_characters': 0,
                    'usage_chunks': 0, 'network_lines': 0,
                    'done_seen': False, 'finish_reason': None,
                    'last_text_epoch': None,
                    'wire_endpoint': BASE_URL + '/chat/completions',
                    'semantic_inactivity_timeout_seconds': self.semantic_timeout_seconds}
        _write_private_json(directory / 'stream-progress.json', progress)
        content, reasoning, usage = [], [], None
        identity, model, created = None, None, None
        data_lines = []
        last_progress = time.monotonic()
        last_semantic_progress = last_progress
        descriptor = os.open(directory / 'stream-chunks.jsonl', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(descriptor, 'w') as chunks, self._client.stream(
                    'POST', BASE_URL + '/chat/completions', json=payload,
                    headers={'Authorization': 'Bearer ' + self._api_key,
                             'Content-Type': 'application/json', 'Accept': 'text/event-stream'}) as response:
                if response.status_code != 200:
                    response.read()
                    return httpx.Response(response.status_code,
                        content=response.content, headers=dict(response.headers))
                progress['status'] = 'receiving'

                def accept_event():
                    nonlocal identity, model, created, usage, last_progress, last_semantic_progress
                    if not data_lines:
                        return
                    data = '\n'.join(data_lines)
                    data_lines.clear()
                    chunks.write(json.dumps({'data': data.replace(self._api_key, '[REDACTED]')},
                                            ensure_ascii=False) + '\n')
                    if data.strip() == '[DONE]':
                        progress['done_seen'] = True
                        return
                    event = json.loads(data)
                    if not isinstance(event, dict) or event.get('error'):
                        raise PhalaProviderError('Provider returned an error or invalid SSE event')
                    progress['chunks'] += 1
                    progress['last_chunk_epoch'] = time.time()
                    progress.setdefault('first_chunk_epoch', progress['last_chunk_epoch'])
                    if event.get('id'):
                        if identity is not None and identity != event['id']:
                            raise PhalaProviderError('Provider changed response identity during streaming')
                        identity = event['id']
                    if event.get('model'):
                        if event['model'] != MODEL or model not in (None, event['model']):
                            raise PhalaProviderError('Provider changed model identity during streaming')
                        model = event['model']
                    if event.get('created') is not None:
                        created = event['created']
                    for choice in event.get('choices') or []:
                        if choice.get('index', 0) != 0:
                            raise PhalaProviderError('Provider returned unexpected multiple choices')
                        delta = choice.get('delta') or {}
                        for key, target, counter in (
                                ('content', content, 'content_characters'),
                                ('reasoning_content', reasoning, 'reasoning_characters')):
                            text = delta.get(key)
                            if text is not None:
                                if not isinstance(text, str):
                                    raise PhalaProviderError('Provider returned a non-text streaming delta')
                                target.append(text)
                                progress[counter] += len(text)
                                if text:
                                    last_semantic_progress = time.monotonic()
                                    progress['last_text_epoch'] = time.time()
                        if choice.get('finish_reason') is not None:
                            progress['finish_reason'] = choice['finish_reason']
                    if event.get('usage') is not None:
                        usage = event['usage']
                        progress['usage_chunks'] += 1
                    if time.monotonic() - last_progress >= 2:
                        chunks.flush()
                        _write_private_json(directory / 'stream-progress.json', progress)
                        last_progress = time.monotonic()

                for line in response.iter_lines():
                    semantic_idle = time.monotonic() - last_semantic_progress
                    progress['semantic_idle_seconds'] = semantic_idle
                    if semantic_idle >= self.semantic_timeout_seconds:
                        raise httpx.ReadTimeout(
                            'DeepSeek stream produced no content or reasoning text for '
                            f'{self.semantic_timeout_seconds:g} seconds')
                    progress['network_lines'] += 1
                    progress['last_received_epoch'] = time.time()
                    if not line:
                        accept_event()
                        if progress['done_seen']:
                            break
                    elif line.startswith('data:'):
                        data_lines.append(line[5:].lstrip(' '))
                    # Comments and non-data SSE fields carry no completion text.
                    if time.monotonic() - last_progress >= 2:
                        chunks.flush()
                        _write_private_json(directory / 'stream-progress.json', progress)
                        last_progress = time.monotonic()
                if data_lines:
                    accept_event()
                chunks.flush()
                if not progress['done_seen'] or progress['finish_reason'] is None or usage is None:
                    raise PhalaProviderError('Streaming response ended before final completion and usage')
                if not identity or model != MODEL:
                    raise PhalaProviderError('Streaming response omitted model or response identity')
                body = {'id': identity, 'object': 'chat.completion', 'created': created,
                        'model': model, 'choices': [{'index': 0,
                            'message': {'role': 'assistant', 'content': ''.join(content),
                                        'reasoning_content': ''.join(reasoning) or None},
                            'finish_reason': progress['finish_reason']}], 'usage': usage}
                progress['status'] = 'completed'
                return httpx.Response(200, json=body, headers=dict(response.headers))
        finally:
            if progress['status'] != 'completed':
                progress['status'] = 'interrupted'
            progress['ended_epoch'] = time.time()
            progress['semantic_idle_seconds'] = time.monotonic() - last_semantic_progress
            _write_private_json(directory / 'stream-progress.json', progress)

    def chat(self, messages: list[dict[str, Any]], *, effort: str = 'low',
             max_tokens: int = 16384, role: str = 'solver',
             response_schema: dict[str, Any] | None = None) -> PhalaResponse:
        if effort not in {'low', 'high'}:
            raise ValueError("This run explicitly uses only low or high DeepSeek effort")
        if type(max_tokens) is not int or not 1 <= max_tokens <= 393216:
            raise ValueError("Invalid DeepSeek output limit")
        requested_max_tokens = max_tokens
        role_floor = self.role_output_token_floors.get(role)
        if role_floor is not None:
            max_tokens = max(max_tokens, role_floor)
        prepared = [{'role': m['role'], 'content': m.get('content') or ''} for m in messages]
        if not prepared or any(m['role'] not in {'system', 'user', 'assistant'} or not isinstance(m['content'], str) for m in prepared):
            raise ValueError("Expected nonempty text Chat Completions messages")
        if response_schema is not None:
            schema_instruction = ("\n\nReturn exactly one JSON value matching the following JSON Schema. "
                                  "Do not wrap the JSON in Markdown, and do not add commentary outside it. "
                                  "Schema property names are fixed literal keys: repeat the same required "
                                  "keys independently in every array entry; do not relabel them across entries. ")
            assessment_keys = (response_schema.get('properties', {}).get('assessments', {})
                               .get('items', {}).get('properties', {}))
            if 'assessment_A' in assessment_keys and 'assessment_B' in assessment_keys:
                schema_instruction += (
                    "In EVERY assessments array entry, use exactly pair_id, assessment_A, "
                    "assessment_B, and reason. assessment_A assesses that pair's artifact_A; "
                    "assessment_B assesses that pair's artifact_B, regardless of their global artifact IDs. "
                    "Never replace assessment_B with assessment_C, assessment_D, or another artifact label. ")
            schema_instruction += '\n' + json.dumps(response_schema, ensure_ascii=False, separators=(',', ':'))
            if prepared[0]['role'] == 'system':
                prepared[0]['content'] += schema_instruction
            else:
                prepared.insert(0, {'role': 'system', 'content': schema_instruction.lstrip()})
        wire_effort = effort
        if effort == 'high':
            if self.high_encoder is None:
                raise PhalaProviderError("High effort requires the official0731 encoder; no request was admitted")
            if [m['role'] for m in prepared] != ['system', 'user']:
                raise PhalaProviderError("Official0731 High requires one leading system message and one user message")
            prepared = self.high_encoder.high_chat_messages(prepared)
            encoding = self.high_encoder.metadata
            if not isinstance(encoding, dict):
                raise PhalaProviderError("Official0731 encoder metadata is invalid")
            wire_effort = 'low'
        payload = {'model': MODEL, 'messages': prepared, 'max_tokens': max_tokens,
                   'stream': self.streaming, 'reasoning_effort': wire_effort, 'thinking': {'type': 'enabled'}}
        if self.streaming:
            payload['stream_options'] = {'include_usage': True}
        parameters = {'provider': 'phala', 'base_url': BASE_URL, 'model': MODEL,
                      'reasoning_effort': effort, 'thinking': {'type': 'enabled'},
                      'max_tokens': max_tokens, 'stream': self.streaming,
                      'requested_max_tokens': requested_max_tokens,
                      'effective_max_tokens': max_tokens,
                      'role_output_token_floor': role_floor,
                      'budget_scope': 'completion_including_reasoning',
                      'visible_output_limit_enforced': False,
                      'output_budget_adjustment_reason': (
                          'Configured role floor adds total-completion reasoning headroom'
                          if max_tokens > requested_max_tokens else
                          'Caller-requested total completion budget; no increase'),
                      'response_format': 'prompt_json_schema' if response_schema is not None else 'text',
                      'client_timeout_seconds': self.read_timeout_seconds,
                      'timeout_scope': 'network_inactivity',
                      'semantic_inactivity_timeout_seconds': self.semantic_timeout_seconds,
                      'client_max_retries': 0, 'transport_retries_maximum': self.transport_retries,
                      'wire_endpoint': BASE_URL + '/chat/completions',
                      'reasoning_control_verification': 'explicit fields sent; upstream tier not independently attested'}
        if effort == 'high':
            parameters.update({'requested_reasoning_effort': effort,
                'effective_reasoning_effort': effort, 'wire_reasoning_effort': wire_effort,
                'reasoning_control': 'official0731_high_prefix_in_leading_system',
                'prompt_encoding': encoding,
                'reasoning_control_verification':
                    'official0731 High prompt encoding applied locally; serving software and weights not independently attested'})
        for attempt in range(self.transport_retries + 1):
            number = self.ledger.admit(payload, role=role, effort=effort)
            directory = self.evidence_root / f'call-{number:06d}'
            _write_private_json(directory / 'request.json', self._redact({
                **payload, '_role': role, '_attempt': attempt + 1,
                '_request_parameters': parameters}))
            try:
                if self.streaming:
                    response = self._stream_response(payload, directory)
                else:
                    response = self._client.post(BASE_URL + '/chat/completions', json=payload,
                        headers={'Authorization': 'Bearer ' + self._api_key,
                                 'Content-Type': 'application/json', 'Accept': 'application/json'})
            except BaseException as error:
                safe = str(error).replace(self._api_key, '[REDACTED]')[:2000]
                self.ledger.fail(number, type(error).__name__, safe, rejected=False)
                _write_private_json(directory / 'error.json', {'type': type(error).__name__, 'message': safe})
                if isinstance(error, (KeyboardInterrupt, SystemExit)):
                    raise
                if attempt < self.transport_retries and isinstance(error, httpx.TransportError):
                    time.sleep(min(2 ** attempt, 4))
                    continue
                raise PhalaProviderError(f'Phala transport failed: {type(error).__name__}; reserve retained', retryable=True) from None
            status = response.status_code
            safe_text = response.text.replace(self._api_key, '[REDACTED]')
            try:
                body = json.loads(safe_text)
            except ValueError:
                body = {'raw_body': safe_text[:4000]}
            receipt_id = response.headers.get('x-receipt-id')
            _write_private_json(directory / 'response.json', {'http_status': status,
                'receipt_id': receipt_id, 'body': body, 'ended_epoch': time.time()})
            if status != 200:
                rejected = status in {400, 401, 402, 403, 404, 405, 413, 422, 429}
                retryable = status in {404, 408, 409, 429, 500, 502, 503, 504}
                self.ledger.fail(number, 'HTTPStatusError', safe_text, rejected=rejected, http_status=status)
                if retryable and attempt < self.transport_retries:
                    time.sleep(min(2 ** attempt, 4))
                    continue
                raise PhalaProviderError(f'Phala rejected request HTTP{status}: {safe_text[:1200]}',
                                         http_status=status, retryable=retryable)
            if not isinstance(body, dict):
                self.ledger.fail(number, 'InvalidResponse', 'Provider returned a non-object response', rejected=False)
                raise PhalaProviderError('Phala returned a malformed response; maximum reservation retained')
            cost = self.ledger.complete(number, body, receipt_id)
            if body.get('model') != MODEL or not body.get('id'):
                raise PhalaProviderError("Phala response omitted or changed its model identity")
            try:
                text = body['choices'][0]['message'].get('content') or ''
            except (KeyError, IndexError, TypeError):
                raise PhalaProviderError("Phala returned a malformed completion") from None
            if not isinstance(text, str):
                raise PhalaProviderError("Phala completion content is not text")
            return PhalaResponse(body, text, cost, body['usage'], parameters, number, receipt_id)
        raise AssertionError('Unreachable transport attempt state')

    def generate_runtime(self, model: str, request, *, timeout_seconds: float = 600):
        from rubric_gen.runtime.llm import GenerationResult
        if model != MODEL:
            raise ValueError("Revision role requested an unexpected model")
        result = self.chat([{'role': 'system', 'content': request.instructions},
                            {'role': 'user', 'content': request.evidence}],
                           effort='low', max_tokens=request.max_output_tokens,
                           role=request.schema_name, response_schema=request.schema)
        return GenerationResult(text=result.text, provider='phala', requested_model=MODEL,
            effective_model=result.response['model'], response_id=result.response['id'],
            request_parameters=result.request_parameters,
            provider_metadata={'usage': result.usage, 'cost_usd': result.cost_usd,
                               'receipt_id': result.receipt_id, 'finish_reason': result.response['choices'][0]['finish_reason']})

    def generate_evolution(self, *, model: str, instructions: str, evidence: str,
                           response_schema: dict[str, Any], max_output_tokens: int,
                           request_context: str, schema_name: str,
                           reasoning_effort: str, max_request_bytes: int = MAX_REQUEST_BYTES,
                           service_tier=None, provider_config=None):
        from rubric_gen.submission_revision.evolution_provider import StructuredProviderOutput
        if model != MODEL or service_tier is not None:
            raise ValueError("Revision proposer requested an unexpected model or service tier")
        if len((instructions + evidence + json.dumps(response_schema)).encode()) > max_request_bytes:
            raise PhalaProviderError("Revision proposer request exceeds its configured byte limit")
        result = self.chat([{'role': 'system', 'content': instructions}, {'role': 'user', 'content': evidence}],
                           effort=reasoning_effort, max_tokens=max_output_tokens,
                           role=f'{request_context}:{schema_name}', response_schema=response_schema)
        return StructuredProviderOutput(response_text=result.text,
            cost={'cost_usd': result.cost_usd, 'estimated_cost_usd': None, 'cost_source': 'phala_reported_usage'},
            generation={'provider': 'phala', 'requested_model': MODEL,
                        'effective_model': result.response['model'], 'response_id': result.response['id'],
                        'request_parameters': result.request_parameters, 'usage': result.usage})

    def close(self):
        self._client.close()


class PhalaRelay:
    def __init__(self, transport: PhalaTransport):
        self.transport = transport
        self.token = secrets.token_urlsafe(32)
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_json(self, status, body):
                encoded = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(encoded)))
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def authenticated(self):
                expected = 'Bearer ' + relay.token
                if not secrets.compare_digest(self.headers.get('Authorization', ''), expected):
                    self.send_json(401, {'error': {'type': 'RelayAuthenticationError', 'message': 'Invalid local relay credential'}})
                    return False
                return True

            def do_GET(self):
                if not self.authenticated():
                    return
                if self.path != '/status':
                    return self.send_json(404, {'error': {'message': 'Unknown relay endpoint'}})
                return self.send_json(200, relay.transport.ledger.summary())

            def do_POST(self):
                if not self.authenticated():
                    return
                if self.path != '/chat':
                    return self.send_json(404, {'error': {'message': 'Unknown relay endpoint'}})
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 < length <= MAX_REQUEST_BYTES:
                        return self.send_json(413, {'error': {'message': 'Relay request too large'}})
                    body = json.loads(self.rfile.read(length))
                    result = relay.transport.chat(**body)
                    return self.send_json(200, result.record())
                except Exception as error:
                    return self.send_json(502, {'error': {
                        'type': type(error).__name__,
                        'message': str(error).replace(relay.transport._api_key, '[REDACTED]'),
                        'http_status': getattr(error, 'http_status', None),
                        'retryable': getattr(error, 'retryable', False)}})

        self._server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self._server.daemon_threads = False
        self.url = f'http://127.0.0.1:{self._server.server_port}'
        self._thread = threading.Thread(target=self._server.serve_forever, name='phala-relay', daemon=True)

    def start(self):
        self._thread.start()
        return self

    def environment(self) -> dict[str, str]:
        return {'PHALA_RELAY_URL': self.url, 'PHALA_RELAY_TOKEN': self.token}

    def close(self):
        self._server.shutdown()
        self._thread.join()
        self._server.server_close()


class RemotePhalaTransport:
    """Trusted subprocess client; this object never has the provider API key."""
    def __init__(self, url: str | None = None, token: str | None = None):
        self.url = url or os.environ['PHALA_RELAY_URL']
        self._token = token or os.environ['PHALA_RELAY_TOKEN']
        if not self.url.startswith('http://127.0.0.1:'):
            raise ValueError("Phala relay must be on loopback")

    def chat(self, messages, *, effort='low', max_tokens=16384, role='solver', response_schema=None):
        # The owner enforces the upstream inactivity timeout. A healthy long SSE
        # response must not be interrupted by an independent loopback read timer.
        with httpx.Client(timeout=httpx.Timeout(None, connect=15, write=30, pool=30),
                          trust_env=False) as client:
            response = client.post(self.url + '/chat', headers={'Authorization': 'Bearer ' + self._token},
                                   json={'messages': messages, 'effort': effort, 'max_tokens': max_tokens,
                                         'role': role, 'response_schema': response_schema})
        body = response.json()
        if response.status_code != 200:
            error = body.get('error', {})
            raise PhalaProviderError(error.get('message', 'Local Phala relay failed'),
                                     http_status=error.get('http_status'), retryable=error.get('retryable', False))
        return PhalaResponse(**body)
