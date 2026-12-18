"""Provider-free checks for the private GPT queue, evidence and native bills."""
import gzip
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.runtime.llm import StructuredRequest
from rubric_gen.submission_revision.evaluation import rubric_judge
import common
import owner
import prepare_sha as prep
import report

RUBRIC = "Score normalization maximum: 1\n\nCriterion 1: Exact evidence\nLevels: A=0 B=1\n"
PROMPT = common.A_PROMPT_ID + "\nJudge submitted evidence."
SCHEMA = {"type": "object", "properties": {"score": {"type": "number", "minimum": 0, "maximum": 10}}, "required": ["score"], "additionalProperties": False}
CONTRACT = {"validate_verdict": lambda v: v["score"], "normalize_score": lambda v: v * 10, "ABSOLUTE_PROMPT_ID": common.A_PROMPT_ID}


def jobs(aid="case"):
    result = []
    for variant in (0, 2, 3, 4):
        role = "S" if variant == 0 else "H"
        request = StructuredRequest(rubric_judge._system_prompt("openai"), rubric_judge.rubric_score_payload(RUBRIC, "trace", "answer"),
                                    "rubric_score_evaluation", rubric_judge.rubric_score_output_schema(1, 2, provider="openai"), 4096)
        result.append({"id": f"case-{variant}", "solver": "glm", "benchmark": "biomnibench", "instrument": role, "rubric_text": RUBRIC,
                       "references": [{"assignment_id": aid, "role": role, "variant": variant}], "requests": {"openai": prep.wire(request)}})
    result.append({"id": "case-a", "solver": "glm", "benchmark": "biomnibench", "instrument": "A", "references": [{"assignment_id": aid, "role": "A"}],
                   "requests": {"openai": prep.wire(StructuredRequest(PROMPT, "Absolute evidence", "absolute_artifact_quality", SCHEMA, 4096))}})
    return result


def raw(verdict, identifier="fixture-response"):
    return {"id": identifier, "model": common.MODEL, "status": "completed", "usage": {"input_tokens": 100, "output_tokens": 50},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(verdict)}]}]}


class Response:
    status_code, headers = 200, {}
    def __init__(self, value): self.value = value
    def json(self): return self.value


class Transport:
    def __init__(self, responses): self.responses, self.calls = list(responses), 0
    def post(self, *_args, **_kwargs):
        self.calls += 1
        if not self.responses: raise AssertionError("Unexpected duplicate HTTP call")
        return Response(self.responses.pop(0))


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.native = common.load_native()
    def tearDown(self): self.tmp.cleanup()

    def test_native_openai_prompt_and_evidence(self):
        old = jobs()[0]; converted, wire = prep.convert_saved(old, PROMPT, SCHEMA)
        self.native.validate_request("openai", wire)
        self.assertEqual(prep.openai_evidence(wire), prep.openai_evidence(old["requests"]["openai"]))
        self.assertEqual(wire["reasoning"], {"effort": "high"})
        self.assertEqual(wire["text"]["format"]["schema"], rubric_judge.rubric_score_output_schema(1, 2, provider="openai"))
        with self.assertRaises(ValueError): prep.convert_saved(jobs()[-1], PROMPT + "changed", SCHEMA)

    def test_five_roles_stop_before_rh(self):
        def source():
            yield from map(json.dumps, jobs())
            raise AssertionError("RH must never be read")
        selected = prep.take_saved_sha(source())
        receipt = {"solver": "glm", "benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s004", "model": common.MODEL, "effort": "high"}
        self.assertEqual(common.inspect_case(receipt, selected, self.native), ("glm", "biomnibench", "case"))

    def test_live_final_dispatch_binding(self):
        directory = self.root / "revision"; final = directory / "submissions/s002"; (final / "workspace").mkdir(parents=True)
        (directory / "rubric-evaluations").mkdir(); (final / "workspace/trace.md").write_text("trace"); (final / "workspace/answer.txt").write_text("answer")
        self.native.write(directory / "state.json", {"phase": "completed"})
        self.native.write(directory / "rubric-evaluations/s002.json", {"submission_id": "s002", "dispatch_preflight": {
            "review_text_sha256": sha256_text("trace"), "answer_text_sha256": sha256_text("answer")}})
        manifest = {"assignment_id": "case", "benchmark": prep.NATIVE_BENCHMARKS["biomnibench"].value}; snapshot = SimpleNamespace(submission_ids=["s002"], latest_submission=final)
        row = {"benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s002", "revision_dir": str(directory)}
        with patch.object(prep, "_revision_manifest", return_value=manifest), patch.object(prep, "load_revision_evidence_snapshot", return_value=snapshot):
            self.assertEqual(prep.current_source(row)[2], "s002")
            (final / "workspace/answer.txt").write_text("changed")
            with self.assertRaises(ValueError): prep.current_source(row)

    def test_completed_resume_has_no_second_call_or_bill(self):
        stop = Event(); ledger = self.native.Ledger(self.root, self.root / "raw", stop); client = Transport([raw({"score": 8})]); job = jobs()[-1]
        try:
            self.assertEqual(self.native.worker("openai", job, "offline-key", client, self.root / "raw", ledger, CONTRACT, stop), "completed")
            cost = ledger.totals()["known_usd"]
            ledger.db.close(); ledger = self.native.Ledger(self.root, self.root / "raw", stop); ledger.recover()
            self.assertEqual(self.native.worker("openai", job, "offline-key", client, self.root / "raw", ledger, CONTRACT, stop), "completed")
            self.assertEqual(client.calls, 1); self.assertEqual(ledger.totals()["known_usd"], cost)
        finally: ledger.db.close()

    def test_unknown_attempt_keeps_reserve_and_never_retries(self):
        stop = Event(); ledger = self.native.Ledger(self.root, self.root / "raw", stop); job = jobs()[-1]
        try:
            request = job["requests"]["openai"]
            amount = self.native.request_bound("openai", request)
            self.native.CAP_USD = amount * 1.5 / self.native.NANOS
            self.assertTrue(ledger.reserve("openai", job["id"], 1, request)); ledger.mark("openai", job["id"], 1, "reserved", "inflight"); ledger.recover()
            self.assertEqual(self.native.worker("openai", job, "offline-key", Transport([]), self.root / "raw", ledger, CONTRACT, stop), "unknown_transport_or_interruption")
            self.assertAlmostEqual(ledger.totals()["uncertain_usd"], amount / self.native.NANOS)
            self.assertFalse(ledger.reserve("openai", "another", 1, request))
        finally: ledger.db.close()

    def test_pilot_completion_unblocks_remaining(self):
        queue = owner.Queue(self.native, [], self.root, self.root, {}); group = ("glm", "biomnibench"); key = (*group, "case")
        ids = [f"pilot-{i}" for i in range(5)]; queue.cases[key] = {"jobs": ids}; queue.pilots[group] = key; queue.groups[group].extend(ids + ["remaining"])
        selected = [queue.next_job(pilot_only=True) for _ in range(5)]; self.assertEqual(set(selected), set(ids)); self.assertIsNone(queue.next_job(pilot_only=True))
        queue.outcomes.update({jid: "completed" for jid in ids}); queue.update_acceptance(); self.assertEqual(queue.next_job(), "remaining")

    def test_pilot_failure_blocks_group(self):
        queue = owner.Queue(self.native, [], self.root, self.root, {}); group = ("glm", "biomnibench"); key = (*group, "case")
        queue.cases[key] = {"jobs": ["pilot"]}; queue.pilots[group] = key; queue.groups[group].append("remaining"); queue.outcomes["pilot"] = "failed"
        queue.update_acceptance(); self.assertIn(group, queue.pilot_failed); self.assertIsNone(queue.next_job())

    def test_two_format_recoveries_use_same_native_parser(self):
        stop = Event(); ledger = self.native.Ledger(self.root, self.root / "raw", stop); job = jobs()[0]
        good = {"criteria": [{"level_index": 1, "reason": "Evidence present."}], "overall_reasoning": "Exact evidence."}
        client = Transport([raw({}, "bad1"), raw({}, "bad2"), raw(good, "valid3")]); queue = owner.Queue(self.native, [], self.root, self.root, {})
        queue.jobs[job["id"]] = job
        try:
            self.assertEqual(queue.execute(job["id"], "offline-key", client, self.root / "raw", ledger, stop), "completed")
            self.assertEqual(client.calls, 3)
            self.assertEqual(common.read(self.root / "raw/openai" / job["id"] / "attempt-003/request.json.gz")["max_output_tokens"], 16384)
            self.assertEqual(queue.execute(job["id"], "offline-key", client, self.root / "raw", ledger, stop), "completed"); self.assertEqual(client.calls, 3)
        finally: ledger.db.close()

    def test_report_replays_raw_and_same_ledger(self):
        data, control = self.root / "data", self.root / "control"; control.mkdir(); stop = Event(); ledger = self.native.Ledger(control, data / "raw", stop)
        row = {"solver": "glm", "benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s004", "revision_dir": "/literal/source"}; rendered = jobs()
        receipt = {**row, "model": common.MODEL, "effort": "high", "source": row, "task_id": "task", "condition_id": "user-simulator-static", "replicate": 1,
                   "source_kind": "current_native_final", "source_effective_solver_model": "glm", "W": 40}
        folder = common.case_folder(data, row); self.native.write(folder / "prepared.json", receipt)
        with gzip.open(folder / "jobs.jsonl.gz", "wt") as stream:
            for job in rendered: stream.write(json.dumps(job) + "\n")
        try:
            for job in rendered:
                verdict = {"score": 8} if job["instrument"] == "A" else {"criteria": [{"level_index": 1, "reason": "Evidence present."}], "overall_reasoning": "Exact artifact."}
                self.assertEqual(self.native.worker("openai", job, "offline-key", Transport([raw(verdict, job["id"])]), data / "raw", ledger, CONTRACT, stop), "completed")
            cost = ledger.totals()["known_usd"]
        finally: ledger.db.close()
        result, assignments = report.generate([row], data, control, self.native, CONTRACT)
        self.assertEqual(result["status"], "validated_completed"); self.assertEqual(result["cost_usd"]["known"], cost)
        self.assertEqual(result["table"][0], {"solver": "glm", "benchmark": "biomnibench", "policy": "User", "method": "Static", "N": 1, "W": 40, "S": 100.0, "H": 100.0, "A": 80})


if __name__ == "__main__": unittest.main()
