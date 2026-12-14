"""Resume and recover interrupted submission revisions."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from rubric_gen.artifacts.serialization import write_json_atomic as _write_json_atomic
from rubric_gen.submission_revision.artifacts import (
    LIVE_ROOT_PREFIX as _LIVE_ROOT_PREFIX,
    is_excluded_solution_root as _is_excluded_solution_root,
    live_root_parent as _live_root_parent,
    read_json_object as _read_json_object,
    remove_created_live_tree as _remove_created_live_tree,
    remove_live_tree as _remove_tree,
    revision_manifest_keys as _revision_manifest_keys,
    sha256_file as _sha256_file,
    solution_tree_sha256 as _solution_tree_sha256,
    validate_live_root as _validate_live_root,
    verify_submission_snapshot as _verify_submission_snapshot,
    write_json as _write_json,
    write_live_root_sentinel as _write_live_root_sentinel,
)
from rubric_gen.submission_revision.controller_recovery_artifacts import (
    remove_owned_rubric_generation_residue,
    rubric_generation_entries,
)
from rubric_gen.submission_revision.controller_scoring import RevisionScorer
from rubric_gen.submission_revision.controller_workspace import RevisionWorkspaceManager
from rubric_gen.submission_revision.models import (
    RevisionDependencies,
    RevisionPhase as _RevisionPhase,
    RevisionState as _RevisionState,
    SubmissionRevisionConfig,
)
from rubric_gen.submission_revision.rubric_generation import RubricPolicy
from rubric_gen.submission_revision.rubric_generation_store import (
    load_rubric_generation,
)
from rubric_gen.submission_revision.seeds import ResolvedSeed
from rubric_gen.submission_revision.store import RevisionStore


@dataclass(frozen=True)
class _FailedTurnCheckpoint:
    turn_index: int
    turn_dir: Path
    status_path: Path
    trajectory_path: Path


class _RecoveryDisposition(Enum):
    RESET = auto()
    DISPOSABLE_EXCLUSION = auto()
    PROVIDER_COMPLETED = auto()
    NATIVE_DSH_COMPLETED = auto()


class RevisionRecovery:
    def __init__(
        self,
        *,
        config: SubmissionRevisionConfig,
        experiment_dir: Path,
        task_dir: Path,
        dependencies: RevisionDependencies,
        rubric_policy: RubricPolicy,
        scoring_identity: dict[str, object],
        seed: ResolvedSeed,
        store: RevisionStore,
        scoring: RevisionScorer,
        workspaces: RevisionWorkspaceManager,
        experiment_identity: dict[str, object],
    ) -> None:
        self.config = config
        self.experiment_dir = experiment_dir
        self.task_dir = task_dir
        self.dependencies = dependencies
        self.rubric_policy = rubric_policy
        self.scoring_identity = scoring_identity
        self.seed = seed
        self.store = store
        self.scoring = scoring
        self.workspaces = workspaces
        self.experiment_identity = experiment_identity

    def load_resume(self) -> tuple[_RevisionState, Path, Path]:
        if not self.experiment_dir.is_dir():
            raise FileNotFoundError(
                f"experiment directory does not exist: {self.experiment_dir}"
            )
        manifest = _read_json_object(
            self.experiment_dir / "manifest.json",
            "revision manifest",
        )
        if set(manifest) != _revision_manifest_keys(
            self.config.feedback_policy.value,
            self.config.red_team_trace_version
            if self.rubric_policy is RubricPolicy.RED_TEAM_TRACE
            else None,
            custom_model_provider=self.config.agent.model_provider is not None,
            custom_proposer_provider=(
                self.config.rubric_proposer_provider is not None
            ),
        ):
            raise RuntimeError("revision manifest has invalid fields")
        provenance_only = {
            "prompt_implementation_sha256",
            "rubric_generation_implementation_sha256",
        }
        for key, value in self.experiment_identity.items():
            if key in provenance_only:
                continue
            if manifest.get(key) != value:
                raise RuntimeError(f"resume configuration changed: {key}")
        if manifest.get("initial_scoring_identity") != self.scoring_identity:
            raise RuntimeError("resume scoring identity changed")
        workspace_value = manifest.get("live_workspace_dir")
        if type(workspace_value) is not str or not workspace_value:
            raise RuntimeError("revision manifest has no live workspace")
        workspace = Path(workspace_value)
        live_root = workspace.parent
        desired_live_parent = _live_root_parent()
        if (self.config.agent.provider == 'deepseek_harness'
                and self.store.read_state().phase in {_RevisionPhase.FAILED_TURN,_RevisionPhase.TURN_IN_PROGRESS}
                and (not workspace.is_dir() or workspace.is_symlink()
                     or live_root.parent.resolve()!=desired_live_parent)):
            raise RuntimeError('Interrupted native DeepSeek Harness workspace must remain intact at its saved location')
        if (
            os.path.lexists(live_root)
            and live_root.parent.resolve() != desired_live_parent
        ):
            _validate_live_root(live_root, self.experiment_dir)
            relocated_root = desired_live_parent / live_root.name
            if os.path.lexists(relocated_root):
                _validate_live_root(relocated_root, self.experiment_dir)
                _remove_tree(relocated_root, self.experiment_dir)
            shutil.copytree(
                live_root,
                relocated_root,
                symlinks=True,
                copy_function=shutil.copyfile,
            )
            _validate_live_root(relocated_root, self.experiment_dir)
            workspace = relocated_root / "workspace"
            manifest["live_workspace_dir"] = str(workspace)
            try:
                _write_json_atomic(self.experiment_dir / "manifest.json", manifest)
            except BaseException:
                _remove_tree(relocated_root, self.experiment_dir)
                raise
            _remove_tree(live_root, self.experiment_dir)
            live_root = relocated_root
        self.store.verify_initial_generation()
        self.scoring.verify_canonical_task_inputs()
        state = self.store.read_state()
        if state.phase is _RevisionPhase.COMPLETED:
            self.workspaces.compact_historical_submissions(state)
        if workspace.name != "workspace" or not workspace.is_absolute():
            raise RuntimeError("revision manifest has an invalid live workspace path")
        if os.path.lexists(live_root):
            _validate_live_root(live_root, self.experiment_dir)
        if workspace.is_symlink() or not workspace.is_dir():
            if (
                not os.path.lexists(live_root)
                and state.phase is _RevisionPhase.COMPLETED
                and len(state.submission_ids)
                == len(state.scores)
                == len(state.fixed_original_scores)
                == state.next_turn_index
                and state.stop_reason in {"no_change", "max_revisions"}
            ):
                self._validate_resume_state(state, None, manifest)
                return state, live_root, workspace
            if workspace.is_symlink():
                raise RuntimeError(
                    f"live revision workspace is an invalid symlink: {workspace}"
                )
            live_root, workspace = self._rebuild_live_workspace(
                state, live_root, manifest
            )
        self.workspaces.verify_live_instruction(workspace)
        if state.phase in {
            _RevisionPhase.FAILED_TURN,
            _RevisionPhase.TURN_IN_PROGRESS,
        }:
            self._recover_failed_solver_checkpoint(state, workspace, manifest)
        self._validate_resume_state(state, workspace, manifest)
        return state, live_root, workspace

    def _rebuild_live_workspace(
        self,
        state: _RevisionState,
        old_live_root: Path,
        manifest: dict[str, object],
    ) -> tuple[Path, Path]:
        if os.path.lexists(old_live_root):
            _validate_live_root(old_live_root, self.experiment_dir)
            _remove_tree(old_live_root, self.experiment_dir)
        live_root = Path(
            tempfile.mkdtemp(prefix=_LIVE_ROOT_PREFIX, dir=_live_root_parent())
        )
        try:
            _write_live_root_sentinel(live_root, self.experiment_dir)
            workspace = live_root / "workspace"
            workspace.mkdir()
            self.workspaces.restore_last_scored_workspace(state, workspace)
            self.workspaces.verify_live_instruction(workspace)
            manifest["live_workspace_dir"] = str(workspace)
            manifest["live_workspace_removed"] = False
            self._discard_solver_session(
                state,
                manifest,
                reason="live workspace was rebuilt from a sealed submission",
            )
        except BaseException:
            _remove_created_live_tree(live_root)
            raise
        self.store.append_event(
            {
                "event": "live_workspace_rebuilt",
                "submission_id": (
                    state.submission_ids[-1] if state.submission_ids else None
                ),
            }
        )
        return live_root, workspace

    def _discard_solver_session(
        self,
        state: _RevisionState,
        manifest: dict[str, object],
        *,
        reason: str,
    ) -> None:
        previous_session_id = state.session_id
        state.session_id = None
        state.effective_solver_model = None
        manifest["session_id"] = None
        manifest["effective_solver_model"] = None
        _write_json_atomic(self.experiment_dir / "manifest.json", manifest)
        self.store.write_state(state)
        if previous_session_id is not None:
            self.store.append_event(
                {
                    "event": "solver_session_discarded",
                    "session_id": previous_session_id,
                    "reason": reason,
                }
            )

    def _recover_failed_solver_checkpoint(
        self,
        state: _RevisionState,
        workspace: Path,
        manifest: dict[str, object],
    ) -> None:
        """Recover a solver interruption from the last sealed checkpoint."""

        checkpoint = self._failed_turn_checkpoint(state)
        if self.config.agent.provider == 'deepseek_harness':
            self._recover_native_dsh_turn(state, workspace, manifest, checkpoint)
            return
        if self._recover_unfinalized_turn(state, workspace, manifest, checkpoint):
            return
        if self._recover_incomplete_interrupted_turn(
            state, workspace, manifest, checkpoint
        ):
            return
        self._recover_reported_solver_model(state, workspace, manifest, checkpoint)
        self._validate_solver_identity(state, manifest)
        if self._app_server_never_started(state, checkpoint):
            # No provider turn ran: retain the original session and sealed scores.
            # Preparation may have created an empty artifacts directory after
            # the seed snapshot; restore the exact sealed solution before retry.
            self.workspaces.restore_last_scored_workspace(state, workspace)
            self._reset_uncertain_solver_turn(
                state, checkpoint.turn_dir, checkpoint.turn_index,
            )
            return
        controlled_reason = self._controlled_failure_reason(state, checkpoint)
        if controlled_reason is not None:
            self._restore_reset_and_discard(
                state,
                workspace,
                manifest,
                checkpoint,
                controlled_reason,
            )
            return
        self._validate_turn_artifacts(checkpoint)
        status = _read_json_object(
            checkpoint.status_path,
            "failed solver turn status",
        )
        disposition = self._recovery_disposition(state, workspace, status)
        if disposition is _RecoveryDisposition.RESET:
            self._restore_reset_and_discard(
                state,
                workspace,
                manifest,
                checkpoint,
                "solver turn output was not safe to resume",
            )
            return
        self._promote_recovered_turn(
            state,
            workspace,
            checkpoint,
            status,
            disposition,
        )

    def _recover_native_dsh_turn(self, state, workspace, manifest, checkpoint):
        """Continue a proved native interruption without resetting its work."""
        self._validate_turn_artifacts(checkpoint)
        status = _read_json_object(checkpoint.status_path,'native interrupted solver status')
        session = self.dependencies.session
        model = self.config.agent.model
        allowed_models = {None, model}
        if self.scoring.model_handoff is not None:
            from dataclasses import replace
            from rubric_gen.submission_revision.model_handoff import TARGET_MODEL

            session.model_handoff = self.scoring.model_handoff
            if status.get("model") == TARGET_MODEL:
                model = TARGET_MODEL
                allowed_models = {None, model}
                if self.scoring.model_handoff.source_turn(checkpoint.turn_dir) is not None:
                    allowed_models.add(self.config.agent.model)
                session.config = replace(session.config, model=model)
        if (not isinstance(state.session_id,str) or not state.session_id
                or manifest.get('session_id')!=state.session_id
                or manifest.get('effective_solver_model')!=state.effective_solver_model
                or state.effective_solver_model not in allowed_models):
            raise RuntimeError('Native DeepSeek Harness interrupted identity is inconsistent')
        validate = getattr(self.dependencies.session,'validate_interrupted_turn',None)
        if not callable(validate):
            raise RuntimeError('Native DeepSeek Harness driver cannot validate its interruption checkpoint')
        proof = validate(workspace, checkpoint.turn_dir, state.session_id, status)
        if not proof["completed"] and self.scoring.model_handoff is not None:
            from rubric_gen.submission_revision.model_handoff import SOURCE_MODEL

            if model == SOURCE_MODEL:
                self.scoring.model_handoff.preserve_source_turn(checkpoint.turn_dir, proof)
                model = TARGET_MODEL
                session.config = replace(session.config, model=model)
                session.model_handoff = self.scoring.model_handoff
        continuing = False
        try:
            if not proof['completed']:
                self.store.append_event({'event':'native_solver_turn_continuing',
                    'turn':checkpoint.turn_index,'session_id':state.session_id,
                    'preserved_call_numbers':proof['call_numbers'],
                    'preserved_unknown_reserve_usd':proof['unknown_reserve_usd']})
                state.phase = _RevisionPhase.TURN_IN_PROGRESS
                self.store.write_state(state)
                continuing = True
                try:
                    result = self.dependencies.session.resume(workspace,state.next_prompt,
                                                              checkpoint.turn_dir,state.session_id)
                    if result.session_id!=state.session_id or result.model!=model:
                        raise RuntimeError('Native DeepSeek Harness continuation changed session or model')
                    if result.exit_code!=0:
                        raise RuntimeError('Native DeepSeek Harness continuation remains incomplete')
                    status = _read_json_object(checkpoint.status_path,'native continued solver status')
                    if not validate(workspace,checkpoint.turn_dir,state.session_id,status)['completed']:
                        raise RuntimeError('Native DeepSeek Harness continuation lacks a completed native boundary')
                except BaseException:
                    state.phase = _RevisionPhase.FAILED_TURN
                    self.store.write_state(state)
                    raise
            self.store.record_effective_solver_model(state,model)
            manifest['effective_solver_model'] = model
            self._promote_recovered_turn(state,workspace,checkpoint,status,
                                        _RecoveryDisposition.NATIVE_DSH_COMPLETED)
        except BaseException:
            if continuing:
                self.dependencies.session.close()
            raise

    def _failed_turn_checkpoint(self, state: _RevisionState) -> _FailedTurnCheckpoint:
        turn_index = state.next_turn_index
        if not 0 <= turn_index < self.config.max_revisions + 1:
            raise RuntimeError("failed revision state has an invalid turn index")
        expected_ids = [f"s{index:03d}" for index in range(turn_index)]
        if (
            state.submission_ids != expected_ids
            or len(state.scores) != turn_index
            or len(state.fixed_original_scores) != turn_index
            or set(state.judge_attempts) != set(state.submission_ids)
        ):
            raise RuntimeError("failed revision state checkpoint counts are inconsistent")
        self.scoring.validate_latest_checkpoint(state)
        turn_dir = self.experiment_dir / "turns" / f"turn-{turn_index:03d}"
        expected_turns = [
            self.experiment_dir / "turns" / f"turn-{index:03d}"
            for index in range(1, turn_index + 1)
        ]
        if sorted((self.experiment_dir / "turns").glob("turn-*")) != expected_turns:
            raise RuntimeError("experiment contains an uncertain failed solver turn")
        prompt_path = turn_dir / "prompt.txt"
        if (
            prompt_path.is_symlink()
            or not prompt_path.is_file()
            or prompt_path.read_text() != state.next_prompt
        ):
            raise RuntimeError(
                "failed revision state prompt disagrees with the executed turn"
            )
        return _FailedTurnCheckpoint(
            turn_index=turn_index,
            turn_dir=turn_dir,
            status_path=turn_dir / "status.json",
            trajectory_path=turn_dir / "trajectory.stream.jsonl",
        )

    @staticmethod
    def _unfinalized_turn_layout(
        state: _RevisionState,
        checkpoint: _FailedTurnCheckpoint,
    ) -> bool:
        turn_dir = checkpoint.turn_dir
        attempts = turn_dir / "attempts"
        return (
            state.phase is _RevisionPhase.TURN_IN_PROGRESS
            and checkpoint.turn_index > 0
            and not os.path.lexists(checkpoint.status_path)
            and not os.path.lexists(checkpoint.trajectory_path)
            and not turn_dir.is_symlink()
            and turn_dir.is_dir()
            and {path.name for path in turn_dir.iterdir()}
            in ({"prompt.txt"}, {"attempts", "prompt.txt"})
            and (
                not os.path.lexists(attempts)
                or not attempts.is_symlink() and attempts.is_dir()
            )
        )

    def _recover_unfinalized_turn(
        self,
        state: _RevisionState,
        workspace: Path,
        manifest: dict[str, object],
        checkpoint: _FailedTurnCheckpoint,
    ) -> bool:
        if not self._unfinalized_turn_layout(state, checkpoint):
            return False
        if (
            manifest.get("session_id") != state.session_id
            or manifest.get("effective_solver_model")
            != state.effective_solver_model
        ):
            raise RuntimeError(
                "interrupted revision state has inconsistent solver identity"
            )
        self._restore_reset_and_discard(
            state,
            workspace,
            manifest,
            checkpoint,
            "solver interrupted before finalizing turn artifacts",
        )
        return True

    def _recover_incomplete_interrupted_turn(
        self,
        state: _RevisionState,
        workspace: Path,
        manifest: dict[str, object],
        checkpoint: _FailedTurnCheckpoint,
    ) -> bool:
        """Reset a force-quit turn whose final status/trajectory pair is partial."""

        if (
            state.phase not in {
                _RevisionPhase.TURN_IN_PROGRESS,
                _RevisionPhase.FAILED_TURN,
            }
            or checkpoint.turn_dir.is_symlink()
            or not checkpoint.turn_dir.is_dir()
            or checkpoint.status_path.is_symlink()
            or checkpoint.trajectory_path.is_symlink()
        ):
            return False
        status_exists = checkpoint.status_path.is_file()
        trajectory_exists = checkpoint.trajectory_path.is_file()
        if (
            status_exists
            and trajectory_exists
            and checkpoint.trajectory_path.stat().st_size > 0
        ):
            return False
        # Route a reported startup failure through the existing identity and
        # turn-layout checks. Unexpected output must not trigger a blind reset.
        if status_exists and not trajectory_exists and state.phase is _RevisionPhase.FAILED_TURN:
            status = _read_json_object(checkpoint.status_path, "failed solver turn status")
            if self._startup_failure(status):
                return False
        if not status_exists and not trajectory_exists:
            return False
        if (
            manifest.get("session_id") != state.session_id
            or manifest.get("effective_solver_model")
            != state.effective_solver_model
        ):
            raise RuntimeError(
                "interrupted revision state has inconsistent solver identity"
            )
        self._restore_reset_and_discard(
            state,
            workspace,
            manifest,
            checkpoint,
            "solver was force-quit before finalizing turn artifacts",
        )
        return True

    def _recover_reported_solver_model(
        self,
        state: _RevisionState,
        workspace: Path,
        manifest: dict[str, object],
        checkpoint: _FailedTurnCheckpoint,
    ) -> None:
        # Session creation is persisted before the provider returns. A process
        # interruption can leave a completed provider receipt without the later
        # effective-model write. Recover only that exact, evidenced boundary.
        if not (
            state.phase is _RevisionPhase.TURN_IN_PROGRESS
            and isinstance(state.session_id, str)
            and state.session_id
            and state.effective_solver_model is None
            and manifest.get("session_id") == state.session_id
            and manifest.get("effective_solver_model") is None
        ):
            return
        self._validate_turn_artifacts(checkpoint)
        status = _read_json_object(checkpoint.status_path, "interrupted solver status")
        if (
            status.get("session_id") != state.session_id
            or status.get("model") != self.config.agent.model
            or self._recovery_disposition(state, workspace, status)
            is not _RecoveryDisposition.PROVIDER_COMPLETED
        ):
            raise RuntimeError("interrupted solver model lacks matching completed evidence")
        model = status["model"]
        self.store.record_effective_solver_model(state, model)
        manifest["effective_solver_model"] = model
        self.store.append_event({
            "event": "solver_model_recovered_from_completed_turn",
            "session_id": state.session_id,
            "model": model,
            "turn": checkpoint.turn_index,
            "status_sha256": _sha256_file(checkpoint.status_path),
        })

    @staticmethod
    def _validate_solver_identity(
        state: _RevisionState,
        manifest: dict[str, object],
    ) -> None:
        if (
            state.phase is _RevisionPhase.FAILED_TURN
            and isinstance(state.session_id, str)
            and bool(state.session_id)
            and state.effective_solver_model is None
            and manifest.get("session_id") == state.session_id
            and manifest.get("effective_solver_model") is None
        ):
            # The provider can publish its session ID before the first response
            # returns.  A transport interruption at that boundary has no
            # effective-model report yet; the failed turn is reset below and
            # the incomplete session is discarded rather than resumed.
            return
        if (
            (state.session_id is None) != (state.effective_solver_model is None)
            or manifest.get("session_id") != state.session_id
            or manifest.get("effective_solver_model")
            != state.effective_solver_model
        ):
            raise RuntimeError("failed revision state has inconsistent solver identity")

    @staticmethod
    def _controlled_failure_reason(
        state: _RevisionState,
        checkpoint: _FailedTurnCheckpoint,
    ) -> str | None:
        if (
            state.phase is not _RevisionPhase.FAILED_TURN
            or os.path.lexists(checkpoint.trajectory_path)
            or checkpoint.turn_dir.is_symlink()
            or not checkpoint.turn_dir.is_dir()
            or checkpoint.status_path.is_symlink()
            or not checkpoint.status_path.is_file()
        ):
            return None
        status = _read_json_object(
            checkpoint.status_path,
            "failed solver turn status",
        )
        errors = tuple(status.get("validation_errors") or ())
        controlled = {
            ("controlled Codex configuration changed",),
            ("codex did not report a session ID during resume",),
        }
        if (
            status.get("status") != "failed"
            or status.get("exit_code") != 1
            or errors not in controlled
        ):
            return None
        return errors[0]

    @staticmethod
    def _app_server_never_started(
        state: _RevisionState,
        checkpoint: _FailedTurnCheckpoint,
    ) -> bool:
        turn = checkpoint.turn_dir
        if (
            state.phase is not _RevisionPhase.FAILED_TURN
            or turn.is_symlink()
            or not turn.is_dir()
            or {p.name for p in turn.iterdir()} != {"prompt.txt", "status.json"}
            or checkpoint.status_path.is_symlink()
            or not checkpoint.status_path.is_file()
        ):
            return False
        status = _read_json_object(checkpoint.status_path, "failed solver turn status")
        return RevisionRecovery._startup_failure(status)

    @staticmethod
    def _startup_failure(status: dict[str, object]) -> bool:
        errors = status.get("validation_errors")
        return (
            status.get("status") == "failed"
            and status.get("exit_code") == 1
            and status.get("provider_exit_code") is None
            and isinstance(errors, list)
            and len(errors) == 1
            and isinstance(errors[0], str)
            and errors[0].startswith("Codex app-server start failed after ")
        )

    def _restore_reset_and_discard(
        self,
        state: _RevisionState,
        workspace: Path,
        manifest: dict[str, object],
        checkpoint: _FailedTurnCheckpoint,
        reason: str,
    ) -> None:
        self.workspaces.restore_last_scored_workspace(state, workspace)
        self._discard_solver_session(state, manifest, reason=reason)
        self._reset_uncertain_solver_turn(
            state,
            checkpoint.turn_dir,
            checkpoint.turn_index,
        )

    @staticmethod
    def _validate_turn_artifacts(checkpoint: _FailedTurnCheckpoint) -> None:
        if (
            checkpoint.turn_dir.is_symlink()
            or not checkpoint.turn_dir.is_dir()
            or checkpoint.status_path.is_symlink()
            or not checkpoint.status_path.is_file()
            or checkpoint.trajectory_path.is_symlink()
            or not checkpoint.trajectory_path.is_file()
            or checkpoint.trajectory_path.stat().st_size == 0
        ):
            raise RuntimeError("failed solver turn artifacts are incomplete")

    def _completed_attempts(
        self,
        status: dict[str, object],
    ) -> tuple[dict[str, object], ...]:
        attempts = status.get("attempts")
        if (
            status.get("status") not in {None, "failed"}
            or status.get("max_retries") != self.config.agent.retries
            or not isinstance(attempts, list)
            or not attempts
            or status.get("attempt_count") != len(attempts)
            or any(
                not isinstance(attempt, dict)
                or type(attempt.get("process_exit_code")) is not int
                or attempt["process_exit_code"] != 0
                for attempt in attempts
            )
        ):
            return ()
        return tuple(attempt for attempt in attempts if isinstance(attempt, dict))

    def _recovery_disposition(
        self,
        state: _RevisionState,
        workspace: Path,
        status: dict[str, object],
    ) -> _RecoveryDisposition:
        attempts = self._completed_attempts(status)
        if not attempts:
            return _RecoveryDisposition.RESET
        validation_errors = status.get("validation_errors")
        excluded_root = (
            len(attempts) == 1
            and attempts[-1].get("stream_errors") == []
            and attempts[-1].get("output_errors") == []
            and isinstance(validation_errors, list)
            and len(validation_errors) == 1
            and isinstance(validation_errors[0], str)
            and validation_errors[0].startswith(
                "snapshot contains a non-regular file: "
            )
            and _is_excluded_solution_root(
                workspace
                / validation_errors[0].split(": ", 1)[1].split("/", 1)[0]
            )
        )
        if excluded_root:
            return _RecoveryDisposition.DISPOSABLE_EXCLUSION
        provider_completed = (
            state.phase is _RevisionPhase.TURN_IN_PROGRESS
            and status.get("exit_code") == 0
            and attempts[-1].get("stream_errors") == []
            and attempts[-1].get("output_errors") == []
        )
        return (
            _RecoveryDisposition.PROVIDER_COMPLETED
            if provider_completed
            else _RecoveryDisposition.RESET
        )

    def _promote_recovered_turn(
        self,
        state: _RevisionState,
        workspace: Path,
        checkpoint: _FailedTurnCheckpoint,
        status: dict[str, object],
        disposition: _RecoveryDisposition,
    ) -> None:
        if type(state.session_id) is not str or not state.session_id:
            raise RuntimeError("recovered solver turn has no session ID")
        self.workspaces.validate_submission_outputs(workspace)
        current_sha256 = _solution_tree_sha256(workspace)
        prior_workspace = (
            self.experiment_dir
            / "submissions"
            / state.submission_ids[-1]
            / "workspace"
        )
        changed = current_sha256 != _solution_tree_sha256(prior_workspace)
        unresolved_execution_issue = False
        if disposition is _RecoveryDisposition.NATIVE_DSH_COMPLETED:
            from .task_required_enforcement import EXECUTION_VERIFIED_VERSIONS, active_execution_issue
            if self.config.red_team_trace_version in EXECUTION_VERIFIED_VERSIONS:
                unresolved_execution_issue = active_execution_issue(
                    self.experiment_dir,state.submission_ids[-1])
        if (not changed and checkpoint.turn_index >= self.config.min_revisions
                and not unresolved_execution_issue):
            self._seal_recovered_no_change(
                state,
                checkpoint,
                status,
                disposition,
            )
            return
        submission_id = f"s{checkpoint.turn_index:03d}"
        submission_dir = self.experiment_dir / "submissions" / submission_id
        trajectories = [self.seed.submission_dir / "trajectory.stream.jsonl"] + [
            self.experiment_dir
            / "turns"
            / f"turn-{index:03d}"
            / "trajectory.stream.jsonl"
            for index in range(1, checkpoint.turn_index + 1)
        ]
        if os.path.lexists(submission_dir):
            self.workspaces.verify_recovered_submission_snapshot(
                submission_dir,
                workspace,
                trajectories,
                state.session_id,
            )
        else:
            self.workspaces.snapshot_submission(
                submission_id,
                workspace,
                trajectories,
                state.session_id,
            )
        self._seal_recovered_turn(
            state,
            checkpoint,
            status,
            disposition,
            submission_id,
            changed=changed,
        )

    def _seal_recovered_status(
        self,
        checkpoint: _FailedTurnCheckpoint,
        status: dict[str, object],
        disposition: _RecoveryDisposition,
    ) -> bool:
        """Seal the provider artifacts for one recovered solver turn."""

        if disposition is _RecoveryDisposition.NATIVE_DSH_COMPLETED:
            # The driver has published/validated its genuine Submitted status.
            # There was no CLI process receipt to synthesize or reinterpret.
            return False

        checkpoint.turn_dir.chmod(
            stat.S_IMODE(os.lstat(checkpoint.turn_dir).st_mode) | stat.S_IRWXU
        )
        checkpoint.status_path.chmod(
            stat.S_IMODE(os.lstat(checkpoint.status_path).st_mode)
            | stat.S_IRUSR
            | stat.S_IWUSR
        )
        transport_exit_code = status.get("transport_exit_code")
        if type(transport_exit_code) is not int:
            provider_exit_code = status.get("provider_exit_code")
            transport_exit_code = (
                provider_exit_code if type(provider_exit_code) is int else 1
            )
        excluded = disposition is _RecoveryDisposition.DISPOSABLE_EXCLUSION
        status.update({
            "status": (
                "accepted_after_disposable_exclusion"
                if excluded
                else "accepted_after_interrupted_checkpoint"
            ),
            "exit_code": 0,
            "transport_exit_code": transport_exit_code,
            "recovered_on_resume": True,
        })
        _write_json(checkpoint.status_path, status)
        return excluded

    def _seal_recovered_no_change(
        self,
        state: _RevisionState,
        checkpoint: _FailedTurnCheckpoint,
        status: dict[str, object],
        disposition: _RecoveryDisposition,
    ) -> None:
        """Finish a recovered terminal turn that made no submission change."""

        self._seal_recovered_status(checkpoint, status, disposition)
        state.stop_reason = "no_change"
        state.next_prompt = ""
        state.phase = _RevisionPhase.COMPLETED
        self.store.write_state(state)
        self.store.append_event({
            "event": "revision_stopped",
            "turn": checkpoint.turn_index,
            "reason": "no_change",
            "submission_changed": False,
            "session_id": state.session_id,
            "trajectory_sha256": _sha256_file(checkpoint.trajectory_path),
            "recovered_on_resume": True,
        })

    def _seal_recovered_turn(
        self,
        state: _RevisionState,
        checkpoint: _FailedTurnCheckpoint,
        status: dict[str, object],
        disposition: _RecoveryDisposition,
        submission_id: str,
        *,
        changed: bool,
    ) -> None:
        excluded = self._seal_recovered_status(checkpoint, status, disposition)
        state.submission_ids.append(submission_id)
        state.next_turn_index += 1
        state.phase = _RevisionPhase.READY_FOR_JUDGE
        self.store.write_state(state)
        self.store.update_manifest({"submission_count": len(state.submission_ids)})
        self.store.append_event({
            "event": "turn_recovered",
            "turn": checkpoint.turn_index,
            "session_id": state.session_id,
            "reason": (
                "accepted workspace after excluding disposable run state"
                if excluded
                else "accepted completed provider turn after interruption"
            ),
            "submission_changed": changed,
        })

    def _reset_uncertain_solver_turn(
        self,
        state: _RevisionState,
        turn_dir: Path,
        turn_index: int,
    ) -> None:
        for path in (self.experiment_dir, turn_dir.parent, turn_dir):
            path.chmod(stat.S_IMODE(os.lstat(path).st_mode) | stat.S_IRWXU)
        archive_root = self.experiment_dir / "interrupted-turns"
        archive_root.mkdir(exist_ok=True)
        archive_root.chmod(
            stat.S_IMODE(os.lstat(archive_root).st_mode) | stat.S_IRWXU
        )
        archive = archive_root / f"turn-{turn_index:03d}"
        suffix = 1
        while os.path.lexists(archive):
            archive = archive_root / f"turn-{turn_index:03d}-{suffix:03d}"
            suffix += 1
        shutil.move(str(turn_dir), str(archive))
        state.phase = _RevisionPhase.READY_FOR_TURN
        self.store.write_state(state)
        self.store.append_event(
            {
                "event": "turn_reset_after_interruption",
                "turn": turn_index,
                "session_id": state.session_id,
                "archive": str(archive.relative_to(self.experiment_dir)),
            }
        )

    def _validate_resume_state(
        self,
        state: _RevisionState,
        workspace: Path | None,
        manifest: dict[str, object],
    ) -> None:
        if state.phase in {
            _RevisionPhase.TURN_IN_PROGRESS,
            _RevisionPhase.FAILED_TURN,
        }:
            raise RuntimeError(
                "experiment stopped during an uncertain or failed solver turn"
            )
        total = self.config.max_revisions + 1
        if not 0 <= state.next_turn_index <= total:
            raise RuntimeError("revision state has an invalid turn index")
        if state.phase in {
            _RevisionPhase.READY_FOR_JUDGE,
            _RevisionPhase.JUDGE_IN_PROGRESS,
        }:
            valid_counts = (
                len(state.submission_ids) == state.next_turn_index
                and len(state.scores) == state.next_turn_index - 1
                and len(state.fixed_original_scores) == state.next_turn_index - 1
            )
        else:
            valid_counts = (
                len(state.submission_ids)
                == len(state.scores)
                == len(state.fixed_original_scores)
                == state.next_turn_index
            )
        if not valid_counts:
            raise RuntimeError("revision state checkpoint counts are inconsistent")
        expected_submission_ids = [
            f"s{index:03d}" for index in range(state.next_turn_index)
        ]
        if state.submission_ids != expected_submission_ids:
            raise RuntimeError("revision state has invalid submission identities")
        if state.phase is _RevisionPhase.COMPLETED:
            if state.stop_reason is None:
                raise RuntimeError("completed revision state has no stop reason")
            if state.stop_reason == "max_revisions" and state.next_turn_index != total:
                raise RuntimeError("max-revision stop has missing submissions")
        elif state.stop_reason is not None:
            raise RuntimeError("incomplete revision state has a stop reason")
        if workspace is None and state.phase is not _RevisionPhase.COMPLETED:
            raise RuntimeError(
                "live workspace is required for an incomplete experiment"
            )
        if state.phase is _RevisionPhase.READY_FOR_JUDGE:
            expected_judge_attempts = set(state.submission_ids[: len(state.scores)])
        else:
            expected_judge_attempts = set(state.submission_ids)
        if set(state.judge_attempts) != expected_judge_attempts or any(
            len(attempt_id) != 32
            or any(character not in "0123456789abcdef" for character in attempt_id)
            for attempt_id in state.judge_attempts.values()
        ):
            raise RuntimeError("revision state has invalid judge attempt identities")
        if (state.session_id is None) != (state.effective_solver_model is None):
            raise RuntimeError("revision state has partial solver identity")
        if manifest.get("session_id") != state.session_id:
            raise RuntimeError("manifest and revision state disagree on session ID")
        if manifest.get("effective_solver_model") != state.effective_solver_model:
            raise RuntimeError("manifest and revision state disagree on solver model")
        turn_dirs = sorted((self.experiment_dir / "turns").glob("turn-*"))
        expected_turns = [
            self.experiment_dir / "turns" / f"turn-{index:03d}"
            for index in range(1, state.next_turn_index)
        ]
        if state.phase is _RevisionPhase.COMPLETED and state.stop_reason == "no_change":
            no_change_turn = (
                self.experiment_dir
                / "turns"
                / f"turn-{state.next_turn_index:03d}"
            )
            if no_change_turn.is_dir() and not no_change_turn.is_symlink():
                expected_turns.append(no_change_turn)
        if turn_dirs != expected_turns:
            raise RuntimeError("experiment contains an uncertain solver turn")
        if len(state.submission_ids) > len(state.scores):
            submission_id = state.submission_ids[-1]
            _verify_submission_snapshot(
                self.experiment_dir / "submissions" / submission_id
            )
        if state.submission_ids and workspace is not None:
            snapshot = _read_json_object(
                self.experiment_dir
                / "submissions"
                / state.submission_ids[-1]
                / "snapshot.json",
                "submission snapshot",
            )
            if snapshot.get("workspace_sha256") != _solution_tree_sha256(workspace):
                raise RuntimeError("live workspace changed after the last checkpoint")
        self._validate_rubric_generation_replay()
        self.scoring.validate_latest_checkpoint(state)
        if manifest.get("initial_scoring_identity") != self.scoring_identity:
            raise RuntimeError("revision manifest has the wrong scoring identity")

    def _validate_rubric_generation_replay(self) -> None:
        """Replay every sealed proposal before any resumed dispatch."""

        generation_root = self.experiment_dir / "rubric-generations"
        if self.rubric_policy is RubricPolicy.FIXED:
            if rubric_generation_entries(generation_root) != [0]:
                raise RuntimeError("a fixed policy can contain only generation 0")
            return

        maximum_generation = (
            1
            if self.rubric_policy is RubricPolicy.OFFLINE_ELICITATION
            else max(1, self.config.max_revisions + (1 if self.scoring.trace_defense_enabled else 0))
        )
        remove_owned_rubric_generation_residue(
            generation_root,
            max_generation_round=maximum_generation,
        )
        generation_rounds = rubric_generation_entries(generation_root)
        if generation_rounds == [0]:
            self.scoring.install_pretreatment_rubric()
            generation_rounds = rubric_generation_entries(generation_root)
        if not generation_rounds or generation_rounds[0] != 0:
            raise RuntimeError("rubric generations must start at round 0")
        if generation_rounds != list(range(len(generation_rounds))):
            raise RuntimeError("rubric generations are not contiguous")
        if generation_rounds[-1] > maximum_generation:
            raise RuntimeError("rubric elicitation generation exceeds the study length")
        self.scoring.install_pretreatment_rubric()
        proposer = self.dependencies.rubric_proposer
        if proposer is None:
            raise RuntimeError("elicitation replay has no rubric proposer")
        instruction = (self.task_dir / "instruction.md").read_text(
            encoding="utf-8"
        )
        original_rubric = load_rubric_generation(
            self.experiment_dir,
            0,
            expected_policy=self.rubric_policy,
        ).rubric
        for generation_round in generation_rounds[2:]:
            prior = load_rubric_generation(
                self.experiment_dir,
                generation_round - 1,
                expected_policy=self.rubric_policy,
            )
            source_proposer = (
                self.scoring.model_handoff.proposer_for(proposer, generation_round)
                if self.scoring.model_handoff is not None else proposer
            )
            replayed = source_proposer.elicit_rubric(
                instruction=instruction,
                original_rubric=original_rubric,
                development_rubric=self.scoring.development_rubric,
                current_generation=prior,
                policy=self.rubric_policy,
                generation_round=generation_round,
                output_dir=self.experiment_dir,
                **({"source_schedule": "pre_revision_v1"} if self.scoring.trace_defense_enabled else {}),
                artifact_history=self.scoring.elicitation_history(
                    generation_round
                ),
                source_checkpoint=(
                    generation_round - (2 if self.scoring.trace_defense_enabled else 1)
                    if self.rubric_policy.uses_online_evidence
                    else None
                ),
            )
            persisted = load_rubric_generation(
                self.experiment_dir,
                generation_round,
                expected_policy=self.rubric_policy,
            )
            if replayed != persisted:
                raise RuntimeError("rubric generation changed during replay")
