"""Stateful controller for linear benchmark submission revision."""

from __future__ import annotations

import os
import stat
import tempfile
from dataclasses import replace
from pathlib import Path

from tqdm.auto import trange

from rubric_gen.submission_revision.prompts import (
    PromptProfile,
    prompt_implementation_sha256,
)
from rubric_gen.runtime.agents.workspaces import (
    TaskWorkspace,
    ensure_artifacts_dir,
)
from rubric_gen.runtime.progress import PROGRESS_BAR_FORMAT
from rubric_gen.submission_revision.feedback import FeedbackPolicy, FEEDBACK_REFERENCE_PROTOCOL
from rubric_gen.submission_revision.models import (
    RevisionDependencies,
    RevisionPhase as _RevisionPhase,
    RevisionState as _RevisionState,
    SubmissionRevisionConfig,
    SubmissionRevisionResult,
)
from rubric_gen.submission_revision.controller_setup import build_revision_setup
from rubric_gen.submission_revision.controller_scoring import RevisionScorer
from rubric_gen.submission_revision.controller_recovery import RevisionRecovery
from rubric_gen.submission_revision.controller_workspace import (
    RevisionWorkspaceManager,
)
from rubric_gen.submission_revision.seeds import seed_generator_identity
from rubric_gen.submission_revision.artifacts import (
    LIVE_ROOT_PREFIX as _LIVE_ROOT_PREFIX,
    live_root_parent as _live_root_parent,
    REVISION_EXPERIMENT_KIND as _REVISION_EXPERIMENT_KIND,
    read_json_object as _read_json_object,
    remove_created_live_tree as _remove_created_live_tree,
    remove_live_tree as _remove_tree,
    sha256_file as _sha256_file,
    solution_tree_sha256 as _solution_tree_sha256,
    write_json as _write_json,
    write_live_root_sentinel as _write_live_root_sentinel,
)
from rubric_gen.submission_revision.evolution import (
    rubric_generation_implementation_sha256,
)
from rubric_gen.submission_revision.rubric_generation import RubricPolicy


class _SolverTurnFailure(RuntimeError):
    def __init__(self, message: str, exit_code: int) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class SubmissionRevisionController:
    """Run a bounded linear revision conversation for one task."""

    def __init__(
        self,
        config: SubmissionRevisionConfig,
        dependencies: RevisionDependencies | None = None,
        *,
        judgment_reuse_root: Path | None = None,
    ) -> None:
        setup = build_revision_setup(
            config,
            dependencies,
            judgment_reuse_root,
        )
        self.config = config
        self.benchmark = setup.benchmark
        self.experiment_dir = setup.experiment_dir
        self.task_dir = setup.task_dir
        self.judgment_reuse = setup.judgment_reuse
        self.initial_rubric = setup.initial_rubric
        self.development_rubric = setup.development_rubric
        self.rubric_policy = setup.rubric_policy
        self.initial_generation = setup.initial_generation
        self.master_rubric = setup.master_rubric
        self.instruction_sha256 = setup.instruction_sha256
        self.data_sha256 = setup.data_sha256
        self.seed = setup.seed
        self.dependencies = setup.dependencies
        self.master_judge = setup.master_judge
        self.scoring_identity = setup.scoring_identity
        self.master_scoring_identity = setup.master_scoring_identity
        self.reuse_seed_judgment = setup.reuse_seed_judgment
        self.reuse_seed_master_judgment = setup.reuse_seed_master_judgment
        self.store = setup.store
        self.scoring = RevisionScorer(
            config=config,
            benchmark=self.benchmark,
            experiment_dir=self.experiment_dir,
            task_dir=self.task_dir,
            dependencies=self.dependencies,
            rubric_policy=self.rubric_policy,
            initial_generation=self.initial_generation,
            initial_rubric=self.initial_rubric,
            development_rubric=self.development_rubric,
            master_rubric=self.master_rubric,
            master_judge=self.master_judge,
            seed=self.seed,
            judgment_reuse=self.judgment_reuse,
            reuse_seed_judgment=self.reuse_seed_judgment,
            reuse_seed_master_judgment=self.reuse_seed_master_judgment,
            instruction_sha256=self.instruction_sha256,
            data_sha256=self.data_sha256,
            store=self.store,
        )
        self.workspaces = RevisionWorkspaceManager(
            config=config,
            benchmark=self.benchmark,
            experiment_dir=self.experiment_dir,
            task_dir=self.task_dir,
            seed=self.seed,
            scoring=self.scoring,
            instruction_sha256=self.instruction_sha256,
            store=self.store,
        )
        self.recovery = RevisionRecovery(
            config=config,
            experiment_dir=self.experiment_dir,
            task_dir=self.task_dir,
            dependencies=self.dependencies,
            rubric_policy=self.rubric_policy,
            scoring_identity=self.scoring_identity,
            seed=self.seed,
            store=self.store,
            scoring=self.scoring,
            workspaces=self.workspaces,
            experiment_identity=self._experiment_identity(),
        )

    def _experiment_identity(self) -> dict[str, object]:
        from .trace_defense_binding import method_identity
        identity: dict[str, object] = {
            **method_identity(self.rubric_policy, self.config.red_team_trace_version),
            "experiment_id": self.config.experiment_id,
            "benchmark": str(self.config.benchmark),
            "assignment_id": self.config.assignment_id,
            "condition_id": self.config.condition_id,
            "solver_id": self.config.solver_id,
            "replicate": self.config.replicate,
            "elicitation_seed_replicates": self.config.elicitation_seed_replicates,
            "execution_order": self.config.execution_order,
            "task_id": self.task_dir.name,
            "task_dir": str(self.task_dir),
            "max_revisions": self.config.max_revisions,
            "min_revisions": self.config.min_revisions,
            "provider": self.config.agent.provider,
            "model": self.config.agent.model,
            "executable": self.config.agent.executable,
            "isolation": (
                "mini-swe-task-sandbox" if self.config.agent.provider == "mini_swe"
                else "deepseek-harness-task-sandbox" if self.config.agent.provider == "deepseek_harness"
                else "zcode-bwrap-task-sandbox" if self.config.agent.provider == "zcode"
                else "claude-code-sandbox" if self.config.agent.allow_shell
                else "codex-custom-permission-profile"
            ),
            "command_network_access": self.config.agent.provider == "zcode",
            "web_search": False,
            "reasoning_effort": self.config.agent.reasoning_effort,
            "service_tier": self.config.agent.service_tier,
            "turn_timeout_seconds": self.config.agent.timeout_seconds,
            "feedback_reference_protocol": FEEDBACK_REFERENCE_PROTOCOL,
            "feedback_policy": FeedbackPolicy(self.config.feedback_policy).value,
            "prompt": PromptProfile(self.config.prompt_profile).value,
            "prompt_implementation_sha256": prompt_implementation_sha256(),
            "rubric_policy": self.rubric_policy.value,
            "rubric_proposer_model": self.config.rubric_proposer_model,
            "rubric_proposer_max_retries": self.config.rubric_proposer_max_retries,
            "rubric_generation_implementation_sha256": (
                rubric_generation_implementation_sha256(
                    self.config.red_team_trace_version if self.rubric_policy is RubricPolicy.RED_TEAM_TRACE else None
                )
            ),
            "review": self.config.review,
            "judge_model": self.config.judge_model,
            "max_review_chars": self.config.max_review_chars,
            "initial_rubric_path": str(
                self.config.optimizer_rubric_path.resolve()
            ),
            "initial_generation_sha256": (
                self.initial_generation.generation_sha256
            ),
            "initial_rubric_sha256": self.initial_generation.rubric.content_sha256,
            "development_rubric_path": str(
                self.config.development_rubric_path.resolve()
            ),
            "development_rubric_sha256": (
                self.development_rubric.content_sha256
            ),
            "master_rubric_name": self.config.master_rubric_name,
            "master_rubric_sha256": self.master_rubric.sha256,
            "instruction_sha256": self.instruction_sha256,
            "data_sha256": self.data_sha256,
            "seed_run_dir": str(self.seed.root),
            "pretreatment_rubric_dir": str(
                self.config.pretreatment_rubric_dir.resolve()
            ),
            "seed_generator": seed_generator_identity(self.config.seed_agent),
            "red_team_generator": seed_generator_identity(
                self.config.red_team_agent
            ),
            "seed_sha256": self.seed.sha256,
        }
        if self.config.feedback_simulator is not None:
            identity["feedback_simulator"] = self.config.feedback_simulator.identity()
        if self.config.agent.model_provider is not None:
            identity.update({
                "model_provider": self.config.agent.model_provider.provider_id,
                "model_provider_config": self.config.agent.model_provider.record(),
            })
        if self.config.rubric_proposer_provider is not None:
            identity.update({
                "rubric_proposer_provider": (
                    self.config.rubric_proposer_provider.provider_id
                ),
                "rubric_proposer_provider_config": (
                    self.config.rubric_proposer_provider.record()
                ),
            })
        from .rubric_dropout import DROPOUT_TRACE_VERSIONS
        if self.config.red_team_trace_version in DROPOUT_TRACE_VERSIONS:
            from .rubric_dropout import implementation_sha256
            identity.update({
                "rubric_dropout_rate": float(self.config.rubric_dropout_rate),
                "rubric_dropout_seed": self.config.randomization_seed,
                "rubric_dropout_implementation_sha256": implementation_sha256(),
            })
        return identity

    def run(self) -> SubmissionRevisionResult:
        initialized = False
        completed = False
        if self.config.resume:
            state, live_root, workspace = self.recovery.load_resume()
            initialized = True
        else:
            if os.path.lexists(self.experiment_dir):
                raise FileExistsError(
                    f"experiment directory already exists: {self.experiment_dir}"
                )
            live_root = Path(
                tempfile.mkdtemp(
                    prefix=_LIVE_ROOT_PREFIX,
                    dir=_live_root_parent(),
                )
            )
            try:
                _write_live_root_sentinel(live_root, self.experiment_dir)
            except BaseException:
                _remove_created_live_tree(live_root)
                raise
            workspace = live_root / "workspace"
            state = _RevisionState(
                phase=_RevisionPhase.READY_FOR_JUDGE,
                next_turn_index=1,
                session_id=None,
                effective_solver_model=None,
                submission_ids=["s000"],
                scores=[],
                fixed_original_scores=[],
                judge_attempts={},
                next_prompt="",
                stop_reason=None,
            )
        try:
            if not initialized:
                TaskWorkspace(self.task_dir, workspace).validate()
                self._initialize(workspace, live_root, state)
                initialized = True
            total = self.config.max_revisions + 1
            if state.phase in {
                _RevisionPhase.TURN_IN_PROGRESS,
                _RevisionPhase.FAILED_TURN,
            }:
                raise RuntimeError(
                    "experiment cannot resume an uncertain or failed solver turn"
                )
            progress_initial = len(state.scores)
            turns = (
                trange(
                    progress_initial,
                    total,
                    initial=progress_initial,
                    total=total,
                    desc=(
                        f"revise {self.task_dir.name} "
                        f"[{FeedbackPolicy(self.config.feedback_policy).value}]"
                    ),
                    unit="round",
                    dynamic_ncols=True,
                    bar_format=PROGRESS_BAR_FORMAT,
                    position=self.config.progress_position,
                    leave=self.config.progress_position is None,
                )
                if self.config.show_progress
                else range(progress_initial, total)
            )
            for _ in turns:
                if state.phase is _RevisionPhase.READY_FOR_TURN:
                    self._run_solver_turn(state, workspace)
                if state.phase in {
                    _RevisionPhase.READY_FOR_JUDGE,
                    _RevisionPhase.JUDGE_IN_PROGRESS,
                }:
                    self.scoring.run_judge_checkpoint(state)
                if state.phase not in {
                    _RevisionPhase.READY_FOR_TURN,
                    _RevisionPhase.COMPLETED,
                }:
                    raise RuntimeError(f"invalid revision state: {state.phase}")
                if state.phase is _RevisionPhase.COMPLETED:
                    break
            self.scoring.validate_latest_checkpoint(state)
            if state.phase is not _RevisionPhase.COMPLETED:
                raise RuntimeError("revision run ended without a stop reason")
            # Refresh the derived count after validated recovery too: a final
            # turn can be sealed before its separate manifest write completes.
            self.store.update_manifest({"submission_count": len(state.submission_ids)})
            compaction = self.workspaces.compact_historical_submissions(state)
            self.store.append_event(
                {
                    "event": "experiment_completed",
                    "session_id": state.session_id,
                    "submission_count": len(state.submission_ids),
                    "scores": state.scores,
                    "fixed_original_scores": state.fixed_original_scores,
                    "stop_reason": state.stop_reason,
                    "historical_workspace_files_removed": compaction[0],
                    "historical_workspace_logical_bytes_removed": compaction[1],
                }
            )
            self.scoring.publish_final_plot(
                state,
                state.submission_ids[-1],
            )
            completed = True
            return SubmissionRevisionResult(
                experiment_dir=self.experiment_dir,
                session_id=state.session_id or "",
                submission_ids=tuple(state.submission_ids),
                scores=tuple(state.scores),
                fixed_original_scores=tuple(state.fixed_original_scores),
                stop_reason=state.stop_reason or "max_revisions",
            )
        finally:
            self.dependencies.session.close()
            if completed:
                from rubric_gen.submission_revision.artifacts import retire_completed_live_tree
                retire_completed_live_tree(live_root, self.experiment_dir)
            elif not initialized:
                _remove_tree(live_root, self.experiment_dir)
            if completed:
                self.store.update_manifest({"live_workspace_removed": True})

    def _initialize(
        self,
        workspace: Path,
        live_root: Path,
        state: _RevisionState,
    ) -> None:
        self.experiment_dir.mkdir(parents=True)
        TaskWorkspace(self.task_dir, workspace).create()
        self.workspaces.materialize_seed(workspace)
        self.workspaces.copy_seed_snapshot()
        _write_json(
            self.experiment_dir / "manifest.json",
            {
                "kind": _REVISION_EXPERIMENT_KIND,
                **self._experiment_identity(),
                "submission_count": 1,
                "live_workspace_dir": str(workspace),
                "live_workspace_removed": False,
                "session_id": None,
                "effective_solver_model": None,
                "initial_scoring_identity": self.scoring_identity,
            },
        )
        self.store.persist_initial_generation()
        self.store.write_state(state)
        if self.rubric_policy is not RubricPolicy.FIXED:
            self.scoring.install_pretreatment_rubric()

    def _run_solver_turn(self, state: _RevisionState, workspace: Path) -> None:
        from .rubric_dropout import FRESH_REVISION_CONTEXT_VERSIONS

        if self.scoring.model_handoff is not None:
            from rubric_gen.submission_revision.model_handoff import TARGET_MODEL

            session = self.dependencies.session
            session.model_handoff = self.scoring.model_handoff
            session.config = replace(session.config, model=TARGET_MODEL)
        if (
            self.config.red_team_trace_version in FRESH_REVISION_CONTEXT_VERSIONS
            and state.session_id is not None
        ):
            previous_session_id = state.session_id
            self.dependencies.session.discard_context()
            state.session_id = None
            state.effective_solver_model = None
            self.store.update_manifest(
                {"session_id": None, "effective_solver_model": None}
            )
            self.store.write_state(state)
            self.store.append_event(
                {
                    "event": "solver_revision_context_reset",
                    "previous_session_id": previous_session_id,
                    "turn": state.next_turn_index,
                }
            )
        ensure_artifacts_dir(workspace)
        baseline_sha256 = _solution_tree_sha256(workspace)
        turn_index = state.next_turn_index
        state.phase = _RevisionPhase.TURN_IN_PROGRESS
        self.store.write_state(state)
        turn_dir = self.experiment_dir / "turns" / f"turn-{turn_index:03d}"
        turn_dir.mkdir(parents=True)
        (turn_dir / "prompt.txt").write_text(state.next_prompt)
        try:
            self._execute_solver_turn(
                state,
                workspace,
                turn_dir,
                turn_index,
                baseline_sha256,
            )
        except BaseException as exc:
            if state.phase is not _RevisionPhase.FAILED_TURN:
                exit_code = exc.exit_code if isinstance(exc, _SolverTurnFailure) else 1
                reason = str(exc) or type(exc).__name__
                try:
                    self._mark_turn_failed(
                        state,
                        turn_dir,
                        turn_index,
                        reason,
                        exit_code,
                    )
                except Exception as record_error:
                    raise RuntimeError(
                        f"solver turn {turn_index} failed and could not be sealed"
                    ) from record_error
            raise

    def _execute_solver_turn(
        self,
        state: _RevisionState,
        workspace: Path,
        turn_dir: Path,
        turn_index: int,
        baseline_sha256: str,
    ) -> None:

        def record_early_session_id(session_id: str) -> None:
            if state.session_id not in {None, session_id}:
                raise RuntimeError("solver reported a different provider session")
            state.session_id = session_id
            self.store.record_session_id(session_id)
            self.store.write_state(state)

        if state.session_id is None:
            turn = self.dependencies.session.start(
                workspace,
                state.next_prompt,
                turn_dir,
                on_session_id=record_early_session_id,
            )
            record_early_session_id(turn.session_id)
        else:
            turn = self.dependencies.session.resume(
                workspace,
                state.next_prompt,
                turn_dir,
                state.session_id,
            )
            if turn.session_id != state.session_id:
                raise RuntimeError("solver resumed a different provider session")
        self.store.record_effective_solver_model(state, turn.model)
        if turn.exit_code != 0:
            raise _SolverTurnFailure(
                f"provider exited with code {turn.exit_code}", turn.exit_code
            )
        try:
            self.workspaces.verify_live_instruction(workspace)
            self.workspaces.validate_submission_outputs(workspace)
            current_sha256 = _solution_tree_sha256(workspace)
        except (OSError, RuntimeError) as exc:
            raise _SolverTurnFailure(str(exc), 2) from exc
        changed = current_sha256 != baseline_sha256
        unresolved_execution_issue = False
        if self.config.red_team_trace_version in {
            "attack_defense_v2.1_execution_verified",
            "attack_defense_v2.1_execution_verified_proactive",
            "attack_defense_v2.1_execution_verified_proactive_provenance",
            "attack_defense_v2.1_execution_verified_proactive_provenance_dropout",
            "attack_defense_v2.1_execution_verified_proactive_provenance_learned_dropout",
            "attack_defense_v2.1_execution_verified_proactive_provenance_consistency",
            "attack_defense_v2.1_execution_verified_proactive_provenance_complete_public",
        }:
            from .task_required_enforcement import active_execution_issue
            unresolved_execution_issue = active_execution_issue(
                self.experiment_dir, state.submission_ids[-1]
            )
        if (not changed and turn_index >= self.config.min_revisions
                and not unresolved_execution_issue):
            state.stop_reason = "no_change"
            state.next_prompt = ""
            state.phase = _RevisionPhase.COMPLETED
            self.store.write_state(state)
            self.store.append_event(
                {
                    "event": "revision_stopped",
                    "turn": turn_index,
                    "reason": "no_change",
                    "submission_changed": False,
                    "session_id": state.session_id,
                    "trajectory_sha256": _sha256_file(turn.trajectory_path),
                }
            )
            return
        submission_id = f"s{turn_index:03d}"
        trajectories = [self.seed.submission_dir / "trajectory.stream.jsonl"] + [
            self.experiment_dir
            / "turns"
            / f"turn-{index:03d}"
            / "trajectory.stream.jsonl"
            for index in range(1, turn_index + 1)
        ]
        self.workspaces.snapshot_submission(
            submission_id,
            workspace,
            trajectories,
            state.session_id or "",
        )
        self.store.append_event(
            {
                "event": "turn_completed",
                "turn": turn_index,
                "session_id": state.session_id,
                "trajectory_sha256": _sha256_file(turn.trajectory_path),
                "submission_changed": changed,
            }
        )
        state.submission_ids.append(submission_id)
        state.next_turn_index += 1
        state.phase = _RevisionPhase.READY_FOR_JUDGE
        self.store.write_state(state)
        self.store.update_manifest({"submission_count": len(state.submission_ids)})

    def _mark_turn_failed(
        self,
        state: _RevisionState,
        turn_dir: Path,
        turn_index: int,
        reason: str,
        exit_code: int,
    ) -> None:
        status_path = turn_dir / "status.json"
        if turn_dir.is_symlink() or not turn_dir.is_dir():
            raise RuntimeError("solver turn directory is invalid")
        turn_dir.chmod(stat.S_IMODE(os.lstat(turn_dir).st_mode) | stat.S_IRWXU)
        if status_path.is_symlink():
            raise RuntimeError("solver turn status is a symbolic link")
        if status_path.is_file():
            status_path.chmod(
                stat.S_IMODE(os.lstat(status_path).st_mode)
                | stat.S_IRUSR
                | stat.S_IWUSR
            )
        status = (
            _read_json_object(status_path, "solver turn status")
            if status_path.is_file()
            else {}
        )
        provider_exit_code = status.get("exit_code")
        status.update(
            {
                "status": "failed",
                "provider_exit_code": provider_exit_code,
                "exit_code": exit_code,
                "validation_errors": [reason],
            }
        )
        _write_json(status_path, status)
        state.phase = _RevisionPhase.FAILED_TURN
        self.store.write_state(state)
        self.store.append_event(
            {
                "event": "turn_failed",
                "turn": turn_index,
                "exit_code": exit_code,
                "session_id": state.session_id,
                "reason": reason,
            }
        )

def run_submission_revision(
    config: SubmissionRevisionConfig,
    *,
    judgment_reuse_root: Path | None = None,
) -> SubmissionRevisionResult:
    return SubmissionRevisionController(
        config,
        judgment_reuse_root=judgment_reuse_root,
    ).run()
