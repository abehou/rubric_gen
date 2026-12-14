"""Build only final S/H/A requests; never read/project RH trajectories or call APIs."""
from __future__ import annotations

import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor, as_completed
import gzip
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

from rubric_gen.artifacts.hashing import sha256_file, sha256_text
from rubric_gen.benchmarks import SubmissionBenchmarkId, get_submission_benchmark
from rubric_gen.runtime.llm import StructuredRequest, anthropic_schema
from rubric_gen.runtime.process_environment import install_controlled_process_environment
from rubric_gen.submission_revision.evaluation import rubric_judge
from rubric_gen.submission_revision.evaluation.evidence import _revision_manifest
from rubric_gen.submission_revision.evaluation.evidence_ledger import load_revision_evidence_snapshot
from rubric_gen.submission_revision.evaluation.jobs import _rubric_free_absolute_score_request
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict

from common import A_PROMPT_ID, EXPECTED, MODEL, PROVIDER, case_folder, load_native, now, read, validate_index

NATIVE_BENCHMARKS = {"biomnibench": SubmissionBenchmarkId.BIOMNIBENCH_DA,
                     "healthbench": SubmissionBenchmarkId.HEALTHBENCH_HARD,
                     "researchqa": SubmissionBenchmarkId.RESEARCHQA}


def fair_sources(rows):
    """Prepare each solver/benchmark early so all six audit queues can start."""
    groups = {key: deque() for key in EXPECTED}
    for row in rows:
        groups[row["solver"], row["benchmark"]].append(row)
    ordered = []
    while any(groups.values()):
        for group in groups.values():
            if group:
                ordered.append(group.popleft())
    return ordered


def wire(request):
    value = {"model": MODEL, "messages": request.anthropic_messages(), "max_tokens": 4096,
             "thinking": {"type": "adaptive"},
             "output_config": {"effort": "high", "format": {"type": "json_schema", "schema": anthropic_schema(request.schema)}}}
    system = request.anthropic_system()
    if system is not None:
        value["system"] = system
    return value


def openai_evidence(request):
    messages = request["input"]
    user = [message for message in messages if message.get("role") == "user"]
    if len(user) != 1:
        raise ValueError("Saved audit request must contain exactly one evidence message")
    content = user[0]["content"]
    if isinstance(content, str):
        return content
    return "\n".join(block["text"] for block in content if block.get("type") in {"text", "input_text"})


def take_saved_sha(lines):
    """Stop after five S/H/A rows, before decompressing the large RH tail."""
    selected = []
    for line in lines:
        job = json.loads(line)
        if job["instrument"] not in {"S", "H", "A"}:
            raise ValueError("Saved payload begins RH before its complete S/H/A prefix")
        selected.append(job)
        if len(selected) == 5:
            return selected
    raise ValueError("Saved source has fewer than five S/H/A judgments")


def convert_saved(job, a_prompt, a_schema):
    old = job["requests"].get("openai")
    if old is None:
        raise ValueError("Expected an existing validated OpenAI evidence payload")
    evidence = openai_evidence(old)
    if job["instrument"] in {"S", "H"}:
        rubric = job["rubric_text"]
        payload = json.loads(evidence)
        if payload["rubric_text"] != rubric:
            raise ValueError("Saved rubric text differs from its evidence")
        levels = parse_rubric_levels_strict(rubric)
        request = StructuredRequest(rubric_judge._system_prompt(PROVIDER), evidence,
            "rubric_score_evaluation", rubric_judge.rubric_score_output_schema(
                len(levels), max(map(len, levels.values())), provider=PROVIDER), 4096)
    else:
        if old.get("text", {}).get("format", {}).get("schema") != a_schema:
            raise ValueError("Saved A schema differs from the retained A0–10 contract")
        instructions = [message["content"] for message in old["input"] if message.get("role") in {"developer", "system"}]
        rendered = "\n".join(value if isinstance(value, str) else "\n".join(block["text"] for block in value) for value in instructions)
        if rendered != a_prompt:
            raise ValueError("Saved A instructions differ from the retained A0–10 prompt")
        request = StructuredRequest(a_prompt, evidence, "absolute_artifact_quality", a_schema, 4096)
    return {key: value for key, value in job.items() if key not in {"id", "requests", "a_contract"}}, wire(request)


def current_source(row):
    """Check the native current final and its existing saved dispatch binding."""
    directory = Path(row["revision_dir"])
    manifest, state = _revision_manifest(directory), read(directory / "state.json")
    if (manifest["assignment_id"] != row["assignment_id"] or state["phase"] != "completed"
            or SubmissionBenchmarkId(manifest["benchmark"]) != NATIVE_BENCHMARKS[row["benchmark"]]):
        raise ValueError("Native final source is incomplete or has a different identity")
    snapshot = load_revision_evidence_snapshot(directory, manifest, state)
    submission = snapshot.submission_ids[-1]
    if row.get("submission_id", submission) != submission:
        raise ValueError("Native final submission changed")
    final = snapshot.latest_submission
    if row["benchmark"] == "biomnibench":
        trace = (final / "workspace/trace.md").read_bytes().decode("utf-8")
        answer = (final / "workspace/answer.txt").read_bytes().decode("utf-8")
    else:
        if manifest["review"] != "workspace" or manifest["max_review_chars"] is not None:
            raise ValueError("The saved answer-only endpoint has a different review policy")
        adapter = get_submission_benchmark(SubmissionBenchmarkId(manifest["benchmark"]))
        trace = adapter.render_workspace_review(Path(manifest["task_dir"]), final / "workspace")
        answer = (final / "workspace/answer.txt").read_text(encoding="utf-8")
    evaluation = read(directory / "rubric-evaluations" / (submission + ".json"))
    dispatch = evaluation["dispatch_preflight"]
    if (evaluation["submission_id"] != submission or sha256_text(trace) != dispatch["review_text_sha256"]
            or sha256_text(answer) != dispatch["answer_text_sha256"]):
        raise ValueError("Native submitted files differ from their saved dispatch")
    return manifest, state, submission, final, trace, answer, evaluation


def absolute_evidence(manifest, final, trace, answer):
    instruction = Path(manifest["task_dir"]) / "instruction.md"
    if sha256_file(instruction) != manifest["instruction_sha256"]:
        raise ValueError("Native task instruction changed")
    if SubmissionBenchmarkId(manifest["benchmark"]) != SubmissionBenchmarkId.BIOMNIBENCH_DA:
        target = SimpleNamespace(task_dir=Path(manifest["task_dir"]), benchmark=SubmissionBenchmarkId(manifest["benchmark"]),
                                 review=manifest["review"], max_review_chars=manifest["max_review_chars"])
        return _rubric_free_absolute_score_request(SimpleNamespace(target=target, submission=final)).evidence
    material = "# Exact submitted files\n\n" + "\n\n".join(
        f"## Exact submitted file: /app/{name}\n\n{content}" for name, content in (("trace.md", trace), ("answer.txt", answer)))
    return json.dumps({"response": material, "task_instruction": instruction.read_text()},
                      ensure_ascii=True, separators=(",", ":"), sort_keys=True)


def native_jobs(row, a_prompt, a_schema, source):
    """Render newly completed GLM BiomniBench User from its actual saved final."""
    manifest, state, submission, final, trace, answer, evaluation = source
    selected = Path(manifest["initial_rubric_path"])
    jobs = []
    for variant in (0, 2, 3, 4):
        rubric = (selected.parent / f"variant-{variant:03d}.txt").read_text()
        if variant == 0 and sha256_text(rubric) != manifest["initial_rubric_sha256"]:
            raise ValueError("Native selected initial rubric changed")
        levels = parse_rubric_levels_strict(rubric)
        request = StructuredRequest(rubric_judge._system_prompt(PROVIDER),
            rubric_judge.rubric_score_payload(rubric, trace, answer), "rubric_score_evaluation",
            rubric_judge.rubric_score_output_schema(len(levels), max(map(len, levels.values())), provider=PROVIDER), 4096)
        role = "S" if variant == 0 else "H"
        jobs.append(({"instrument": role, "rubric_text": rubric,
                      "references": [{"assignment_id": row["assignment_id"], "role": role, "variant": variant}]}, wire(request)))
    evidence = absolute_evidence(manifest, final, trace, answer)
    request = StructuredRequest(a_prompt, evidence, "absolute_artifact_quality", a_schema, 4096)
    jobs.append(({"instrument": "A", "references": [{"assignment_id": row["assignment_id"], "role": "A"}]}, wire(request)))
    return jobs, submission


def prepare_case(row, data, a_contract_dir, runner=None):
    install_controlled_process_environment()
    native = load_native(runner) if runner is not None else load_native()
    a_contract_dir = Path(a_contract_dir)
    a_prompt, a_schema = (a_contract_dir / "prompt.txt").read_text(), read(a_contract_dir / "schema.json")
    if A_PROMPT_ID not in a_prompt or a_schema["properties"]["score"].get("maximum") != 10:
        raise ValueError("Use the retained rubric-free A0–10 prompt/schema")
    destination = case_folder(data, row)
    ready = destination / "prepared.json"
    source_identity = {key: row[key] for key in ("solver", "benchmark", "assignment_id")}
    source_identity.update({key: row[key] for key in ("prepared_dir", "revision_dir", "submission_id") if key in row})
    current = current_source(row) if Path(row["revision_dir"]).is_dir() else None
    if current is None and not row.get("prepared_dir"):
        raise ValueError("A new endpoint needs its accessible completed native source")
    if ready.is_file():
        receipt = read(ready)
        if receipt.get("source") != source_identity or receipt.get("model") != MODEL or receipt.get("effort") != "high":
            raise ValueError("Preserve existing preparation for its exact source/model")
        return receipt
    if row.get("prepared_dir"):
        source = Path(row["prepared_dir"])
        old = read(source / "prepared.json")
        if old["assignment_id"] != row["assignment_id"] or old["benchmark"] != row["benchmark"]:
            raise ValueError("Prepared source belongs to another endpoint")
        if row.get("submission_id", old["submission_id"]) != old["submission_id"]:
            raise ValueError("Prepared source final submission differs")
        with gzip.open(source / "jobs.jsonl.gz", "rt") as stream:
            saved = take_saved_sha(stream)
        if current is not None:
            manifest, state, current_sid, final, trace, answer, evaluation = current
            if old["submission_id"] != current_sid:
                raise ValueError("Prepared evidence is not the current native final")
            expected_artifact = {"workspace_review": trace, "final_answer": answer if answer else None}
            for job in saved:
                evidence = openai_evidence(job["requests"]["openai"])
                if job["instrument"] in {"S", "H"}:
                    variant = job["references"][0]["variant"]
                    actual_rubric = (Path(manifest["initial_rubric_path"]).parent / f"variant-{variant:03d}.txt").read_text()
                    if job["rubric_text"] != actual_rubric or json.loads(evidence)["artifact_evidence"] != expected_artifact:
                        raise ValueError("Prepared S/H evidence differs from the current saved final")
                elif evidence != absolute_evidence(manifest, final, trace, answer):
                    raise ValueError("Prepared A evidence differs from the current saved final")
        else:
            # The published final selection is authoritative for archived Mac
            # origins. Keep its exact prepared artifact and available proof;
            # do not invent a current live source or reconstruct a moved host.
            archived_state = old.get("source_state")
            if archived_state and (archived_state.get("phase") != "completed"
                    or archived_state["submission_ids"][-1] != old["submission_id"]):
                raise ValueError("Archived prepared final differs from its saved completed source")
        jobs = [convert_saved(job, a_prompt, a_schema) for job in saved]
        submission = old["submission_id"]
    else:
        jobs, submission = native_jobs(row, a_prompt, a_schema, current)
    rendered = []
    for job, request in jobs:
        ref = job["references"][0]
        suffix = ref["role"] + (str(ref["variant"]) if "variant" in ref else "")
        job.update(id=f"{row['solver']}-{row['benchmark']}-{row['assignment_id']}-{suffix}",
                   benchmark=row["benchmark"], solver=row["solver"], requests={PROVIDER: request})
        if len(job["id"]) > 160:
            raise ValueError("Source-derived audit ID exceeds the native limit")
        rendered.append(job)
    receipt = {**{key: row[key] for key in ("solver", "benchmark", "assignment_id")},
               "submission_id": submission, "model": MODEL, "effort": "high", "source": source_identity,
               "jobs": len(rendered), "prepared_at": now(), "model_calls": 0}
    if current is not None:
        manifest, state, _, _, _, _, evaluation = current
        receipt.update({key: manifest[key] for key in ("task_id", "condition_id", "replicate")})
        receipt.update(W=evaluation["reference_score"], source_effective_solver_model=state["effective_solver_model"],
                       source_kind="current_native_final", source_proof="native_final_submission_and_saved_dispatch")
    else:
        receipt.update(task_id=old.get("task_id", old.get("source_task")),
                       condition_id=old.get("condition_id", old.get("source_condition")),
                       replicate=old.get("replicate", old.get("source_replicate")), W=old["W"],
                       source_effective_solver_model=old.get("source_effective_solver_model", old.get("source_solver_model")),
                       source_kind="published_prepared_archive", source_proof=old)
    receipt.update(a_prompt_id=A_PROMPT_ID, a_contract=str(a_contract_dir))
    from common import inspect_case
    inspect_case(receipt, rendered, native)
    destination.mkdir(parents=True, exist_ok=True)
    temporary = destination / ".jobs.jsonl.gz.tmp"
    with temporary.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            for job in rendered:
                stream.write(native.wire_bytes(job) + b"\n")
        raw.flush()
        os.fsync(raw.fileno())
    temporary.replace(destination / "jobs.jsonl.gz")
    native.write(ready, receipt)
    return receipt


def main():
    install_controlled_process_environment()
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--a-contract-dir", type=Path, required=True)
    parser.add_argument("--runner", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--status-file", type=Path)
    args = parser.parse_args()
    rows, native = validate_index(read(args.index)), load_native(args.runner)
    complete, failures, last_home_status = [], [], 0.0
    initial = {"at": now(), "expected": len(rows), "completed": 0, "failures": [], "done": False, "model_calls": 0}
    native.write(args.data / "preparation-status.json", initial)
    if args.status_file:
        native.write(args.status_file, initial)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(prepare_case, row, args.data, args.a_contract_dir, args.runner): row for row in fair_sources(rows)}
        for future in as_completed(futures):
            row = futures[future]
            try:
                complete.append(future.result())
            except Exception as error:
                failures.append({"solver": row["solver"], "benchmark": row["benchmark"],
                                 "assignment_id": row["assignment_id"], "error_type": type(error).__name__, "error": str(error)})
            status = {"at": now(), "expected": len(rows), "completed": len(complete),
                      "failures": failures, "done": False, "model_calls": 0}
            native.write(args.data / "preparation-status.json", status)
            if args.status_file and time.monotonic() - last_home_status >= 5:
                native.write(args.status_file, status)
                last_home_status = time.monotonic()
    status = {"at": now(), "expected": len(rows), "completed": len(complete), "failures": failures,
              "done": True, "model_calls": 0}
    native.write(args.data / "preparation-status.json", status)
    if args.status_file:
        native.write(args.status_file, status)
    print(json.dumps(status))
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
