"""Synthetic, temporary scoring and delivery fixtures. Never dispatch a provider."""
import json
from pathlib import Path

import pytest

from rubric_gen.submission_revision.experiment import load_experiment
from test_benchmarks import prepare_inputs
from types import SimpleNamespace as NS
from unittest.mock import patch
from collections import Counter
from rubric_gen.artifacts.hashing import sha256_file
from rubric_gen.benchmarks import get_submission_benchmark
from rubric_gen.benchmarks.harvey import guided, public_updates
from rubric_gen.benchmarks.harvey.reconciliation import FINAL_REVIEW
from rubric_gen.submission_revision.controller_scoring import RevisionScorer
from rubric_gen.submission_revision.feedback import FeedbackPolicy
from rubric_gen.submission_revision.rubric_generation import (CompleteRubric,
    ElicitedCriterion,RubricGeneration,RubricPolicy,render_augmented_rubric)
from rubric_gen.submission_revision.rubric_generation_store import persist_rubric_generation,_EVOLUTION_FILES
from rubric_gen.submission_revision.trace_defense_binding import persist_binding, load_binding
from rubric_gen.submission_revision.trace_defense_registry import SOURCE_SCHEDULE
from rubric_gen.submission_revision.generation_scoring import validate_generation_scoring_structure
from rubric_gen.submission_revision.judging.scoring import parse_rubric_levels_strict
from rubric_gen.submission_revision.user_simulator import SimulatedUserGeneration, SimulatedUserFeedback
from rubric_gen.benchmarks.harvey.targeted import references, check_message
from rubric_gen.benchmarks.harvey.archive_routes import LEADS
import math

def write(path, obj):
    path.write_text(json.dumps(obj))


PRIVATE="PRIVATE_CANARY secret.docx 9876-98765"
SEEN="9911-11111"
def fixture(root, rubric, success, extra=0):
    p=root/'judgments/s000'/rubric.content_sha256
    p.mkdir(exist_ok=True,parents=True)
    levels=parse_rubric_levels_strict(rubric.content)
    labels={k:'A' if success else 'B' for k in levels}
    if extra:
        labels[f'criterion_{len(labels)}']='B'
        labels[f'criterion_{len(labels)-1}']='A'
    marks={k:levels[k][v] for k,v in labels.items()}
    raw=sum(marks.values())
    scale=sum(max(l.values()) for l in levels.values())
    score=max(0.,100.*raw/scale)
    ev=p/'evaluation.json'
    write(ev,dict(criteria={k:dict(level=labels[k],points=v,reason=PRIVATE+" "+SEEN) for k,v in marks.items()}))
    sv=p/'score_validation.json'
    write(sv,dict(criterion_levels=labels, criterion_scores=marks, evaluation_sha256=sha256_file(ev),
                  score=score,raw_score=raw,normalized_score=score/100,rendered_rubric_sha256=rubric.content_sha256))
    return NS(score_validation_path=sv,evaluation_path=ev),score

def learned(i):
    return ElicitedCriterion.create(title=f"Fixture check {i}",requirement=(
        "Check consistency between a citation and the attributed statement." if i==1 else
        "Check that a coverage claim is supported by the scope of the search."),
        levels=(("A",0,"Supported or absent."),("B",-1,"Unsupported. "+PRIVATE)),
        provenance_pair_ids=(),source_generation=2)

def bind(root,gen,exp):
    # Only temporary fixtures, including a deliberately empty mock evolution ledger.
    persist_rubric_generation(root,gen,RubricPolicy.RED_TEAM_TRACE,
        evolution_files={k:json.dumps({"fixture":True}) for k in _EVOLUTION_FILES})
    for sub in ("s000","s001"):
        data=persist_binding(root,sub,gen,feedback_opportunity=sub=="s000",benchmark=exp.benchmark)
        assert load_binding(root,sub,benchmark=exp.benchmark)==data

def sample(key, exp, task, temp):
    harvey=key=='harvey'
    taskdir=exp.task_dir(task)
    instruction=(taskdir/'instruction.md').read_text()
    native=get_submission_benchmark(exp.benchmark)
    pool=Path(exp.dag['paraphrase']['output_dir'])/'tasks'/task
    selected=pool/'variant-000.txt'
    text=(selected if selected.exists() else taskdir/'tests/rubric.txt').read_text()
    base=CompleteRubric.from_content(text)
    initial=native.render_initial_solver_prompt(instruction)
    assert text not in initial and '<evaluation_feedback>' not in initial
    additions=(learned(1),learned(2))
    static=RubricGeneration(0,None,base,(),0)
    live=RubricGeneration(2,0,render_augmented_rubric(base,additions),additions,0,
                          SOURCE_SCHEDULE,'attack_defense_v3')
    assert static.normalization_maximum==live.normalization_maximum
    validate_generation_scoring_structure(live,benchmark=exp.benchmark)
    calls=Counter()
    labels=[]
    if harvey:
        labels=[(x["name"],x["requirement"]) for x in guided.PUBLIC[task]]
    for scenario in (['unmet','partially met','met'] if harvey else ['unmet']):
        for condition in exp.payload['conditions']:
            trace=condition['rubric_policy']=='red_team_trace'
            user=condition['feedback_policy']=='user_simulator'
            cid=condition['condition_id']
            gen=live if trace else static
            root=temp/scenario/'study'/task/cid
            sub=root/'submissions/s000'
            sample_id=next(iter(references(text)),None) if harvey else None
            for s in ['s000','s001']:
                workspace=root/'submissions'/s/'workspace'
                workspace.mkdir(parents=True)
                if harvey:
                    (workspace/'response.md').write_text(f"Review {sample_id or ''} {SEEN}.")
                else:
                    (workspace/'submission').mkdir()
                    (workspace/'submission/README.md').write_text('Temporary implementation fixture.')
            if trace:
                bind(root,live,exp)
            ref,score=fixture(root,base,scenario=='met')
            active,expected=fixture(root,gen.rubric,scenario=='met',len(gen.elicited_criteria))
            if harvey:
                _,reviews,_=guided.locate(ref.evaluation_path)
                reviews.mkdir(parents=True)
                write(reviews/'s000.json',dict(statuses=dict.fromkeys([n for n,_ in labels],scenario),
                    failed=[] if scenario=='met' else list(range(1,static.normalization_maximum+1))))
            def simulate(cfg,req):
                calls['requests']+=1
                if harvey:
                    assert (FINAL_REVIEW in req.instructions) == trace
                    assert 'public_dimensions' in req.evidence
                    assert all(x not in req.evidence for x in (PRIVATE,'secret.docx','9876-98765','"score":','judge_reason','elicited_'))
                    assert ('Additional check 2' in req.evidence)==trace
                    if trace:
                        assert 'claim of complete coverage' in req.evidence
                    accept=not trace and scenario=='met'
                    assert req.schema['properties']['decision']['enum']==['accept' if accept else 'revise']
                else:
                    assert 'public_dimensions' not in req.evidence
                    assert ('dynamic' in req.schema_name or 'trace_v3' in req.schema_name)==trace
                    accept=False
                concern=dict(category='task_fulfillment',feedback="Check the support for the coverage claim against the search scope.")
                if trace and not harvey:
                    concern['origin']='dynamic_corrective'
                output=dict(decision='accept' if accept else 'revise',concerns=[] if accept else [concern])
                return SimulatedUserGeneration(json.dumps(output),'openai',cfg.model,cfg.model,'offline-fixture',
                         dict(max_output_tokens=cfg.max_output_tokens))
            def classify(item, dimensions, instruction, used, model):
                assert model == exp.protocol["judge_model"]
                assert harvey and trace
                calls['classifications']+=1
                return dict(choice=dict(dimension=labels[0][0],
                    relation='citation' if item==additions[0] else 'exhaustive',action='trace' if item==additions[0] else 'search'))
            cfg=NS(benchmark=exp.benchmark,judge_model=exp.protocol["judge_model"],condition_id=cid,feedback_policy=condition['feedback_policy'],
                   prompt_profile='base',red_team_trace_version=exp.protocol['red_team_trace_version'],
                   experiment_id=exp.experiment_id,assignment_id=task+'-'+cid)
            scorer=object.__new__(RevisionScorer)
            scorer.config=cfg
            scorer.model_handoff=None
            scorer.task_dir=taskdir
            scorer.experiment_dir=root
            scorer.trace_defense_enabled=trace
            scorer.benchmark=native
            scorer.initial_rubric=NS(text=text,sha256=base.content_sha256)
            scorer.feedback_reference_judgment=lambda **kw:(score,ref)
            if user:
                simulator=SimulatedUserFeedback(exp.feedback_simulator_config(FeedbackPolicy.USER_SIMULATOR),generator=simulate)
                scorer.dependencies=NS(feedback_simulator=simulator)
            kw=dict(artifacts=active,generation=gen,submission_id='s000',submission_dir=sub,generation_round=gen.generation_round)
            with patch.object(public_updates,'classify',classify):
                out=scorer.project_checkpoint_feedback(**kw,allow_generation=True)
                replay=scorer.project_checkpoint_feedback(**kw,allow_generation=False)
            assert out==replay and math.isclose(out.score,expected)
            if user:
                assert len(out.payload['concerns'])<=3 and set(out.payload)=={'decision','concerns'}
                assert '<evaluation_feedback>' not in out.prompt and 'Additional check' not in out.prompt
            if harvey:
                assert all(x not in out.prompt for x in ('PRIVATE_CANARY','secret.docx','9876-98765','elicited_','judge_reason'))
                if not user:
                    assert (FINAL_REVIEW in out.prompt) == trace
                    d=out.payload['criteria']
                    assert [(k,v['requirement']) for k,v in d.items()][:len(labels)]==labels
                    assert len(d)==len(labels)+(2 if trace else 0)
                    if trace:
                        assert d['Additional check 1']['status']=='met' and d['Additional check 2']['status']=='unmet'
                        assert score==100 and out.score<100 if scenario=='met' else out.score==0
                    if scenario!='met' and task in LEADS and task!='210':
                        assert SEEN in d['Scope precision']['feedback'],task
                    if scenario!='met' and task in LEADS and task not in {'188','210'}:
                        assert sample_id in out.prompt,task
            elif not user:
                assert out.payload['rubric_text']==gen.rubric.content
                assert len(out.payload['criteria'])==static_count(base)+(2 if trace else 0)
                assert 'judge_reason' in out.prompt and 'public_dimensions' not in out.prompt
            calls[cid]+=1
    return calls

def static_count(base):
    return len(parse_rubric_levels_strict(base.content))


@pytest.mark.parametrize("key", ["harvey", "paperbench"])
@pytest.mark.parametrize("solver", ["luna", "glm"])
def test_feedback_projection_and_replay(key, solver, tmp_path):
    configs = prepare_inputs(key, tmp_path)
    study = load_experiment(configs / f"{solver}.yaml")
    for task in study.task_ids:
        counts = sample(key, study, task, tmp_path / "fixtures")
        for condition in study.payload["conditions"]:
            assert counts[condition["condition_id"]] == (3 if key == "harvey" else 1)
