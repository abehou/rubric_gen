"""OpenRouter GLM transport for revision. Importing it cannot launch an experiment.

Consolidates the Static relay, rollback ledger, Chat limits, User output
allowance and SSE heartbeats. The owner supplies an explicit ledger cap.
"""
from __future__ import annotations

import json
import math
import secrets
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

MODEL = "z-ai/glm-5.3-flash"
BASE_URL = "https://openrouter.ai/api/v1"
# Historical reservation rates. Known charges use per-request reported cost.
INPUT_RATE = 0.225
OUTPUT_RATE = 0.75
CACHE_RATE = 0.045
MAX_CHAT_OUTPUT_TOKENS = 128000
OVERRUN = "reported usage exceeded conservative reservation; new admissions stopped"
PROVIDER_POLICY = {
    "order": ["fireworks/spot/flex", "pearl-research/fp4", "fireworks/spot", "wafer/us"],
    "max_price": {"prompt": 0.075, "completion": 0.25},
    "allow_fallbacks": True,
    "data_collection": "deny",
}


class Ledger:
    def __init__(self, path: Path, *, cap_usd: float):
        if type(cap_usd) not in (float, int) or not math.isfinite(cap_usd) or cap_usd <= 0:
            raise ValueError("An explicit positive budget is required")
        self.cap = float(cap_usd)
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS meta (
                id INTEGER PRIMARY KEY CHECK(id=1), cap REAL NOT NULL)""")
            row = db.execute("SELECT cap FROM meta WHERE id=1").fetchone()
            if row is None:
                db.execute("INSERT INTO meta VALUES(1, ?)", (self.cap,))
            elif row[0] != self.cap:
                raise RuntimeError("GLM run ledger cap mismatch")
            db.execute("""CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY, started REAL NOT NULL, endpoint TEXT NOT NULL,
                reserved REAL NOT NULL, actual REAL, status TEXT NOT NULL,
                model TEXT NOT NULL, provider TEXT, usage TEXT, error TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_holds (
                id TEXT PRIMARY KEY, reserved REAL NOT NULL CHECK(reserved >= 0),
                evidence TEXT NOT NULL)""")
            db.commit()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            db.execute("PRAGMA busy_timeout=30000")
            mode = db.execute("PRAGMA journal_mode").fetchone()[0].lower()
            if mode == "wal":
                raise RuntimeError("WAL ledger requires offline migration after every owner is idle")
            if mode != "delete":
                mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0].lower()
            if mode != "delete":
                raise RuntimeError("GLM ledger requires DELETE rollback journal mode")
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    def add_hold(self, hold_id: str, reserved_usd: float, evidence: dict) -> bool:
        """Record a known accounting uncertainty once; identical repeats are safe."""
        if not isinstance(hold_id, str) or not hold_id.strip():
            raise ValueError("Accounting hold requires an identifier")
        if (type(reserved_usd) not in {int, float} or not math.isfinite(reserved_usd)
                or reserved_usd < 0):
            raise ValueError("Accounting hold requires a finite nonnegative reserve")
        if not isinstance(evidence, dict) or not evidence:
            raise ValueError("Accounting hold requires saved evidence")
        encoded = json.dumps(evidence, ensure_ascii=False, sort_keys=True, allow_nan=False)
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT reserved,evidence FROM accounting_holds WHERE id=?", (hold_id,)).fetchone()
            if existing is not None:
                if existing != (reserved_usd, encoded):
                    raise RuntimeError("Accounting hold identifier already has different evidence or reserve")
                db.rollback()
                return False
            db.execute("INSERT INTO accounting_holds(id,reserved,evidence) VALUES(?,?,?)",
                       (hold_id, reserved_usd, encoded))
            db.commit()
        return True

    def hold_summary(self) -> dict:
        with self.lock, self._db() as db:
            rows = db.execute("SELECT id,reserved,evidence FROM accounting_holds ORDER BY id").fetchall()
        return {"count": len(rows), "reserved_usd": sum(row[1] for row in rows),
                "holds": [{"id": row[0], "reserved_usd": row[1], "evidence": json.loads(row[2])}
                          for row in rows]}

    def admit(self, endpoint: str, payload: dict) -> tuple[str, float]:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        prompt_bound = len(encoded.encode("utf-8")) + 8192
        output_bound = payload.get("max_output_tokens", payload.get("max_tokens", payload.get("max_completion_tokens", 32768)))
        maximum = 128000 if endpoint == "/v1/chat/completions" else 65536
        if type(output_bound) is not int or not 1 <= output_bound <= maximum:
            raise ValueError("Request must specify a bounded output-token limit")
        reserve = (prompt_bound * INPUT_RATE + output_bound * OUTPUT_RATE) / 1_000_000
        call_id = uuid.uuid4().hex
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM calls WHERE error=? LIMIT 1", (OVERRUN,)).fetchone():
                raise RuntimeError("A previous charge exceeded its reservation")
            used, pending = db.execute("SELECT coalesce(sum(CASE WHEN status='done' THEN actual WHEN status='unknown' THEN reserved ELSE 0 END),0), coalesce(sum(CASE WHEN status='pending' THEN reserved ELSE 0 END),0) FROM calls").fetchone()
            held = db.execute("SELECT coalesce(sum(reserved),0) FROM accounting_holds").fetchone()[0]
            if used + pending + held + reserve > self.cap + 1e-10:
                db.rollback()
                raise RuntimeError("Cumulative GLM relay cap cannot admit this request")
            db.execute("INSERT INTO calls(id,started,endpoint,reserved,status,model) VALUES(?,?,?,?,?,?)",
                       (call_id, time.time(), endpoint, reserve, "pending", MODEL))
            db.commit()
        return call_id, reserve

    def summary(self):
        with self.lock, self._db() as db:
            db.execute("BEGIN")
            row = db.execute("""SELECT
              coalesce(sum(CASE WHEN status='done' THEN actual ELSE 0 END),0),
              coalesce(sum(CASE WHEN status='unknown' THEN reserved ELSE 0 END),0),
              coalesce(sum(CASE WHEN status='pending' THEN reserved ELSE 0 END),0),
              count(*), sum(status='pending'), sum(status='unknown') FROM calls""").fetchone()
            held = db.execute("SELECT coalesce(sum(reserved),0) FROM accounting_holds").fetchone()[0]
        return (row[0], row[1] + held, row[2], row[3], row[4] or 0, row[5] or 0)

    def finish(self, call_id: str, *, actual: float | None, provider: str | None,
               usage: dict | None, error: str | None = None):
        with self.lock, self._db() as db:
            row = db.execute("SELECT reserved FROM calls WHERE id=?", (call_id,)).fetchone()
            if row is None:
                raise RuntimeError("missing relay admission record")
            reserved = row[0]
            if actual is not None and (not math.isfinite(actual) or actual < 0):
                actual = None
            status = "done" if actual is not None else "unknown"
            if actual is not None and actual > reserved + 0.000001:
                error = OVERRUN
            db.execute("UPDATE calls SET status=?,actual=?,provider=?,usage=?,error=? WHERE id=?",
                       (status, actual, provider, json.dumps(usage) if usage is not None else None,
                        error, call_id))
            db.commit()


class RequestPacer:
    """Space upstream admissions to stay below OpenRouter's per-minute model cap."""
    def __init__(self, requests_per_minute: int):
        if type(requests_per_minute) is not int or not 1 <= requests_per_minute <= 100:
            raise ValueError("requests_per_minute must be between 1 and 100")
        self.interval = 60.0 / requests_per_minute
        self.lock = threading.Lock()
        self.next_request = 0.0

    def wait_turn(self) -> None:
        with self.lock:
            now = time.monotonic()
            scheduled = max(now, self.next_request)
            self.next_request = scheduled + self.interval
        delay = scheduled - time.monotonic()
        if delay > 0:
            time.sleep(delay)


def _messages(payload: dict) -> list[dict]:
    inp = payload.get("input", "")
    out = []
    instructions = payload.get("instructions")
    if instructions:
        out.append({"role": "system", "content": instructions})
    if isinstance(inp, str):
        out.append({"role": "user", "content": inp})
    elif isinstance(inp, list):
        for item in inp:
            if not isinstance(item, dict):
                continue
            role = item.get("role", "user")
            content = item.get("content", "")
            if isinstance(content, list):
                content = "\n".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
            out.append({"role": role if role in {"system", "user", "assistant"} else "user", "content": str(content)})
    else:
        raise ValueError("Unsupported Responses input")
    if not out:
        raise ValueError("Empty model input")
    return out


def _chat_payload(endpoint: str, payload: dict) -> dict:
    if endpoint == "/v1/chat/completions":
        if not isinstance(payload, dict):
            raise ValueError("Chat request must be an object")
        if "max_output_tokens" in payload:
            raise ValueError("Chat requests must use max_tokens or max_completion_tokens")
        incoming = {key: payload[key] for key in ("max_tokens", "max_completion_tokens") if key in payload}
        for value in incoming.values():
            if type(value) is not int or not 1 <= value <= MAX_CHAT_OUTPUT_TOKENS:
                raise ValueError("Request must specify a bounded output-token limit")
        if len(set(incoming.values())) > 1:
            raise ValueError("Conflicting Chat output-token limits")
        effective = next(iter(incoming.values()), 8192)
        body = dict(payload)
        body["max_tokens"] = effective
        body.pop("max_completion_tokens", None)
    else:
        body = {
            "messages": _messages(payload),
            "max_tokens": payload.get("max_output_tokens", 32768),
            "stream": False,
        }
        text_cfg = payload.get("text") or {}
        fmt = text_cfg.get("format") if isinstance(text_cfg, dict) else None
        if isinstance(fmt, dict) and fmt.get("type") == "json_schema":
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": fmt.get("name", "response"), "strict": fmt.get("strict", True),
                "schema": fmt.get("schema", {"type": "object"})}}
        elif isinstance(fmt, dict) and fmt.get("type") == "json_object":
            body["response_format"] = {"type": "json_object"}
        if (isinstance(fmt, dict) and fmt.get("type") == "json_schema"
                and fmt.get("name") in {"submission_simulated_user_feedback",
                                        "submission_simulated_user_history_summary"}
                and body["max_tokens"] == 1024):
            # Convert before admission so the ledger reserves the effective limit.
            body["max_tokens"] = 4096
        if payload.get("temperature") is not None:
            body["temperature"] = payload["temperature"]
        reasoning = payload.get("reasoning")
        if isinstance(reasoning, dict):
            effort = reasoning.get("effort")
            # GLM-5.3-Flash requires reasoning and rejects `none`. Map the
            # runtime's default no-reasoning request to its lowest effort.
            if effort == "none":
                effort = "low"
            if effort in {"low", "medium", "high", "max"}:
                body["reasoning"] = {"effort": effort}
    if endpoint == "/v1/chat/completions" and "reasoning" not in body:
        body["reasoning"] = {"effort": body.pop("reasoning_effort", "low")}
    requested = body.get("model") or payload.get("model") or MODEL
    if requested not in {MODEL, "glm-5.3-flash", "rubric-relay/glm-5.3-flash"}:
        raise ValueError("Only GLM-5.3-Flash is enabled for this experiment")
    body["model"] = MODEL
    body["provider"] = dict(PROVIDER_POLICY)
    body["usage"] = {"include": True}
    if endpoint == "/v1/responses":
        body["stream"] = False
    return body


def _actual_usage(usage: object) -> tuple[float | None, dict | None]:
    if not isinstance(usage, dict):
        return None, None
    amount = usage.get("cost")
    if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount >= 0:
        return float(amount), usage
    inp = usage.get("prompt_tokens", usage.get("input_tokens"))
    out = usage.get("completion_tokens", usage.get("output_tokens"))
    detail = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cached = detail.get("cached_tokens", 0) if isinstance(detail, dict) else 0
    if all(type(v) is int and v >= 0 for v in (inp, out, cached)) and cached <= inp:
        return ((inp-cached)*INPUT_RATE + cached*CACHE_RATE + out*OUTPUT_RATE)/1_000_000, usage
    return None, usage


def _response_object(body: dict, client_model: str) -> dict:
    choice = (body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    usage = body.get("usage") or {}
    return {
        "id": body.get("id", "resp_" + secrets.token_hex(12)), "object": "response",
        "created_at": body.get("created", int(time.time())), "status": "completed",
        "error": None, "incomplete_details": None,
        "model": client_model, "output": [{"id": "msg_" + secrets.token_hex(8),
            "type": "message", "status": "completed", "role": "assistant",
            "content": [{"type": "output_text", "text": content, "annotations": []}]}],
        "output_text": content,
        "usage": {"input_tokens": usage.get("prompt_tokens", usage.get("input_tokens", 0)),
                  "output_tokens": usage.get("completion_tokens", usage.get("output_tokens", 0)),
                  "total_tokens": usage.get("total_tokens", 0),
                  "input_tokens_details": {"cached_tokens": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)},
                  "output_tokens_details": {"reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)}}
    }


def _response_sse(response: dict) -> bytes:
    """Encode a completed OpenRouter chat result as Responses API SSE events."""
    output = response["output"][0]
    part = output["content"][0]
    text = part.get("text", "")
    item_id = output["id"]
    created = dict(response, status="in_progress", output=[], output_text="", usage=None)
    events = [
        {"type": "response.created", "sequence_number": 0, "response": created},
        {"type": "response.output_item.added", "sequence_number": 1, "output_index": 0,
         "item": {"id": item_id, "type": "message", "status": "in_progress", "role": "assistant", "content": []}},
        {"type": "response.content_part.added", "sequence_number": 2, "item_id": item_id,
         "output_index": 0, "content_index": 0,
         "part": {"type": "output_text", "text": "", "annotations": []}},
        {"type": "response.output_text.delta", "sequence_number": 3, "item_id": item_id,
         "output_index": 0, "content_index": 0, "delta": text, "logprobs": []},
        {"type": "response.output_text.done", "sequence_number": 4, "item_id": item_id,
         "output_index": 0, "content_index": 0, "text": text, "logprobs": []},
        {"type": "response.content_part.done", "sequence_number": 5, "item_id": item_id,
         "output_index": 0, "content_index": 0, "part": part},
        {"type": "response.output_item.done", "sequence_number": 6, "output_index": 0, "item": output},
        {"type": "response.completed", "sequence_number": 7, "response": response},
    ]
    return b"".join(
        ("event: " + event["type"] + "\ndata: " + json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n\n").encode()
        for event in events
    ) + b"data: [DONE]\n\n"


def start_relay(api_key: str, ledger: Ledger, *, worker_key: str, port: int,
                max_inflight: int = 60, requests_per_minute: int | None = None):
    if not api_key or not worker_key or api_key == worker_key:
        raise ValueError("Separate private upstream and local worker keys are required")
    client = httpx.Client(timeout=httpx.Timeout(7200, connect=30), trust_env=False)
    if type(max_inflight) is not int or max_inflight < 1:
        raise ValueError("max_inflight must be a positive integer")
    provider_slots = threading.BoundedSemaphore(max_inflight)
    request_pacer = RequestPacer(requests_per_minute) if requests_per_minute else None

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *_):
            pass
        def _send(self, status, body, content_type="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status); self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data))); self.send_header("Connection", "close")
            self.end_headers(); self.wfile.write(data)
        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer " + worker_key:
                return self._send(401, {"error": {"message": "relay authentication required"}})
            if self.path not in {"/v1/chat/completions", "/v1/responses"}:
                return self._send(403, {"error": {"message": "endpoint disabled"}})
            call_id = None; known_cost = None; reported_provider = None; usage = None
            original = None
            relay_error = None
            slot_acquired = False
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 32_000_000:
                    return self._send(400, {"error": {"message": "invalid request size"}})
                original = json.loads(self.rfile.read(length))
                client_model = str(original.get("model") or "glm-5.3-flash").rsplit("/", 1)[-1]
                client_stream = original.get("stream") is True
                payload = _chat_payload(self.path, original)
                provider_slots.acquire()
                slot_acquired = True
                if request_pacer is not None:
                    request_pacer.wait_turn()
                call_id, _ = ledger.admit(self.path, payload)
                if payload.get("stream"):
                    with client.stream("POST", BASE_URL + "/chat/completions",
                        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json",
                                 "HTTP-Referer": "https://rubric-gen.local", "X-Title": "Rubric Gen GLM experiment"},
                        json=payload) as response:
                        if response.status_code != 200:
                            self._send(response.status_code, {"error": {"message": "Upstream request failed"}})
                            return
                        self.send_response(200); self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Cache-Control", "no-cache"); self.send_header("Connection", "close"); self.end_headers()
                        self.close_connection = True
                        provider_names = set()
                        for line in response.iter_lines():
                            if not line:
                                self.wfile.write(b"\n"); self.wfile.flush(); continue
                            if not line.startswith("data: "):
                                continue
                            try:
                                event = json.loads(line[6:])
                                if event.get("provider"): provider_names.add(str(event["provider"]).lower())
                                if event.get("usage"):
                                    known_cost, usage = _actual_usage(event["usage"])
                                if event.get("model"):
                                    event["model"] = client_model
                                line = "data: " + json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                            except Exception:
                                pass
                            self.wfile.write((line+"\n").encode()); self.wfile.flush()
                        reported_provider = ",".join(sorted(provider_names)) or None
                else:
                    response = client.post(BASE_URL + "/chat/completions",
                        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json",
                                 "HTTP-Referer": "https://rubric-gen.local", "X-Title": "Rubric Gen GLM experiment"},
                        json=payload)
                    if not response.is_success:
                        return self._send(response.status_code, {"error": {"message": "Upstream request failed"}})
                    value = response.json()
                    selected_provider = value.get("provider")
                    reported_provider = (str(selected_provider).lower()
                                         if selected_provider else None)
                    known_cost, usage = _actual_usage(value.get("usage"))
                    if known_cost is None:
                        raise RuntimeError("OpenRouter did not report billable usage")
                    if self.path == "/v1/responses":
                        result = _response_object(value, client_model)
                        if client_stream:
                            return self._send(200, _response_sse(result), "text/event-stream")
                    else:
                        value["model"] = client_model
                        result = value
                    return self._send(200, result)
            except Exception as exc:
                detail = str(exc).replace(api_key, "[redacted]").replace(worker_key, "[redacted]")
                relay_error = f"{type(exc).__name__}: {detail[:400]}"
                limits = {key: (type(original.get(key)).__name__, repr(original.get(key))[:40])
                          for key in ("max_tokens", "max_completion_tokens", "max_output_tokens")
                          if isinstance(original, dict) and key in original}
                print(f"relay_error endpoint={self.path} call_id={call_id or 'unadmitted'} {relay_error}",
                      f" token_limits={limits}", file=sys.stderr, flush=True)
                try: self._send(502, {"error": {"message": f"metered relay failed: {type(exc).__name__}"}})
                except OSError: pass
            finally:
                if call_id:
                    ledger.finish(call_id, actual=known_cost, provider=reported_provider,
                                  usage=usage, error=relay_error or (None if known_cost is not None else "usage unknown"))
                if slot_acquired:
                    provider_slots.release()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    from . import keepalive
    keepalive.install(server, sys.modules[__name__])
    server.daemon_threads = False
    server.client = client
    thread = threading.Thread(target=server.serve_forever, daemon=True, name="glm-metered-relay")
    thread.start()
    return server
