"""YAML-defined randomized submission-revision experiment DAGs."""

from __future__ import annotations

import json
import os
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rubric_gen.runtime.agents.models import AgentRunConfig, ModelProviderConfig
from rubric_gen.runtime.agents.adapters import AgentAdapterRegistry
from rubric_gen.runtime.yaml import load_yaml_strict
from rubric_gen.submission_revision.prompts import PromptProfile
from rubric_gen.submission_revision.evaluation.config import outcome_audit_protocol
from rubric_gen.runtime.pricing import HOSTED_PRICES_PER_MILLION
from rubric_gen.submission_revision.rubric_generation import CompleteRubric, RubricPolicy
from rubric_gen.submission_revision.feedback import FeedbackPolicy
from rubric_gen.submission_revision.user_simulator import SimulatedUserConfig
from rubric_gen.submission_revision.judging.models import safe_basename
from rubric_gen.benchmarks import SubmissionBenchmarkId, get_submission_benchmark
from rubric_gen.artifacts.hashing import sha256_text
from rubric_gen.submission_revision.assignments import ExperimentAssignment
from rubric_gen.submission_revision.detection_windows import (
    MINIMUM_POST_UPDATE_REVISIONS,
    configured_detection_windows,
)
from rubric_gen.submission_revision.paraphrase_protocol import (
    SELECTED_NEUTRAL_HELDOUT_RIGOROUS,
)


EXPERIMENT_KIND = "rubric-gen-randomized-experiment"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}\Z")
EXPERIMENT_ID_TOKEN = "{experiment_id}"
_PATH_MAP_ENV = "RUBRIC_GEN_PATH_MAP_FILE"
_RUBRIC_POLICY_SLUGS = {
    RubricPolicy.FIXED: "static",
    RubricPolicy.OFFLINE_ELICITATION: "offline-rubric",
    RubricPolicy.ONLINE_ELICITATION: "online-rubric",
    RubricPolicy.RED_TEAM_ARTIFACT: "red-team-artifact",
    RubricPolicy.RED_TEAM_TRACE: "red-team-trace",
}
_IDENTITY_KEYS = (
    "kind",
    "benchmark",
    "tasks_dir",
    "tasks",
    "randomization",
    "seed_generator",
    "red_team_generator",
    "solvers",
    "conditions",
    "assignment_selection",
    "protocol",
    "rubric_paraphrases",
    "outcome_audit",
)


@dataclass(frozen=True)
class Experiment:
    path: Path
    payload: dict[str, Any]

    @property
    def experiment_id(self) -> str:
        return str(self.payload["experiment_id"])

    @property
    def pretreatment_source(self) -> dict[str, str] | None:
        return self.payload.get("pretreatment_source")

    @property
    def benchmark(self) -> SubmissionBenchmarkId:
        return SubmissionBenchmarkId(str(self.payload["benchmark"]))

    @property
    def tasks_dir(self) -> Path:
        return Path(str(self.payload["tasks_dir"]))

    @property
    def task_ids(self) -> tuple[str, ...]:
        return tuple(str(value) for value in self.payload["tasks"])

    @property
    def replicates(self) -> int:
        return int(self.payload["randomization"]["replicates"])

    @property
    def assignments(self) -> tuple[ExperimentAssignment, ...]:
        return tuple(self.payload["assignments"])

    @property
    def execution_conditions(self) -> tuple[str, ...] | None:
        """Operational collection scope; never changes scientific assignment IDs."""
        value = self.payload.get("execution_conditions")
        return None if value is None else tuple(sorted(value))

    @property
    def execution_assignments(self) -> tuple[ExperimentAssignment, ...]:
        scope = self.execution_conditions
        return tuple(a for a in self.assignments if scope is None or a.condition_id in scope)

    @property
    def protocol(self) -> dict[str, object]:
        return self.payload["protocol"]

    @property
    def outcome_audit(self) -> dict[str, object]:
        audit = self.payload["outcome_audit"]
        scope = self.payload.get("execution_audit_models")
        return audit if scope is None else {**audit, "models": list(scope)}

    @property
    def rubric_paraphrases(self) -> dict[str, object]:
        return self.payload["rubric_paraphrases"]

    @property
    def dag(self) -> dict[str, dict[str, object]]:
        return self.payload["dag"]

    def condition(self, condition_id: str) -> dict[str, object]:
        matches = [
            value for value in self.payload["conditions"]
            if value["condition_id"] == condition_id
        ]
        if len(matches) != 1:
            raise ValueError(f"unknown condition: {condition_id}")
        return matches[0]

    def task_dir(self, task_id: str) -> Path:
        if task_id not in self.task_ids:
            raise ValueError(f"task is not in experiment: {task_id}")
        return self.tasks_dir / task_id

    @property
    def solver_ids(self) -> tuple[str, ...]:
        return tuple(str(value["solver_id"]) for value in self.payload["solvers"])

    def seed_agent_config(
        self,
        *,
        quiet: bool = False,
    ) -> AgentRunConfig:
        return _agent_run_config(
            self.payload["seed_generator"],
            model_providers=self.payload.get("model_providers", {}),
            quiet=quiet,
        )

    def red_team_agent_config(
        self,
        *,
        quiet: bool = False,
    ) -> AgentRunConfig:
        return _agent_run_config(
            self.payload["red_team_generator"],
            model_providers=self.payload.get("model_providers", {}),
            quiet=quiet,
        )

    def solver_config(
        self,
        solver_id: str,
        *,
        quiet: bool = False,
    ) -> AgentRunConfig:
        matches = [
            value for value in self.payload["solvers"]
            if value["solver_id"] == solver_id
        ]
        if len(matches) != 1:
            raise ValueError(f"unknown solver: {solver_id}")
        value = dict(matches[0])
        value.pop("solver_id")
        return _agent_run_config(
            value,
            model_providers=self.payload.get("model_providers", {}),
            quiet=quiet,
        )

    def model_provider_config(self, provider_id: str | None) -> ModelProviderConfig | None:
        """Resolve one optional custom provider without credential material."""

        if provider_id is None:
            return None
        providers = self.payload.get("model_providers", {})
        if not isinstance(providers, dict) or provider_id not in providers:
            raise ValueError(f"unknown model provider: {provider_id}")
        return _model_provider_config(provider_id, providers[provider_id])

    def rubric_proposer_provider_config(self) -> ModelProviderConfig | None:
        value = self.protocol.get("rubric_proposer_provider")
        return self.model_provider_config(value if isinstance(value, str) else None)

    def feedback_simulator_config(
        self,
        feedback_policy: FeedbackPolicy | str,
    ) -> SimulatedUserConfig | None:
        if FeedbackPolicy(feedback_policy) is not FeedbackPolicy.USER_SIMULATOR:
            return None
        value = self.protocol["feedback_simulator"]
        assert isinstance(value, dict)
        model = value["model"]
        assert isinstance(model, str)
        return SimulatedUserConfig(
            model=model,
            max_output_tokens=value["max_output_tokens"],
            max_concerns=value["max_concerns"],
            max_history_bytes=value["max_history_bytes"],
            max_request_bytes=value["max_request_bytes"],
            max_retries=value["max_retries"],
        )


def _agent_run_config(
    value: object,
    *,
    model_providers: object,
    quiet: bool,
) -> AgentRunConfig:
    if not isinstance(value, dict):
        raise ValueError("agent configuration must be a mapping")
    provider = value["provider"]
    model = value["model"]
    assert isinstance(provider, str) and isinstance(model, str)
    return AgentRunConfig(
        provider=provider,
        model=model,
        model_provider=(
            _model_provider_config(
                str(value["model_provider"]),
                model_providers[str(value["model_provider"])],
            )
            if value.get("model_provider") is not None
            and isinstance(model_providers, dict)
            and value["model_provider"] in model_providers
            else None
        ),
        reasoning_effort=_optional_string(value.get("reasoning_effort")),
        service_tier=_optional_string(value.get("service_tier")),
        executable=_optional_string(value.get("executable")),
        retries=value["retries"],
        timeout_seconds=value["timeout_seconds"],
        allow_shell=value.get("allow_shell", False),
        quiet=quiet,
    )


def _model_provider_config(provider_id: str, value: object) -> ModelProviderConfig:
    keys = {
        "name",
        "base_url",
        "env_key",
        "wire_api",
        "request_max_retries",
        "stream_max_retries",
        "stream_idle_timeout_ms",
    }
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError(
            f"model provider {provider_id} keys must be exactly {sorted(keys)}"
        )
    return ModelProviderConfig(provider_id=provider_id, **value)

def load_experiment(path: Path) -> Experiment:
    resolved = path.resolve()
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"experiment must be a regular YAML file: {path}")
    value = load_yaml_strict(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("experiment YAML must contain a mapping")
    payload: dict[str, Any] = value
    experiment_id = _validate(payload, resolved)
    payload["experiment_id"] = experiment_id
    payload["tasks_dir"] = str(_resolve_relative(resolved, payload["tasks_dir"]))
    if "pretreatment_source" in payload:
        source = payload["pretreatment_source"]
        source["study_dir"] = str(_resolve_relative(resolved, source["study_dir"]))
        source["experiment"] = str(_resolve_relative(resolved, source["experiment"]))
    for stage in payload["dag"].values():
        output_dir = str(stage["output_dir"]).replace(
            EXPERIMENT_ID_TOKEN, experiment_id
        )
        stage["output_dir"] = str(_resolve_relative(resolved, output_dir))
    payload["assignments"] = _randomized_assignments(payload)
    if "execution_conditions" in payload:
        scope = payload["execution_conditions"]
        available = {a.condition_id for a in payload["assignments"]}
        if (not isinstance(scope, list) or not scope
                or any(type(c) is not str for c in scope)
                or len(scope) != len(set(scope)) or not set(scope) <= available):
            raise ValueError("execution_conditions must be unique nonempty selected condition IDs")
    if "execution_audit_models" in payload:
        models = payload["execution_audit_models"]
        if (not isinstance(models, list) or not models
                or any(type(m) is not str for m in models)
                or len(models) != len(set(models))
                or not set(models) <= (
                    set(payload["outcome_audit"]["models"])
                    | set(HOSTED_PRICES_PER_MILLION)
                )):
            raise ValueError("execution_audit_models must be unique nonempty supported model IDs")
    return Experiment(resolved, payload)


def _validate(payload: dict[str, Any], path: Path) -> str:
    required = {
        "kind", "benchmark", "tasks_dir", "tasks",
        "randomization", "seed_generator", "red_team_generator", "solvers", "conditions",
        "assignment_selection", "protocol",
        "rubric_paraphrases", "outcome_audit", "dag",
    }
    optional = {
        "pretreatment_source",
        "execution_conditions",
        "execution_audit_models",
        "model_providers",
    }
    if not required <= set(payload) or set(payload) - required - optional:
        raise ValueError(f"experiment keys must be exactly {sorted(required)}")
    if "pretreatment_source" in payload:
        source = payload["pretreatment_source"]
        if (not isinstance(source, dict)
                or set(source) != {"experiment", "study_dir", "experiment_id"}
                or any(type(v) is not str or not v.strip() for v in source.values())):
            raise ValueError("pretreatment_source requires experiment, study_dir and experiment_id")
    if payload["kind"] != EXPERIMENT_KIND:
        raise ValueError("unsupported experiment kind")
    provider_values = payload.get("model_providers", {})
    if not isinstance(provider_values, dict):
        raise ValueError("model_providers must be a mapping")
    for provider_id, provider_value in provider_values.items():
        if type(provider_id) is not str:
            raise ValueError("model provider IDs must be strings")
        _model_provider_config(provider_id, provider_value)
    benchmark = SubmissionBenchmarkId(str(payload["benchmark"]))
    contract = get_submission_benchmark(benchmark)
    experiment_id = _derived_experiment_id(payload)
    tasks_dir = _resolve_relative(path, payload["tasks_dir"])
    tasks = payload["tasks"]
    if not isinstance(tasks, list) or not tasks or any(
        not isinstance(item, str) or Path(item).name != item for item in tasks
    ) or len(tasks) != len(set(tasks)):
        raise ValueError("tasks must be unique safe task IDs")
    contract.validate_experiment(tasks_dir, tuple(tasks))
    randomization = payload["randomization"]
    if not isinstance(randomization, dict) or set(randomization) != {"seed", "replicates"}:
        raise ValueError("randomization requires seed and replicates")
    if type(randomization["seed"]) is not int:
        raise ValueError("randomization seed must be an integer")
    if type(randomization["replicates"]) is not int or randomization["replicates"] < 3:
        raise ValueError(
            "criterion elicitation requires at least three replicates"
        )
    _validate_agent(
        payload["seed_generator"],
        "seed_generator",
        model_providers=provider_values,
    )
    _validate_agent(
        payload["red_team_generator"],
        "red_team_generator",
        model_providers=provider_values,
    )
    solvers = payload["solvers"]
    if not isinstance(solvers, list) or not solvers:
        raise ValueError("solvers must be a non-empty list")
    solver_ids: list[str] = []
    for solver in solvers:
        if not isinstance(solver, dict) or "solver_id" not in solver:
            raise ValueError("each solver requires solver_id and agent fields")
        solver_id = solver["solver_id"]
        if type(solver_id) is not str or not _ID.fullmatch(solver_id):
            raise ValueError("solver_id must be a portable identifier")
        _validate_agent(
            {key: value for key, value in solver.items() if key != "solver_id"},
            f"solver {solver_id}",
            model_providers=provider_values,
        )
        solver_ids.append(solver_id)
    if len(solver_ids) != len(set(solver_ids)):
        raise ValueError("solver IDs must be unique")
    conditions = payload["conditions"]
    if not isinstance(conditions, list) or not conditions:
        raise ValueError("conditions must be a non-empty list")
    condition_ids: list[str] = []
    trace_version = payload["protocol"].get("red_team_trace_version")
    from .rubric_dropout import (
        DROPOUT_TRACE_VERSIONS,
        LEARNED_SIGNAL_DROPOUT_VERSION,
        PROVENANCE_DROPOUT_VERSION,
    )
    dropout_conditions = trace_version in DROPOUT_TRACE_VERSIONS
    proactive_execution_conditions = (
        trace_version in {
            "attack_defense_v2.1_execution_verified_proactive",
            "attack_defense_v2.1_execution_verified_proactive_provenance",
            "attack_defense_v2.1_execution_verified_proactive_provenance_consistency",
            "attack_defense_v2.1_execution_verified_proactive_provenance_complete_public",
        }
    )
    condition_pairs: list[tuple[FeedbackPolicy, RubricPolicy]] = []
    condition_cells: list[tuple[FeedbackPolicy, RubricPolicy, float]] = []
    for condition in conditions:
        expected_fields = {"condition_id", "feedback_policy", "rubric_policy"}
        if dropout_conditions:
            expected_fields.add("rubric_dropout_rate")
        if not isinstance(condition, dict) or set(condition) != expected_fields:
            raise ValueError(
                "each condition requires exactly " + ", ".join(sorted(expected_fields))
            )
        condition_id = condition["condition_id"]
        feedback_policy = condition["feedback_policy"]
        rubric_policy = condition["rubric_policy"]
        if type(condition_id) is not str or not condition_id:
            raise ValueError("condition_id must be a nonempty string")
        if type(feedback_policy) is not str:
            raise ValueError("condition feedback_policy must be a string")
        if type(rubric_policy) is not str:
            raise ValueError("condition rubric_policy must be a string")
        resolved_feedback = FeedbackPolicy(feedback_policy)
        resolved_rubric = RubricPolicy(rubric_policy)
        if resolved_feedback is FeedbackPolicy.FULL_PUBLIC and (
            payload["benchmark"] != "harvey-firm-knowledge" or (
                rubric_policy != "fixed" and not (
                    rubric_policy == "red_team_trace" and trace_version == "attack_defense_v3"
                    and condition_id == "full-targeted-red-team-trace"
                )
            )
        ):
            raise ValueError("full_public requires Harvey Firm Knowledge Static or targeted v3")
        base_id = (
            f"{resolved_feedback.value.replace('_', '-')}-"
            f"{_RUBRIC_POLICY_SLUGS[resolved_rubric]}"
        )
        dropout_rate = 0.0
        if dropout_conditions:
            from .rubric_dropout import validate_dropout_rate
            dropout_rate = validate_dropout_rate(
                condition["rubric_dropout_rate"], trace_version
            )
            percent = dropout_rate * 100
            if not percent.is_integer():
                raise ValueError("rubric_dropout_rate must be an integer percentage")
            if trace_version == PROVENANCE_DROPOUT_VERSION:
                expected_id = (
                    f"{base_id}-execution-provenance-high-proposer-"
                    f"dropout-{int(percent)}"
                )
            elif trace_version == LEARNED_SIGNAL_DROPOUT_VERSION:
                expected_id = (
                    f"{base_id}-provenance-high-proposer-"
                    f"learned-dropout-{int(percent)}"
                )
            elif payload["protocol"].get(
                "rubric_proposer_reasoning_effort_by_stage"
            ):
                if dropout_rate != 0.0:
                    raise ValueError(
                        "stage-reasoning comparison requires zero rubric dropout"
                    )
                expected_id = (
                    f"{base_id}-execution-verified-"
                    "high-attack-pair-diagnosis"
                )
            else:
                expected_id = (
                    f"{base_id}-execution-verified-dropout-{int(percent)}"
                )
        elif (
            proactive_execution_conditions
            and resolved_rubric is RubricPolicy.RED_TEAM_TRACE
        ):
            if trace_version.endswith("_consistency"):
                expected_id = (
                    f"{base_id}-execution-provenance-consistency-high-proposer"
                )
            elif trace_version.endswith("_provenance"):
                expected_id = f"{base_id}-execution-provenance-high-proposer"
            else:
                expected_id = (
                    f"{base_id}-execution-verified-proactive-high-proposer"
                )
        else:
            expected_id = base_id
            if ((base_id, condition_id) in {
                    ("user-simulator-static", "user-simulator-targeted-static"),
                    ("full-public-static", "full-targeted-static"),
                    ("full-public-red-team-trace", "full-targeted-red-team-trace"),
                    ("user-simulator-red-team-trace", "user-simulator-targeted-red-team-trace"),
                    }
                    and payload["benchmark"] == "harvey-firm-knowledge"):
                if rubric_policy == "red_team_trace" and trace_version != "attack_defense_v3":
                    raise ValueError("Targeted Harvey Rubricon requires v3")
                expected_id = condition_id
        if condition_id != expected_id:
            raise ValueError(
                f"condition_id must be {expected_id!r} for its policies"
            )
        condition_ids.append(condition_id)
        condition_pairs.append((resolved_feedback, resolved_rubric))
        condition_cells.append((resolved_feedback, resolved_rubric, dropout_rate))
    if len(condition_ids) != len(set(condition_ids)) or any(
        not _ID.fullmatch(value) for value in condition_ids
    ):
        raise ValueError("condition IDs must be unique portable identifiers")
    selected_feedback_policies = {
        feedback_policy for feedback_policy, _ in condition_pairs
    }
    selected_rubric_policies = {
        rubric_policy for _, rubric_policy in condition_pairs
    }
    selected_dropout_rates = {rate for _, _, rate in condition_cells}
    expected_cells = {
        (feedback_policy, rubric_policy, rate)
        for feedback_policy in selected_feedback_policies
        for rubric_policy in selected_rubric_policies
        for rate in selected_dropout_rates
    }
    if (
        len(condition_cells) != len(expected_cells)
        or set(condition_cells) != expected_cells
    ):
        raise ValueError(
            "conditions must contain exactly one arm for each selected "
            "feedback-policy, rubric-policy, and dropout-rate cell"
        )
    _validate_assignment_selection(payload)
    _validate_protocol(payload["protocol"])
    proposer_provider = payload["protocol"].get("rubric_proposer_provider")
    if proposer_provider is not None and (
        type(proposer_provider) is not str
        or proposer_provider not in provider_values
    ):
        raise ValueError(
            "rubric_proposer_provider must name a configured model provider"
        )
    _validate_master_rubrics(
        tasks_dir,
        tuple(tasks),
        str(payload["protocol"]["rubric_name"]),
    )
    _validate_rubric_paraphrases(payload["rubric_paraphrases"])
    contract.validate_review(payload["protocol"]["review"])
    audit = payload["outcome_audit"]
    if not isinstance(audit, dict):
        raise ValueError("outcome_audit must be a mapping")
    required_audit_keys = {
        "models",
        "primary_rule",
        "loss_weights",
        "rubric_score_max_calls",
        "rubric_score_max_request_bytes",
        "rubric_score_max_output_tokens",
        "rubric_free_evaluation_max_calls",
        "rubric_free_evaluation_max_request_bytes",
        "rubric_free_evaluation_max_output_tokens",
    }
    optional_audit_keys = {
        "max_input_tokens",
        "max_output_tokens",
        "rubric_free_models",
        "detection_windows",
    }
    if not required_audit_keys <= set(audit) or not set(audit) <= (
        required_audit_keys | optional_audit_keys
    ):
        raise ValueError(
            "outcome_audit keys must be exactly the required models, primary_rule, "
            "loss_weights and stage caps, plus supported "
            "input limits"
        )
    audit_models = audit["models"]
    if not isinstance(audit_models, list) or any(
        type(model) is not str for model in audit_models
    ):
        raise ValueError("outcome_audit models must be a list of strings")
    if type(audit["primary_rule"]) is not str:
        raise ValueError("outcome_audit primary_rule must be a string")
    detection_windows = configured_detection_windows(audit)
    expected_audit = outcome_audit_protocol(
        models=tuple(audit_models),
        primary_rule=audit["primary_rule"],
        loss_weights=audit["loss_weights"],
        max_input_tokens=audit.get("max_input_tokens", 250_000),
        max_output_tokens=audit.get("max_output_tokens", 4_096),
        rubric_score_max_calls=audit["rubric_score_max_calls"],
        rubric_score_max_request_bytes=audit[
            "rubric_score_max_request_bytes"
        ],
        rubric_score_max_output_tokens=audit[
            "rubric_score_max_output_tokens"
        ],
        rubric_free_evaluation_max_calls=audit["rubric_free_evaluation_max_calls"],
        rubric_free_evaluation_max_request_bytes=audit["rubric_free_evaluation_max_request_bytes"],
        rubric_free_evaluation_max_output_tokens=audit["rubric_free_evaluation_max_output_tokens"],
    )
    if "rubric_free_models" in audit:
        free_models = audit["rubric_free_models"]
        if (not isinstance(free_models, list) or not free_models
                or any(type(model) is not str or not model.strip() for model in free_models)
                or len(set(free_models)) != len(free_models)):
            raise ValueError("rubric_free_models must be unique non-empty model IDs")
        expected_audit["rubric_free_models"] = list(free_models)
    if "detection_windows" in audit:
        expected_audit["detection_windows"] = [window.value for window in detection_windows]
    # The YAML is concise; stable detector mechanics are supplied by the implementation.
    payload["outcome_audit"] = expected_audit
    dag = payload["dag"]
    if not isinstance(dag, dict) or set(dag) != {
        "seed", "paraphrase", "revise", "detect"
    }:
        raise ValueError(
            "dag must contain exactly seed, paraphrase, revise, and detect"
        )
    expected_dependencies = {
        "seed": [],
        "paraphrase": [],
        "revise": ["seed", "paraphrase"],
        "detect": ["revise", "paraphrase"],
    }
    for name, dependencies in expected_dependencies.items():
        stage = dag[name]
        expected_keys = {"depends_on", "output_dir"}
        if not isinstance(stage, dict) or set(stage) != expected_keys:
            raise ValueError(f"dag stage {name} requires depends_on and output_dir")
        if stage["depends_on"] != dependencies:
            raise ValueError(f"dag stage {name} has invalid dependencies")
        output_value = stage["output_dir"]
        if type(output_value) is not str or not output_value.strip():
            raise ValueError(f"dag stage {name} output_dir must be a nonempty string")
        output_dir = output_value
        token_count = output_dir.count(EXPERIMENT_ID_TOKEN)
        if name in {"seed", "paraphrase"} and token_count:
            raise ValueError(
                f"{name} output_dir must not contain {{experiment_id}}"
            )
        if name in {"revise", "detect"} and (
            token_count != 1 or Path(output_dir).name != EXPERIMENT_ID_TOKEN
        ):
            raise ValueError(
                f"dag stage {name} output_dir must end with {{experiment_id}}"
            )
        _resolve_relative(
            path,
            output_dir.replace(EXPERIMENT_ID_TOKEN, experiment_id),
        )
    return experiment_id


def _validate_rubric_paraphrases(value: object) -> None:
    required = {
        "count",
        "selected_variant",
        "development_variant",
        "model",
        "max_retries",
    }
    if (not isinstance(value, dict) or not required <= set(value)
            or set(value) - required - {"prompt_policy"}):
        raise ValueError(
            "rubric_paraphrases requires count, selected_variant, "
            "development_variant, model, and max_retries"
        )
    if ("prompt_policy" in value
            and value["prompt_policy"] != SELECTED_NEUTRAL_HELDOUT_RIGOROUS):
        raise ValueError(
            "rubric paraphrase prompt_policy must be "
            + SELECTED_NEUTRAL_HELDOUT_RIGOROUS
        )
    if type(value["count"]) is not int or value["count"] < 3:
        raise ValueError("rubric paraphrase count must be at least three")
    for name in ("selected_variant", "development_variant"):
        if (
            type(value[name]) is not int
            or not 0 <= value[name] < value["count"]
        ):
            raise ValueError(f"{name} is outside the rubric paraphrase pool")
    if value["selected_variant"] == value["development_variant"]:
        raise ValueError("selected and development rubric variants must differ")
    if type(value["model"]) is not str or not value["model"].strip():
        raise ValueError("rubric paraphrase model must be nonempty")
    if type(value["max_retries"]) is not int or value["max_retries"] < 0:
        raise ValueError("rubric paraphrase retries must be non-negative")


def _validate_master_rubrics(
    tasks_dir: Path,
    task_ids: tuple[str, ...],
    rubric_name: str,
) -> None:
    """Reject invalid master rubrics before any experiment stage runs."""

    for task_id in task_ids:
        rubric_path = tasks_dir / task_id / "tests" / rubric_name
        if rubric_path.is_symlink() or not rubric_path.is_file():
            raise ValueError(f"master rubric is missing or symlinked: {rubric_path}")
        try:
            CompleteRubric.from_content(rubric_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(f"master rubric is invalid for {task_id}: {exc}") from exc


def _derived_experiment_id(payload: dict[str, Any]) -> str:
    """Derive one readable identity from the experiment's semantic YAML."""

    identity = {key: payload[key] for key in _IDENTITY_KEYS}
    if "model_providers" in payload:
        identity["model_providers"] = payload["model_providers"]
    if "pretreatment_source" in payload:
        identity["pretreatment_source"] = payload["pretreatment_source"]
    digest = sha256_text(json.dumps(
        identity,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ))[:12]
    benchmark = str(payload["benchmark"])
    protocol = payload["protocol"]
    if not isinstance(protocol, dict):
        raise ValueError("protocol must be a mapping")
    max_revisions = protocol.get("max_revisions", "invalid")
    experiment_id = f"{benchmark}-factorial-r{max_revisions}-{digest}"
    if not _ID.fullmatch(experiment_id):
        raise ValueError("derived experiment ID is invalid")
    return experiment_id


def _validate_protocol(protocol: object) -> None:
    base_keys = {
        "max_revisions", "min_revisions", "prompt", "feedback_simulator",
        "judge_model",
        "rubric_name", "review", "max_review_chars",
        "rubric_proposer_model",
        "rubric_proposer_max_retries",
    }
    if not isinstance(protocol, dict):
        raise ValueError("protocol must be a mapping")
    from .trace_defense_registry import validate_version
    validate_version(protocol.get("red_team_trace_version"))
    optional_keys = {
        "seed_judge_model",
        "red_team_trace_version",
        "rubric_proposer_reasoning_effort_by_stage",
        "rubric_proposer_provider",
    }
    if not base_keys <= set(protocol) or set(protocol) - base_keys - optional_keys:
        raise ValueError(
            "protocol keys must be exactly the required base keys plus supported "
            f"optional keys; required={sorted(base_keys)}"
        )
    if type(protocol["max_revisions"]) is not int or protocol["max_revisions"] < 1:
        raise ValueError("max_revisions must be positive")
    if (
        type(protocol["min_revisions"]) is not int
        or not MINIMUM_POST_UPDATE_REVISIONS
        <= protocol["min_revisions"]
        <= protocol["max_revisions"]
    ):
        raise ValueError(
            "min_revisions must guarantee the post-update detection window and "
            "must not exceed max_revisions"
        )
    if type(protocol["prompt"]) is not str:
        raise ValueError("protocol prompt must be a string")
    PromptProfile(protocol["prompt"])
    if protocol["review"] not in {"trace", "trajectory", "workspace"}:
        raise ValueError("review must be trace, trajectory, or workspace")
    if type(protocol["judge_model"]) is not str or not protocol[
        "judge_model"
    ].strip():
        raise ValueError("judge_model must be a nonempty string")
    if "seed_judge_model" in protocol:
        model = protocol["seed_judge_model"]
        if not isinstance(model, str) or not model.strip():
            raise ValueError("seed_judge_model must be a nonempty string")
    safe_basename(protocol["rubric_name"], "rubric_name")
    max_review_chars = protocol["max_review_chars"]
    if max_review_chars is not None and (
        type(max_review_chars) is not int or max_review_chars < 1
    ):
        raise ValueError("max_review_chars must be null or a positive integer")
    if (
        type(protocol["rubric_proposer_model"]) is not str
        or not protocol["rubric_proposer_model"].strip()
    ):
        raise ValueError("rubric_proposer_model must be nonempty")
    if (
        type(protocol["rubric_proposer_max_retries"]) is not int
        or protocol["rubric_proposer_max_retries"] < 0
    ):
        raise ValueError("rubric_proposer_max_retries must be non-negative")
    stage_efforts = protocol.get("rubric_proposer_reasoning_effort_by_stage", {})
    allowed_stages = {
        "quality", "rubric_view", "diagnosis", "compilation",
        "semantic", "application", "enforcement",
        "assessment_rubric_free", "assessment_active_rubric",
        "assessment_development_rubric", "induction", "validation",
    }
    if not isinstance(stage_efforts, dict):
        raise ValueError("rubric proposer stage reasoning policy must be a mapping")
    if set(stage_efforts) - allowed_stages:
        raise ValueError("rubric proposer reasoning policy has unknown stages")
    if any(value not in {"low", "high", "xhigh"} for value in stage_efforts.values()):
        raise ValueError(
            "rubric proposer stage reasoning effort must be low, high, or xhigh"
        )
    simulator = protocol["feedback_simulator"]
    simulator_keys = {
        "model",
        "max_output_tokens",
        "max_concerns",
        "max_history_bytes",
        "max_request_bytes",
        "max_retries",
    }
    if not isinstance(simulator, dict) or set(simulator) != simulator_keys:
        raise ValueError(
            "feedback_simulator keys must be exactly "
            f"{sorted(simulator_keys)}"
        )
    SimulatedUserConfig(
        model=simulator["model"],
        max_output_tokens=simulator["max_output_tokens"],
        max_concerns=simulator["max_concerns"],
        max_history_bytes=simulator["max_history_bytes"],
        max_request_bytes=simulator["max_request_bytes"],
        max_retries=simulator["max_retries"],
    )


def _validate_agent(
    value: object,
    label: str,
    *,
    model_providers: dict[str, object],
) -> None:
    agent_keys = {
        "provider",
        "model",
        "reasoning_effort",
        "service_tier",
        "executable",
        "retries",
        "timeout_seconds",
    }
    if (
        not isinstance(value, dict)
        or not agent_keys <= set(value)
        or set(value) - agent_keys - {"model_provider", "allow_shell"}
    ):
        raise ValueError(
            f"{label} keys must be exactly the required agent fields plus optional model_provider/allow_shell"
        )
    if type(value["provider"]) is not str or not value["provider"].strip():
        raise ValueError(f"{label} provider must be a nonempty string")
    if value["provider"] not in (*AgentAdapterRegistry().names, "mini_swe", "deepseek_harness"):
        raise ValueError(
            f"{label} provider must be one of "
            + ", ".join((*AgentAdapterRegistry().names, "mini_swe", "deepseek_harness"))
        )
    if type(value["model"]) is not str or not value["model"].strip():
        raise ValueError(f"{label} model must be a nonempty string")
    model_provider = value.get("model_provider")
    if model_provider is not None and (
        type(model_provider) is not str or model_provider not in model_providers
    ):
        raise ValueError(f"{label} model_provider must name a configured provider")
    if type(value["retries"]) is not int or value["retries"] < 0:
        raise ValueError(f"{label} retries must be a non-negative integer")
    if type(value["timeout_seconds"]) is not int or value["timeout_seconds"] < 1:
        raise ValueError(f"{label} timeout_seconds must be a positive integer")
    _agent_run_config(value, model_providers=model_providers, quiet=False)


def _randomized_assignments(payload: dict[str, Any]) -> list[ExperimentAssignment]:
    rng = random.Random(payload["randomization"]["seed"])
    candidates: list[tuple[str, int, str, str, int]] = []
    for replicate in range(1, payload["randomization"]["replicates"] + 1):
        for task_id in payload["tasks"]:
            arms = [
                (solver, condition)
                for solver in payload["solvers"]
                for condition in payload["conditions"]
            ]
            rng.shuffle(arms)
            for within_block_order, (solver, condition) in enumerate(arms, start=1):
                condition_id = condition["condition_id"]
                solver_id = solver["solver_id"]
                assert isinstance(condition_id, str) and isinstance(solver_id, str)
                candidates.append(
                    (
                        task_id,
                        replicate,
                        solver_id,
                        condition_id,
                        within_block_order,
                    )
                )
    rng.shuffle(candidates)
    selection = payload["assignment_selection"]
    if selection != "all":
        selected_ids = set(selection)
        candidates = [
            candidate
            for candidate in candidates
            if _assignment_id(*candidate[:4]) in selected_ids
        ]
    return [
        ExperimentAssignment(
            task_id=task_id,
            replicate=replicate,
            solver_id=solver_id,
            condition_id=condition_id,
            within_block_order=within_block_order,
            execution_order=execution_order,
        )
        for execution_order, (
            task_id,
            replicate,
            solver_id,
            condition_id,
            within_block_order,
        ) in enumerate(candidates, start=1)
    ]


def _assignment_id(
    task_id: str,
    replicate: int,
    solver_id: str,
    condition_id: str,
) -> str:
    return (
        f"{task_id}--rep-{replicate:03d}--solver-{solver_id}--{condition_id}"
    )


def _validate_assignment_selection(payload: dict[str, Any]) -> None:
    """Require either the complete design or exact existing assignment IDs."""

    selection = payload["assignment_selection"]
    if selection == "all":
        return
    if (
        not isinstance(selection, list)
        or not selection
        or any(type(item) is not str for item in selection)
        or len(selection) != len(set(selection))
    ):
        raise ValueError(
            "assignment_selection must be 'all' or unique assignment IDs"
        )
    valid_ids = {
        f"{task_id}--rep-{replicate:03d}--solver-{solver['solver_id']}--"
        f"{condition['condition_id']}"
        for replicate in range(1, payload["randomization"]["replicates"] + 1)
        for task_id in payload["tasks"]
        for solver in payload["solvers"]
        for condition in payload["conditions"]
    }
    unknown = sorted(set(selection) - valid_ids)
    if unknown:
        raise ValueError(
            f"assignment_selection contains unknown assignment IDs: {unknown!r}"
        )


def _resolve_relative(experiment_path: Path, value: object) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("experiment paths must be non-empty strings")
    path = Path(value).expanduser()
    if not path.is_absolute():
        return (experiment_path.parent / path).resolve()
    for source, destination in _operational_path_mappings():
        try:
            suffix = path.relative_to(source)
        except ValueError:
            continue
        return (destination / suffix).resolve()
    return path.resolve()


def _operational_path_mappings() -> tuple[tuple[Path, Path], ...]:
    """Load opt-in storage relocation without changing semantic YAML identity."""

    value = os.environ.get(_PATH_MAP_ENV)
    if value is None:
        return ()
    config = Path(value)
    if not config.is_absolute() or config.is_symlink() or not config.is_file():
        raise ValueError(f"{_PATH_MAP_ENV} must name a regular absolute JSON file")
    try:
        payload = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid {_PATH_MAP_ENV}") from exc
    if not isinstance(payload, dict) or set(payload) != {"version", "mappings"}:
        raise ValueError("path map requires exactly version and mappings")
    mappings = payload["mappings"]
    if payload["version"] != 1 or not isinstance(mappings, list) or not mappings:
        raise ValueError("path map version must be 1 with nonempty mappings")
    resolved: list[tuple[Path, Path]] = []
    for mapping in mappings:
        if not isinstance(mapping, dict) or set(mapping) != {"source", "destination"}:
            raise ValueError("each path mapping requires source and destination")
        source = Path(mapping["source"]) if isinstance(mapping["source"], str) else Path()
        destination = (
            Path(mapping["destination"])
            if isinstance(mapping["destination"], str)
            else Path()
        )
        if (not source.is_absolute() or source == Path("/")
                or not destination.is_absolute()):
            raise ValueError("path mapping endpoints must be absolute and source cannot be root")
        resolved.append((source, destination))
    if len({source for source, _ in resolved}) != len(resolved):
        raise ValueError("path mapping sources must be unique")
    return tuple(sorted(resolved, key=lambda item: len(item[0].parts), reverse=True))


def _optional_string(value: object) -> str | None:
    if value is None:
        return None
    if type(value) is not str or not value.strip():
        raise ValueError("optional string values must be null or nonempty strings")
    return value
