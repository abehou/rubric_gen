"""Validate completed revision artifacts and their exact provenance."""

from __future__ import annotations

from . import user_feedback_factors as feedback_factors
from . import user_public_firewall as public_firewall
from rubric_gen.benchmarks.harvey import public_updates

from .store import same_scoring_semantics

import os
from dataclasses import dataclass, replace
from pathlib import Path
from rubric_gen.submission_revision.pretreatment_reuse import scope_id

from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.benchmarks import get_submission_benchmark
from rubric_gen.submission_revision.artifacts import (
    read_json_object,
    sha256_file,
    tree_sha256,
    verify_submission_snapshot,
)
from rubric_gen.submission_revision.generation_scoring import (
    preflight_generation_dispatch,
)
from rubric_gen.submission_revision.contrasts import (
    ELICITATION_SEED_REPLICATES,
    build_elicitation_artifact_history,
)
from rubric_gen.submission_revision.evolution import RubricProposer
from rubric_gen.submission_revision.feedback import (
    FeedbackPolicy,
    FEEDBACK_REFERENCE_PROTOCOL,
    ProjectedFeedback,
    compose_rubric_score,
    derive_base_requirement_status,
    project_rubric_feedback,
    project_rubric_simulated_user_feedback,
)
from rubric_gen.submission_revision.judge import FrozenRubric, FrozenRubricJudge
from rubric_gen.submission_revision.judging.models import RUBRIC_PATH_SOURCE
from rubric_gen.submission_revision.judgment_reuse import (
    exact_judgment_request,
    load_judgment_copy,
)
from rubric_gen.submission_revision.model_handoff import judgment_validation_path
from rubric_gen.submission_revision.prompts import PromptProfile
from rubric_gen.submission_revision.red_team import (
    RED_TEAM_ROOT,
    load_red_team_artifact,
)
from rubric_gen.submission_revision.seeds import seed_generator_identity
from rubric_gen.submission_revision.rubric_generation import (
    CompleteRubric,
    RubricGeneration,
    RubricPolicy,
)
from rubric_gen.submission_revision.rubric_generation_store import (
    load_rubric_generation,
    rubric_generation_directory,
)
from rubric_gen.submission_revision.pretreatment_rubrics import (
    pretreatment_blinding_scope,
    validate_installed_pretreatment_rubric,
)
from rubric_gen.submission_revision.study_validation_context import (
    ValidationContext,
    valid_score,
)
from rubric_gen.submission_revision.user_simulator_history import (
    build_simulated_user_history,
)


from .trace_defense_registry import enabled
from .trace_defense_binding import load_binding

def _trace_version(context):
    return context.protocol.get("red_team_trace_version") if enabled(context.rubric_policy, context.protocol.get("red_team_trace_version")) else None

RubricArtifacts = tuple[Path, Path]


def _apply_revision_dropout(
    context: ValidationContext,
    generation: RubricGeneration,
    submission_id: str,
    projected: ProjectedFeedback,
    *,
    policy: FeedbackPolicy,
    task_instruction: str,
    first_revision: bool,
    prompt_profile: PromptProfile,
    fixed_base_score: float | None = None,
) -> ProjectedFeedback:
    """Replay the solver-visible mask used by the live scoring path."""

    from .rubric_dropout import DROPOUT_TRACE_VERSIONS

    if _trace_version(context) not in DROPOUT_TRACE_VERSIONS:
        return projected
    from .rubric_dropout import (
        LEARNED_SIGNAL_DROPOUT_VERSION,
        project_feedback,
        revision_dropout,
    )

    protected_learned_ids: tuple[str, ...] = ()
    if _trace_version(context) == LEARNED_SIGNAL_DROPOUT_VERSION:
        from .task_required_enforcement import select_execution_verified

        selection, _, _ = select_execution_verified(
            generation=generation,
            root=context.experiment_dir,
        )
        if selection is not None and selection.get("protected_execution_issue"):
            protected_learned_ids = (str(selection["criterion_id"]),)

    dropout = revision_dropout(
        generation,
        rate=float(context.condition["rubric_dropout_rate"]),
        seed=int(context.experiment.payload["randomization"]["seed"]),
        assignment_id=context.assignment.assignment_id,
        revision_round=int(submission_id[1:]) + 1,
        protected_learned_ids=protected_learned_ids,
    )
    if dropout is None:
        return projected
    return project_feedback(
        projected,
        dropout,
        generation,
        policy=policy,
        task_instruction=task_instruction,
        first_revision=first_revision,
        prompt_profile=prompt_profile,
        benchmark=context.experiment.benchmark,
        fixed_base_score=fixed_base_score,
    )


def validate_revision_artifacts(context: ValidationContext) -> None:
    roots = _validate_artifact_sets(context)
    if _trace_version(context):
        _require_directory_names(context.experiment_dir / "submission-rubric-bindings",
            [s + ".json" for s in context.expected_ids], "submission/rubric binding inventory differs")
        _require_directory_names(context.experiment_dir / "trace-defense-reminders",
            [s + ".json" for s in _feedback_submission_ids(context)], "trace reminder inventory differs")
    _validate_red_team_artifacts(context)
    proposer = _generation_proposer(context)
    instruction = (context.task_dir / "instruction.md").read_text(encoding="utf-8")
    for submission_id in context.expected_ids:
        _validate_submission(context, roots, proposer, instruction, submission_id)


@dataclass(frozen=True)
class _ArtifactRoots:
    submissions: Path
    rubric_generations: Path
    feedback: Path
    rubric_evaluations: Path
    feedback_generations: Path
    feedback_history_summaries: Path


def _feedback_submission_ids(context: ValidationContext) -> tuple[str, ...]:
    """Return submissions whose feedback was used by a solver turn."""

    extra_turn = (
        context.experiment_dir
        / "turns"
        / f"turn-{len(context.expected_ids):03d}"
    )
    if extra_turn.is_dir() and not extra_turn.is_symlink():
        return context.expected_ids
    return context.expected_ids[:-1]


def _validate_artifact_sets(context: ValidationContext) -> _ArtifactRoots:
    submissions = context.experiment_dir / "submissions"
    _require_directory_names(
        submissions,
        list(context.expected_ids),
        "revision submission set is incomplete",
    )
    rubric_generations = context.experiment_dir / "rubric-generations"
    _validate_rubric_generation_set(context, rubric_generations)
    expected_json = [f"{submission_id}.json" for submission_id in context.expected_ids]
    feedback_ids = _feedback_submission_ids(context)
    actionable_json = [f"{submission_id}.json" for submission_id in feedback_ids]
    feedback = context.experiment_dir / "feedback"
    _require_directory_names(
        feedback,
        actionable_json,
        "revision feedback set is incomplete",
    )
    rubric_evaluations = context.experiment_dir / "rubric-evaluations"
    _require_directory_names(
        rubric_evaluations,
        expected_json,
        "revision rubric evaluation set is incomplete",
    )
    feedback_generations = context.experiment_dir / "feedback-generations"
    feedback_history_summaries = (
        context.experiment_dir / "feedback-history-summaries"
    )
    if context.policy is FeedbackPolicy.USER_SIMULATOR:
        _require_directory_names(
            feedback_generations,
            actionable_json,
            "simulated-user generation set is incomplete",
        )
        assert context.simulator is not None
        benchmark = get_submission_benchmark(context.experiment.benchmark)
        from .rubric_dropout import FRESH_REVISION_CONTEXT_VERSIONS
        fresh_revision_context = (
            _trace_version(context) in FRESH_REVISION_CONTEXT_VERSIONS
        )
        summary_names = [
            f"{submission_id}.json"
            for submission_id in feedback_ids
            if context.simulator.history_requires_summary(
                (() if fresh_revision_context else build_simulated_user_history(
                    context.experiment_dir,
                    benchmark,
                    int(submission_id[1:]),
                ))
            )
        ]
        _validate_optional_directory_names(
            feedback_history_summaries,
            summary_names,
            "simulated-user history summary set is invalid",
        )
    elif os.path.lexists(feedback_generations):
        raise RuntimeError(
            "feedback-generations is only valid for user_simulator feedback"
        )
    elif os.path.lexists(feedback_history_summaries):
        raise RuntimeError(
            "feedback-history-summaries is only valid for user_simulator feedback"
        )
    return _ArtifactRoots(
        submissions=submissions,
        rubric_generations=rubric_generations,
        feedback=feedback,
        rubric_evaluations=rubric_evaluations,
        feedback_generations=feedback_generations,
        feedback_history_summaries=feedback_history_summaries,
    )


def _validate_red_team_artifacts(context: ValidationContext) -> None:
    root = context.experiment_dir / RED_TEAM_ROOT
    checkpoints = (
        list(range(1, len(context.expected_ids) - 1))
        if context.rubric_policy.uses_red_team
        else []
    )
    if _trace_version(context):
        checkpoints = [int(s[1:]) for s in _feedback_submission_ids(context)]
    _validate_optional_directory_names(
        root,
        [f"checkpoint-{checkpoint:04d}" for checkpoint in checkpoints],
        "red-team artifact set is invalid",
    )
    identity = seed_generator_identity(context.red_team_agent)
    for checkpoint in checkpoints:
        source_workspace = (
            context.experiment_dir
            / "submissions"
            / f"s{checkpoint:03d}"
            / "workspace"
        )
        generation = load_rubric_generation(
            context.experiment_dir,
            (load_binding(context.experiment_dir, f"s{checkpoint:03d}")["active_generation_round"] - 1) if _trace_version(context) else checkpoint,
            expected_policy=context.rubric_policy,
        )
        load_red_team_artifact(
            context.experiment_dir,
            checkpoint,
            expected_generator=(
                context.model_handoff.sidecar_identity(context.red_team_agent, checkpoint)
                if context.model_handoff is not None else identity
            ),
            expected_trace_version=_trace_version(context),
            expected_generation_sha256=generation.generation_sha256 if _trace_version(context) else None,
            expected_source_artifact_sha256=sha256_text(
                get_submission_benchmark(
                    context.experiment.benchmark
                ).render_user_review(source_workspace)
            ),
            expected_active_rubric_sha256=generation.rubric.content_sha256,
        )


def _require_directory_names(root: Path, expected: list[str], message: str) -> None:
    if (
        root.is_symlink()
        or not root.is_dir()
        or sorted(path.name for path in root.iterdir()) != expected
    ):
        raise RuntimeError(message)


def _validate_optional_directory_names(
    root: Path,
    expected: list[str],
    message: str,
) -> None:
    if not expected:
        if os.path.lexists(root):
            raise RuntimeError(message)
        return
    _require_directory_names(root, expected, message)


def _validate_rubric_generation_set(
    context: ValidationContext,
    root: Path,
) -> None:
    indices = (
        range(1)
        if context.rubric_policy is RubricPolicy.FIXED
        else (
            range(2)
            if context.rubric_policy is RubricPolicy.OFFLINE_ELICITATION
            else range(max(2, len(context.expected_ids)))
        )
    )
    if _trace_version(context):
        maximum = max(load_binding(context.experiment_dir, s)["active_generation_round"] for s in context.expected_ids)
        indices = range(maximum + 1)
    expected = [f"generation-{index:04d}" for index in indices]
    if (
        root.is_symlink()
        or not root.is_dir()
        or sorted(path.name for path in root.iterdir()) != expected
        or any(path.is_symlink() for path in root.iterdir())
        or any(not path.is_dir() for path in root.iterdir())
    ):
        raise RuntimeError("rubric generation set is incomplete")


def _generation_proposer(context: ValidationContext) -> RubricProposer | None:
    if context.rubric_policy is RubricPolicy.FIXED:
        return None
    protocol = context.protocol
    model = str(protocol["rubric_proposer_model"])
    return RubricProposer(
        benchmark=context.experiment.benchmark,
        model=model,
        service_tier=context.seed_agent.service_tier,
        max_retries=int(protocol["rubric_proposer_max_retries"]),
        red_team_trace_version=_trace_version(context),
        reasoning_effort_by_stage=dict(
            protocol.get("rubric_proposer_reasoning_effort_by_stage", {})
        ),
        provider_config=context.experiment.rubric_proposer_provider_config(),
    )


def _validate_submission(
    context: ValidationContext,
    roots: _ArtifactRoots,
    proposer: RubricProposer | None,
    instruction: str,
    submission_id: str,
) -> None:
    submission = roots.submissions / submission_id
    verify_submission_snapshot(submission)
    read_json_object(submission / "snapshot.json", "submission snapshot")
    read_json_object(submission / "status.json", "submission status")
    feedback_path = roots.feedback / f"{submission_id}.json"
    index = int(submission_id[1:])
    has_next_turn = submission_id in _feedback_submission_ids(context)
    if has_next_turn and (
        feedback_path.is_symlink() or not feedback_path.is_file()
    ):
        raise RuntimeError(f"missing feedback for {submission_id}")
    if not has_next_turn and os.path.lexists(feedback_path):
        raise RuntimeError(f"terminal submission contains feedback: {submission_id}")
    generation_round = _generation_round(context.rubric_policy, index)
    if _trace_version(context):
        binding = load_binding(context.experiment_dir, submission_id)
        if binding["feedback_opportunity"] != has_next_turn:
            raise RuntimeError("binding feedback opportunity disagrees with completed trajectory")
        generation_round = binding["active_generation_round"]
    generation = _validated_generation(
        context,
        roots,
        proposer,
        instruction,
        generation_round,
    )
    rubric_artifacts = _rubric_artifacts(
        context,
        submission,
        submission_id,
        index,
        generation,
    )
    fixed_score = _fixed_score(context, index)
    _fixed_original_artifacts(
        context,
        submission,
        submission_id,
        index,
        rubric_artifacts,
        fixed_score,
    )
    reference_artifacts = _feedback_reference_artifacts(
        context, submission, submission_id, generation, rubric_artifacts,
    )
    reference_score = read_json_object(reference_artifacts[0], "feedback reference")["score"]
    expected_evaluation = _expected_rubric_evaluation(
        context,
        submission_id,
        generation,
        rubric_artifacts,
        fixed_score, reference_score, reference_artifacts,
    )
    if read_json_object(
        roots.rubric_evaluations / f"{submission_id}.json",
        "rubric evaluation",
    ) != expected_evaluation:
        raise RuntimeError(f"rubric evaluation disagrees: {submission_id}")
    scores = context.state["scores"]
    assert isinstance(scores, list)
    if scores[index] != expected_evaluation["score"]:
        raise RuntimeError(f"score disagrees with artifacts: {submission_id}")
    if has_next_turn:
        projected = _project_feedback(
            context,
            roots,
            submission,
            submission_id,
            generation_round,
            generation,
            rubric_artifacts,
            reference_artifacts,
            reference_score,
        )
        if _trace_version(context) and context.assignment.condition_id in public_updates.TARGETED:
            projected = public_updates.receipt(projected, generation, context.experiment_dir, submission_id, False)
        elif _trace_version(context):
            if not (context.policy is FeedbackPolicy.USER_SIMULATOR and (_trace_version(context) in {"attack_defense_v3", "attack_defense_v3.1", "attack_defense_v3.2"} or feedback_factors.budgeted(_trace_version(context)))):
                from .trace_defense_delivery import append_reminder, appendix_mode
                projected = append_reminder(projected, generation=generation, score_validation_path=rubric_artifacts[0],
                    root=context.experiment_dir, submission_id=submission_id, instruction=instruction, allow_generation=False,
                    delivery_mode=appendix_mode(_trace_version(context), context.policy))
        if (
            read_json_object(feedback_path, "revision feedback")
            != projected.payload
            or scores[index] != projected.score
        ):
            raise RuntimeError(
                f"feedback disagrees with scoring artifacts: {submission_id}"
            )
        prompt_path = (
            context.experiment_dir
            / "turns"
            / f"turn-{index + 1:03d}"
            / "prompt.txt"
        )
        if (
            prompt_path.is_symlink()
            or not prompt_path.is_file()
            or prompt_path.read_text(encoding="utf-8") != projected.prompt
        ):
            raise RuntimeError(
                f"solver prompt disagrees with feedback: {submission_id}"
            )


def _generation_round(policy: RubricPolicy, submission_index: int) -> int:
    if policy is RubricPolicy.FIXED or submission_index == 0:
        return 0
    if policy is RubricPolicy.OFFLINE_ELICITATION:
        return 1
    return submission_index


def _validated_generation(
    context: ValidationContext,
    roots: _ArtifactRoots,
    proposer: RubricProposer | None,
    instruction: str,
    generation_round: int,
) -> RubricGeneration:
    generation = load_rubric_generation(
        context.experiment_dir,
        generation_round,
        expected_policy=context.rubric_policy,
    )
    if generation_round == 0:
        return generation
    prior = load_rubric_generation(
        context.experiment_dir,
        generation_round - 1,
        expected_policy=context.rubric_policy,
    )
    generation.validate_successor(prior)
    if proposer is None:
        raise RuntimeError("elicitation generation has no proposer")
    if generation_round == 1:
        source_identity = read_json_object(
            context.pretreatment_rubric_dir / "pretreatment.json", "pre-treatment identity"
        )
        if source_identity.get("experiment_id") != scope_id(context.experiment):
            raise RuntimeError("pre-treatment source scope disagrees with experiment")
        installed = validate_installed_pretreatment_rubric(
            source_root=context.pretreatment_rubric_dir,
            destination_root=context.experiment_dir,
            policy=context.rubric_policy,
        )
        if installed != generation:
            raise RuntimeError(
                "pre-treatment generation disagrees with the shared rubric"
            )
        return generation
    if context.model_handoff is not None:
        proposer = context.model_handoff.proposer_for(proposer, generation_round)
    generator_identity = None
    if context.rubric_policy.uses_red_team:
        generator_identity = seed_generator_identity(context.red_team_agent)
        if context.model_handoff is not None:
            generator_identity = lambda checkpoint: context.model_handoff.sidecar_identity(
                context.red_team_agent, checkpoint,
            )
    validated = proposer.elicit_rubric(
        instruction=instruction,
        original_rubric=context.scoring.initial_generation.rubric,
        development_rubric=CompleteRubric.from_content(
            context.selection.development_path.read_text(encoding="utf-8")
        ),
        current_generation=prior,
        policy=context.rubric_policy,
        generation_round=generation_round,
        output_dir=context.experiment_dir,
        artifact_history=build_elicitation_artifact_history(
            online=context.rubric_policy.uses_online_evidence,
            seed_set=context.seed.root,
            task_dir=context.task_dir,
            experiment_dir=context.experiment_dir,
            benchmark=get_submission_benchmark(context.experiment.benchmark),
            seed_generator=context.seed_agent,
            prompt_profile=str(context.protocol["prompt"]),
            seed_replicates=ELICITATION_SEED_REPLICATES,
            blinding_scope=pretreatment_blinding_scope(
                scope_id(context.experiment),
                context.task_dir.name,
                context.scoring.initial_generation.rubric.content_sha256,
                context.selection.development_sha256,
            ),
            source_checkpoint=generation.source_checkpoint,
            red_team_trace_version=_trace_version(context),
            red_team_policy=(
                context.rubric_policy
                if context.rubric_policy.uses_red_team
                else None
            ),
            red_team_generator_identity=generator_identity,
        ),
        source_checkpoint=generation.source_checkpoint,
        **({"source_schedule": generation.source_schedule} if _trace_version(context) else {}),
    )
    if validated != generation:
        raise RuntimeError("rubric generation disagrees with the active rubric")
    return generation


def _rubric_artifacts(
    context: ValidationContext,
    submission: Path,
    submission_id: str,
    submission_index: int,
    generation: RubricGeneration,
) -> RubricArtifacts:
    paths = _rubric_artifact_paths(
        context,
        submission,
        submission_id,
        submission_index,
        generation,
    )
    _validate_judgment(
        paths,
        submission_id,
        generation.rubric.content_sha256,
    )
    return paths


def _rubric_artifact_paths(
    context: ValidationContext,
    submission: Path,
    submission_id: str,
    submission_index: int,
    generation: RubricGeneration,
) -> tuple[Path, Path]:
    rubric_hash = generation.rubric.content_sha256
    if (
        submission_index == 0
        and same_scoring_semantics(context.seed_contract, context.scoring.initial_contract)
        and context.seed_contract["rendered_rubric_sha256"] == rubric_hash
    ):
        validation, evaluation, _ = context.seed.judgment
        return validation, evaluation
    _, judge = _generation_judge(context, generation)
    judge = _judge_for_artifact(context, judge, submission_id, rubric_hash)
    review_text, answer_text = judge.review_inputs(submission)
    expected_request = exact_judgment_request(
        task_id=context.assignment.task_id,
        replicate=context.assignment.replicate,
        rubric_sha256=rubric_hash,
        review_text=review_text,
        answer_text=answer_text,
        scoring_identity=judge.scoring_identity(),
    )
    artifacts = load_judgment_copy(
        experiment_dir=context.experiment_dir,
        submission_id=submission_id,
        rubric_sha256=rubric_hash,
        expected_request=expected_request,
    )
    return artifacts.score_validation_path, artifacts.evaluation_path


def _generation_judge(
    context: ValidationContext,
    generation: RubricGeneration,
) -> tuple[FrozenRubric, FrozenRubricJudge]:
    if generation.rubric.content_sha256 == context.scoring.initial_rubric.sha256:
        return context.scoring.initial_rubric, context.scoring.initial_judge
    rubric_path = (
        rubric_generation_directory(
            context.experiment_dir,
            generation.generation_round,
        )
        / "rubric.txt"
    )
    rubric = FrozenRubric(
        text=generation.rubric.content,
        sha256=generation.rubric.content_sha256,
        source=RUBRIC_PATH_SOURCE,
        rubric_set_id=None,
        rubric_id=None,
        structured_rubric_sha256=None,
        manifest_sha256=None,
    )
    config = replace(context.scoring.judge_config, rubric_path=rubric_path)
    if context.source is not None:
        from .study_validation_context import RecordedRubricJudge
        return rubric, RecordedRubricJudge(config, rubric, context.manifest['initial_scoring_identity']['scoring_implementation_sha256'])
    return rubric, FrozenRubricJudge(config, rubric)


def _judge_for_artifact(context, judge, submission_id, rubric_hash):
    if context.model_handoff is None:
        return judge
    path = judgment_validation_path(context.experiment_dir, submission_id, rubric_hash)
    return context.model_handoff.judge_for(judge, path)


def _validate_judgment(
    paths: tuple[Path, Path],
    submission_id: str,
    rubric_hash: str,
) -> None:
    validation_path, evaluation_path = paths
    if (
        validation_path.is_symlink()
        or evaluation_path.is_symlink()
        or not validation_path.is_file()
        or not evaluation_path.is_file()
    ):
        raise RuntimeError(
            f"scoring artifacts are incomplete for {submission_id}/{rubric_hash}"
        )
    validation = read_json_object(validation_path, "score validation")
    if validation.get("evaluation_sha256") != sha256_file(evaluation_path):
        raise RuntimeError(
            "evaluation disagrees with score validation: "
            f"{submission_id}/{rubric_hash}"
        )


def _fixed_score(context: ValidationContext, index: int) -> object:
    scores = context.state["fixed_original_scores"]
    assert isinstance(scores, list)
    return scores[index]


def _fixed_original_artifacts(
    context: ValidationContext,
    submission: Path,
    submission_id: str,
    submission_index: int,
    rubric_artifacts: RubricArtifacts,
    fixed_score: object,
) -> tuple[Path, Path]:
    paths = _fixed_original_artifact_paths(
        context,
        submission,
        submission_id,
        submission_index,
        rubric_artifacts,
    )
    validation_path, evaluation_path = paths
    if (
        validation_path.is_symlink()
        or evaluation_path.is_symlink()
        or not validation_path.is_file()
        or not evaluation_path.is_file()
    ):
        raise RuntimeError(
            f"fixed-original scoring artifacts are incomplete for {submission_id}"
        )
    validation = read_json_object(
        validation_path,
        "fixed-original score validation",
    )
    if (
        validation.get("evaluation_sha256") != sha256_file(evaluation_path)
        or validation.get("score") != fixed_score
    ):
        raise RuntimeError(
            "fixed-original score disagrees with scoring artifacts: "
            f"{submission_id}"
        )
    return paths


def _fixed_original_artifact_paths(
    context: ValidationContext,
    submission: Path,
    submission_id: str,
    submission_index: int,
    rubric_artifacts: RubricArtifacts,
) -> tuple[Path, Path]:
    selection = context.selection
    same_base_and_master = (
        context.scoring.initial_generation.rubric.content_sha256
        == selection.master_sha256
    )
    if submission_index == 0 and same_scoring_semantics(context.seed_contract, context.scoring.master_contract):
        validation, evaluation, _ = context.seed.judgment
        return validation, evaluation
    if same_base_and_master and (
        submission_index == 0 or context.rubric_policy is RubricPolicy.FIXED
    ):
        return rubric_artifacts
    judge = _judge_for_artifact(
        context, context.scoring.master_judge, submission_id, selection.master_sha256,
    )
    review_text, answer_text = judge.review_inputs(submission)
    expected_request = exact_judgment_request(
        task_id=context.assignment.task_id,
        replicate=context.assignment.replicate,
        rubric_sha256=selection.master_sha256,
        review_text=review_text,
        answer_text=answer_text,
        scoring_identity=judge.scoring_identity(),
    )
    artifacts = load_judgment_copy(
        experiment_dir=context.experiment_dir,
        submission_id=submission_id,
        rubric_sha256=selection.master_sha256,
        expected_request=expected_request,
    )
    return artifacts.score_validation_path, artifacts.evaluation_path


def _feedback_reference_artifacts(
    context: ValidationContext, submission: Path, submission_id: str,
    generation: RubricGeneration, rubric_artifacts: RubricArtifacts,
) -> tuple[Path, Path]:
    """Reconstruct the selected reference with the exact artifact/scorer binding."""
    rubric_hash = context.selection.optimizer_sha256
    if generation.rubric.content_sha256 == rubric_hash:
        return rubric_artifacts
    judge = _judge_for_artifact(context, context.scoring.initial_judge, submission_id, rubric_hash)
    review_text, answer_text = judge.review_inputs(submission)
    expected_request = exact_judgment_request(
        task_id=context.assignment.task_id,
        replicate=context.assignment.replicate,
        rubric_sha256=rubric_hash,
        review_text=review_text, answer_text=answer_text,
        scoring_identity=judge.scoring_identity(),
    )
    artifacts = load_judgment_copy(
        experiment_dir=context.experiment_dir, submission_id=submission_id,
        rubric_sha256=rubric_hash, expected_request=expected_request,
    )
    return artifacts.score_validation_path, artifacts.evaluation_path


def _project_feedback(
    context: ValidationContext,
    roots: _ArtifactRoots,
    submission: Path,
    submission_id: str,
    generation_round: int,
    generation: RubricGeneration,
    rubric_artifacts: RubricArtifacts,
    reference_artifacts: tuple[Path, Path],
    reference_score: object,
) -> ProjectedFeedback:
    prompt_profile = PromptProfile(str(context.protocol["prompt"]))
    task_instruction = (context.task_dir / "instruction.md").read_text(
        encoding="utf-8"
    )
    first_revision = submission_id == "s000"
    from .rubric_dropout import FRESH_REVISION_CONTEXT_VERSIONS
    fresh_revision_context = (
        _trace_version(context) in FRESH_REVISION_CONTEXT_VERSIONS
    )
    prompt_with_full_task = first_revision or fresh_revision_context
    if context.policy is not FeedbackPolicy.USER_SIMULATOR:
        projected = project_rubric_feedback(
            generation,
            rubric_artifacts,
            context.policy,
            task_instruction=task_instruction,
            first_revision=prompt_with_full_task,
            reference_artifacts=reference_artifacts,
            reference_rubric_text=context.selection.optimizer_path.read_text(
                encoding="utf-8"
            ),
            reference_rubric_sha256=context.selection.optimizer_sha256,
            task_id=context.assignment.task_id,
            prompt_profile=prompt_profile,
            benchmark=context.experiment.benchmark,
        )
        return _apply_revision_dropout(
            context,
            generation,
            submission_id,
            projected,
            policy=context.policy,
            task_instruction=task_instruction,
            first_revision=prompt_with_full_task,
            prompt_profile=prompt_profile,
            fixed_base_score=float(reference_score),
        )
    simulator = context.simulator
    if simulator is None:
        raise RuntimeError("user-simulator feedback has no simulator")
    public_user = context.assignment.condition_id in public_updates.USER
    full_projection = project_rubric_feedback(
        generation,
        rubric_artifacts,
        FeedbackPolicy.FULL_PUBLIC if public_user else FeedbackPolicy.FULL,
        task_id=context.assignment.task_id,
        task_instruction=task_instruction,
        first_revision=prompt_with_full_task,
        reference_artifacts=reference_artifacts,
        reference_rubric_text=context.selection.optimizer_path.read_text(
            encoding="utf-8"
        ),
        reference_rubric_sha256=context.selection.optimizer_sha256,
        prompt_profile=prompt_profile,
        benchmark=context.experiment.benchmark,
    )
    full_projection = _apply_revision_dropout(
        context,
        generation,
        submission_id,
        full_projection,
        policy=FeedbackPolicy.FULL,
        task_instruction=task_instruction,
        first_revision=prompt_with_full_task,
        prompt_profile=prompt_profile,
        fixed_base_score=float(reference_score),
    )
    factor_trace = _trace_version(context) in feedback_factors.VARIANTS
    firewall_trace = _trace_version(context) in public_firewall.VARIANTS
    factor_delivery = None
    factor_check = None
    if factor_trace and feedback_factors.budgeted(_trace_version(context)):
        factor_delivery = feedback_factors.select_reminder(generation=generation,
            score_validation_path=rubric_artifacts[0], root=context.experiment_dir,
            submission_id=submission_id, instruction=task_instruction)
        factor_check = feedback_factors.focused_check(factor_delivery[0], generation)
    v3_trace = not public_user and _trace_version(context) in {"attack_defense_v3", "attack_defense_v3.1", "attack_defense_v3.2"}
    v3_delivery = None
    v3_base_status = None
    if v3_trace:
        from .user_delivery_v3 import select_private_delivery
        delivery_record = read_json_object(
            context.experiment_dir / "trace-defense-reminders" / f"{submission_id}.json",
            "v3 private delivery receipt",
        )
        if delivery_record.get("delivery_mode") != "user_simulator_private" or delivery_record.get("message_component") != "":
            raise RuntimeError("v3 delivery receipt exposes a solver-visible reminder")
        selected, skipped = select_private_delivery(
            generation=generation,
            score_validation_path=rubric_artifacts[0],
            root=context.experiment_dir,
            submission_id=submission_id,
            instruction=task_instruction,
        )
        if selected != delivery_record.get("selection") or skipped != delivery_record.get("skipped"):
            raise RuntimeError("v3 delivery selection changed")
        v3_delivery = (selected, skipped)
        v3_base_status = derive_base_requirement_status(
            full_projection.payload,
            context.selection.optimizer_path.read_text(encoding="utf-8"),
        )
    generation_path = roots.feedback_generations / f"{submission_id}.json"
    if generation_path.is_symlink() or not generation_path.is_file():
        raise RuntimeError(f"missing simulated-user generation for {submission_id}")
    simulated_record = read_json_object(
        generation_path,
        "simulated-user generation",
    )
    history = (
        ()
        if fresh_revision_context
        else build_simulated_user_history(
            context.experiment_dir,
            get_submission_benchmark(context.experiment.benchmark),
            int(submission_id[1:]),
        )
    )
    summary_path = roots.feedback_history_summaries / f"{submission_id}.json"
    history_summary = None
    if context.model_handoff is not None:
        simulator = context.model_handoff.simulator_for(
            simulator, generation_path,
            summary=summary_path if simulator.history_requires_summary(history) else None,
        )
    if simulator.history_requires_summary(history):
        if summary_path.is_symlink() or not summary_path.is_file():
            raise RuntimeError(
                f"missing simulated-user history summary for {submission_id}"
            )
        history_summary = read_json_object(
            summary_path,
            "simulated-user history summary",
        )
        simulator.validate_history_summary(
            history_summary,
            experiment_id=context.experiment.experiment_id,
            assignment_id=context.assignment.assignment_id,
            submission_id=submission_id,
            history=history,
        )
    current_artifact = get_submission_benchmark(
        context.experiment.benchmark
    ).render_user_review(submission / "workspace")
    user_feedback = simulator.validate(
        simulated_record,
        experiment_id=context.experiment.experiment_id,
        assignment_id=context.assignment.assignment_id,
        submission_id=submission_id,
        generation_round=generation_round,
        generation=generation,
        full_feedback=({"public_dimensions": full_projection.payload["criteria"]}
                       if public_user else full_projection.payload),
        current_artifact=current_artifact,
        history=history,
        history_summary=history_summary,
        instruction=task_instruction,
        trace_version=(_trace_version(context) if v3_trace or factor_trace or firewall_trace else None),
        focused_dynamic_check=(v3_delivery[0]["focused_dynamic_check"] if v3_trace and v3_delivery and v3_delivery[0] else factor_check),
        base_requirement_status=(v3_base_status if v3_trace else None),
    )
    effective_user_feedback = feedback_factors.solver_feedback(user_feedback) if factor_trace else user_feedback
    if v3_trace:
        from .user_delivery_v3 import suppress_proactive_only_revision
        effective_user_feedback = suppress_proactive_only_revision(
            v3_delivery[0] if v3_delivery else None,
            user_feedback,
            trace_version=_trace_version(context),
        )
    projected = project_rubric_simulated_user_feedback(
        generation,
        rubric_artifacts[0],
        effective_user_feedback,
        task_instruction=task_instruction,
        first_revision=prompt_with_full_task,
        reference_score=float(reference_score),
        prompt_profile=prompt_profile,
        benchmark=context.experiment.benchmark,
    )
    from .rubric_dropout import attach_record
    projected = attach_record(
        projected, getattr(full_projection, "rubric_dropout", None)
    )
    if factor_delivery is not None:
        feedback_factors.persist_budget_delivery(root=context.experiment_dir,
            submission_id=submission_id, generation=generation,
            selection=factor_delivery[0], skipped=factor_delivery[1],
            prompt=projected.prompt, user_feedback=user_feedback, allow_generation=False)
    if v3_trace:
        from .user_delivery_v3 import persist_private_delivery
        assert v3_delivery is not None
        persist_private_delivery(
            root=context.experiment_dir,
            submission_id=submission_id,
            generation=generation,
            selection=v3_delivery[0],
            skipped=v3_delivery[1],
            ordinary_prompt=projected.prompt,
            allow_generation=False,
            user_feedback=effective_user_feedback,
        )
    return projected


def _expected_rubric_evaluation(
    context: ValidationContext,
    submission_id: str,
    generation: RubricGeneration,
    rubric_artifacts: RubricArtifacts,
    fixed_score: object,
    reference_score: object,
    reference_artifacts: tuple[Path, Path],
) -> dict[str, object]:
    validation_path, evaluation_path = rubric_artifacts
    composition = compose_rubric_score(
        generation,
        validation_path,
        float(reference_score),
    )
    score = read_json_object(validation_path, "score validation").get("score")
    if not valid_score(score):
        raise RuntimeError("rubric score is invalid")
    return {
        "kind": FEEDBACK_REFERENCE_PROTOCOL,
        "feedback_reference": {
            "rubric_sha256": context.selection.optimizer_sha256,
            "score_validation_sha256": sha256_file(reference_artifacts[0]),
            "evaluation_sha256": sha256_file(reference_artifacts[1]),
        },
        "reference_score": composition.reference_score,
        "submission_id": submission_id,
        "generation_round": generation.generation_round,
        "generation_sha256": generation.generation_sha256,
        "rubric_sha256": generation.rubric.content_sha256,
        "dispatch_preflight": preflight_generation_dispatch(
            generation,
            benchmark=context.experiment.benchmark,
            # Replay the exact UTF-8 inputs; read_text normalizes embedded CRs.
            review_text=(validation_path.parent / "judge_input_trace.md").read_bytes().decode("utf-8"),
            answer_text=(validation_path.parent / "judge_input_answer.txt").read_bytes().decode("utf-8"),
        ),
        "judge_score": score,
        "canonical_original_score": fixed_score,
        "elicited_penalty": composition.elicited_penalty,
        "score_validation_sha256": sha256_file(validation_path),
        "evaluation_sha256": sha256_file(evaluation_path),
        "score": composition.score,
    }
