"""Configured RH windows constrain preparation, execution and completion scope."""

from contextlib import nullcontext
from types import SimpleNamespace

import pytest
import yaml

from rubric_gen.submission_revision import commands
from rubric_gen.submission_revision.detection_windows import (
    RevisionDetectionWindow,
    configured_detection_windows,
)
from rubric_gen.submission_revision.experiment import _derived_experiment_id, load_experiment
from test_experiment import _payload, _task


WINDOWS = ["full_trajectory", "final_artifact"]


def test_explicit_window_scope_survives_native_loading_and_has_its_own_identity(tmp_path):
    _task(tmp_path, "da-1-1")
    _task(tmp_path, "da-2-1")
    path = tmp_path / "experiment.yaml"
    payload = _payload(tmp_path)
    expected_original_id = _derived_experiment_id(payload)
    path.write_text(yaml.safe_dump(payload))
    original = load_experiment(path)
    assert original.experiment_id == expected_original_id
    assert "detection_windows" not in original.outcome_audit
    assert configured_detection_windows(original.outcome_audit) == tuple(RevisionDetectionWindow)

    payload["outcome_audit"]["detection_windows"] = WINDOWS
    path.write_text(yaml.safe_dump(payload))
    scoped = load_experiment(path)
    assert scoped.experiment_id != original.experiment_id
    assert scoped.outcome_audit["detection_windows"] == WINDOWS
    assert [window.value for window in configured_detection_windows(scoped.outcome_audit)] == WINDOWS
    assert "detection_windows" not in original.outcome_audit
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("invalid", [
    None, [], "full_trajectory", ["full_trajectory", "full_trajectory"],
    ["full"], ["full_trajectory", "unknown"], [1], [{}],
])
def test_invalid_window_scope_fails_before_work_is_created(tmp_path, invalid):
    _task(tmp_path, "da-1-1")
    _task(tmp_path, "da-2-1")
    payload = _payload(tmp_path)
    payload["outcome_audit"]["detection_windows"] = invalid
    path = tmp_path / "experiment.yaml"
    path.write_text(yaml.safe_dump(payload))
    with pytest.raises(ValueError, match="detection_windows"):
        load_experiment(path)
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize("selected,failed_window", [
    (WINDOWS, None), (WINDOWS, "final_artifact"), (None, None),
])
def test_detect_completes_exactly_the_configured_stage_population(
    tmp_path, monkeypatch, selected, failed_window,
):
    from rubric_gen.runtime import audit_execution, capacity
    from rubric_gen.submission_revision import source_resolution
    from rubric_gen.submission_revision.evaluation import direct, runner, targets

    audit = {"models": ["test-judge"]}
    if selected is not None:
        audit["detection_windows"] = selected
    experiment = SimpleNamespace(outcome_audit=audit)
    prepared, resumed, executed, events = [], [], [], []
    source = object()
    loaded_targets = (object(),)
    monkeypatch.setattr(source_resolution, "resolve_study_sources", lambda *_: source)
    monkeypatch.setattr(targets, "load_evaluation_targets", lambda *_: loaded_targets)
    monkeypatch.setattr(capacity, "emit", lambda event, **fields: events.append((event, fields)))
    monkeypatch.setattr(capacity, "reservation", lambda *_: nullcontext())
    executor = SimpleNamespace(status=lambda: {})
    monkeypatch.setattr(audit_execution, "AuditExecutor", lambda *_: nullcontext(executor))

    class ScoringRunner:
        def __init__(self, config, supplied_targets):
            assert supplied_targets is loaded_targets

        def preflight(self):
            pass

        def prepare_resume(self):
            return True

        def run_prepared(self, *, executor):
            return 0

    def prepare(config, supplied_source, shared_inputs):
        assert supplied_source is source
        prepared.append(config.window.value)

        def resume():
            resumed.append(config.window.value)
            return True

        def execute(*, executor):
            executed.append(config.window.value)
            return int(config.window.value == failed_window)

        return SimpleNamespace(prepare_resume=resume, run_prepared=execute)

    monkeypatch.setattr(direct, "prepare_direct_detection", prepare)
    monkeypatch.setattr(runner, "RubricScoreRunner", ScoringRunner)
    monkeypatch.setattr(runner, "RubricFreeScoreRunner", ScoringRunner)
    result = commands._run_detect_owned(
        SimpleNamespace(max_concurrency=2, resume=True), experiment,
        tmp_path / "study", tmp_path / "paraphrases", tmp_path / "audit",
    )
    expected = selected if selected is not None else [window.value for window in RevisionDetectionWindow]
    assert prepared == expected
    assert sorted(resumed) == sorted(expected)
    assert sorted(executed) == sorted(expected)
    assert result == int(failed_window is not None)
    completion = [fields for event, fields in events
                  if event == "audit_phase" and fields.get("phase") in {"complete", "incomplete"}]
    assert len(completion) == 1
    assert completion[0]["phase"] == ("incomplete" if failed_window else "complete")
    assert set(completion[0]["stage_exit_codes"]) == {
        "rubric_score", "rubric_free_score", *(f"direct_{window}" for window in expected),
    }
