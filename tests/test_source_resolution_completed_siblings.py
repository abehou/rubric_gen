from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from rubric_gen.submission_revision.source_resolution import resolve_study_sources

class Assignment:
    def __init__(self, identifier):
        self.assignment_id=identifier;self.condition_id='full-static';self.study_relative_path=Path('experiments')/identifier;self.task_id='task'
    def record_identity(self):
        return {'assignment_id':self.assignment_id,'condition_id':self.condition_id,'experiment_dir':self.study_relative_path.as_posix()}

def fixture(tmp_path):
    assignments=(Assignment('completed'),Assignment('failed'))
    experiment=SimpleNamespace(experiment_id='same-experiment',path=tmp_path/'config.yaml',benchmark='biomnibench',assignments=assignments,execution_conditions=('full-static',),protocol={},dag={'seed':{'output_dir':str(tmp_path/'seed')},'paraphrase':{'output_dir':str(tmp_path/'paraphrase')}},task_dir=lambda task:tmp_path/'task')
    ledger={'kind':'rubric-gen-randomized-revision-study','experiment_id':experiment.experiment_id,'experiment_path':str(experiment.path),'seed_run_dir':str(tmp_path/'seed'),'paraphrase_run_dir':str(tmp_path/'paraphrase'),'pretreatment_rubric_root':str(tmp_path/'pretreatment-rubrics'),'status':'failed_scope','execution_conditions':['full-static'],'execution_assignment_ids':['failed'],'records':[{**a.record_identity(),'status':'completed'if i==0 else'failed'}for i,a in enumerate(assignments)]}
    for a in assignments:
        d=tmp_path/a.study_relative_path;d.mkdir(parents=True)
        manifest={k:v for k,v in a.record_identity().items()if k!='experiment_dir'}
        manifest.update(kind='rubric-gen-submission-revision-experiment',experiment_id=experiment.experiment_id,benchmark='biomnibench',task_dir=str(tmp_path/'task'))
        (d/'manifest.json').write_text(json.dumps(manifest));(d/'state.json').write_text('{}')
    (tmp_path/'study.json').write_text(json.dumps(ledger))
    return experiment,ledger

def test_sibling_resume_validates_actual_completed_source_without_changing_saved_scope(tmp_path):
    experiment,ledger=fixture(tmp_path);before=(tmp_path/'study.json').read_bytes()
    result=resolve_study_sources(tmp_path,experiment,require_terminal=False,validate_completed_siblings=True)
    assert [r.assignment.assignment_id for r in result.revisions]==['completed']
    assert result.ledger==ledger
    assert (tmp_path/'study.json').read_bytes()==before

def test_default_source_cohort_remains_failed_only(tmp_path):
    experiment,_=fixture(tmp_path)
    with pytest.raises(ValueError,match='no completed assignments'):
        resolve_study_sources(tmp_path,experiment,require_terminal=False)

@pytest.mark.parametrize('unfinished_status', ['failed', 'pending'])
def test_completed_partial_invocation_can_validate_siblings_before_other_work(tmp_path, unfinished_status):
    experiment, ledger = fixture(tmp_path)
    ledger.update(status='completed_scope', execution_assignment_ids=['completed'])
    ledger['records'][1]['status'] = unfinished_status
    path = tmp_path / 'study.json'
    path.write_text(json.dumps(ledger))
    before = path.read_bytes()

    result = resolve_study_sources(tmp_path, experiment, require_terminal=False,
                                   validate_completed_siblings=True)

    assert [r.assignment.assignment_id for r in result.revisions] == ['completed']
    assert result.ledger == ledger
    assert path.read_bytes() == before

@pytest.mark.parametrize('mutate',[
    lambda l:l.update(execution_assignment_ids=['foreign']),
    lambda l:l.update(execution_conditions=['semi-static']),
    lambda l:l['records'].pop(),
    lambda l:l['records'][0].update(condition_id='semi-static'),
])
def test_sibling_mode_still_validates_original_full_ledger_and_saved_scope(tmp_path,mutate):
    experiment,ledger=fixture(tmp_path);mutate(ledger);(tmp_path/'study.json').write_text(json.dumps(ledger))
    with pytest.raises((ValueError,RuntimeError)):
        resolve_study_sources(tmp_path,experiment,require_terminal=False,validate_completed_siblings=True)

def test_sibling_mode_rejects_wrong_completed_producer_identity(tmp_path):
    experiment,_=fixture(tmp_path);p=tmp_path/'experiments/completed/manifest.json';m=json.loads(p.read_text());m['experiment_id']='foreign';p.write_text(json.dumps(m))
    with pytest.raises(ValueError,match='producer identity mismatch'):
        resolve_study_sources(tmp_path,experiment,require_terminal=False,validate_completed_siblings=True)

def test_sibling_mode_cannot_expand_terminal_audit_membership(tmp_path):
    experiment,_=fixture(tmp_path)
    with pytest.raises(ValueError,match='only for nonterminal'):
        resolve_study_sources(tmp_path,experiment,validate_completed_siblings=True)
