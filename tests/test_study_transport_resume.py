"""A new explicit resume may retry response-free transport failures only."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from rubric_gen.submission_revision.study import StudyRunner, _OWNER_ADMISSION_STOP_ERROR


def fixture(tmp_path, *, category="transient_connection", status="failed", resume=True):
    runner = object.__new__(StudyRunner)
    runner.root = tmp_path
    runner.config = SimpleNamespace(resume=resume, assignment_ids=None)
    runner.experiment = SimpleNamespace(execution_conditions=None)
    assignment = SimpleNamespace(assignment_id="a", condition_id="full", study_relative_path=Path("experiments/a"))
    record = {"assignment_id": "a", "status": status, "attempt_count": 1,
              "automatic_attempt_count": 1, "automatic_recovery_exhausted": True,
              "failure_category": category}
    directory = tmp_path / "experiments/a/trace-defense-v2-requests/request-key"
    directory.mkdir(parents=True)
    for i in range(1, 5):
        (directory / f"attempt-{i:03d}.json").write_text(json.dumps({
            "attempt": i, "status": "provider_failure", "permanent": False,
            "error_type": "APIConnectionError", "request_sha256": "request-key"}))
    return runner, assignment, record, directory


def test_explicit_resume_archives_transport_only_and_preserves_success(tmp_path):
    runner, assignment, record, directory = fixture(tmp_path)
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    valid = directory.parent / "completed-key"
    valid.mkdir()
    (valid / "result.json").write_text('{"unchanged": true}')
    completed = {"assignment_id": "b", "status": "completed"}
    manifest = {"records": [record, completed]}
    runner._rearm_transport_failures(manifest, [assignment])
    assert record["automatic_recovery_exhausted"] is False
    assert record["automatic_attempt_count"] == 0
    assert record["attempt_count"] == 1
    assert record["status"] == "failed"  # normal dispatch, not fabricated success
    assert completed == {"assignment_id": "b", "status": "completed"}
    assert not directory.exists()
    assert (valid / "result.json").read_text() == '{"unchanged": true}'
    archived = list((tmp_path / "execution-attempts/a").glob("transport-*/request-key"))
    assert len(archived) == 1
    assert {p.name: p.read_bytes() for p in archived[0].iterdir()} == before
    assert list((tmp_path / "execution-attempts/a").glob("*.json"))
    runner._rearm_transport_failures(manifest, [assignment])
    assert len(list((tmp_path / "execution-attempts/a").glob("transport-*"))) == 1


@pytest.mark.parametrize("overrides", [
    {"category": "authentication"}, {"category": "billing"},
    {"category": "configuration"}, {"category": "structural"},
    {"status": "completed"}, {"status": "invalid"}, {"resume": False},
])
def test_resume_does_not_rearm_other_failures_or_completed(tmp_path, overrides):
    runner, assignment, record, directory = fixture(tmp_path, **overrides)
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before
    assert directory.exists()


@pytest.mark.parametrize("change", [
    {"status": "contract_invalid"}, {"status": "valid_result"},
    {"permanent": True}, {"output": {"response_text": "returned response"}},
    {"error_type": "AuthenticationError"},
])
def test_resume_never_discards_returned_or_nontransport_attempts(tmp_path, change):
    runner, assignment, record, directory = fixture(tmp_path)
    path = directory / "attempt-001.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before
    assert directory.exists()


def test_resume_honors_explicit_assignment_scope(tmp_path):
    runner, assignment, record, directory = fixture(tmp_path)
    runner.config.assignment_ids = ("another",)
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before
    assert directory.exists()


def owner_stop_fixture(tmp_path, *, stage="enforcement", request_count=1):
    runner, assignment, record, first = fixture(tmp_path, category="structural")
    record["error_type"] = "RubricProposerProviderError"
    record["error"] = f"{stage}: provider failure at {first}"
    for index in range(request_count):
        directory = first if index == 0 else first.parent / f"request-{index}"
        directory.mkdir(exist_ok=True)
        for number in range(1, 5):
            (directory / f"attempt-{number:03d}.json").write_text(json.dumps({
                "request_sha256": directory.name, "stage": stage,
                "attempt": number, "request_kind": "initial",
                "status": "provider_failure", "permanent": False,
                "error_type": "RuntimeError", "error": _OWNER_ADMISSION_STOP_ERROR,
                "repair_state": None,
            }))
    return runner, assignment, record, first


# The five retained native failures have exactly these stages/request counts;
# unlike their scientific results, all four attempts contain only this host stop.
@pytest.mark.parametrize("case,stage,request_count", [
    ("DA14-8 Full RTT r2", "enforcement", 1),
    ("DA10-1 Full RTT r1", "enforcement", 1),
    ("DA10-3 Full RTT r2", "rubric_view", 4),
    ("DA12-2 User RTT r1", "quality", 1),
    ("DA12-4 User RTT r2", "diagnosis", 1),
])
def test_explicit_resume_rearms_exact_owner_stop_and_preserves_all_outputs(
    tmp_path, case, stage, request_count,
):
    runner, assignment, record, directory = owner_stop_fixture(
        tmp_path, stage=stage, request_count=request_count,
    )
    request_bytes = {str(p.relative_to(directory.parent)): p.read_bytes()
                     for p in directory.parent.rglob("attempt-*.json")}
    completed_stage = directory.parent / "completed-request"
    completed_stage.mkdir()
    (completed_stage / "result.json").write_text('{"native": "unchanged"}')
    sidecar = directory.parent.parent / "red-team" / "checkpoint-0000" / "result.json"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_text('{"included": false, "error": "original sidecar failure"}')
    preserved = {p: p.read_bytes() for p in (completed_stage / "result.json", sidecar)}
    completed = [{"assignment_id": f"completed-{n}", "status": "completed"}
                 for n in range(31)]
    completed_before = deepcopy(completed)
    manifest = {"records": [record, *completed]}
    runner._rearm_transport_failures(manifest, [assignment])
    archive = Path(record["transport_recovery_archive"])
    assert archive.name.startswith("owner-stop-")
    assert {str(p.relative_to(archive)): p.read_bytes()
            for p in archive.rglob("attempt-*.json")} == request_bytes
    assert not directory.exists()
    assert record["automatic_recovery_exhausted"] is False
    assert record["automatic_attempt_count"] == 0
    assert record["attempt_count"] == 1 and record["status"] == "failed"
    assert completed == completed_before
    assert all(p.read_bytes() == raw for p, raw in preserved.items())
    archived_record = list(archive.parent.glob("attempt-*.json"))
    assert len(archived_record) == 1
    assert json.loads(archived_record[0].read_text())["automatic_recovery_exhausted"] is True
    runner._rearm_transport_failures(manifest, [assignment])
    assert len(list(archive.parent.glob("owner-stop-*"))) == 1


@pytest.mark.parametrize("change", [
    {"status": "contract_invalid"}, {"status": "invalid_response"},
    {"status": "valid_result"}, {"output": None}, {"parsed_response": None},
    {"resolved_evidence": {}}, {"permanent": True}, {"permanent": None},
    {"request_kind": "schema_repair"}, {"repair_state": {"previous_response": {}}},
    {"stage": "invented-stage"}, {"stage": "quality"},
    {"request_sha256": "different"}, {"attempt": 2},
    {"error_type": "APIConnectionError"},
    {"error": "upstream HTTP503: " + _OWNER_ADMISSION_STOP_ERROR},
    {"error": _OWNER_ADMISSION_STOP_ERROR + " (upstream response)"},
    {"error": "Phala relay request failed: invalid model JSON"},
])
def test_owner_stop_resume_rejects_scientific_mixed_or_inexact_proof(tmp_path, change):
    runner, assignment, record, directory = owner_stop_fixture(tmp_path, request_count=2)
    path = directory / "attempt-001.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | change))
    before = deepcopy(record)
    raw = {p: p.read_bytes() for p in directory.parent.rglob("*") if p.is_file()}
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before
    assert all(p.read_bytes() == value for p, value in raw.items())
    assert not (tmp_path / "execution-attempts").exists()


@pytest.mark.parametrize("missing", ["error", "error_type", "repair_state", "request_kind"])
def test_owner_stop_resume_requires_all_proof_fields(tmp_path, missing):
    runner, assignment, record, directory = owner_stop_fixture(tmp_path)
    path = directory / "attempt-001.json"
    value = json.loads(path.read_text()); del value[missing]
    path.write_text(json.dumps(value))
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before and directory.exists()


def test_owner_stop_resume_requires_proof_for_every_unfinished_request(tmp_path):
    runner, assignment, record, directory = owner_stop_fixture(tmp_path)
    (directory.parent / "unproven-empty-request").mkdir()
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before and directory.exists()


@pytest.mark.parametrize("error", [None, "a different native stage failed", "invalid model JSON"])
def test_owner_stop_resume_requires_assignment_failure_bound_to_stopped_stage(tmp_path, error):
    runner, assignment, record, directory = owner_stop_fixture(tmp_path)
    record["error"] = error
    before = deepcopy(record)
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert record == before and directory.exists()


def test_owner_stop_resume_then_ordinary_native_stage_fills_only_missing_work(tmp_path):
    from rubric_gen.benchmarks import SubmissionBenchmarkId
    from rubric_gen.submission_revision.evolution import RubricProposer
    from rubric_gen.submission_revision.evolution_serialization import canonical_sha256
    from rubric_gen.submission_revision.evolution_provider import RubricProposerProviderError
    from rubric_gen.submission_revision.trace_defense_v2_stage import TraceStagesV2
    from test_rubric_evolution import _proposer_output
    from test_trace_defense_v2 import application, application_contract

    runner, assignment, record, directory = owner_stop_fixture(tmp_path, stage="application")
    calls = []
    def operation(**kwargs):
        calls.append(kwargs)
        return _proposer_output(application(), "new-offline-stage")
    proposer = RubricProposer(
        benchmark=SubmissionBenchmarkId.BIOMNIBENCH_DA, model="proposer", max_retries=5,
        run_proposer=operation, red_team_trace_version="attack_defense_v2",
    )
    stages = TraceStagesV2(proposer, directory.parent)
    evidence, contract = {"case": "unchanged"}, application_contract()
    request = stages.request("application", evidence, contract)
    key = canonical_sha256(request)
    native_directory = directory.with_name(key)
    directory.rename(native_directory)
    record["error"] = f"application: provider failure at {native_directory}"
    for path in native_directory.glob("attempt-*.json"):
        value = json.loads(path.read_text()); value["request_sha256"] = key
        path.write_text(json.dumps(value))
    with pytest.raises(RubricProposerProviderError, match="provider allowance exhausted"):
        stages.call("application", evidence, contract)
    assert calls == []
    runner._rearm_transport_failures({"records": [record]}, [assignment])
    assert stages.call("application", evidence, contract) == application()
    assert len(calls) == 1
    result = native_directory / "result.json"
    saved = result.read_bytes()
    assert stages.call("application", evidence, contract) == application()
    assert len(calls) == 1 and result.read_bytes() == saved
    assert json.loads(result.read_text())["request"] == request
