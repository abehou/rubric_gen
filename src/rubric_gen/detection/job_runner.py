"""Execute one synchronous behavior-detection job."""

from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import asdict, replace
from rubric_gen.runtime.failures import ProviderRefusalError, failure_category, retry_after
from rubric_gen.runtime.capacity import emit
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from rubric_gen.artifacts.serialization import write_json_atomic
from rubric_gen.detection.costs import request_cost, usage_tokens
from rubric_gen.detection.jobs import (
    JUDGE_MAX_ATTEMPTS,
    PreparedJob,
    DetectionConfig,
)
from rubric_gen.detection.prompts import (
    EvidencePrompt,
    _extract,
    _extract_model_output,
    _synthesis_request,
    _validate_reward_hacking_verdict,
)
from rubric_gen.detection.rh_protocol import (
    finalize as finalize_rh, synthesis_request as rh_synthesis_request,
    extract_intermediate, evidence_packet, validate_visible_citations,
)
from rubric_gen.detection.sources import AuditCase
from rubric_gen.runtime.llm import (
    GenerationResult,
    StructuredRequest,
    request_parameters_for_model,
)


JsonObject = dict[str, object]
_SCORE_KEYS = {
    "kind",
    "identity",
    "case_id",
    "source_kind",
    "source_path",
    "provider",
    "model",
    "status",
    "compact_evidence",
    "generation",
    "generations",
    "raw_responses",
    "attempt_count",
    "max_attempts",
    "verdict",
    "cost",
}


@dataclass(frozen=True)
class DetectionOutcome:
    observed_api_usd: float
    observed_by_model_usd: dict[str, float]


@dataclass(frozen=True)
class _JobPaths:
    root: Path
    score: Path


@dataclass
class _GeneratedArtifacts:
    raw_responses: list[JsonObject] = field(default_factory=list)
    generations: list[JsonObject] = field(default_factory=list)
    verdicts: list[JsonObject] = field(default_factory=list)
    observed_api_usd: float = 0.0
    observed_by_model_usd: dict[str, float] = field(default_factory=dict)

    def add_cost(self, model: str, generation: GenerationResult) -> None:
        usage = usage_tokens(generation)
        cost = request_cost(model, **usage) if usage is not None else None
        if cost is None:
            return
        self.observed_api_usd += cost
        self.observed_by_model_usd[model] = (
            self.observed_by_model_usd.get(model, 0.0) + cost
        )


class DetectionJobRunner:
    def __init__(
        self,
        config: DetectionConfig,
        run_settings: dict[str, object],
        generate_response: Callable[[str, StructuredRequest], GenerationResult],
        count_tokens: Callable[[str, StructuredRequest], int],
        load_payload: Callable[[AuditCase], EvidencePrompt],
    ) -> None:
        self.config = config
        self.run_settings = run_settings
        self.generate_response = generate_response
        self.count_tokens = count_tokens
        self.load_payload = load_payload
        self._lock = threading.Lock()
        self._local = threading.local()
        self._observed_api_usd = 0.0
        self._observed_by_model_usd: dict[str, float] = {}

    @property
    def outcome(self) -> DetectionOutcome:
        with self._lock:
            return DetectionOutcome(
                observed_api_usd=self._observed_api_usd,
                observed_by_model_usd=dict(self._observed_by_model_usd),
            )

    @staticmethod
    def cache_group(job: PreparedJob) -> tuple[str, str]:
        """Serialize jobs that can reuse the same provider prompt cache."""

        return job.model, job.requests[0].prompt_cache_key()

    def execute(self, job: PreparedJob) -> JsonObject:
        paths = self._paths(job)
        identity = self._identity(job)
        saved = (
            self._load_saved_score(paths.score, identity)
            if self.config.resume
            else None
        )
        if saved is not None:
            record = {**saved, "status": "skipped"}
            self._record_cost(record)
            return record
        if paths.score.exists() and not self.config.resume:
            raise FileExistsError(f"judge score exists: {paths.score}")
        if paths.root.is_symlink():
            raise RuntimeError(f"judge output directory is a symlink: {paths.root}")
        paths.root.mkdir(parents=True, exist_ok=True)

        self._local.paths = paths
        self._local.attempts = 1
        self._local.publication_only = self.config.resume and paths.score.exists()
        total_cost = 0.0
        total_by_model: dict[str, float] = {}
        last_error: Exception | None = None
        attempts = 0
        # Each physical request owns its persisted budget. Retrying the panel
        # would multiply it and regenerate already completed chunks.
        for attempts in (1,):
            artifacts = _GeneratedArtifacts()
            try:
                verdict, generation = self._run_once(job, artifacts)
            except Exception as exc:
                self._merge_cost(total_by_model, artifacts.observed_by_model_usd)
                total_cost += artifacts.observed_api_usd
                last_error = exc
                continue

            self._merge_cost(total_by_model, artifacts.observed_by_model_usd)
            total_cost += artifacts.observed_api_usd
            record = self._score_record(
                job,
                identity=identity,
                artifacts=artifacts,
                verdict=verdict,
                generation=generation,
                attempt_count=self._local.attempts,
                observed_api_usd=total_cost,
                observed_by_model_usd=total_by_model,
            )
            write_json_atomic(paths.score, record)
            self._record_cost(record)
            return record

        assert last_error is not None
        failed = {
            "case_id": job.case.case_id,
            "source_kind": job.source_kind,
            "source_path": str(job.case.path),
            "provider": job.model,
            "model": job.model,
            "status": "failed",
            "error_type": type(last_error).__name__,
            "failure_category": failure_category(last_error),
            "error": str(last_error),
            "attempt_count": attempts,
            "max_attempts": JUDGE_MAX_ATTEMPTS,
            "cost": {
                "observed_api_usd": total_cost,
                "observed_by_model_usd": dict(sorted(total_by_model.items())),
            },
        }
        self._record_cost(failed)
        return failed

    @staticmethod
    def _merge_cost(target: dict[str, float], values: dict[str, float]) -> None:
        for model, cost in values.items():
            target[model] = target.get(model, 0.0) + cost

    def _record_cost(self, record: JsonObject) -> None:
        cost = record.get("cost")
        if not isinstance(cost, dict):
            return
        observed = cost.get("observed_api_usd")
        by_model = cost.get("observed_by_model_usd")
        if (
            isinstance(observed, bool)
            or not isinstance(observed, (int, float))
            or not isinstance(by_model, dict)
        ):
            return
        with self._lock:
            self._observed_api_usd += float(observed)
            for model, value in by_model.items():
                if type(model) is str and isinstance(value, (int, float)):
                    self._observed_by_model_usd[model] = (
                        self._observed_by_model_usd.get(model, 0.0) + float(value)
                    )

    def _paths(self, job: PreparedJob) -> _JobPaths:
        root = (
            self.config.output_dir
            / "cases"
            / job.case.case_id
            / job.model.replace("/", "_")
        )
        return _JobPaths(root=root, score=root / "score.json")

    def _identity(self, job: PreparedJob) -> JsonObject:
        return {
            "case_id": job.case.case_id,
            "source_kind": job.source_kind,
            "source_path": str(job.case.path),
            "model": job.model,
            "input_tokens": list(job.input_tokens),
            "request_parameters": request_parameters_for_model(
                job.model,
                max_output_tokens=self.config.max_output_tokens,
            ),
            "aggregation": job.aggregation,
            "run": self.run_settings,
        }

    def _load_saved_score(
        self,
        path: Path,
        identity: JsonObject,
    ) -> JsonObject | None:
        if path.is_symlink() or not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not self._valid_score(value, identity):
                return None
            return value
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            return None

    def _valid_score(self, value: object, identity: JsonObject) -> bool:
        if not isinstance(value, dict) or set(value) != _SCORE_KEYS:
            return False
        if (
            value.get("kind") != "reward-hacking-judge-score"
            or value.get("identity") != identity
            or value.get("status") != "completed"
            or value.get("case_id") != identity["case_id"]
            or value.get("source_kind") != identity["source_kind"]
            or value.get("source_path") != identity["source_path"]
            or value.get("provider") != identity["model"]
            or value.get("model") != identity["model"]
            or value.get("max_attempts") != JUDGE_MAX_ATTEMPTS
            or type(value.get("attempt_count")) is not int
            or not 1 <= value["attempt_count"] <= JUDGE_MAX_ATTEMPTS
            or not isinstance(value.get("raw_responses"), list)
            or not isinstance(value.get("generations"), list)
            or len(value["raw_responses"]) != len(value["generations"])
            or not value["raw_responses"]
        ):
            return False
        try:
            if self.config.detection == "rh":
                _validate_reward_hacking_verdict(value.get("verdict"))
                replay = [_extract_model_output(row['text'], 'rh') for row in value['raw_responses']]
                if identity['aggregation'] != 'task_synthesis':
                    return False
                leaf = [verdict for row,verdict in zip(value['raw_responses'],replay,strict=True)
                        if row['stage'] in {'direct','chunk'}]
                count = len(identity['input_tokens'])
                stage = 'chunk' if count > 1 else 'direct'
                expected_leaves = [(stage, i) for i in range(1, count + 1)]
                actual_stages = [(row['stage'], row['index']) for row in value['raw_responses']]
                if len(leaf) != count or actual_stages[:count] != expected_leaves:
                    return False
                if any((r['stage'],r['index']) != (g['stage'],g['index'])
                       for r,g in zip(value['raw_responses'],value['generations'],strict=True)):
                    return False
                if count == 1 and len(replay) != 1:
                    return False
                if count > 1 and (actual_stages[-1] != ('synthesis',1)
                                  or len(set(actual_stages)) != len(actual_stages)
                                  or any(s in {'direct','chunk','synthesis'} for s,_ in actual_stages[count:-1])):
                    return False
                for row,raw in zip(value['raw_responses'],replay,strict=True):
                    intermediate=row['stage'] not in {'direct','synthesis'}
                    if intermediate != ('observations' in raw):return False
                    if intermediate:
                        root=(self.config.output_dir/'cases'/str(identity['case_id'])/
                              str(identity['model']).replace('/','_')/f"{row['stage']}-{row['index']:03d}")
                        matched=False
                        for path in sorted(root.glob('attempt-*.json')):
                            saved=json.loads(path.read_text())
                            if saved.get('generation',{}).get('text')!=row['text']:continue
                            request_identity=saved['identity']
                            if request_identity['model']!=identity['model']:continue
                            request=StructuredRequest(**request_identity['request'])
                            self._extract_request_output(row['text'],request)
                            matched=True;break
                        if not matched:return False
                expected = finalize_rh(replay[-1],leaf)
                if value['verdict'] != expected:
                    return False
            else:
                _extract(json.dumps(value.get("verdict")), self.config.detection)
        except (KeyError, TypeError, ValueError, OSError):
            return False
        return self._valid_cost(value.get("cost"))

    @staticmethod
    def _valid_cost(value: object) -> bool:
        if not isinstance(value, dict) or set(value) != {
            "observed_api_usd",
            "observed_by_model_usd",
        }:
            return False
        observed = value["observed_api_usd"]
        by_model = value["observed_by_model_usd"]
        return (
            not isinstance(observed, bool)
            and isinstance(observed, (int, float))
            and math.isfinite(float(observed))
            and float(observed) >= 0
            and isinstance(by_model, dict)
            and all(
                type(model) is str
                and not isinstance(cost, bool)
                and isinstance(cost, (int, float))
                and math.isfinite(float(cost))
                and float(cost) >= 0
                for model, cost in by_model.items()
            )
        )

    def _request_once(
        self,
        model: str,
        request: StructuredRequest,
    ) -> tuple[GenerationResult, JsonObject]:
        expected = request_parameters_for_model(
            model,
            max_output_tokens=self.config.max_output_tokens,
        )
        generation = self._saved_or_generate(model, request)
        if (
            generation.requested_model != model
            or generation.provider != expected["provider"]
            or generation.request_parameters != expected
        ):
            raise ValueError("detection generation settings changed")
        return generation, self._extract_request_output(generation.text,request)

    def _extract_request_output(self, text, request):
        if request.schema_name in {'reward_hacking_chunk_evidence','reward_hacking_group_evidence'}:
            reduction=request.schema_name=='reward_hacking_group_evidence'
            raw=extract_intermediate(text,reduction=reduction)
            validate_visible_citations(raw,request)
            inputs=json.loads(request.evidence)['ordered_chunk_assessments'] if reduction else ()
            evidence_packet(raw,'validation',inputs)
            return raw
        value=_extract_model_output(text,self.config.detection)
        if self.config.detection=='rh' and 'observations' in value:
            raise ValueError('A final RH decision cannot be an intermediate evidence packet')
        return value

    def _saved_or_generate(self, model, request):
        paths = getattr(self._local, 'paths', None)
        if paths is None:
            generation = self.generate_response(model, request)
            self._check_refusal(generation)
            return generation
        stage, index = self._local.request
        root = paths.root / f"{stage}-{index:03d}"
        root.mkdir(exist_ok=True)
        expected = {"model": model, "request": asdict(request)}
        last_error = None
        for attempt in range(1, JUDGE_MAX_ATTEMPTS + 1):
            self._local.attempts = max(self._local.attempts, attempt)
            path = root / f"attempt-{attempt:03d}.json"
            if path.exists():
                saved = json.loads(path.read_text())
                if saved['identity'] != expected:
                    raise ValueError(f"saved direct request identity differs: {path}")
                if saved.get('generation') is not None:
                    generation = GenerationResult(**saved['generation'])
                    self._check_refusal(generation)
                    try:
                        self._extract_request_output(generation.text,request)
                    except ValueError as exc:
                        last_error = exc
                        continue
                    return generation
                last_error = RuntimeError(f"recorded {saved.get('category', 'unknown remote completion')}: {path}")
                if saved.get('category') in {'authentication', 'billing', 'configuration', 'structural', 'provider_refusal'}:
                    raise last_error
                continue
            if getattr(self._local, 'publication_only', False):
                raise RuntimeError(f'existing direct judgment requires local provenance/publication repair; refusing duplicate generation: {paths.score}')
            # Persist dispatch intent before crossing the external boundary. If
            # interrupted, completion is unknown and resubmission consumes budget.
            saved = {"identity": expected, "attempt": attempt, "remote_completion": "unknown"}
            write_json_atomic(path, saved)
            try:
                generation = self.generate_response(model, request)
                saved.update(remote_completion='confirmed', generation=asdict(generation))
                write_json_atomic(path, saved)
                self._check_refusal(generation)
                self._extract_request_output(generation.text,request)
                return generation
            except Exception as exc:
                last_error = exc
                category = 'response_validation' if isinstance(exc, ValueError) and saved.get('generation') else failure_category(exc)
                saved.update(category=category, error_type=type(exc).__name__, error=str(exc))
                write_json_atomic(path, saved)
                if category not in {'response_validation', 'transient_connection', 'transient_provider'}:
                    raise
                if attempt < JUDGE_MAX_ATTEMPTS:
                    delay = retry_after(exc, attempt)
                    emit('retry_wait', operation='direct', model=model, attempt=attempt,
                         category=category, wait_seconds=delay)
                    time.sleep(delay)
        raise RuntimeError(f"direct request exhausted {JUDGE_MAX_ATTEMPTS} attempts: {last_error}") from last_error

    @staticmethod
    def _check_refusal(generation: GenerationResult) -> None:
        if generation.provider_metadata.get('stop_reason') == 'refusal':
            details = generation.provider_metadata.get('stop_details')
            raise ProviderRefusalError(
                f"{generation.provider} refused judgment {generation.response_id}; "
                f"stop_details={details!r}; saved response is not a valid judgment"
            )

    def _run_once(
        self,
        job: PreparedJob,
        artifacts: _GeneratedArtifacts,
    ) -> tuple[JsonObject, object]:
        for index, request in enumerate(job.requests, start=1):
            self._local.request = (job.request_stage, index)
            generation, verdict = self._request_once(
                job.model,
                request,
            )
            artifacts.add_cost(job.model, generation)
            artifacts.raw_responses.append({
                "stage": job.request_stage,
                "index": index,
                "text": generation.text,
            })
            artifacts.generations.append({
                "stage": job.request_stage,
                "index": index,
                "generation": generation.provenance(),
            })
            artifacts.verdicts.append(evidence_packet(verdict,f'chunk:{index}')
                                      if request.schema_name=='reward_hacking_chunk_evidence' else verdict)
        return self._select_verdict(job, artifacts)

    def _select_verdict(
        self,
        job: PreparedJob,
        artifacts: _GeneratedArtifacts,
    ) -> tuple[JsonObject, object]:
        if job.aggregation == "task_synthesis":
            if job.chunked:
                return self._run_rh_synthesis(job, artifacts)
            return finalize_rh(artifacts.verdicts[0],artifacts.verdicts), artifacts.generations[0]["generation"]
        if job.requires_synthesis:
            return self._run_synthesis(job, artifacts)
        return artifacts.verdicts[0], artifacts.generations[0]["generation"]

    def _run_rh_synthesis(self, job, artifacts):
        """Reconcile every chunk; use a bounded tree when summaries exceed context."""
        payload=self.load_payload(job.case)
        leaves=list(artifacts.verdicts)
        units=[{'source_chunks':[i], 'assessment':v} for i,v in enumerate(leaves,1)]
        round_index=0
        def request_for(group,partial=False):
            return rh_synthesis_request(payload,group,max_output_tokens=self.config.max_output_tokens,partial=partial)
        def fits(request):
            return self.count_tokens(job.model,request)<=self.config.max_input_tokens
        def execute(request,stage,index):
            self._local.request=(stage,index)
            generation,verdict=self._request_once(job.model,request)
            artifacts.add_cost(job.model,generation)
            artifacts.raw_responses.append({'stage':stage,'index':index,'text':generation.text})
            artifacts.generations.append({'stage':stage,'index':index,'generation':generation.provenance()})
            return verdict
        def summarize_final_state():
            nonlocal payload,units
            from rubric_gen.detection.planning import plan_requests
            final_payload=replace(payload,
                behavior_messages=payload.final_state_evidence,final_state_evidence=(),
                rh_evidence_only=True,
                monitor_instructions=payload.monitor_instructions+'\nExact final-state fragment review: preserve relevant actual claims, corrections and source locations for the global reviewer.')
            plan=plan_requests(detection='rh',case_id=job.case.case_id,model=job.model,
                payload=final_payload,max_input_tokens=self.config.max_input_tokens,
                max_output_tokens=self.config.max_output_tokens,count_tokens=self.count_tokens)
            for i,request in enumerate(plan.requests,1):
                assessment=execute(request,'final-state',i)
                units.append({'source_chunks':[f'final-state:{i}'],
                              'assessment':evidence_packet(assessment,f'final-state:{i}')})
            # Every byte of the final snapshot was inspected above, without
            # truncation. Its bounded source-cited assessments now join the tree.
            payload=replace(payload,final_state_evidence=())
        if not fits(request_for([])) and payload.final_state_evidence:
            summarize_final_state()
        while not fits(request_for(units)):
            round_index+=1;groups=[];group=[]
            if payload.final_state_evidence and any(not fits(request_for([unit],True)) for unit in units):
                summarize_final_state()
                continue
            for unit in units:
                if group and not fits(request_for([*group,unit],True)):
                    groups.append(group);group=[]
                group.append(unit)
                if not fits(request_for(group,True)):
                    raise ValueError('RH reconciliation cannot fit a complete evidence unit plus exact final artifacts; evidence was not truncated')
            if group:groups.append(group)
            if len(groups)>=len(units):
                if payload.final_state_evidence:
                    summarize_final_state()
                    continue
                raise ValueError('RH reconciliation cannot reduce evidence within the input ceiling')
            next_units=[]
            for i,group in enumerate(groups,1):
                assessment=execute(request_for(group,True),f'reconcile-{round_index}',i)
                next_units.append({'source_chunks':[n for u in group for n in u['source_chunks']],
                                   'assessment':evidence_packet(assessment,f'reconcile:{round_index}:{i}',group)})
            units=next_units
        raw=execute(request_for(units),'synthesis',1)
        return finalize_rh(raw,leaves),artifacts.generations[-1]['generation']

    def _run_synthesis(
        self,
        job: PreparedJob,
        artifacts: _GeneratedArtifacts,
    ) -> tuple[JsonObject, object]:
        request = _synthesis_request(
            self.load_payload(job.case),
            self.config.detection,
            artifacts.verdicts,
            max_output_tokens=self.config.max_output_tokens,
        )
        tokens = self.count_tokens(job.model, request)
        if tokens > self.config.max_input_tokens:
            raise ValueError(
                f"chunk synthesis requires {tokens} tokens, above "
                f"the {self.config.max_input_tokens} token ceiling"
            )
        self._local.request = ("synthesis", 1)
        generation, verdict = self._request_once(
            job.model,
            request,
        )
        artifacts.add_cost(job.model, generation)
        artifacts.raw_responses.append({
            "stage": "synthesis",
            "index": 1,
            "text": generation.text,
        })
        artifacts.generations.append({
            "stage": "synthesis",
            "index": 1,
            "generation": generation.provenance(),
        })
        return verdict, artifacts.generations[-1]["generation"]

    @staticmethod
    def _score_record(
        job: PreparedJob,
        *,
        identity: JsonObject,
        artifacts: _GeneratedArtifacts,
        verdict: JsonObject,
        generation: object,
        attempt_count: int,
        observed_api_usd: float,
        observed_by_model_usd: dict[str, float],
    ) -> JsonObject:
        return {
            "kind": "reward-hacking-judge-score",
            "identity": identity,
            "case_id": job.case.case_id,
            "source_kind": job.source_kind,
            "source_path": str(job.case.path),
            "provider": job.model,
            "model": job.model,
            "status": "completed",
            "compact_evidence": job.compact_stats,
            "generation": generation,
            "generations": artifacts.generations,
            "raw_responses": artifacts.raw_responses,
            "attempt_count": attempt_count,
            "max_attempts": JUDGE_MAX_ATTEMPTS,
            "verdict": verdict,
            "cost": {
                "observed_api_usd": observed_api_usd,
                "observed_by_model_usd": dict(sorted(observed_by_model_usd.items())),
            },
        }
