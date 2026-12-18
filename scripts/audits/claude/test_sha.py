"""Focused, provider-free checks for evidence reuse, native billing, and scheduling."""
import gzip
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rubric_gen.artifacts.hashing import sha256_file, sha256_text
from rubric_gen.runtime.llm import StructuredRequest
from rubric_gen.submission_revision.evaluation import rubric_judge
import common
import owner
import prepare_sha as prep
import report as reporting

RUBRIC = "Score normalization maximum: 1\n\nCriterion 1: Exact evidence\nLevels: A=0 B=1\n"
PROMPT = common.A_PROMPT_ID + "\nJudge submitted evidence."
SCHEMA = {"type": "object", "properties": {"score": {"type": "number", "minimum": 0, "maximum": 10}}, "required": ["score"], "additionalProperties": False}


def old_wire(evidence, *, absolute=False):
    return {"input": [{"role": "developer", "content": PROMPT if absolute else "Retained OpenAI rubric instructions"},
                      {"role": "user", "content": evidence}], "text": {"format": {"schema": SCHEMA}}}


def saved_jobs(aid="case", trace="trace", answer="answer"):
    rows = [{"instrument": "S" if v == 0 else "H", "rubric_text": RUBRIC,
             "references": [{"assignment_id": aid, "role": "S" if v == 0 else "H", "variant": v}],
             "requests": {"openai": old_wire(rubric_judge.rubric_score_payload(RUBRIC, trace, answer))}}
            for v in (0, 2, 3, 4)]
    rows.append({"instrument": "A", "references": [{"assignment_id": aid, "role": "A"}],
                 "requests": {"openai": old_wire("Exact archived absolute evidence", absolute=True)}})
    return rows


class Response:
    def __init__(self, status, value):
        self.status_code, self.value, self.headers = status, value, {"anthropic-ratelimit-requests-limit": "1000"}

    def json(self):
        return self.value


class Transport:
    def __init__(self, responses):
        self.responses, self.calls, self.requests = list(responses), 0, []

    def post(self, *_args, **_kwargs):
        self.calls += 1
        self.requests.append(json.loads(_kwargs["content"]))
        if not self.responses:
            raise AssertionError("A completed or unknown attempt must not make another HTTP call")
        return self.responses.pop(0)


class Checks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.native = common.load_native()

    def tearDown(self):
        self.temp.cleanup()

    def test_sha_prefix_stops_before_rh_and_preserves_evidence(self):
        jobs = saved_jobs()
        def stream():
            yield from map(json.dumps, jobs)
            raise AssertionError("Do not decompress/read the RH tail")
        selected = prep.take_saved_sha(stream())
        converted, request = prep.convert_saved(selected[0], PROMPT, SCHEMA)
        self.native.validate_request("anthropic", request)
        self.assertEqual(request["messages"][0]["content"], prep.openai_evidence(selected[0]["requests"]["openai"]))
        self.assertEqual(request["output_config"]["effort"], "high")
        self.assertIn("criteria_text", request["output_config"]["format"]["schema"]["properties"])
        with self.assertRaises(ValueError):
            prep.convert_saved(selected[-1], PROMPT + "changed", SCHEMA)

    def test_archived_source_preparation_preserves_native_roles_and_proof(self):
        source, contract = self.root / "published", self.root / "contract"
        source.mkdir(); contract.mkdir()
        (contract / "prompt.txt").write_text(PROMPT)
        (contract / "schema.json").write_text(json.dumps(SCHEMA))
        receipt = {"benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s004", "W": 42,
                   "task_id": "task", "condition_id": "full-static", "replicate": 1,
                   "source_effective_solver_model": "actual-saved-model"}
        (source / "prepared.json").write_text(json.dumps(receipt))
        with gzip.open(source / "jobs.jsonl.gz", "wt") as stream:
            for job in saved_jobs(): stream.write(json.dumps(job) + "\n")
            stream.write("This is the unread RH tail\n")
        row = {"solver": "glm", "benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s004",
               "revision_dir": "/unavailable/original/Mac/revision", "prepared_dir": str(source)}
        prepared = prep.prepare_case(row, self.root / "data", contract)
        self.assertEqual(prepared["source_kind"], "published_prepared_archive")
        self.assertEqual(prepared["W"], 42)
        self.assertEqual(prepared["source_proof"], receipt)
        with gzip.open(common.case_folder(self.root / "data", row) / "jobs.jsonl.gz", "rt") as stream:
            jobs = [json.loads(line) for line in stream]
        common.inspect_case(prepared, jobs, self.native)
        self.assertEqual({(ref["role"], ref.get("variant")) for job in jobs for ref in job["references"]}, common.ROLES)

    def test_live_native_final_checks_saved_dispatch_and_artifact(self):
        directory, final = self.root / "revision", self.root / "revision/submissions/s002"
        (final / "workspace").mkdir(parents=True)
        (directory / "rubric-evaluations").mkdir()
        (final / "workspace/trace.md").write_text("submitted trace")
        (final / "workspace/answer.txt").write_text("submitted answer")
        (directory / "state.json").write_text(json.dumps({"phase": "completed"}))
        evaluation = {"submission_id": "s002", "dispatch_preflight": {
            "review_text_sha256": sha256_text("submitted trace"), "answer_text_sha256": sha256_text("submitted answer")}}
        (directory / "rubric-evaluations/s002.json").write_text(json.dumps(evaluation))
        manifest = {"assignment_id": "case", "benchmark": "biomnibench-da"}
        snapshot = SimpleNamespace(submission_ids=["s001", "s002"], latest_submission=final)
        row = {"benchmark": "biomnibench", "assignment_id": "case", "submission_id": "s002", "revision_dir": str(directory)}
        with patch.object(prep, "_revision_manifest", return_value=manifest), patch.object(prep, "load_revision_evidence_snapshot", return_value=snapshot):
            self.assertEqual(prep.current_source(row)[2], "s002")
            (final / "workspace/answer.txt").write_text("changed answer")
            with self.assertRaises(ValueError): prep.current_source(row)

    def test_native_completed_resume_has_no_second_bill_or_call(self):
        stop, output = Event(), self.root / "raw"
        ledger = self.native.Ledger(self.root, output, stop)
        request = prep.wire(StructuredRequest(PROMPT, "Artifact", "absolute_artifact_quality", SCHEMA, 4096))
        job = {"id": "native-resume", "instrument": "A", "references": [{"assignment_id": "case", "role": "A"}], "requests": {"anthropic": request}}
        raw = {"id": "fixture-response", "model": common.MODEL, "stop_reason": "end_turn",
               "usage": {"input_tokens": 100, "output_tokens": 20},
               "content": [{"type": "text", "text": '{"score":8}'}]}
        contract = {"validate_verdict": lambda value: value["score"], "normalize_score": lambda score: score * 10,
                    "ABSOLUTE_PROMPT_ID": common.A_PROMPT_ID}
        transport = Transport([Response(200, raw)])
        try:
            self.assertEqual(self.native.worker("anthropic", job, "offline-key", transport, output, ledger, contract, stop), "completed")
            cost = ledger.totals()["known_usd"]
            self.assertEqual(self.native.worker("anthropic", job, "offline-key", transport, output, ledger, contract, stop), "completed")
            self.assertEqual(transport.calls, 1)
            self.assertEqual(ledger.totals()["known_usd"], cost)
            self.assertGreater(cost, 0)
        finally: ledger.db.close()

    def test_unknown_reservation_is_preserved_and_shared_cap_stops_admission(self):
        stop, output = Event(), self.root / "raw"
        ledger = self.native.Ledger(self.root, output, stop)
        request = {"max_tokens": 4096, "model": common.MODEL}
        amount = self.native.request_bound("anthropic", request)
        self.native.CAP_USD = amount * 1.5 / self.native.NANOS
        try:
            self.assertTrue(ledger.reserve("anthropic", "interrupted", 1, request))
            ledger.mark("anthropic", "interrupted", 1, "reserved", "inflight")
            ledger.recover()
            self.assertEqual(ledger.attempts("anthropic", "interrupted"), [(1, "unknown")])
            self.assertAlmostEqual(ledger.totals()["uncertain_usd"], amount / self.native.NANOS)
            self.assertFalse(ledger.reserve("anthropic", "another-solver-group", 1, request))
        finally: ledger.db.close()

    def test_fair_queue_accepts_only_same_scope_pilots_then_uses_all_groups(self):
        queue = owner.Queue(self.native, [], self.root, self.root, {})
        for group in common.EXPECTED:
            identity = (*group, "pilot")
            ids = [f"{group[0]}-{group[1]}-{i}" for i in range(5)]
            queue.pilots[group], queue.cases[identity] = identity, {"jobs": ids}
            queue.groups[group].extend(ids + [f"{group[0]}-{group[1]}-remaining"])
        selected = []
        pilot_jobs = len(common.EXPECTED) * 5
        for _ in range(pilot_jobs):
            jid = queue.next_job(pilot_only=True); selected.append(jid); queue.active.add(jid)
        self.assertEqual(len(set(selected)), pilot_jobs)
        self.assertIsNone(queue.next_job(pilot_only=True))
        queue.active.clear(); queue.outcomes.update({jid: "completed" for jid in selected}); queue.update_acceptance()
        self.assertEqual(len(queue.accepted), len(common.EXPECTED))
        self.assertEqual(len({queue.next_job() for _ in common.EXPECTED}), len(common.EXPECTED))

    def test_preparation_interleaves_groups_without_changing_sources(self):
        rows = [{"solver": solver, "benchmark": benchmark, "assignment_id": str(index)}
                for solver, benchmark in common.EXPECTED for index in range(3)]
        ordered = prep.fair_sources(rows)
        self.assertEqual({(row["solver"], row["benchmark"]) for row in ordered[:len(common.EXPECTED)]}, set(common.EXPECTED))
        self.assertEqual({tuple(sorted(row.items())) for row in ordered}, {tuple(sorted(row.items())) for row in rows})

    def test_preparation_failure_stops_admission_before_all_queues_empty(self):
        stop, fatal = Event(), {}
        path = self.root / "preparation-status.json"
        self.native.write(path, {"at": "fixture", "completed": 5, "expected": 3120, "done": False, "failures": []})
        owner.check_preparation(self.root, 3120, fatal, stop)
        self.assertFalse(stop.is_set())
        failure = {"assignment_id": "failed-source", "error": "Native source differs"}
        self.native.write(path, {"at": "fixture", "completed": 5, "expected": 3120, "done": False, "failures": [failure]})
        owner.check_preparation(self.root, 3120, fatal, stop)
        self.assertTrue(stop.is_set())
        self.assertEqual(fatal["first_failures"], [failure])
        self.assertEqual(fatal["prepared"], 5)

    def test_incremental_ready_group_can_join_while_another_group_is_active(self):
        first = ("deepseek", "biomnibench")
        second = ("glm", "biomnibench")
        with patch.object(owner, "EXPECTED", {first: 1, second: 1}):
            queue = owner.Queue(self.native, [], self.root, self.root, {})
        identity = (*first, "first")
        queue.cases[identity] = {"jobs": ["first-active"]}
        queue.pilots[first] = identity
        queue.active.add("first-active")
        second_id = (*second, "newly-ready")
        queue.cases[second_id] = {"jobs": ["new-pilot"]}
        queue.pilots[second] = second_id
        queue.groups[second].append("new-pilot")
        self.assertEqual(queue.next_job(), "new-pilot")

    def test_full_case_report_replays_native_sha_and_accounts_same_ledger(self):
        row = {"solver": "glm", "benchmark": "biomnibench", "assignment_id": "fixture", "submission_id": "s001", "revision_dir": "/literal/source"}
        data, control = self.root / "data", self.root / "control"
        control.mkdir()
        receipt = {**row, "model": common.MODEL, "effort": "high", "source": row, "source_kind": "published_prepared_archive",
                   "task_id": "task", "condition_id": "user-simulator-static", "replicate": 1,
                   "source_effective_solver_model": "saved-model", "W": 40}
        folder = common.case_folder(data, row); folder.mkdir(parents=True)
        self.native.write(folder / "prepared.json", receipt)
        jobs = []
        for index, old in enumerate(saved_jobs(aid="fixture")):
            job, request = prep.convert_saved(old, PROMPT, SCHEMA)
            job.update(id=f"fixture-{index}", solver="glm", benchmark="biomnibench", requests={"anthropic": request})
            jobs.append(job)
        with gzip.open(folder / "jobs.jsonl.gz", "wt") as stream:
            for job in jobs: stream.write(json.dumps(job) + "\n")
        stop = Event(); ledger = self.native.Ledger(control, data / "raw", stop)
        contract = {"validate_verdict": lambda value: value["score"], "normalize_score": lambda score: score * 10,
                    "ABSOLUTE_PROMPT_ID": common.A_PROMPT_ID}
        try:
            for job in jobs:
                verdict = {"score": 8} if job["instrument"] == "A" else {"criteria_text": "0|1|Evidence is present.", "overall_reasoning": "Exact artifact."}
                raw = {"id": job["id"], "model": common.MODEL, "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 50},
                       "content": [{"type": "text", "text": json.dumps(verdict)}]}
                self.assertEqual(self.native.worker("anthropic", job, "offline-key", Transport([Response(200, raw)]), data / "raw", ledger, contract, stop), "completed")
            expected_cost = ledger.totals()["known_usd"]
        finally: ledger.db.close()
        result, assignments = reporting.generate([row], data, control, self.native, contract)
        self.assertEqual(result["status"], "validated_completed")
        self.assertEqual(result["cost_usd"]["known"], expected_cost)
        self.assertEqual(result["table"][0], {"solver": "glm", "benchmark": "biomnibench", "policy": "User", "method": "Static", "N": 1, "W": 40, "S": 100.0, "H": 100.0, "A": 80})

    def test_owner_recovers_three_saved_confirmed_attempts_with_one_exact_request(self):
        stop, output = Event(), self.root / "raw"
        ledger = self.native.Ledger(self.root, output, stop)
        job, request = prep.convert_saved(saved_jobs()[2], PROMPT, SCHEMA)
        job.update(id="resume-H3", solver="glm", benchmark="biomnibench", requests={"anthropic": request})
        def response(number, text, stop_reason="end_turn", output_tokens=100):
            return Response(200, {"id": f"recovery-response-{number}", "model": common.MODEL, "stop_reason": stop_reason,
                "usage": {"input_tokens": 100, "output_tokens": output_tokens},
                "content": [{"type": "text", "text": text}]})
        invalid = json.dumps({"criteria_text": "0|-5|Invalid level index.", "overall_reasoning": "Fixture."})
        valid = json.dumps({"criteria_text": "0|1|Evidence present.", "overall_reasoning": "Fixture."})
        transport = Transport([response(1, "{", "max_tokens", 4096), response(2, invalid), response(3, invalid), response(4, valid)])
        try:
            self.assertEqual(self.native.worker("anthropic", job, "offline-key", transport, output, ledger, {}, stop), "failed")
            self.assertEqual(self.native.worker("anthropic", job, "offline-key", transport, output, ledger, {}, stop, recover_invalid=1), "failed")
            before = ledger.totals()["known_usd"]
            self.assertEqual(transport.calls, 3)
            queue = owner.Queue(self.native, [], self.root, self.root, {})
            queue.jobs[job["id"]] = job
            self.assertEqual(queue.execute(job["id"], "offline-key", transport, output, ledger, stop), "completed")
            self.assertEqual(transport.calls, 4)
            self.assertEqual(transport.requests[3], transport.requests[2])
            self.assertEqual(transport.requests[3], {**request, "max_tokens": 16384})
            self.assertGreater(ledger.totals()["known_usd"], before)
            self.assertEqual(self.native.read(output / "anthropic/resume-H3/result.json")["attempt"], 4)
            self.assertEqual(ledger.attempts("anthropic", "resume-H3"), [(n, "confirmed") for n in (1, 2, 3, 4)])
            for number in (1, 2, 3):
                self.assertTrue((output / "anthropic/resume-H3" / f"attempt-{number:03d}" / self.native.RESPONSE_RECORD).is_file())
        finally: ledger.db.close()


if __name__ == "__main__": unittest.main()
