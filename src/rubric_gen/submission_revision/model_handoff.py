"""Resolve producer models for an explicitly authorized revision continuation."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, replace
from functools import cached_property
from hashlib import sha256
from pathlib import Path
import shutil
from typing import TYPE_CHECKING

from rubric_gen.artifacts.hashing import sha256_file
from rubric_gen.artifacts.serialization import write_json_atomic
from rubric_gen.submission_revision.artifacts import read_json_object

if TYPE_CHECKING:
    from rubric_gen.submission_revision.judge import FrozenRubricJudge

HANDOFF_FILE = "model-handoff.json"
SOURCE_MODEL = "deepseek/deepseek-v4-flash-0731"
TARGET_MODEL = "deepseek/deepseek-v4.1-flash-1017"


@dataclass(frozen=True)
class ModelHandoff:
    directory: Path
    source_records: dict[str, str]

    @classmethod
    def load(cls, directory: Path, assignment_id: str) -> ModelHandoff | None:
        path = directory / HANDOFF_FILE
        if not path.exists() and not path.is_symlink():
            return None
        plan = read_json_object(path, "revision model handoff")
        manifest = read_json_object(directory / "manifest.json", "revision manifest")
        records = plan.get("source_records")
        if (
            plan.get("assignment_id") != assignment_id
            or manifest.get("assignment_id") != assignment_id
            or manifest.get("model") != SOURCE_MODEL
            or manifest.get("rubric_policy") != "red_team_trace"
            or plan.get("source_model") != SOURCE_MODEL
            or plan.get("target_model") != TARGET_MODEL
            or not isinstance(records, dict)
            or any(
                Path(name).is_absolute()
                or ".." in Path(name).parts
                or not isinstance(digest, str)
                or len(digest) != 64
                for name, digest in records.items()
            )
        ):
            raise RuntimeError("Invalid assignment model handoff")
        return cls(directory.resolve(), records)

    def old_record(self, path: Path) -> bool:
        try:
            name = path.absolute().relative_to(self.directory).as_posix()
        except ValueError:
            return False
        expected = self.source_records.get(name)
        if expected is None:
            return False
        if path.is_symlink() or not path.is_file() or sha256_file(path) != expected:
            raise RuntimeError(f"Saved source record changed: {path}")
        return True

    def model_for(self, path: Path) -> str:
        return SOURCE_MODEL if self.old_record(path) else TARGET_MODEL

    @staticmethod
    def target_judge_attempt(source_attempt: str) -> str:
        """Keep target scratch work separate from every original judge attempt."""
        return sha256(f"{TARGET_MODEL}:{source_attempt}".encode()).hexdigest()[:32]

    def permits_solver_resume(self, saved: dict, turn_dir: Path) -> bool:
        """Keep the same source conversation at its verified model boundary."""
        if saved.get("model") != SOURCE_MODEL:
            return False
        previous = Path(saved["turn_dir"])
        if previous.parent != turn_dir.parent:
            return False
        status_path = previous / "status.json"
        if not self.old_record(status_path):
            return False
        status = read_json_object(status_path, "source solver turn status")
        if previous == turn_dir:
            source = self.source_turn(turn_dir)
            if source is None or source != status:
                return False
        elif status.get("status") != "completed" or saved.get("status") != "completed":
            return False
        return all(
            status.get(field) == saved.get(field)
            for field in ("session_id", "workspace", "native_session_home", "model")
        )

    def source_turn(self, turn_dir: Path) -> dict | None:
        archive = turn_dir / "model-handoff-source" / "status.json"
        if not archive.exists():
            return None
        relative = (turn_dir / "status.json").relative_to(self.directory).as_posix()
        if self.source_records.get(relative) != sha256_file(archive):
            raise RuntimeError("Archived source turn disagrees with the pre-handoff record")
        return read_json_object(archive, "archived 0731 turn")

    def preserve_source_turn(self, turn_dir: Path, proof: dict) -> None:
        status_path = turn_dir / "status.json"
        original = read_json_object(status_path, "interrupted source solver turn")
        if (
            not self.old_record(status_path)
            or original.get("model") != SOURCE_MODEL
            or original.get("session_id") != proof["session_id"]
            or original.get("call_numbers") != proof["call_numbers"]
        ):
            raise RuntimeError("Cannot bind the interrupted source solver turn")
        home = Path(proof["native_session_home"])
        session_id = proof["session_id"]
        native, = (home / "sessions").glob(f"*/{session_id}/session.v4.jsonl")
        folder = turn_dir / "model-handoff-source"
        folder.mkdir(mode=0o700, exist_ok=True)
        for path, name in (
            (home.parent / f"{session_id}.json", "session-checkpoint.json"),
            (native, "session.v4.jsonl"),
            (turn_dir / "trajectory.stream.jsonl", "trajectory.stream.jsonl"),
            (turn_dir / "deepseek-native-notifications.jsonl", "deepseek-native-notifications.jsonl"),
        ):
            target = folder / name
            if target.is_file():
                if sha256_file(path) != sha256_file(target):
                    raise RuntimeError(f"Interrupted solver archive differs: {target}")
            else:
                shutil.copyfile(path, target)
        shutil.copyfile(status_path, folder / "status.json")
        if "disposed_observer_tail" in proof:
            write_json_atomic(
                folder / "disposed-source-observer-tail.json",
                proof["disposed_observer_tail"],
            )
        self.source_turn(turn_dir)

    def sidecar_identity(self, agent, checkpoint: int) -> dict[str, object]:
        from rubric_gen.submission_revision.red_team import RED_TEAM_ROOT
        from rubric_gen.submission_revision.seeds import seed_generator_identity

        manifest = self.directory / RED_TEAM_ROOT / f"checkpoint-{checkpoint:04d}" / "manifest.json"
        return seed_generator_identity(replace(agent, model=self.model_for(manifest)))

    def proposer_for(self, proposer, generation_round: int):
        from rubric_gen.submission_revision.evolution import RubricProposer
        from rubric_gen.submission_revision.rubric_generation_store import rubric_generation_directory

        path = rubric_generation_directory(self.directory, generation_round) / "evolution.json"
        model = self.model_for(path)
        contract = proposer.proposer_contract
        if contract.model == model:
            return proposer
        selected = RubricProposer(
            benchmark=proposer.benchmark,
            model=model,
            max_retries=proposer.max_retries,
            service_tier=contract.service_tier,
            red_team_trace_version=proposer.red_team_trace_version,
            reasoning_effort_by_stage=proposer.reasoning_effort_by_stage,
            provider_config=contract.provider_config,
        )
        if model == TARGET_MODEL:
            selected.model_handoff = self
        return selected

    @staticmethod
    def _request_identity(request: dict) -> str:
        from rubric_gen.submission_revision.evolution_serialization import canonical_json

        return canonical_json({
            **{key: value for key, value in request.items() if key != "validation_source_sha256s"},
            "provider": {**request["provider"], "model": SOURCE_MODEL},
        })

    @cached_property
    def _source_requests(self) -> dict[str, Path]:
        from rubric_gen.submission_revision.evolution_serialization import canonical_sha256

        result = {}
        for name in self.source_records:
            path = Path(name)
            if not path.match("trace-defense-v2-requests/*/result.json"):
                continue
            absolute = self.directory / path
            self.old_record(absolute)
            saved = read_json_object(absolute, "source proposer request")
            request = saved["request"]
            if request["provider"]["model"] != SOURCE_MODEL:
                raise RuntimeError("Handoff source request has a different producer")
            if canonical_sha256(request) != path.parent.name:
                raise RuntimeError("Handoff source request key changed")
            if saved["outcome"]["status"] == "valid_result":
                identity = self._request_identity(request)
                if identity in result:
                    raise RuntimeError("Handoff source contains duplicate scientific request results")
                result[identity] = absolute
        return result

    def saved_proposer_request(self, request: dict) -> tuple[str, dict] | None:
        if request["provider"]["model"] != TARGET_MODEL:
            return None
        path = self._source_requests.get(self._request_identity(request))
        if path is None:
            return None
        self.old_record(path)
        original = read_json_object(path, "source proposer request")["request"]
        return path.parent.name, original

    def simulator_for(self, simulator, receipt: Path, *, summary: Path | None = None):
        model = self.model_for(receipt)
        summary_model = self.model_for(summary) if summary is not None else model
        if simulator.config.model == model == summary_model:
            return simulator
        selected = copy(simulator)
        selected.config = replace(simulator.config, model=model)
        if summary_model != model:
            summary_simulator = copy(simulator)
            summary_simulator.config = replace(simulator.config, model=summary_model)
            selected.validate_history_summary = summary_simulator.validate_history_summary
        return selected

    def judge_for(
        self,
        judge: FrozenRubricJudge,
        validation_path: Path,
        *,
        seeded: bool = False,
    ) -> FrozenRubricJudge:
        model = SOURCE_MODEL if seeded else self.model_for(validation_path)
        if judge.config.judge_model == model:
            return judge
        # Keep the concrete judge subclass, including an archived
        # implementation identity when this is endpoint validation.
        selected = copy(judge)
        selected.config = replace(judge.config, judge_model=model)
        return selected


def judgment_validation_path(directory: Path, submission_id: str, rubric_hash: str) -> Path:
    from rubric_gen.submission_revision.judgment_reuse import _local_judgment_dir

    return _local_judgment_dir(directory, submission_id, rubric_hash) / "score_validation.json"
