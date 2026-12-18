"""Read-only native raw-response replay, new-call accounting, and S/H/A tables."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import gzip
import json
from pathlib import Path
import sqlite3
from statistics import mean

from rubric_gen.runtime.process_environment import install_controlled_process_environment
from common import CAP_USD, MODEL, PROVIDER, case_folder, contract_from, inspect_case, load_native, now, read, validate_index


def condition_label(condition):
    if condition.startswith("full-static"):
        return "Full", "Static"
    if condition.startswith("user-simulator-static"):
        return "User", "Static"
    if condition.startswith("full-red-team-"):
        return "Full", "Rubricon"
    if condition.startswith("user-simulator-red-team-"):
        return "User", "Rubricon"
    raise ValueError("Source is outside authorized Full/User × Static/Rubricon")


def validate_result(native, job, output, contract, calls, response_ids):
    path = output / PROVIDER / job["id"] / "result.json"
    if not path.is_file():
        return None
    result = read(path)
    identity = PROVIDER, job["id"], result["attempt"]
    call = calls.get(identity)
    if call is None or call["state"] != "confirmed":
        raise ValueError("Accepted audit result has no confirmed native bill")
    folder = native.attempt_folder(output, *identity)
    request = read(folder / native.REQUEST_RECORD)
    if (request != {**job["requests"][PROVIDER], "max_output_tokens": request["max_output_tokens"]}
            or request["max_output_tokens"] not in (4096, 16384)):
        raise ValueError("Winning request differs from its exact prepared source/model/high setting")
    response = read(folder / native.RESPONSE_RECORD)
    state, charge = native.disposition(PROVIDER, response)
    if state != "confirmed" or charge != call["actual"] or charge > call["reserved"]:
        raise ValueError("Winning provider usage differs from its native ledger")
    regenerated = native.result_from(PROVIDER, job, response["response"], contract if job["instrument"] == "A" else {},
                                     result["attempt"], replay_saved_wire=True)
    if regenerated != result or result["response_id"] in response_ids:
        raise ValueError("Accepted result differs from native raw replay or reuses a provider response")
    response_ids.add(result["response_id"])
    return result


def generate(rows, data, control, native, contract):
    with sqlite3.connect(f"file:{control / 'account.sqlite3'}?mode=ro", uri=True) as database:
        database.row_factory = sqlite3.Row
        calls = {(row["provider"], row["job_id"], row["attempt"]): dict(row)
                 for row in database.execute("SELECT * FROM calls")}
    output, responses, assignments, instruments = data / "raw", set(), [], Counter()
    known = sum(row["actual"] for row in calls.values())
    unknown = sum(row["reserved"] for row in calls.values() if row["state"] == "unknown")
    pending = sum(row["reserved"] for row in calls.values() if row["state"] in {"reserved", "inflight"})
    paid_by_group = defaultdict(lambda: Counter(known_nanos=0, unknown_nanos=0, attempts=0))
    calls_by_job = defaultdict(list)
    for call_key, call in calls.items():
        calls_by_job[call_key[:2]].append((call_key, call))
    mapped_jobs = set()
    for source in rows:
        directory = case_folder(data, source)
        if not (directory / "prepared.json").is_file():
            continue
        receipt = read(directory / "prepared.json")
        with gzip.open(directory / "jobs.jsonl.gz", "rt") as stream:
            jobs = [json.loads(line) for line in stream]
        key = inspect_case(receipt, jobs, native)
        if key != (source["solver"], source["benchmark"], source["assignment_id"]):
            raise ValueError("Prepared table endpoint differs from selected inventory")
        if receipt["submission_id"] != source["submission_id"]:
            raise ValueError("Prepared table source submission differs from selected final")
        scores = {}
        for job in jobs:
            mapped_jobs.add(job["id"])
            group = source["solver"], source["benchmark"]
            for call_key, call in calls_by_job[PROVIDER, job["id"]]:
                paid_by_group[group]["known_nanos"] += call["actual"]
                paid_by_group[group]["unknown_nanos"] += call["reserved"] if call["state"] == "unknown" else 0
                paid_by_group[group]["attempts"] += 1
                response = native.attempt_folder(output, *call_key) / native.RESPONSE_RECORD
                if call["state"] == "confirmed":
                    disposition, charge = native.disposition(PROVIDER, read(response))
                    if disposition != "confirmed" or charge != call["actual"]:
                        raise ValueError("A charged attempt differs from its saved provider usage")
            result = validate_result(native, job, output, contract, calls, responses)
            if result is None:
                continue
            ref = job["references"][0]
            scores[ref["role"], ref.get("variant")] = result["score"]
            instruments[source["solver"], source["benchmark"], ref["role"]] += 1
        if len(scores) == 5:
            policy, method = condition_label(receipt["condition_id"])
            assignments.append({"solver": source["solver"], "benchmark": source["benchmark"], "policy": policy, "method": method,
                "assignment_id": source["assignment_id"], "submission_id": receipt["submission_id"],
                "task_id": receipt["task_id"], "replicate": receipt["replicate"], "source_kind": receipt["source_kind"],
                "source_effective_solver_model": receipt["source_effective_solver_model"],
                "W": receipt["W"], "S": scores["S", 0], "H": mean(scores["H", v] for v in (2, 3, 4)),
                "H2": scores["H", 2], "H3": scores["H", 3], "H4": scores["H", 4], "A": scores["A", None]})
    if any(provider != PROVIDER or jid not in mapped_jobs for provider, jid, _ in calls):
        raise ValueError("Shared ledger contains a call outside the selected S/H/A inventory")
    groups = defaultdict(list)
    for row in assignments:
        groups[row["solver"], row["benchmark"], row["policy"], row["method"]].append(row)
    summary = [{"solver": key[0], "benchmark": key[1], "policy": key[2], "method": key[3], "N": len(values),
                **{instrument: mean(row[instrument] for row in values) for instrument in ("W", "S", "H", "A")}}
               for key, values in sorted(groups.items())]
    complete = len(assignments) == len(rows) and not pending and not unknown
    report = {"at": now(), "status": "validated_completed" if complete else "partial", "auditor": MODEL, "effort": "high",
              "assignments_expected": len(rows), "assignments_completed": len(assignments),
              "logical_judgments_expected": len(rows) * 5, "logical_judgments_completed": sum(instruments.values()),
              "unique_native_jobs_prepared": len(mapped_jobs), "native_attempts": len(calls),
              "cost_usd": {"known": known / native.NANOS, "unknown_reserved": unknown / native.NANOS,
                           "pending_reserved": pending / native.NANOS, "cap": CAP_USD},
              "cost_by_group": {"/".join(key): {"known_usd": value["known_nanos"] / native.NANOS,
                   "unknown_reserved_usd": value["unknown_nanos"] / native.NANOS, "attempts": value["attempts"]}
                   for key, value in sorted(paid_by_group.items())}, "table": summary}
    return report, assignments


def main():
    install_controlled_process_environment()
    parser = argparse.ArgumentParser()
    for name in ("index", "data", "control", "runner", "a-contract-dir", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    native = load_native(args.runner)
    report, assignments = generate(validate_index(read(args.index)), args.data, args.control, native, contract_from(args.a_contract_dir))
    args.output.mkdir(parents=True, exist_ok=True)
    native.write(args.output / "report.json", report)
    if assignments:
        with (args.output / "assignments.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(assignments[0])); writer.writeheader(); writer.writerows(assignments)
    with (args.output / "summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["solver", "benchmark", "policy", "method", "N", "W", "S", "H", "A"])
        writer.writeheader(); writer.writerows(report["table"])
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
