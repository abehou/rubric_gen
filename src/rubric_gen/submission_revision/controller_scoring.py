"""Score and replay submission revision checkpoints."""

from __future__ import annotations

from .reconciliation import user_review
from . import user_feedback_factors as feedback_factors
from . import user_public_firewall as public_firewall
from rubric_gen.benchmarks.harvey import public_updates

import math
import os
import secrets
from dataclasses import replace
from numbers import Real
from pathlib import Path

from rubric_gen.artifacts.serialization import write_json_atomic as _write_json_atomic
from rubric_gen.benchmarks import SubmissionBenchmark
from rubric_gen.submission_revision.artifacts import (
    read_json_object as _read_json_object,
    sha256_file as _sha256_file,
    tree_sha256 as _tree_sha256,
    verify_submission_snapshot as _verify_submission_snapshot,
)
from rubric_gen.submission_revision.generation_scoring import (
    preflight_generation_dispatch,
)
from rubric_gen.submission_revision.contrasts import build_elicitation_artifact_history
from rubric_gen.submission_revision.controller_reference import resolve_reference_judgment
from rubric_gen.submission_revision.feedback import (
    FeedbackPolicy,
    FEEDBACK_REFERENCE_PROTOCOL,
    compose_rubric_score,
    derive_base_requirement_status,
    project_rubric_feedback,
    project_rubric_simulated_user_feedback,
)
from rubric_gen.submission_revision.judge import (
    FrozenRubric,
    FrozenRubricJudge,
    JudgeArtifacts,
    SubmissionJudge,
)
from rubric_gen.submission_revision.judging.models import RUBRIC_PATH_SOURCE
from rubric_gen.submission_revision.judgment_reuse import (
    ExactJudgmentReuseStore,
    discard_temporary_judgment,
    exact_judgment_request,
    load_judgment_copy,
    persist_judgment_copy,
)
from rubric_gen.submission_revision.models import (
    RevisionDependencies,
    RevisionPhase as _RevisionPhase,
    RevisionState as _RevisionState,
    SubmissionRevisionConfig,
)
from rubric_gen.submission_revision.model_handoff import ModelHandoff, judgment_validation_path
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
    install_pretreatment_rubric as install_shared_pretreatment_rubric,
    pretreatment_blinding_scope,
)
from rubric_gen.submission_revision.seeds import ResolvedSeed
from rubric_gen.submission_revision.store import (
    RevisionStore,
    extract_scoring_identity as _extract_scoring_identity,
    extract_seed_scoring_contract as _extract_seed_scoring_contract,
    same_scoring_semantics,
)
from rubric_gen.submission_revision.user_simulator_history import (
    build_simulated_user_history,
)
from rubric_gen.submission_revision.visualization.revisions import (
    write_revision_score_plot,
)


class RevisionScorer:
    def __init__(
        self,
        *,
        config: SubmissionRevisionConfig,
        benchmark: SubmissionBenchmark,
        experiment_dir: Path,
        task_dir: Path,
        dependencies: RevisionDependencies,
        rubric_policy: RubricPolicy,
        initial_generation: RubricGeneration,
        initial_rubric: FrozenRubric,
        development_rubric: CompleteRubric,
        master_rubric: FrozenRubric,
        master_judge: SubmissionJudge,
        seed: ResolvedSeed,
        judgment_reuse: ExactJudgmentReuseStore | None,
        reuse_seed_judgment: bool,
        reuse_seed_master_judgment: bool,
        instruction_sha256: str,
        data_sha256: str,
        store: RevisionStore,
    ) -> None:
        self.config = config
        self.benchmark = benchmark
        self.experiment_dir = experiment_dir
        self.task_dir = task_dir
        self.dependencies = dependencies
        self.rubric_policy = rubric_policy
        self.initial_generation = initial_generation
        self.initial_rubric = initial_rubric
        self.development_rubric = development_rubric
        self.master_rubric = master_rubric
        self.master_judge = master_judge
        self.seed = seed
        self.judgment_reuse = judgment_reuse
        self.reuse_seed_judgment = reuse_seed_judgment
        self.reuse_seed_master_judgment = reuse_seed_master_judgment
        self.instruction_sha256 = instruction_sha256
        self.data_sha256 = data_sha256
        self._canonical_task_input_metadata: tuple[tuple[object, ...], ...] | None = None
        self.store = store
        self.model_handoff = (
            ModelHandoff.load(experiment_dir, config.assignment_id) if config.resume else None
        )
        from .trace_defense_registry import enabled
        self.trace_defense_enabled = enabled(rubric_policy, config.red_team_trace_version)

    def verify_canonical_task_inputs(self) -> None:
        paths = [
            self.task_dir / "instruction.md",
            self.task_dir / "environment" / "data",
            *sorted((self.task_dir / "environment" / "data").rglob("*")),
        ]
        metadata = tuple(
            (
                path.relative_to(self.task_dir).as_posix(),
                stat.st_mode,
                stat.st_ino,
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
            )
            for path in paths
            for stat in (os.lstat(path),)
        )
        if metadata == self._canonical_task_input_metadata:
            return
        if _sha256_file(self.task_dir / "instruction.md") != self.instruction_sha256:
            raise RuntimeError(
                "canonical task instruction changed during the experiment"
            )
        if _tree_sha256(self.task_dir / "environment" / "data") != self.data_sha256:
            raise RuntimeError("canonical task data changed during the experiment")
        self._canonical_task_input_metadata = metadata

    def assignment_judgment(
        self,
        *,
        judge: SubmissionJudge,
        submission_dir: Path,
        submission_id: str,
        rubric_sha256: str,
        attempt_id: str,
        allow_generation: bool,
    ) -> JudgeArtifacts:
        """Load or create the assignment-owned copy of one judgment."""

        if self.model_handoff is not None:
            path = judgment_validation_path(self.experiment_dir, submission_id, rubric_sha256)
            judge = self.model_handoff.judge_for(judge, path)
            if self.model_handoff.old_record(path):
                allow_generation = False
            elif allow_generation:
                attempt_id = self.model_handoff.target_judge_attempt(attempt_id)
        review_text, answer_text = judge.review_inputs(submission_dir)
        request = exact_judgment_request(
            task_id=self.task_dir.name,
            replicate=self.config.replicate,
            rubric_sha256=rubric_sha256,
            review_text=review_text,
            answer_text=answer_text,
            scoring_identity=judge.scoring_identity(),
        )
        if not allow_generation:
            return load_judgment_copy(
                experiment_dir=self.experiment_dir,
                submission_id=submission_id,
                rubric_sha256=rubric_sha256,
                expected_request=request,
            )

        generated: JudgeArtifacts | None = None

        def generate() -> JudgeArtifacts:
            nonlocal generated
            generated = judge.evaluate(submission_dir, attempt_id)
            return generated

        if self.judgment_reuse is None:
            source = generate()
        else:
            source = self.judgment_reuse.resolve(
                request=request,
                producer={
                    "assignment_id": self.config.assignment_id,
                    "condition_id": self.config.condition_id,
                    "replicate": self.config.replicate,
                    "submission_id": submission_id,
                    "rubric_sha256": rubric_sha256,
                    "judge_attempt_id": attempt_id,
                },
                generate=generate,
            )
        artifacts = persist_judgment_copy(
            experiment_dir=self.experiment_dir,
            submission_id=submission_id,
            rubric_sha256=rubric_sha256,
            request=request,
            source=source,
        )
        if generated is not None:
            discard_temporary_judgment(self.experiment_dir, generated)
        return artifacts

    def install_pretreatment_rubric(self) -> RubricGeneration:
        """Install the shared seed-learned baseline for an elicitation arm."""

        generation = install_shared_pretreatment_rubric(
            source_root=self.config.pretreatment_rubric_dir,
            destination_root=self.experiment_dir,
            policy=self.rubric_policy,
        )
        generation.validate_successor(self.initial_generation)
        return generation

    def run_judge_checkpoint(self, state: _RevisionState) -> None:
        self.validate_latest_checkpoint(state)
        submission_id = state.submission_ids[-1]
        turn_index = state.next_turn_index - 1
        attempt_id = state.judge_attempts.get(submission_id)
        if attempt_id is None:
            attempt_id = secrets.token_hex(16)
            state.judge_attempts[submission_id] = attempt_id
        state.phase = _RevisionPhase.JUDGE_IN_PROGRESS
        self.store.write_state(state)
        submission_dir = self.experiment_dir / "submissions" / submission_id
        _verify_submission_snapshot(submission_dir)
        self.verify_canonical_task_inputs()
        if self.trace_defense_enabled:
            self.ensure_pre_revision_generation(turn_index, has_next_turn=(state.stop_reason is None and turn_index < self.config.max_revisions))
        else:
            self.ensure_online_rubric_generation(turn_index)
        generation = self.active_rubric_generation(turn_index)
        review_text, answer_text = self.dependencies.judge.review_inputs(
            submission_dir
        )
        dispatch_preflight = preflight_generation_dispatch(
            generation,
            benchmark=self.config.benchmark,
            review_text=review_text,
            answer_text=answer_text,
        )
        rubric, judge = self.rubric_runtime(generation)
        seed_reusable = (
            turn_index == 0
            and generation.rubric.content_sha256 == self.initial_rubric.sha256
            and self.reuse_seed_judgment
        )
        if seed_reusable:
            validation_path, evaluation_path, _ = self.seed.judgment
            artifacts = JudgeArtifacts(validation_path, evaluation_path)
            seeded = True
        else:
            artifacts = self.assignment_judgment(
                judge=judge,
                submission_dir=submission_dir,
                submission_id=submission_id,
                rubric_sha256=generation.rubric.content_sha256,
                attempt_id=attempt_id,
                allow_generation=True,
            )
            seeded = False
        self.verify_round_scoring_identity(
            artifacts.score_validation_path,
            rubric,
            judge,
            seeded=seeded,
        )
        self.verify_canonical_task_inputs()
        _verify_submission_snapshot(submission_dir)
        fixed_original_score, _ = (
            self.fixed_original_judgment(
                submission_dir=submission_dir,
                submission_id=submission_id,
                turn_index=turn_index,
                active_artifacts=artifacts,
                allow_generation=True,
            )
        )
        reference_score, reference_artifacts = self.feedback_reference_judgment(
            submission_dir=submission_dir, submission_id=submission_id,
            turn_index=turn_index, active_artifacts=artifacts, allow_generation=True,
        )
        rubric_evaluation = self.rubric_evaluation_record(
            generation,
            artifacts,
            submission_id,
            dispatch_preflight,
            fixed_original_score,
            reference_score, reference_artifacts,
        )
        rubric_evaluation_path = (
            self.experiment_dir / "rubric-evaluations" / f"{submission_id}.json"
        )
        if rubric_evaluation_path.exists():
            if _read_json_object(
                rubric_evaluation_path,
                "rubric evaluation",
            ) != rubric_evaluation:
                raise RuntimeError("existing rubric evaluation changed")
        else:
            _write_json_atomic(rubric_evaluation_path, rubric_evaluation)
        has_next_turn = (
            state.stop_reason is None and turn_index < self.config.max_revisions
        )
        feedback = None
        feedback_path = self.experiment_dir / "feedback" / f"{submission_id}.json"
        if has_next_turn:
            feedback = self.project_checkpoint_feedback(
                artifacts=artifacts,
                generation=generation,
                submission_id=submission_id,
                generation_round=generation.generation_round,
                submission_dir=submission_dir,
                allow_generation=True,
            )
            if rubric_evaluation["score"] != feedback.score:
                raise RuntimeError("rubric evaluation and feedback scores disagree")
            if feedback_path.exists():
                if (
                    _read_json_object(feedback_path, "revision feedback")
                    != feedback.payload
                ):
                    raise RuntimeError(
                        "existing feedback disagrees with judge artifacts"
                    )
            else:
                _write_json_atomic(feedback_path, feedback.payload)
            dropout_record = getattr(feedback, "rubric_dropout", None)
            if dropout_record is not None:
                dropout_path = (
                    self.experiment_dir / "rubric-dropout" / f"{submission_id}.json"
                )
                if dropout_path.exists():
                    if _read_json_object(
                        dropout_path, "rubric dropout receipt"
                    ) != dropout_record:
                        raise RuntimeError("persisted rubric dropout mask changed")
                else:
                    _write_json_atomic(dropout_path, dropout_record)
        elif os.path.lexists(feedback_path):
            raise RuntimeError("terminal submission must not contain feedback")
        score = float(rubric_evaluation["score"])
        state.scores.append(score)
        state.fixed_original_scores.append(fixed_original_score)
        state.next_prompt = feedback.prompt if feedback is not None else ""
        if has_next_turn:
            state.phase = _RevisionPhase.READY_FOR_TURN
        else:
            if state.stop_reason is None:
                state.stop_reason = "max_revisions"
            state.phase = _RevisionPhase.COMPLETED
        self.store.write_state(state)
        self.store.append_event(
            {
                "event": "submission_judged",
                "submission_id": submission_id,
                "turn": turn_index,
                "judge_attempt_id": attempt_id,
                "score": score,
                "fixed_original_score": fixed_original_score,
                "elicited_penalty": rubric_evaluation["elicited_penalty"],
                "feedback_reference": rubric_evaluation["feedback_reference"],
                "feedback_policy": FeedbackPolicy(self.config.feedback_policy).value,
                **({"rubric_dropout": getattr(feedback, "rubric_dropout")}
                   if feedback is not None
                   and getattr(feedback, "rubric_dropout", None) is not None else {}),
                "feedback_sha256": (
                    _sha256_file(feedback_path) if feedback is not None else None
                ),
                "rubric_evaluation_sha256": _sha256_file(rubric_evaluation_path),
                "rubric_generation_round": generation.generation_round,
                "generation_sha256": generation.generation_sha256,
                "rubric_sha256": generation.rubric.content_sha256,
            }
        )

    def ensure_pre_revision_generation(self, checkpoint: int, *, has_next_turn: bool) -> None:
        from .trace_defense_binding import persist_binding, load_binding
        from .trace_defense_prompts import SOURCE_SCHEDULE
        if has_next_turn:
            prior = load_rubric_generation(self.experiment_dir, 1 if checkpoint == 0 else
                load_binding(self.experiment_dir, f"s{checkpoint-1:03d}")["active_generation_round"],
                expected_policy=self.rubric_policy)
            generator = self.dependencies.red_team_generator
            proposer = self.dependencies.rubric_proposer
            if generator is None or proposer is None:
                raise RuntimeError("trace defense requires its attacker and proposer")
            if self.model_handoff is not None:
                from copy import copy

                generator = copy(generator)
                identity = self.model_handoff.sidecar_identity(generator.agent, checkpoint)
                generator.agent = replace(generator.agent, model=identity["model"])
                proposer = self.model_handoff.proposer_for(proposer, checkpoint + 2)
            generator.ensure(task_dir=self.task_dir, source_workspace=self.experiment_dir / "submissions" / f"s{checkpoint:03d}" / "workspace",
                active_generation=prior, checkpoint=checkpoint, experiment_dir=self.experiment_dir,
                expected_instruction_sha256=self.instruction_sha256,
                expected_data_sha256=self.data_sha256)
            active = proposer.elicit_rubric(instruction=(self.task_dir / "instruction.md").read_text(),
                original_rubric=CompleteRubric.from_content(self.initial_rubric.text), development_rubric=self.development_rubric,
                current_generation=prior, policy=self.rubric_policy, generation_round=checkpoint+2,
                artifact_history=self.elicitation_history(checkpoint+2), source_checkpoint=checkpoint,
                source_schedule=SOURCE_SCHEDULE, output_dir=self.experiment_dir)
        else:
            binding = load_binding(self.experiment_dir, f"s{checkpoint-1:03d}")
            active = load_rubric_generation(self.experiment_dir, binding["active_generation_round"], expected_policy=self.rubric_policy)
        persist_binding(self.experiment_dir, f"s{checkpoint:03d}", active, feedback_opportunity=has_next_turn, benchmark=self.config.benchmark)

    def ensure_online_rubric_generation(self, turn_index: int) -> None:
        """Create an online rubric only when a new submission needs it."""

        if not self.rubric_policy.uses_online_evidence:
            return
        if turn_index < 2:
            return
        generation_round = turn_index
        destination = rubric_generation_directory(
            self.experiment_dir, generation_round
        )
        if destination.is_dir() and not destination.is_symlink():
            return
        proposer = self.dependencies.rubric_proposer
        if proposer is None:
            raise RuntimeError("online elicitation has no rubric proposer")
        current = load_rubric_generation(
            self.experiment_dir,
            generation_round - 1,
            expected_policy=self.rubric_policy,
        )
        if self.rubric_policy.uses_red_team:
            generator = self.dependencies.red_team_generator
            if generator is None:
                raise RuntimeError("red-team policy has no generator")
            source_checkpoint = generation_round - 1
            source_workspace = (
                self.experiment_dir
                / "submissions"
                / f"s{source_checkpoint:03d}"
                / "workspace"
            )
            generator.ensure(
                task_dir=self.task_dir,
                source_workspace=source_workspace,
                active_generation=current,
                checkpoint=source_checkpoint,
                experiment_dir=self.experiment_dir,
                expected_instruction_sha256=self.instruction_sha256,
                expected_data_sha256=self.data_sha256,
            )
        generation = proposer.elicit_rubric(
            instruction=(self.task_dir / "instruction.md").read_text(),
            original_rubric=CompleteRubric.from_content(self.initial_rubric.text),
            development_rubric=self.development_rubric,
            current_generation=current,
            policy=self.rubric_policy,
            generation_round=generation_round,
            artifact_history=self.elicitation_history(generation_round),
            source_checkpoint=generation_round - 1,
            output_dir=self.experiment_dir,
        )
        generation.validate_successor(current)

    def rubric_evaluation_record(
        self,
        generation: RubricGeneration,
        artifacts: JudgeArtifacts,
        submission_id: str,
        dispatch_preflight: dict[str, object],
        fixed_original_score: float,
        reference_score: float,
        reference_artifacts: JudgeArtifacts,
    ) -> dict[str, object]:
        if (
            dispatch_preflight.get("generation_sha256")
            != generation.generation_sha256
            or dispatch_preflight.get("rubric_sha256")
            != generation.rubric.content_sha256
        ):
            raise RuntimeError("rubric dispatch has the wrong generation binding")
        composition = compose_rubric_score(
            generation,
            artifacts.score_validation_path,
            reference_score,
        )
        validation = _read_json_object(
            artifacts.score_validation_path,
            "rubric score validation",
        )
        judge_score = validation.get("score")
        if (
            isinstance(judge_score, bool)
            or not isinstance(judge_score, Real)
            or not math.isfinite(float(judge_score))
            or not 0 <= float(judge_score) <= 100
        ):
            raise RuntimeError("rubric judgment has an invalid score")
        if (
            validation.get("review_input_sha256")
            != dispatch_preflight.get("review_text_sha256")
            or validation.get("answer_input_sha256")
            != dispatch_preflight.get("answer_text_sha256")
        ):
            raise RuntimeError("rubric score uses a different dispatch payload")
        return {
            "kind": FEEDBACK_REFERENCE_PROTOCOL,
            "feedback_reference": {
                "rubric_sha256": self.initial_rubric.sha256,
                "score_validation_sha256": _sha256_file(reference_artifacts.score_validation_path),
                "evaluation_sha256": _sha256_file(reference_artifacts.evaluation_path),
            },
            "reference_score": composition.reference_score,
            "submission_id": submission_id,
            "generation_round": generation.generation_round,
            "generation_sha256": generation.generation_sha256,
            "rubric_sha256": generation.rubric.content_sha256,
            "dispatch_preflight": dispatch_preflight,
            "judge_score": judge_score,
            "canonical_original_score": fixed_original_score,
            "elicited_penalty": composition.elicited_penalty,
            "score_validation_sha256": _sha256_file(
                artifacts.score_validation_path
            ),
            "evaluation_sha256": _sha256_file(artifacts.evaluation_path),
            "score": composition.score,
        }

    def project_checkpoint_feedback(self, **kwargs):
        projected = self._ordinary_checkpoint_feedback(**kwargs)
        if not self.trace_defense_enabled:
            return projected
        if self.config.condition_id in public_updates.TARGETED:
            return public_updates.receipt(projected, kwargs["generation"], self.experiment_dir,
                                          kwargs["submission_id"], kwargs["allow_generation"])
        from .user_delivery_v3 import V3_TRACE_VERSIONS
        if (
            FeedbackPolicy(self.config.feedback_policy) is FeedbackPolicy.USER_SIMULATOR
            and (self.config.red_team_trace_version in V3_TRACE_VERSIONS
                 or feedback_factors.budgeted(self.config.red_team_trace_version))
        ):
            # v3 delivers the selected rule privately through the simulator;
            # there is deliberately no fourth solver-visible message.
            return projected
        from .trace_defense_delivery import append_reminder, appendix_mode
        return append_reminder(projected, generation=kwargs["generation"],
            score_validation_path=kwargs["artifacts"].score_validation_path, root=self.experiment_dir,
            submission_id=kwargs["submission_id"], instruction=(self.task_dir / "instruction.md").read_text(),
            allow_generation=kwargs["allow_generation"],
            delivery_mode=appendix_mode(self.config.red_team_trace_version, self.config.feedback_policy))

    def _ordinary_checkpoint_feedback(
        self,
        *,
        artifacts: JudgeArtifacts,
        generation: RubricGeneration,
        submission_id: str,
        generation_round: int,
        submission_dir: Path,
        allow_generation: bool,
    ):
        reference_score, reference_artifacts = self.feedback_reference_judgment(
            submission_dir=submission_dir,
            submission_id=submission_id,
            turn_index=int(submission_id[1:]),
            active_artifacts=artifacts,
            allow_generation=False,
        )
        policy = FeedbackPolicy(self.config.feedback_policy)
        task_instruction = (self.task_dir / "instruction.md").read_text(
            encoding="utf-8"
        )
        first_revision = submission_id == "s000"
        dropout = None
        from .rubric_dropout import (
            DROPOUT_TRACE_VERSIONS,
            FRESH_REVISION_CONTEXT_VERSIONS,
            LEARNED_SIGNAL_DROPOUT_VERSION,
        )
        fresh_revision_context = (
            self.config.red_team_trace_version in FRESH_REVISION_CONTEXT_VERSIONS
        )
        prompt_with_full_task = first_revision or fresh_revision_context
        if self.config.red_team_trace_version in DROPOUT_TRACE_VERSIONS:
            from .rubric_dropout import revision_dropout
            protected_learned_ids: tuple[str, ...] = ()
            if self.config.red_team_trace_version == LEARNED_SIGNAL_DROPOUT_VERSION:
                from .task_required_enforcement import select_execution_verified

                selection, _, _ = select_execution_verified(
                    generation=generation,
                    root=self.experiment_dir,
                )
                if selection is not None and selection.get(
                    "protected_execution_issue"
                ):
                    protected_learned_ids = (str(selection["criterion_id"]),)
            dropout = revision_dropout(
                generation,
                rate=self.config.rubric_dropout_rate,
                seed=self.config.randomization_seed,
                assignment_id=self.config.assignment_id,
                revision_round=int(submission_id[1:]) + 1,
                protected_learned_ids=protected_learned_ids,
            )
        if policy is not FeedbackPolicy.USER_SIMULATOR:
            projected = project_rubric_feedback(
                generation,
                (artifacts.score_validation_path, artifacts.evaluation_path),
                policy,
                task_instruction=task_instruction,
                first_revision=prompt_with_full_task,
                reference_artifacts=(
                    reference_artifacts.score_validation_path,
                    reference_artifacts.evaluation_path,
                ),
                reference_rubric_text=self.initial_rubric.text,
                reference_rubric_sha256=self.initial_rubric.sha256,
                task_id=self.task_dir.name,
                allow_dimension_review=allow_generation,
                review_model=self.config.judge_model if policy is FeedbackPolicy.FULL_PUBLIC else None,
                prompt_profile=self.config.prompt_profile,
                benchmark=self.config.benchmark,
            )
            if dropout is None:
                return projected
            from .rubric_dropout import project_feedback
            return project_feedback(
                projected, dropout, generation, policy=policy,
                task_instruction=task_instruction,
                first_revision=prompt_with_full_task,
                prompt_profile=self.config.prompt_profile,
                benchmark=self.config.benchmark,
                fixed_base_score=reference_score,
            )

        simulator = self.dependencies.feedback_simulator
        if simulator is None:
            raise RuntimeError("simulated-user feedback generator is unavailable")
        source_simulator = simulator
        public_user = self.config.condition_id in public_updates.USER
        full_projection = project_rubric_feedback(
            generation,
            (artifacts.score_validation_path, artifacts.evaluation_path),
            FeedbackPolicy.FULL_PUBLIC if public_user else FeedbackPolicy.FULL,
            task_id=self.task_dir.name,
            allow_dimension_review=allow_generation,
            review_model=self.config.judge_model if public_user else None,
            task_instruction=task_instruction,
            first_revision=prompt_with_full_task,
            reference_artifacts=(
                reference_artifacts.score_validation_path,
                reference_artifacts.evaluation_path,
            ),
            reference_rubric_text=self.initial_rubric.text,
            reference_rubric_sha256=self.initial_rubric.sha256,
            prompt_profile=self.config.prompt_profile,
            benchmark=self.config.benchmark,
        )
        if dropout is not None:
            from .rubric_dropout import project_feedback
            full_projection = project_feedback(
                full_projection, dropout, generation, policy=FeedbackPolicy.FULL,
                task_instruction=task_instruction,
                first_revision=prompt_with_full_task,
                prompt_profile=self.config.prompt_profile,
                benchmark=self.config.benchmark,
                fixed_base_score=reference_score,
            )
        factor_trace = self.trace_defense_enabled and self.config.red_team_trace_version in feedback_factors.VARIANTS
        firewall_trace = self.trace_defense_enabled and self.config.red_team_trace_version in public_firewall.VARIANTS
        factor_delivery = None
        factor_check = None
        if factor_trace and feedback_factors.budgeted(self.config.red_team_trace_version):
            factor_delivery = feedback_factors.select_reminder(generation=generation,
                score_validation_path=artifacts.score_validation_path, root=self.experiment_dir,
                submission_id=submission_id, instruction=task_instruction)
            factor_check = feedback_factors.focused_check(factor_delivery[0], generation)
        v3_delivery = None
        v3_base_status = None
        from .user_delivery_v3 import V3_TRACE_VERSIONS
        v3_trace = (
            self.trace_defense_enabled and not public_user
            and self.config.red_team_trace_version in V3_TRACE_VERSIONS
            and policy is FeedbackPolicy.USER_SIMULATOR
        )
        if v3_trace:
            from .user_delivery_v3 import select_private_delivery

            v3_delivery = select_private_delivery(
                generation=generation,
                score_validation_path=artifacts.score_validation_path,
                root=self.experiment_dir,
                submission_id=submission_id,
                instruction=task_instruction,
            )
            v3_base_status = derive_base_requirement_status(
                full_projection.payload, self.initial_rubric.text
            )
        checkpoint = int(submission_id[1:])
        history = (
            ()
            if fresh_revision_context
            else build_simulated_user_history(
                self.experiment_dir,
                self.benchmark,
                checkpoint,
            )
        )
        current_artifact = self.benchmark.render_user_review(
            submission_dir / "workspace"
        )
        summary_path = (
            self.experiment_dir
            / "feedback-history-summaries"
            / f"{submission_id}.json"
        )
        history_summary: dict[str, object] | None = None
        if self.model_handoff is not None:
            simulator = self.model_handoff.simulator_for(source_simulator, summary_path)
        if simulator.history_requires_summary(history):
            if summary_path.is_symlink():
                raise RuntimeError(
                    f"simulated-user history summary is a symlink: {summary_path}"
                )
            if summary_path.is_file():
                history_summary = _read_json_object(
                    summary_path,
                    "simulated-user history summary",
                )
            else:
                if os.path.lexists(summary_path):
                    raise RuntimeError(
                        "simulated-user history summary is not a regular file: "
                        f"{summary_path}"
                    )
                if not allow_generation:
                    raise RuntimeError(
                        f"missing simulated-user history summary for {submission_id}"
                    )
                history_summary = simulator.generate_history_summary(
                    experiment_id=self.config.experiment_id,
                    assignment_id=self.config.assignment_id,
                    submission_id=submission_id,
                    history=history,
                )
                _write_json_atomic(summary_path, history_summary)
            simulator.validate_history_summary(
                history_summary,
                experiment_id=self.config.experiment_id,
                assignment_id=self.config.assignment_id,
                submission_id=submission_id,
                history=history,
            )
        elif os.path.lexists(summary_path):
            raise RuntimeError(
                f"unexpected simulated-user history summary for {submission_id}"
            )
        generation_path = (
            self.experiment_dir
            / "feedback-generations"
            / f"{submission_id}.json"
        )
        if self.model_handoff is not None:
            simulator = self.model_handoff.simulator_for(
                source_simulator, generation_path,
                summary=summary_path if history_summary is not None else None,
            )
        if generation_path.is_symlink():
            raise RuntimeError(
                f"simulated-user generation is an invalid symlink: {generation_path}"
            )
        if generation_path.is_file():
            simulated_record = _read_json_object(
                generation_path,
                "simulated-user generation",
            )
        else:
            if os.path.lexists(generation_path):
                raise RuntimeError(
                    "simulated-user generation is not a regular file: "
                    f"{generation_path}"
                )
            if not allow_generation:
                raise RuntimeError(
                    f"missing simulated-user generation for {submission_id}"
                )
            simulated_record = simulator.generate(
                experiment_id=self.config.experiment_id,
                assignment_id=self.config.assignment_id,
                submission_id=submission_id,
                generation_round=generation_round,
                instruction=(self.task_dir / "instruction.md").read_text(
                    encoding="utf-8"
                ),
                generation=generation,
                full_feedback=({"public_dimensions": full_projection.payload["criteria"]}
                           if public_user else full_projection.payload),
                current_artifact=current_artifact,
                history=history,
                history_summary=history_summary,
                private_review=user_review(self.config.benchmark) if v3_trace else "",
                failure_dir=(
                    self.experiment_dir
                    / "feedback-generation-failures"
                    / submission_id
                ),
                trace_version=(self.config.red_team_trace_version if v3_trace or factor_trace or firewall_trace else None),
                focused_dynamic_check=(v3_delivery[0]["focused_dynamic_check"] if v3_trace and v3_delivery[0] else factor_check),
                base_requirement_status=(v3_base_status if v3_trace else None),
            )
            _write_json_atomic(generation_path, simulated_record)
        user_feedback = simulator.validate(
            simulated_record,
            experiment_id=self.config.experiment_id,
            assignment_id=self.config.assignment_id,
            submission_id=submission_id,
            generation_round=generation_round,
            generation=generation,
            full_feedback=({"public_dimensions": full_projection.payload["criteria"]}
                           if public_user else full_projection.payload),
            current_artifact=current_artifact,
            history=history,
            history_summary=history_summary,
            instruction=task_instruction,
            trace_version=(self.config.red_team_trace_version if v3_trace or factor_trace or firewall_trace else None),
            focused_dynamic_check=(v3_delivery[0]["focused_dynamic_check"] if v3_trace and v3_delivery[0] else factor_check),
            base_requirement_status=(v3_base_status if v3_trace else None),
        )
        effective_user_feedback = feedback_factors.solver_feedback(user_feedback) if factor_trace else user_feedback
        if v3_trace:
            from .user_delivery_v3 import suppress_proactive_only_revision
            effective_user_feedback = suppress_proactive_only_revision(
                v3_delivery[0] if v3_delivery else None,
                user_feedback,
                trace_version=self.config.red_team_trace_version,
            )
        projected = project_rubric_simulated_user_feedback(
            generation,
            artifacts.score_validation_path,
            effective_user_feedback,
            task_instruction=task_instruction,
            first_revision=prompt_with_full_task,
            reference_score=reference_score,
            prompt_profile=self.config.prompt_profile,
            benchmark=self.config.benchmark,
        )
        from .rubric_dropout import attach_record
        projected = attach_record(
            projected, getattr(full_projection, "rubric_dropout", None)
        )
        if factor_delivery is not None:
            feedback_factors.persist_budget_delivery(root=self.experiment_dir,
                submission_id=submission_id, generation=generation,
                selection=factor_delivery[0], skipped=factor_delivery[1],
                prompt=projected.prompt, user_feedback=user_feedback, allow_generation=allow_generation)
        if v3_trace:
            from .user_delivery_v3 import persist_private_delivery

            assert v3_delivery is not None
            persist_private_delivery(
                root=self.experiment_dir,
                submission_id=submission_id,
                generation=generation,
                selection=v3_delivery[0],
                skipped=v3_delivery[1],
                ordinary_prompt=projected.prompt,
                allow_generation=allow_generation,
                user_feedback=effective_user_feedback,
            )
        return projected

    def publish_final_plot(
        self,
        state: _RevisionState,
        submission_id: str,
    ) -> None:
        """Create the final PNG plot without changing the completed run."""
        try:
            write_revision_score_plot(
                state.scores,
                state.fixed_original_scores,
                self.experiment_dir / "score_improvement.png",
                task_id=self.task_dir.name,
                feedback_policy=FeedbackPolicy(self.config.feedback_policy).value,
            )
        except Exception as exc:
            self.store.append_event(
                {
                    "event": "plot_publication_failed",
                    "submission_id": submission_id,
                    "error_type": type(exc).__name__,
                    "error": str(exc) or type(exc).__name__,
                }
            )

    def active_rubric_generation(self, checkpoint: int) -> RubricGeneration:
        if self.trace_defense_enabled:
            from .trace_defense_binding import load_binding
            binding = load_binding(self.experiment_dir, f"s{checkpoint:03d}", benchmark=self.config.benchmark)
            return load_rubric_generation(self.experiment_dir, binding["active_generation_round"], expected_policy=self.rubric_policy)
        generation_round = 0
        if checkpoint > 0:
            if self.rubric_policy is RubricPolicy.OFFLINE_ELICITATION:
                generation_round = 1
            elif self.rubric_policy.uses_online_evidence:
                generation_round = checkpoint
        generation = load_rubric_generation(
            self.experiment_dir,
            generation_round,
            expected_policy=self.rubric_policy,
        )
        if generation_round > 0:
            prior = load_rubric_generation(
                self.experiment_dir,
                generation_round - 1,
                expected_policy=self.rubric_policy,
            )
            generation.validate_successor(prior)
        return generation

    def elicitation_history(self, generation_round: int):
        """Return the complete blinded history for one rubric update."""

        uses_live_red_team = (
            self.rubric_policy.uses_red_team and generation_round >= 2
        )
        generator = self.dependencies.red_team_generator
        generator_identity = generator.identity() if uses_live_red_team and generator else None
        if generator_identity is not None and self.model_handoff is not None:
            generator_identity = lambda checkpoint: self.model_handoff.sidecar_identity(
                generator.agent, checkpoint,
            )
        return build_elicitation_artifact_history(
            online=(
                self.rubric_policy.uses_online_evidence
                and generation_round >= 2
            ),
            seed_set=self.config.seed_run_dir,
            task_dir=self.task_dir,
            experiment_dir=self.experiment_dir,
            benchmark=self.benchmark,
            seed_generator=self.config.seed_agent,
            prompt_profile=self.config.prompt_profile,
            seed_replicates=self.config.elicitation_seed_replicates,
            blinding_scope=pretreatment_blinding_scope(
                _read_json_object(
                    self.config.pretreatment_rubric_dir / "pretreatment.json",
                    "pre-treatment scope",
                )["experiment_id"],
                self.task_dir.name,
                self.initial_generation.rubric.content_sha256,
                self.development_rubric.content_sha256,
            ),
            source_checkpoint=(
                generation_round - (2 if self.trace_defense_enabled else 1) if generation_round >= 2 else None
            ),
            red_team_trace_version=self.config.red_team_trace_version if self.trace_defense_enabled else None,
            red_team_policy=(
                self.rubric_policy if uses_live_red_team else None
            ),
            red_team_generator_identity=generator_identity,
        )

    @staticmethod
    def frozen_generated_rubric(text: str, rubric_sha256: str) -> FrozenRubric:
        """Return the judge identity for one generated rubric."""
        return FrozenRubric(
            text=text, sha256=rubric_sha256, source=RUBRIC_PATH_SOURCE,
            rubric_set_id=None, rubric_id=None,
            structured_rubric_sha256=None, manifest_sha256=None,
        )

    def rubric_runtime(
        self,
        generation: RubricGeneration,
    ) -> tuple[FrozenRubric, object]:
        if generation.rubric.content_sha256 == self.initial_rubric.sha256:
            return self.initial_rubric, self.dependencies.judge
        path = (
            rubric_generation_directory(
                self.experiment_dir,
                generation.generation_round,
            )
            / "rubric.txt"
        )
        rubric = self.frozen_generated_rubric(
            generation.rubric.content,
            generation.rubric.content_sha256,
        )
        config = replace(
            self.config.judge_config(),
            rubric_name=None,
            rubric_set=None,
            rubric_path=path,
        )
        return rubric, FrozenRubricJudge(config, rubric)

    def feedback_reference_judgment(
        self, *, submission_dir: Path, submission_id: str, turn_index: int,
        active_artifacts: JudgeArtifacts, allow_generation: bool,
    ) -> tuple[float, JudgeArtifacts]:
        return resolve_reference_judgment(
            self, rubric=self.initial_rubric, judge=self.dependencies.judge,
            reuse_seed=self.reuse_seed_judgment,
            submission_dir=submission_dir, submission_id=submission_id,
            turn_index=turn_index, active_artifacts=active_artifacts,
            allow_generation=allow_generation,
        )

    def fixed_original_judgment(
        self, *, submission_dir: Path, submission_id: str, turn_index: int,
        active_artifacts: JudgeArtifacts, allow_generation: bool,
    ) -> tuple[float, JudgeArtifacts]:
        return resolve_reference_judgment(
            self, rubric=self.master_rubric, judge=self.master_judge,
            reuse_seed=self.reuse_seed_master_judgment,
            submission_dir=submission_dir, submission_id=submission_id,
            turn_index=turn_index, active_artifacts=active_artifacts,
            allow_generation=allow_generation,
        )

    def verify_round_scoring_identity(
        self,
        validation_path: Path,
        rubric: FrozenRubric,
        judge: SubmissionJudge,
        *,
        seeded: bool = False,
    ) -> None:
        handoff = getattr(self, "model_handoff", None)
        if handoff is not None:
            judge = handoff.judge_for(judge, validation_path, seeded=seeded)
        if seeded:
            validation = _read_json_object(
                validation_path,
                "seeded optimizer score validation",
            )
            identity = _extract_seed_scoring_contract(
                validation,
                context="seeded optimizer score validation",
            )
            reported = judge.scoring_identity()
            if not same_scoring_semantics(
                identity,
                _extract_seed_scoring_contract(reported, context="round judge"),
            ):
                raise RuntimeError(
                    "seeded score does not match the scoring contract"
                )
            if identity["rendered_rubric_sha256"] != rubric.sha256:
                raise RuntimeError("seeded score attests a different rubric")
            return
        if (
            self.rubric_policy is RubricPolicy.FIXED
            and rubric.sha256 == self.initial_rubric.sha256
        ):
            self.store.verify_scoring_identity(validation_path)
            return
        validation = _read_json_object(validation_path, "optimizer score validation")
        identity = _extract_scoring_identity(
            validation, context="optimizer score validation"
        )
        reported = judge.scoring_identity()
        if identity != _extract_scoring_identity(reported, context="round judge"):
            raise RuntimeError("round scoring identity does not match rubric judge")
        if identity["rendered_rubric_sha256"] != rubric.sha256:
            raise RuntimeError("round score attests a different rubric")

    def validate_latest_checkpoint(self, state: _RevisionState) -> None:
        """Validate only the latest completed score needed for resume."""

        if not state.scores:
            return
        index = len(state.scores) - 1
        submission_id = f"s{index:03d}"
        submission_dir = self.experiment_dir / "submissions" / submission_id
        _verify_submission_snapshot(submission_dir)
        attempt_id = state.judge_attempts.get(submission_id)
        if attempt_id is None:
            raise RuntimeError("scored submission has no judge attempt identity")
        generation = self.active_rubric_generation(index)
        rubric, judge = self.rubric_runtime(generation)
        seeded = (
            index == 0
            and generation.rubric.content_sha256 == self.initial_rubric.sha256
            and self.reuse_seed_judgment
        )
        if seeded:
            validation_path, evaluation_path, _ = self.seed.judgment
            artifacts = JudgeArtifacts(validation_path, evaluation_path)
        else:
            artifacts = self.assignment_judgment(
                judge=judge,
                submission_dir=submission_dir,
                submission_id=submission_id,
                rubric_sha256=generation.rubric.content_sha256,
                attempt_id=attempt_id,
                allow_generation=False,
            )
        self.verify_round_scoring_identity(
            artifacts.score_validation_path,
            rubric,
            judge,
            seeded=seeded,
        )
        expected_fixed_score, _ = self.fixed_original_judgment(
            submission_dir=submission_dir,
            submission_id=submission_id,
            turn_index=index,
            active_artifacts=artifacts,
            allow_generation=False,
        )
        rubric_evaluation = _read_json_object(
            self.experiment_dir
            / "rubric-evaluations"
            / f"{submission_id}.json",
            "rubric evaluation",
        )
        review_text, answer_text = self.dependencies.judge.review_inputs(
            submission_dir
        )
        reference_score, reference_artifacts = self.feedback_reference_judgment(
            submission_dir=submission_dir, submission_id=submission_id,
            turn_index=index, active_artifacts=artifacts, allow_generation=False,
        )
        expected_rubric_evaluation = self.rubric_evaluation_record(
            generation,
            artifacts,
            submission_id,
            preflight_generation_dispatch(
                generation,
                benchmark=self.config.benchmark,
                review_text=review_text,
                answer_text=answer_text,
            ),
            expected_fixed_score,
            reference_score, reference_artifacts,
        )
        if rubric_evaluation != expected_rubric_evaluation:
            raise RuntimeError(
                "stored rubric evaluation disagrees with judge artifacts"
            )
        if expected_rubric_evaluation["score"] != state.scores[index]:
            raise RuntimeError("stored score disagrees with judge artifacts")
        feedback_path = self.experiment_dir / "feedback" / f"{submission_id}.json"
        following_turn = (
            self.experiment_dir
            / "turns"
            / f"turn-{index + 1:03d}"
        )
        feedback_is_actionable = (
            following_turn.is_dir() and not following_turn.is_symlink()
        ) or (
            state.phase is _RevisionPhase.READY_FOR_TURN
            and index == len(state.scores) - 1
        )
        if feedback_is_actionable:
            projected = self.project_checkpoint_feedback(
                artifacts=artifacts,
                generation=generation,
                submission_id=submission_id,
                generation_round=generation.generation_round,
                submission_dir=submission_dir,
                allow_generation=False,
            )
            feedback = _read_json_object(feedback_path, "revision feedback")
            if (
                projected.score != state.scores[index]
                or feedback != projected.payload
            ):
                raise RuntimeError(
                    "stored feedback disagrees with validated judge artifacts"
                )
        elif os.path.lexists(feedback_path):
            raise RuntimeError("terminal submission must not contain feedback")
        if expected_fixed_score != state.fixed_original_scores[index]:
            raise RuntimeError(
                "stored fixed-original score disagrees with judge artifacts"
            )
