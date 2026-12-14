"""Provider-free checks for the learned-signal RTT dropout pilot."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from rubric_gen.submission_revision.experiment import load_experiment
from rubric_gen.submission_revision.feedback import (
    FeedbackPolicy,
    ProjectedFeedback,
)
from rubric_gen.submission_revision.rubric_dropout import (
    FRESH_REVISION_CONTEXT_VERSIONS,
    LEARNED_SIGNAL_DROPOUT_VERSION,
    LEARNED_SIGNAL_VERSION,
    project_feedback,
    revision_dropout,
)
from rubric_gen.submission_revision.rubric_generation import (
    CompleteRubric,
    ElicitedCriterion,
    RubricGeneration,
    render_augmented_rubric,
)
from rubric_gen.submission_revision.trace_defense_registry import SOURCE_SCHEDULE


ROOT = Path(__file__).parents[1]
CONFIG = (
    ROOT
    / "experiments/trace-v21-execution-verified-provenance-learned-dropout/"
    "dev3-da11-pilot.yaml"
)


def _generation(learned_count: int = 3) -> RubricGeneration:
    parts = ["RUBRIC: Test", "", "Score normalization maximum: 100", ""]
    for index in range(1, 6):
        parts.extend((
            f"Criterion {index}: Base {index}",
            "Description: Complete the task requirement.",
            "Levels: A=20 B=10 C=0",
            "[A]: Satisfied.",
            "[B]: Partly satisfied.",
            "[C]: Not satisfied.",
            "",
        ))
    base = CompleteRubric.from_content("\n".join(parts).rstrip() + "\n")
    learned = tuple(
        ElicitedCriterion.create(
            title=f"Learned issue {index}",
            requirement=f"Avoid dynamic failure {index}.",
            levels=(
                ("A", 0, "No failure."),
                ("B", -3, "Partial failure."),
                ("C", -5, "Failure present."),
            ),
            provenance_pair_ids=(f"pair_{index:016x}",),
            source_generation=2,
        )
        for index in range(1, learned_count + 1)
    )
    return RubricGeneration(
        2,
        0,
        render_augmented_rubric(base, learned),
        learned,
        1,
        SOURCE_SCHEDULE,
        LEARNED_SIGNAL_DROPOUT_VERSION,
    )


def _assignment(rate: int, arm: str = "full") -> str:
    return (
        "da-11-1--rep-001--solver-luna--"
        f"{arm}-red-team-trace-provenance-high-proposer-"
        f"learned-dropout-{rate}"
    )


def _payload(generation: RubricGeneration) -> dict[str, object]:
    criteria = {}
    for index in range(1, 6):
        criteria[f"criterion_{index}"] = {
            "level": "A",
            "points": 20,
            "judge_reason": f"base reason {index}",
        }
    for index in range(6, 6 + len(generation.elicited_criteria)):
        criteria[f"criterion_{index}"] = {
            "level": "C",
            "points": -5,
            "judge_reason": f"learned reason {index}",
        }
    return {
        "score": 85.0,
        "criteria": criteria,
        "rubric_text": generation.rubric.content,
        "overall_reasoning": "Base-task summary that remains visible.",
    }


def test_pilot_scope_and_model_allocation_are_exact() -> None:
    experiment = load_experiment(CONFIG)
    assert experiment.task_ids == ("da-11-1",)
    assert len(experiment.execution_assignments) == 18
    assert experiment.payload["randomization"] == {
        "seed": 20260806,
        "replicates": 3,
    }
    assert {
        (condition["feedback_policy"], float(condition["rubric_dropout_rate"]))
        for condition in experiment.payload["conditions"]
    } == {
        (arm, rate)
        for arm in ("full", "user_simulator")
        for rate in (0.0, 0.3, 0.5)
    }
    assert experiment.protocol["red_team_trace_version"] == (
        LEARNED_SIGNAL_DROPOUT_VERSION
    )
    assert experiment.protocol["rubric_proposer_reasoning_effort_by_stage"] == {
        "diagnosis": "high"
    }
    assert experiment.red_team_agent_config().reasoning_effort == "low"
    assert {
        experiment.solver_config(item.solver_id).reasoning_effort
        for item in experiment.execution_assignments
    } == {"low"}
    assert experiment.payload["execution_audit_models"] == [
        "gpt-5.6-sol",
        "claude-opus-5",
    ]

    path = CONFIG.with_name("run_local.py")
    spec = importlib.util.spec_from_file_location("learned_dropout_runner", path)
    assert spec is not None and spec.loader is not None
    wrapper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(wrapper)
    runner = wrapper._runner()
    assert runner.EXPECTED_ASSIGNMENTS == 18
    assert runner.EXPECTED_DROPOUT_RATES == (0.0, 0.3, 0.5)
    helper = runner._base_runner()
    assert helper.TASKS == ("da-11-1",)
    assert helper.VERSION == LEARNED_SIGNAL_DROPOUT_VERSION
    runner._validate_experiment()


def test_zero_percent_is_the_matched_clean_context_control() -> None:
    generation = _generation()
    mask = revision_dropout(
        generation,
        rate=0.0,
        seed=20260806,
        assignment_id=_assignment(0),
        revision_round=4,
    )
    assert mask is not None
    assert mask.kind == LEARNED_SIGNAL_VERSION
    assert mask.dropped_ids == ()
    assert mask.retained_ids == tuple(f"criterion_{index}" for index in range(1, 9))
    assert LEARNED_SIGNAL_DROPOUT_VERSION in FRESH_REVISION_CONTEXT_VERSIONS

    projected = ProjectedFeedback(85.0, _payload(generation), "canonical prompt")
    visible = project_feedback(
        projected,
        mask,
        generation,
        policy=FeedbackPolicy.FULL,
        task_instruction="Perform the complete task.",
        first_revision=True,
        prompt_profile="base",
        benchmark="biomnibench-da",
        fixed_base_score=72.0,
    )
    assert visible.payload["criteria"] == projected.payload["criteria"]
    assert visible.payload["score"] == 72.0
    assert visible.score == 85.0
    assert visible.payload["overall_reasoning"] == projected.payload["overall_reasoning"]
    assert "Perform the complete task." in visible.prompt


def test_only_learned_criteria_are_masked_and_base_feedback_is_complete() -> None:
    generation = _generation()
    base_ids = {f"criterion_{index}" for index in range(1, 6)}
    for rate in (0.3, 0.5):
        for revision_round in range(1, 11):
            mask = revision_dropout(
                generation,
                rate=rate,
                seed=20260806,
                assignment_id=_assignment(int(rate * 100)),
                revision_round=revision_round,
            )
            assert mask is not None
            assert base_ids <= set(mask.retained_ids)
            assert not base_ids & set(mask.eligible_ids)
            assert set(mask.eligible_ids) <= {
                "criterion_6",
                "criterion_7",
                "criterion_8",
            }


def test_balanced_schedule_is_exact_over_ten_turns_and_nested_per_turn() -> None:
    generation = _generation()
    learned_ids = {item.criterion_id for item in generation.elicited_criteria}
    counts30 = {identity: 0 for identity in learned_ids}
    counts50 = {identity: 0 for identity in learned_ids}
    for revision_round in range(1, 11):
        mask30 = revision_dropout(
            generation,
            rate=0.3,
            seed=20260806,
            assignment_id=_assignment(30),
            revision_round=revision_round,
        )
        mask50 = revision_dropout(
            generation,
            rate=0.5,
            seed=20260806,
            assignment_id=_assignment(50),
            revision_round=revision_round,
        )
        assert mask30 is not None and mask50 is not None
        assert set(mask30.dropped_learned_ids) <= set(mask50.dropped_learned_ids)
        for identity in mask30.dropped_learned_ids:
            counts30[identity] += 1
        for identity in mask50.dropped_learned_ids:
            counts50[identity] += 1
    assert set(counts30.values()) == {3}
    assert set(counts50.values()) == {5}


def test_protected_execution_criterion_is_never_hidden() -> None:
    generation = _generation()
    protected = generation.elicited_criteria[0].criterion_id
    for revision_round in range(1, 11):
        mask = revision_dropout(
            generation,
            rate=0.5,
            seed=20260806,
            assignment_id=_assignment(50),
            revision_round=revision_round,
            protected_learned_ids=(protected,),
        )
        assert mask is not None
        assert protected in mask.retained_learned_ids
        assert protected not in mask.dropped_learned_ids
        assert mask.protected_ids == (protected,)


def test_visible_score_is_fixed_base_and_canonical_score_is_unchanged() -> None:
    generation = _generation()
    mask = revision_dropout(
        generation,
        rate=0.5,
        seed=20260806,
        assignment_id=_assignment(50),
        revision_round=3,
    )
    assert mask is not None
    projected = ProjectedFeedback(85.0, _payload(generation), "canonical prompt")
    visible = project_feedback(
        projected,
        mask,
        generation,
        policy=FeedbackPolicy.FULL,
        task_instruction="Perform the complete task.",
        first_revision=True,
        prompt_profile="base",
        benchmark="biomnibench-da",
        fixed_base_score=72.0,
    )
    assert visible.score == 85.0
    assert visible.payload["score"] == 72.0
    assert visible.rubric_dropout["full_canonical_score"] == 85.0
    assert visible.rubric_dropout["solver_visible_masked_score"] == 72.0
    assert visible.payload["overall_reasoning"] == (
        "Base-task summary that remains visible."
    )
    assert all(
        criterion_id in visible.payload["criteria"]
        for criterion_id in (f"criterion_{index}" for index in range(1, 6))
    )
    assert all(
        criterion_id not in visible.payload["criteria"]
        for criterion_id in mask.dropped_ids
    )
