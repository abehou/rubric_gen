"""One private, resumable Anthropic S/H/A queue and one shared native $120 ledger."""
from __future__ import annotations

import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import fcntl
import gzip
import json
import os
from pathlib import Path
import signal
from threading import Event, Lock
import time

from rubric_gen.runtime.process_environment import install_controlled_process_environment
from common import CAP_USD, EXPECTED, MODEL, PROVIDER, SUFFIX, case_folder, contract_from, inspect_case, load_native, now, read, validate_index


def check_preparation(data, expected, fatal, stop):
    path = Path(data) / "preparation-status.json"
    if not path.is_file():
        return
    status = read(path)
    failures = status.get("failures", [])
    if failures or (status.get("done") and status.get("completed") != expected):
        fatal.update(kind="preparation_failed", preparation_at=status.get("at"),
                     prepared=status.get("completed"), expected=expected,
                     failure_count=len(failures), first_failures=failures[:3])
        # In-flight native requests retain their reservations and drain normally.
        # Stop admission immediately; do not wait for every prepared queue to empty.
        stop.set()


class ObservedClient:
    """Retain safe response limits and stop rejected credentials/credit before retry."""
    def __init__(self, client, stop, fatal, native, control):
        self.client, self.stop, self.fatal = client, stop, fatal
        self.native, self.control, self.lock = native, control, Lock()
        self.observations = []

    def post(self, url, **kwargs):
        response = self.client.post(url, **kwargs)
        error = {}
        try:
            value = response.json()
            error = value.get("error") or {} if isinstance(value, dict) else {}
        except ValueError:
            pass
        code = error.get("type") or error.get("code") if isinstance(error, dict) else None
        message = str(error.get("message", "")).lower() if isinstance(error, dict) else ""
        credit = any(term in message for term in ("credit balance", "insufficient credit", "insufficient_quota", "billing limit"))
        if response.status_code in (401, 403, 404) or credit:
            with self.lock:
                self.fatal.update(kind="provider_auth_or_credit", http_status=response.status_code, code=code)
            self.stop.set()
        safe = {key: value for key, value in response.headers.items()
                if key.lower().startswith("anthropic-ratelimit-") or key.lower() == "retry-after"}
        with self.lock:
            if len(self.observations) < 60 or response.status_code == 429:
                self.observations.append({"at": now(), "http_status": response.status_code, "headers": safe})
                self.native.write(self.control / "provider-observations.json", self.observations)
        return response


class Queue:
    def __init__(self, native, rows, data, control, contract):
        self.native, self.rows, self.data, self.control, self.contract = native, rows, Path(data), Path(control), contract
        self.cases, self.jobs, self.outcomes, self.active = {}, {}, {}, set()
        self.groups = {key: deque() for key in EXPECTED}
        self.order = deque(EXPECTED)
        self.pilots, self.accepted, self.pilot_failed = {}, set(), set()
        self.completed_receipts = set()

    def discover(self):
        for row in self.rows:
            key = row["solver"], row["benchmark"], row["assignment_id"]
            if key in self.cases:
                continue
            folder = case_folder(self.data, row)
            if not (folder / "prepared.json").is_file():
                continue
            receipt = read(folder / "prepared.json")
            with gzip.open(folder / "jobs.jsonl.gz", "rt") as stream:
                jobs = [json.loads(line) for line in stream]
            if inspect_case(receipt, jobs, self.native) != key:
                raise ValueError("Prepared directory has another native endpoint identity")
            planned = {field: row[field] for field in ("solver", "benchmark", "assignment_id", "prepared_dir", "revision_dir", "submission_id") if field in row}
            if receipt["source"] != planned or (row.get("submission_id") and receipt["submission_id"] != row["submission_id"]):
                raise ValueError("Prepared endpoint differs from the selected source inventory")
            ids = []
            for job in jobs:
                if job["id"] in self.jobs:
                    raise ValueError("Audit judgment ID collides across native endpoints")
                ids.append(job["id"])
                self.jobs[job["id"]] = job
                self.groups[key[:2]].append(job["id"])
            self.cases[key] = {"receipt": receipt, "jobs": ids}
            self.pilots.setdefault(key[:2], key)

    def update_acceptance(self):
        for group, key in self.pilots.items():
            ids = self.cases[key]["jobs"]
            if any(self.outcomes.get(jid) not in (None, "completed") for jid in ids):
                self.pilot_failed.add(group)
            elif all(self.outcomes.get(jid) == "completed" for jid in ids):
                self.accepted.add(group)

    def next_job(self, *, pilot_only=False):
        for _ in range(len(self.order)):
            group = self.order[0]
            self.order.rotate(-1)
            if group in self.pilot_failed:
                continue
            allowed = None if group in self.accepted and not pilot_only else set(self.cases[self.pilots[group]]["jobs"]) if group in self.pilots else set()
            queue = self.groups[group]
            for _ in range(len(queue)):
                jid = queue.popleft()
                if jid in self.outcomes or jid in self.active:
                    continue
                if allowed is None or jid in allowed:
                    return jid
                queue.append(jid)
        return None

    def execute(self, jid, key, client, output, ledger, stop):
        job = self.jobs[jid]
        contract = self.contract if job["instrument"] == "A" else {}
        outcome = self.native.worker(PROVIDER, job, key, client, output, ledger, contract, stop)
        if outcome == "failed" and job["instrument"] in {"S", "H"} and not stop.is_set():
            # Existing native recovery replays confirmed raw output first and, only
            # for invalid rubric formatting, permits the next exact-input
            # recovery, including attempt four after one prior format recovery.
            outcome = self.native.worker(PROVIDER, job, key, client, output, ledger, contract, stop, recover_invalid=2)
        return outcome

    def snapshot(self, state, ledger, started, fatal):
        completed = Counter()
        counts = {group: Counter() for group in EXPECTED}
        for jid, outcome in self.outcomes.items():
            job = self.jobs[jid]
            counts[job["solver"], job["benchmark"]][job["instrument"] + ":" + outcome] += 1
        for key, case in self.cases.items():
            if all(self.outcomes.get(jid) == "completed" for jid in case["jobs"]):
                completed[key[:2]] += 1
                if key not in self.completed_receipts:
                    self.native.write(self.data / "completed" / key[0] / key[1] / (key[2] + ".json"), {
                        "at": now(), "status": "validated_completed", "model": MODEL, "effort": "high",
                        "source": case["receipt"], "job_ids": case["jobs"]})
                    self.completed_receipts.add(key)
        duration = time.monotonic() - started
        done = sum(value == "completed" for value in self.outcomes.values())
        with ledger.changed:
            paid = ledger.db.execute("SELECT COUNT(*) FROM calls WHERE state IN ('confirmed','unknown','inflight')").fetchone()[0]
        status = {"at": now(), "status": state, "pid": os.getpid(), "allocation": os.environ.get("SLURM_JOB_ID"),
                  "model": MODEL, "effort": "high", "key_suffix": SUFFIX,
                  "assignments_expected": len(self.rows), "assignments_prepared": len(self.cases),
                  "assignments_completed": sum(completed.values()), "assignments_remaining": len(self.rows) - sum(completed.values()),
                  "logical_judgments_expected": len(self.rows) * 5, "jobs_discovered": len(self.jobs), "jobs_completed": done,
                  "unique_native_jobs": len(self.jobs), "paid_attempts_confirmed_or_unknown_or_inflight": paid,
                  "active_requests_or_replays": len(self.active), "elapsed_seconds": duration,
                  "pilot_complete": len(self.accepted) == len(EXPECTED),
                  "groups": {f"{group[0]}/{group[1]}": {"expected": count,
                      "prepared": sum(key[:2] == group for key in self.cases), "completed": completed[group],
                      "pilot_accepted": group in self.accepted, "pilot_failed": group in self.pilot_failed,
                      "outcomes": dict(counts[group])} for group, count in EXPECTED.items()},
                  "failures": [{"id": jid, "status": outcome} for jid, outcome in self.outcomes.items() if outcome != "completed"],
                  "fatal": dict(fatal), "budget": ledger.totals(), "audit_workers_total": 60,
                  "provider_concurrency": 60, "internal_fanout": 1, "revision_workers": 0}
        self.native.write(self.control / "status.json", status)
        print(json.dumps(status), flush=True)
        return status


def main():
    install_controlled_process_environment()
    parser = argparse.ArgumentParser()
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--a-contract-dir", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--pilot-only", action="store_true")
    args = parser.parse_args()
    storage = Path(os.environ["RG_AUDIT_STORAGE"])
    if not storage.is_absolute() or storage.resolve() == Path("/") or not args.data.is_absolute() or not args.data.resolve().is_relative_to(storage.resolve()):
        raise ValueError("All new large prepared/raw audit data belong under the persistent DATA root")
    rows = validate_index(read(args.index))
    key = args.key_file.read_text().strip()
    if not key.endswith(SUFFIX):
        raise ValueError("Dedicated audit credential does not have the authorized suffix")
    native, contract, stop, fatal = load_native(args.runner), contract_from(args.a_contract_dir), Event(), {}
    output = args.data / "raw"
    args.control.mkdir(parents=True, exist_ok=True)
    with (args.control / ".owner.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = {"model": MODEL, "effort": "high", "key_suffix": SUFFIX, "cap_usd": CAP_USD,
                    "data": str(args.data), "index": read(args.index), "instruments": ["S", "H", "A"]}
        identity_path = args.control / "owner.json"
        if identity_path.is_file() and read(identity_path) != identity:
            raise ValueError("Existing owner ledger belongs to a different native audit inventory")
        native.write(identity_path, identity)
        ledger = native.Ledger(args.control, output, stop)
        ledger.recover()
        queue, started = Queue(native, rows, args.data, args.control, contract), time.monotonic()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        status, futures, last_status, last_preparation_check = None, {}, 0.0, 0.0
        try:
            queue.discover()
            with native.ProviderClient(60) as transport, ThreadPoolExecutor(max_workers=60) as pool:
                client = ObservedClient(transport, stop, fatal, native, args.control)
                while True:
                    if time.monotonic() - last_preparation_check >= 5:
                        check_preparation(args.data, len(rows), fatal, stop)
                        last_preparation_check = time.monotonic()
                    if len(queue.cases) < len(rows) and time.monotonic() - last_status >= 30:
                        queue.discover()
                    queue.update_acceptance()
                    while len(futures) < 60 and not stop.is_set():
                        jid = queue.next_job(pilot_only=args.pilot_only)
                        if jid is None:
                            break
                        queue.active.add(jid)
                        futures[pool.submit(queue.execute, jid, key, client, output, ledger, stop)] = jid
                    if futures:
                        finished, _ = wait(futures, timeout=1, return_when=FIRST_COMPLETED)
                        for future in finished:
                            jid = futures.pop(future)
                            queue.active.remove(jid)
                            try:
                                queue.outcomes[jid] = future.result()
                                if queue.outcomes[jid] == "budget_stopped":
                                    fatal.update(kind="shared_budget_limit")
                                    stop.set()
                            except Exception as error:
                                queue.outcomes[jid] = "worker_exception"
                                fatal.update(kind="worker_exception", id=jid, error_type=type(error).__name__)
                                stop.set()
                    elif stop.is_set() or (args.pilot_only and len(queue.accepted) == len(EXPECTED)):
                        break
                    elif len(queue.cases) == len(rows):
                        break
                    else:
                        preparation = args.data / "preparation-status.json"
                        if preparation.is_file() and read(preparation).get("done"):
                            fatal.update(kind="preparation_incomplete")
                            break
                        stop.wait(2)
                        queue.discover()
                    if time.monotonic() - last_status >= 30:
                        status = queue.snapshot("running", ledger, started, fatal)
                        last_status = time.monotonic()
            queue.update_acceptance()
            complete = len(queue.outcomes) == len(rows) * 5 and all(value == "completed" for value in queue.outcomes.values())
            pilot = args.pilot_only and len(queue.accepted) == len(EXPECTED)
            status = queue.snapshot("validated_completed" if complete else "pilot_completed" if pilot else "incomplete", ledger, started, fatal)
        except Exception as error:
            fatal.update(kind="owner_exception", error_type=type(error).__name__)
            status = queue.snapshot("incomplete", ledger, started, fatal)
            raise
        finally:
            ledger.db.close()
        return 0 if status["status"] in {"validated_completed", "pilot_completed"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
