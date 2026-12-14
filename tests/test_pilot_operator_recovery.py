"""Offline recovery selection and real native case resume after an operator hold."""
from copy import deepcopy
from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import sqlite3
import uuid

import pytest


ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / 'experiments/biomnibench-mini-swe-phala-revision-dev1-20261103/operator_recovery.py'
spec = importlib.util.spec_from_file_location('pilot_operator_recovery_tests', PATH)
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)


def hold_request(case, key, **changes):
    directory = case / 'trace-defense-v2-requests' / key
    directory.mkdir(parents=True)
    for index in range(1, 5):
        attempt = {'request_sha256': key, 'attempt': index, 'stage': 'diagnosis',
                   'status': 'provider_failure', 'permanent': False,
                   'error_type': 'RuntimeError',
                   'error': 'Phala relay request failed: ' + recovery.OPERATOR_PAUSE_MESSAGE}
        attempt.update(changes)
        (directory / f'attempt-{index:03d}.json').write_text(json.dumps(attempt))
    return directory


def proof_files(root):
    root.mkdir(parents=True)
    ledger = root / 'phala-budget.sqlite3'
    with sqlite3.connect(ledger) as connection:
        connection.execute('CREATE TABLE budget (id INTEGER PRIMARY KEY,cap_usd REAL)')
        connection.execute('INSERT INTO budget VALUES (1,10)')
        connection.execute('CREATE TABLE calls (number INTEGER PRIMARY KEY,effort TEXT,role TEXT,status TEXT,started REAL)')
    receipt = root / 'high-encoding-admission-hold.json'
    receipt.write_text(json.dumps({'epoch': 100.0, 'reason': recovery.HOLD_REASON,
                                  'cap_usd': 10, 'blocked_effort': 'high',
                                  'current_low_calls_preserved': True}))
    return ledger, receipt


def runtime_receipt(root):
    path = root / 'runtime-upgrade-admission-hold.json'
    path.write_text(json.dumps({'epoch': 100.0, 'cap_usd': 10,
                               'accepted_calls_preserved': True, 'blocked_roles': 'all',
                               'error': recovery.RUNTIME_PAUSE_MESSAGE}))
    return path


def test_selection_never_archives_scientific_or_other_failed_requests(tmp_path):
    case = tmp_path / 'case'
    selected = hold_request(case, 'operator-hold')
    success = hold_request(case, 'completed')
    (success / 'result.json').write_text('{"outcome":"preserved"}')
    excluded = [success,
                hold_request(case, 'returned-output', output={'response_text': 'model response'}),
                hold_request(case, 'contract-error', status='contract_invalid'),
                hold_request(case, 'other-error', error='unrelated network failure'),
                hold_request(case, 'wrong-stage', stage='quality'),
                hold_request(case, 'permanent', permanent=True)]
    mixed = hold_request(case, 'mixed')
    path = mixed / 'attempt-004.json'
    value = json.loads(path.read_text())
    value['error'] = 'different failure'
    path.write_text(json.dumps(value))
    excluded.append(mixed)
    before = {path: path.read_bytes() for directory in [selected, *excluded]
              for path in directory.iterdir()}
    assert recovery.operator_hold_requests(case) == [selected]
    assert all(path.read_bytes() == content for path, content in before.items())


def test_runtime_hold_selection_retains_each_native_stage_and_refuses_mixed_or_returned_work(tmp_path):
    case = tmp_path / 'case'
    error = 'Phala relay request failed: ' + recovery.RUNTIME_PAUSE_MESSAGE
    quality = hold_request(case, 'quality-held', stage='quality', error=error)
    view = hold_request(case, 'view-held', stage='rubric_view', error=error)
    unknown = hold_request(case, 'not-native', stage='invented-stage', error=error)
    returned = hold_request(case, 'model-output', stage='quality', error=error,
                            output={'response_text': 'Retained scientific response'})
    other_hold = hold_request(case, 'different-hold')
    mixed = hold_request(case, 'mixed-stage', stage='quality', error=error)
    path = mixed / 'attempt-004.json'
    value = json.loads(path.read_text())
    value['stage'] = 'rubric_view'
    path.write_text(json.dumps(value))
    before = {path: path.read_bytes() for path in case.rglob('*') if path.is_file()}
    assert recovery.operator_hold_requests(case, runtime_stage_names={'quality', 'rubric_view'}) == [quality, view]
    assert all(path.read_bytes() == data for path, data in before.items())
    assert all(path.exists() for path in (unknown, returned, other_hold, mixed))


@pytest.mark.parametrize('change', ['wrong-cap', 'pending', 'scientific-high'])
def test_hold_proof_refuses_another_budget_or_admitted_scientific_work(tmp_path, change):
    ledger, receipt = proof_files(tmp_path / 'control')
    with sqlite3.connect(ledger) as connection:
        if change == 'wrong-cap':
            connection.execute('UPDATE budget SET cap_usd=20')
        else:
            connection.execute('INSERT INTO calls VALUES (1,?,?,?,101)',
                               ('low' if change == 'pending' else 'high',
                                'diagnosis', 'pending' if change == 'pending' else 'completed'))
    before = ledger.read_bytes()
    with pytest.raises(RuntimeError, match='same idle \\$10 ledger'):
        recovery._hold_proof(ledger, receipt)
    assert ledger.read_bytes() == before


def test_hold_proof_allows_the_explicit_high_acceptance_control_without_accounting_changes(tmp_path):
    ledger, receipt = proof_files(tmp_path / 'control')
    with sqlite3.connect(ledger) as connection:
        connection.execute('INSERT INTO calls VALUES (1,?,?,?,101)',
                           ('high', 'acceptance_official0731_high', 'completed'))
    before = ledger.read_bytes()
    raw, proof = recovery._hold_proof(ledger, receipt)
    assert raw == receipt.read_bytes()
    assert proof['scientific_high_calls_since_hold'] == 0
    assert ledger.read_bytes() == before


@pytest.mark.parametrize('role', ['trace_defense_v2_rubric_view', 'acceptance_official0731_high'])
def test_runtime_hold_proof_refuses_every_new_admission_and_preserves_ledger(tmp_path, role):
    ledger, _ = proof_files(tmp_path / 'control')
    receipt = runtime_receipt(ledger.parent)
    with sqlite3.connect(ledger) as connection:
        connection.execute('INSERT INTO calls VALUES (1,?,?,?,101)', ('low', role, 'completed'))
    before = ledger.read_bytes()
    with pytest.raises(RuntimeError, match='no new admissions'):
        recovery._hold_proof(ledger, receipt, runtime_upgrade=True)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize('validation_failure', [False, True])
@pytest.mark.parametrize('hold_kind', ['high', 'runtime'])
def test_explicit_recovery_uses_native_case_resume_then_validation_before_completion(
    tmp_path, monkeypatch, validation_failure, hold_kind,
):
    import test_submission_revision as fixtures
    from rubric_gen.submission_revision import controller
    from rubric_gen.submission_revision.evolution_provider import RubricProposerProviderError
    from rubric_gen.submission_revision.models import RevisionDependencies
    from rubric_gen.submission_revision.study import StudyRunner, StudyRunConfig
    from rubric_gen.submission_revision.study import _exclusive_study_lease

    fixtures._resolve_test_paraphrase.__wrapped__(monkeypatch)
    task = fixtures._write_task(tmp_path)
    config = fixtures._config(tmp_path, task, rounds=1)
    experiment = fixtures._design(config, task)
    if hold_kind == 'runtime':
        experiment.payload['protocol']['red_team_trace_version'] = 'attack_defense_v2.1_execution_verified_proactive_provenance'
    assignment = fixtures._validation_assignment(config, task)
    experiment.payload['assignments'] = (assignment,)
    study_root = tmp_path / 'study'
    study_root.mkdir()
    runner = StudyRunner(StudyRunConfig(experiment=experiment,
        seed_run_dir=config.seed_run_dir, paraphrase_run_dir=tmp_path / 'paraphrases',
        output_dir=study_root, max_concurrency=1, resume=True,
        assignment_ids=(assignment.assignment_id,)))
    config = replace(config, experiment_dir=runner._experiment_dir(assignment),
                     execution_order=assignment.execution_order)
    assignments = sorted(experiment.assignments, key=lambda item: item.execution_order)
    runner._write_manifest(runner._new_manifest(assignments))

    class HoldJudge(fixtures.FakeJudge):
        def evaluate(self, *args, **kwargs):
            try:
                pause = recovery.RUNTIME_PAUSE_MESSAGE if hold_kind == 'runtime' else recovery.OPERATOR_PAUSE_MESSAGE
                raise RuntimeError('Phala relay request failed: ' + pause)
            except RuntimeError as error:
                raise RubricProposerProviderError('diagnosis: provider allowance exhausted') from error

    runner._mark_assignment_running(assignment.assignment_id)
    try:
        controller.SubmissionRevisionController(config, RevisionDependencies(
            session=fixtures.FakeSession(), judge=HoldJudge(task, (0, 90), tmp_path / 'judge'))).run()
    except RubricProposerProviderError as error:
        runner._mark_assignment_failed(assignment.assignment_id, error)
    else:
        pytest.fail('The fixture must retain a real interrupted native case')
    old_record = deepcopy(next(record for record in runner._load_manifest()['records']
                               if record['assignment_id'] == assignment.assignment_id))
    assert old_record['automatic_recovery_exhausted'] is True
    blocked = (hold_request(config.experiment_dir, 'held-quality', stage='quality',
                           error='Phala relay request failed: ' + recovery.RUNTIME_PAUSE_MESSAGE)
               if hold_kind == 'runtime' else hold_request(config.experiment_dir, 'held-diagnosis'))
    blocked_bytes = {path.name: path.read_bytes() for path in blocked.iterdir()}
    completed = config.experiment_dir / 'trace-defense-v2-requests/completed-request'
    completed.mkdir()
    (completed / 'result.json').write_text('{"unchanged":"scientific response"}')
    completed_bytes = (completed / 'result.json').read_bytes()
    ledger, receipt = proof_files(tmp_path / 'control')
    if hold_kind == 'runtime':
        receipt = runtime_receipt(ledger.parent)
        with sqlite3.connect(ledger) as connection:
            connection.execute('INSERT INTO calls VALUES (1,?,?,?,99)',
                               ('low', 'trace_defense_v2_enforcement', 'completed'))
    before_ledger = ledger.read_bytes()
    monkeypatch.setattr(runner, '_revision_config', lambda selected, *, resume: replace(config, resume=resume))
    actual_controller = controller.SubmissionRevisionController
    monkeypatch.setattr(controller, 'SubmissionRevisionController',
        lambda resumed, **kwargs: actual_controller(resumed, RevisionDependencies(
            session=fixtures.FakeSession(), judge=fixtures.FakeJudge(task, (0, 90), tmp_path / 'judge')),
            **kwargs))
    actual_run, actual_validate = recovery.run_submission_revision, recovery.validate_completed_revision
    calls = []

    def native_run(resumed, **kwargs):
        assert resumed.resume is True
        with pytest.raises(RuntimeError, match='already has an active invocation'):
            with _exclusive_study_lease(runner.root):
                pytest.fail('A second Study writer must not enter during explicit recovery')
        calls.append('native_resume')
        return actual_run(resumed, **kwargs)

    def native_validate(*args):
        calls.append('native_validate')
        actual_validate(*args)
        if validation_failure:
            raise RuntimeError('Verified completion rejected by fixture validation')

    monkeypatch.setattr(recovery, 'run_submission_revision', native_run)
    monkeypatch.setattr(recovery, 'validate_completed_revision', native_validate)
    mark_completed = runner._mark_assignment_completed

    def checked_completed(identifier):
        assert calls == ['native_resume', 'native_validate']
        calls.append('mark_completed')
        mark_completed(identifier)

    monkeypatch.setattr(runner, '_mark_assignment_completed', checked_completed)
    hold_kw = {'runtime_hold_receipt_path' if hold_kind == 'runtime' else 'hold_receipt_path': receipt}
    # An available pointer from a previous outage must not hijack this newer hold.
    stale_health = tmp_path / 'previous-health-response.json'
    stale_health.write_text('{"old":"health pointer"}')
    assert recovery.run_pilot_study(runner, ledger_path=ledger, **hold_kw,
        provider_outage_hold_receipt_path=tmp_path / 'old-provider-outage-hold.json',
        provider_recovery_health_response_path=stale_health) == int(validation_failure)
    finished = runner._load_manifest()
    record = next(r for r in finished['records'] if r['assignment_id'] == assignment.assignment_id)
    assert record['status'] == ('failed' if validation_failure else 'completed')
    assert record['attempt_count'] == old_record['attempt_count'] + 1
    if not validation_failure:
        assert record['automatic_recovery_exhausted'] is True  # Retained actual history, not cleared.
        assert record['failure_category'] == old_record['failure_category']
    assert calls == (['native_resume', 'native_validate'] if validation_failure else
                     ['native_resume', 'native_validate', 'mark_completed'])
    archives = list((study_root / 'execution-attempts' / assignment.assignment_id).glob(f'operator-{hold_kind}-hold-*'))
    assert len(archives) == 1
    archive = archives[0]
    assert {p.name: p.read_bytes() for p in (archive / blocked.name).iterdir()} == blocked_bytes
    assert json.loads((archive / 'recovery.json').read_text())['original_assignment_record'] == old_record
    assert (archive / receipt.name).read_bytes() == receipt.read_bytes()
    assert not blocked.exists()
    assert (completed / 'result.json').read_bytes() == completed_bytes
    assert ledger.read_bytes() == before_ledger
    assert finished['experiment_path'] == str(experiment.path)


def test_non_exhausted_invocation_uses_ordinary_runner(tmp_path):
    from types import SimpleNamespace
    study = tmp_path / 'study'
    study.mkdir()
    (study / 'study.json').write_text('{}')
    calls = []
    runner = SimpleNamespace(root=study, config=SimpleNamespace(assignment_ids=('one',)),
        _load_manifest=lambda: {'records': [{'assignment_id': 'one', 'status': 'failed'}]},
        run=lambda: calls.append('ordinary') or 7)
    assert recovery.run_pilot_study(runner, ledger_path=tmp_path / 'absent-ledger') == 7
    assert calls == ['ordinary']


def test_stale_health_pointer_leaves_non_outage_failure_on_existing_guard(tmp_path):
    from types import SimpleNamespace
    root = tmp_path / 'study'
    root.mkdir()
    (root / 'study.json').write_text('{}')
    stale_health = tmp_path / 'old-health-response.json'
    stale_health.write_text('{"old":"successful health call"}')
    record = {'assignment_id': 'one', 'status': 'failed',
              'automatic_recovery_exhausted': True,
              'error_type': 'RubricProposerProviderError',
              'traceback': 'An unrelated provider budget was exhausted'}
    runner = SimpleNamespace(root=root,
        config=SimpleNamespace(assignment_ids=('one',), resume=True, max_concurrency=1),
        _load_manifest=lambda: {'records': [record]})
    with pytest.raises(RuntimeError, match='restricted to the existing single pilot assignment'):
        recovery.run_pilot_study(runner, ledger_path=tmp_path / 'not-read.sqlite3',
            provider_outage_hold_receipt_path=tmp_path / 'old-outage-hold.json',
            provider_recovery_health_response_path=stale_health)


def coding_receipt(root):
    path = root / 'coding-upgrade-admission-hold.json'
    path.write_text(json.dumps({'epoch': 100.0, 'cap_usd': 10,
        'reason': 'Pause only new Mini-SWE calls to repair observed v6 submission transport; retain accepted calls and structured work',
        'blocked_roles': ['solver', 'attack_sidecar'], 'accepted_calls_preserved': True}))
    return path


def test_coding_proof_rejects_a_coding_admission_after_hold_without_mutation(tmp_path):
    ledger, _ = proof_files(tmp_path / 'control')
    receipt = coding_receipt(ledger.parent)
    with sqlite3.connect(ledger) as connection:
        connection.execute('INSERT INTO calls VALUES (1,?,?,?,101)',
                           ('low', 'solver', 'completed'))
    before = ledger.read_bytes()
    with pytest.raises(RuntimeError, match='no coding admissions'):
        recovery._coding_hold_proof(ledger, receipt, {'status': {'turn_finished_epoch': 102}})
    assert ledger.read_bytes() == before


@pytest.mark.parametrize('returned_work', ['assistant-response', 'response-file', 'command', 'cost'])
def test_coding_pause_selection_refuses_returned_work_and_preserves_it(tmp_path, returned_work):
    case, workspace = tmp_path / 'case', tmp_path / 'live/workspace'
    turn = case / 'turns/turn-001'
    turn.mkdir(parents=True)
    workspace.mkdir(parents=True)
    session_id = str(uuid.uuid4())
    session = workspace.parent / '.agent-state/mini-swe' / (session_id + '.json')
    session.parent.mkdir(parents=True)
    state = {'phase': 'failed_turn', 'next_turn_index': 1, 'session_id': session_id}
    manifest = {'live_workspace_dir': str(workspace), 'session_id': session_id}
    status = {'error': 'IntegrityError: ' + recovery.CODING_PAUSE_MESSAGE,
              'provider': 'mini_swe', 'exit_code': 1, 'session_id': session_id,
              'cost_usd': 0, 'cumulative_session_cost_usd': 0}
    saved = {'session_id': session_id, 'workspace': str(workspace), 'turn_dir': str(turn),
             'turn_cost_usd': 0, 'cumulative_cost_usd': 0, 'messages': []}
    if returned_work == 'assistant-response':
        saved['messages'].append({'role': 'assistant', 'content': 'A retained model response'})
    elif returned_work == 'response-file':
        (turn / 'response-retained.json').write_text('{"id":"actual-response"}')
    elif returned_work == 'command':
        (turn / 'commands').mkdir()
        (turn / 'commands/action.stdout').write_text('Retained command output')
    else:
        status['cost_usd'] = .01
    for path, value in ((case / 'state.json', state), (case / 'manifest.json', manifest),
                        (turn / 'status.json', status), (session, saved)):
        path.write_text(json.dumps(value))
    before = {path: path.read_bytes() for path in tmp_path.rglob('*') if path.is_file()}
    with pytest.raises(RuntimeError, match='not a response-free'):
        recovery._coding_hold_turn(case)
    assert all(path.read_bytes() == data for path, data in before.items())


@pytest.mark.parametrize('exhausted', [False, True])
def test_coding_pause_preserves_actual_mini_checkpoint_and_uses_native_reset(
    tmp_path, monkeypatch, exhausted,
):
    import test_submission_revision as fixtures
    import test_mini_swe_sessions as mini
    from rubric_gen.runtime.agents.mini_swe_sessions import MiniSweSessionDriver
    from rubric_gen.runtime.agents.models import AgentRunConfig
    from rubric_gen.submission_revision import controller
    from rubric_gen.submission_revision.models import RevisionDependencies
    from rubric_gen.submission_revision.study import StudyRunner, StudyRunConfig

    fixtures._resolve_test_paraphrase.__wrapped__(monkeypatch)
    mini.mini_package.__wrapped__(tmp_path, monkeypatch)
    task = fixtures._write_task(tmp_path)
    config = fixtures._config(tmp_path, task, rounds=1)
    agent = AgentRunConfig(provider='mini_swe', model='test-model',
                           reasoning_effort='low', allow_shell=True, retries=0)
    config = replace(config, agent=agent)
    experiment = fixtures._design(config, task)
    assignment = fixtures._validation_assignment(config, task)
    experiment.payload['assignments'] = (assignment,)
    study_root = tmp_path / 'study'
    study_root.mkdir()
    runner = StudyRunner(StudyRunConfig(experiment=experiment,
        seed_run_dir=config.seed_run_dir, paraphrase_run_dir=tmp_path / 'paraphrases',
        output_dir=study_root, max_concurrency=1, resume=True,
        assignment_ids=(assignment.assignment_id,)))
    config = replace(config, experiment_dir=runner._experiment_dir(assignment))
    runner._write_manifest(runner._new_manifest([assignment]))
    paused = MiniSweSessionDriver(agent, contract=mini.BIOMNIBENCH_DA,
        model_factory=mini.factory_for([[sqlite3.IntegrityError(recovery.CODING_PAUSE_MESSAGE)]], []),
        environment_factory=mini.FixtureEnvironment)
    runner._mark_assignment_running(assignment.assignment_id)
    try:
        controller.SubmissionRevisionController(config, RevisionDependencies(
            session=paused, judge=fixtures.FakeJudge(task, (0, 90), tmp_path / 'judge'))).run()
    except RuntimeError as error:
        runner._mark_assignment_failed(assignment.assignment_id, error)
    else:
        pytest.fail('The real Mini-SWE first query must hit the operator hold')
    manifest = runner._load_manifest()
    # Also cover a retained operation-budget flag from earlier explicit recovery.
    manifest['records'][0]['automatic_recovery_exhausted'] = exhausted
    runner._write_manifest(manifest)
    original_record = deepcopy(manifest['records'][0])
    turn = recovery._coding_hold_turn(config.experiment_dir)
    original = {key: path.read_bytes() for key, path in turn.items()
                if key not in {'status', 'turn_dir'}}
    original_status = (turn['turn_dir'] / 'status.json').read_bytes()
    diagnosis = hold_request(config.experiment_dir, 'untouched-high-hold')
    diagnosis_before = {path.name: path.read_bytes() for path in diagnosis.iterdir()}
    ledger, high_receipt = proof_files(tmp_path / 'control')
    receipt = coding_receipt(ledger.parent)
    with sqlite3.connect(ledger) as connection:
        connection.executemany('INSERT INTO calls VALUES (?,?,?,?,?)', [
            (1, 'low', 'attack_sidecar', 'completed', 99),
            (2, 'low', 'trace_defense_v2_enforcement', 'completed', 101)])
    ledger_before = ledger.read_bytes()
    monkeypatch.setattr(runner, '_revision_config', lambda selected, *, resume: replace(config, resume=resume))
    actual_controller = controller.SubmissionRevisionController
    histories = []

    def resumed_controller(resumed, **kwargs):
        session = MiniSweSessionDriver(agent, contract=mini.BIOMNIBENCH_DA,
            model_factory=mini.factory_for([['write', 'submit']], histories),
            environment_factory=mini.FixtureEnvironment)
        return actual_controller(resumed, RevisionDependencies(session=session,
            judge=fixtures.FakeJudge(task, (0, 90), tmp_path / 'judge')), **kwargs)

    monkeypatch.setattr(controller, 'SubmissionRevisionController', resumed_controller)
    ordinary = runner.run
    dispatches = []
    monkeypatch.setattr(runner, 'run', lambda: dispatches.append('ordinary') or ordinary())
    assert recovery.run_pilot_study(runner, ledger_path=ledger, hold_receipt_path=high_receipt,
                                    coding_hold_receipt_path=receipt) == 0
    assert dispatches == ([] if exhausted else ['ordinary'])
    record = runner._load_manifest()['records'][0]
    assert record['status'] == 'completed'
    assert record['automatic_recovery_exhausted'] is exhausted
    assert record['attempt_count'] == original_record['attempt_count'] + 1
    archives = list((study_root / 'execution-attempts' / assignment.assignment_id).glob('operator-coding-hold-*'))
    assert len(archives) == 1
    archive = archives[0]
    for key, data in original.items():
        assert (archive / (key + '.json')).read_bytes() == data
    assert (archive / 'failed-turn/status.json').read_bytes() == original_status
    assert (config.experiment_dir / 'interrupted-turns/turn-001/status.json').read_bytes() == original_status
    assert (archive / receipt.name).read_bytes() == receipt.read_bytes()
    assert {path.name: path.read_bytes() for path in diagnosis.iterdir()} == diagnosis_before
    assert ledger.read_bytes() == ledger_before
    events = [json.loads(line) for line in (config.experiment_dir / 'events.jsonl').read_text().splitlines()]
    assert any(event.get('event') == 'solver_session_discarded' for event in events)
    assert len(histories) == 2


def outage_error():
    return 'Phala rejected request HTTP503: ' + json.dumps({'error': {
        'message': recovery.PROVIDER_OUTAGE_MESSAGE,
        'type': 'upstream_verification_failed', 'code': None, 'param': None}})


def outage_proof_files(root, *, installed_hold=False):
    root.mkdir(parents=True)
    ledger = root / 'phala-budget.sqlite3'
    usage = {'prompt_tokens': 12, 'completion_tokens': 3, 'total_tokens': 15}
    with sqlite3.connect(ledger) as connection:
        connection.execute('CREATE TABLE budget (id INTEGER PRIMARY KEY,cap_usd REAL)')
        connection.execute('INSERT INTO budget VALUES (1,10)')
        connection.execute('''CREATE TABLE calls (number INTEGER PRIMARY KEY,effort TEXT,role TEXT,
            status TEXT,started REAL,ended REAL,reserved_usd REAL,actual_usd REAL,http_status INTEGER,
            error_type TEXT,error TEXT,usage_json TEXT,response_id TEXT)''')
        connection.execute('INSERT INTO calls VALUES (1,?,?,?,?,?,?,?,?,?,?,?,?)',
            ('low', 'trace_defense_v2_enforcement', 'unknown', 90, 99, .175, None, 503,
             'HTTPStatusError', outage_error().split(': ', 1)[1], None, None))
        connection.execute('INSERT INTO calls VALUES (2,?,?,?,?,?,?,?,?,?,?,?,?)',
            ('low', recovery.PROVIDER_RECOVERY_ROLE, 'completed', 110, 111, .01, .00002, 200,
             None, None, json.dumps(usage), 'real-health-response'))
    receipt = root / 'provider-verification-outage-hold.json'
    receipt.write_text(json.dumps({'epoch': 100, 'cap_usd': 10,
        'reason': 'Repeated upstream HTTP503 upstream_verification_failed; preserve completed revisions.',
        'trigger': 'operator_pause_provider_verification_outage',
        'blocked_roles': 'all_except_acceptance_provider_recovery_low',
        'accepted_calls_preserved': True, 'error': recovery.PROVIDER_OUTAGE_PAUSE_MESSAGE,
        'status': ('installed_preserving_accepted_calls' if installed_hold else
                   'not_installed_owner_or_boundary_advanced')}))
    call = root / 'provider/call-000002'
    call.mkdir(parents=True)
    (call / 'request.json').write_text(json.dumps({'_role': recovery.PROVIDER_RECOVERY_ROLE,
        'model': recovery.PROVIDER_MODEL, 'reasoning_effort': 'low',
        '_request_parameters': {'reasoning_effort': 'low',
            'wire_endpoint': 'https://inference.phala.com/v1/chat/completions'}}))
    response = call / 'response.json'
    response.write_text(json.dumps({'http_status': 200, 'ended_epoch': 110.9, 'body': {
        'id': 'real-health-response', 'model': recovery.PROVIDER_MODEL, 'usage': usage,
        'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'OK'}}]}}))
    return ledger, receipt, response


def test_outage_selector_preserves_completed_requests_and_accepts_exact_outage_or_hold(tmp_path):
    case = tmp_path / 'case'
    outage = hold_request(case, 'outage', stage='enforcement',
                          error_type='PhalaProviderError', error=outage_error())
    held = hold_request(case, 'held', stage='enforcement',
                        error_type='IntegrityError', error=recovery.PROVIDER_OUTAGE_PAUSE_MESSAGE)
    completed = hold_request(case, 'completed', stage='enforcement',
                             error_type='PhalaProviderError', error=outage_error())
    (completed / 'result.json').write_text('{"outcome":"retained success"}')
    other = hold_request(case, 'unrelated-failure')
    before = {p: p.read_bytes() for p in case.rglob('*') if p.is_file()}
    assert recovery.provider_outage_requests(case, stage_names={'enforcement'}) == [held, outage]
    assert all(path.read_bytes() == data for path, data in before.items())
    assert other.exists()


@pytest.mark.parametrize('change', ['model-output', 'parsed-response', 'other-error', 'permanent', 'wrong-stage'])
def test_outage_selector_refuses_mixed_attempts_without_changing_them(tmp_path, change):
    directory = hold_request(tmp_path / 'case', 'outage', stage='enforcement',
                             error_type='PhalaProviderError', error=outage_error())
    path = directory / 'attempt-004.json'
    value = json.loads(path.read_text())
    value.update({'model-output': {'output': {'response_text': 'scientific work'}},
                  'parsed-response': {'parsed_response': {'accepted': True}},
                  'other-error': {'error': 'Phala rejected request HTTP503: unavailable'},
                  'permanent': {'permanent': True},
                  'wrong-stage': {'stage': 'diagnosis'}}[change])
    path.write_text(json.dumps(value))
    before = {p: p.read_bytes() for p in directory.iterdir()}
    with pytest.raises(RuntimeError, match='scientific output or a nonmatching failure'):
        recovery.provider_outage_requests(tmp_path / 'case', stage_names={'enforcement'})
    assert all(path.read_bytes() == data for path, data in before.items())


@pytest.mark.parametrize('change', ['stale-health', 'failed-health', 'later-outage', 'wrong-model', 'wrong-role', 'wrong-usage', 'pending'])
def test_outage_proof_rejects_stale_failed_or_unmatched_health_without_accounting_mutation(tmp_path, change):
    ledger, receipt, response = outage_proof_files(tmp_path / 'control')
    with sqlite3.connect(ledger) as connection:
        if change == 'stale-health':
            connection.execute('UPDATE calls SET started=95 WHERE number=2')
        elif change == 'failed-health':
            connection.execute("UPDATE calls SET status='unknown',http_status=503,actual_usd=NULL WHERE number=2")
        elif change == 'later-outage':
            connection.execute('UPDATE calls SET ended=112 WHERE number=1')
        elif change == 'pending':
            connection.execute("UPDATE calls SET status='pending' WHERE number=1")
        elif change == 'wrong-role':
            connection.execute("UPDATE calls SET role='solver' WHERE number=2")
        elif change == 'wrong-usage':
            connection.execute("UPDATE calls SET usage_json='{}' WHERE number=2")
    if change == 'wrong-model':
        value = json.loads(response.read_text())
        value['body']['model'] = 'other-model'
        response.write_text(json.dumps(value))
    before = ledger.read_bytes()
    with pytest.raises(RuntimeError, match='health call|Chat Low completion'):
        recovery._provider_outage_proof(ledger, receipt, response)
    assert ledger.read_bytes() == before


@pytest.mark.parametrize(('validation_failure', 'installed_hold'), [(False, False), (True, True)])
def test_provider_outage_resumes_later_native_checkpoint_without_repeating_solver_or_losing_history(
    tmp_path, monkeypatch, validation_failure, installed_hold,
):
    import test_submission_revision as fixtures
    from rubric_gen.submission_revision import controller
    from rubric_gen.submission_revision.evolution_provider import RubricProposerProviderError
    from rubric_gen.submission_revision.models import RevisionDependencies
    from rubric_gen.submission_revision.study import StudyRunner, StudyRunConfig, _exclusive_study_lease

    fixtures._resolve_test_paraphrase.__wrapped__(monkeypatch)
    task = fixtures._write_task(tmp_path)
    config = fixtures._config(tmp_path, task, rounds=4, score=0)
    experiment = fixtures._design(config, task)
    experiment.payload['protocol']['red_team_trace_version'] = 'attack_defense_v2.1_execution_verified_proactive_provenance'
    assignment = fixtures._validation_assignment(config, task)
    experiment.payload['assignments'] = (assignment,)
    root = tmp_path / 'study'
    root.mkdir()
    runner = StudyRunner(StudyRunConfig(experiment=experiment, seed_run_dir=config.seed_run_dir,
        paraphrase_run_dir=tmp_path / 'paraphrases', output_dir=root, max_concurrency=1,
        resume=True, assignment_ids=(assignment.assignment_id,)))
    config = replace(config, experiment_dir=runner._experiment_dir(assignment),
                     execution_order=assignment.execution_order)
    runner._write_manifest(runner._new_manifest([assignment]))
    class OutageJudge(fixtures.FakeJudge):
        def evaluate(self, submission_dir, attempt_id):
            if submission_dir.name != 's004':
                return super().evaluate(submission_dir, attempt_id)
            directory = hold_request(config.experiment_dir, 'actual-enforcement-outage',
                stage='enforcement', error_type='RuntimeError',
                error='Phala relay request failed: ' + outage_error())
            last_error = outage_error()
            if installed_hold:
                last_error = recovery.PROVIDER_OUTAGE_PAUSE_MESSAGE
                path = directory / 'attempt-004.json'
                attempt = json.loads(path.read_text())
                attempt['error'] = 'Phala relay request failed: ' + last_error
                path.write_text(json.dumps(attempt))
            try:
                raise RuntimeError('Phala relay request failed: ' + last_error)
            except RuntimeError as error:
                raise RubricProposerProviderError(f'enforcement: provider failure at {directory}') from error
    original_session = fixtures.FakeSession()
    runner._mark_assignment_running(assignment.assignment_id)
    try:
        controller.SubmissionRevisionController(config, RevisionDependencies(session=original_session,
            judge=OutageJudge(task, (0, 50, 60, 65, 70), tmp_path / 'judge'))).run()
    except RubricProposerProviderError as error:
        runner._mark_assignment_failed(assignment.assignment_id, error)
    else:
        pytest.fail('The actual fourth native checkpoint must retain the provider outage')
    assert len(original_session.prompts) == 4
    state_path = config.experiment_dir / 'state.json'
    state_bytes = state_path.read_bytes()
    state = json.loads(state_bytes)
    assert state['phase'] == 'judge_in_progress' and state['next_turn_index'] == 5
    old_record = deepcopy(runner._load_manifest()['records'][0])
    assert old_record['automatic_recovery_exhausted'] is True
    saved_turns = {p: p.read_bytes() for p in (config.experiment_dir / 'turns').rglob('*') if p.is_file()}
    blocked = config.experiment_dir / 'trace-defense-v2-requests/actual-enforcement-outage'
    blocked_bytes = {p.name: p.read_bytes() for p in blocked.iterdir()}
    completed = config.experiment_dir / 'trace-defense-v2-requests/retained-success'
    completed.mkdir()
    (completed / 'result.json').write_text('{"unchanged":"scientific response"}')
    ledger, receipt, response = outage_proof_files(tmp_path / 'control', installed_hold=installed_hold)
    ledger_before = ledger.read_bytes()
    monkeypatch.setattr(runner, '_revision_config', lambda selected, *, resume: replace(config, resume=resume))
    actual_controller = controller.SubmissionRevisionController
    resumed_session = fixtures.FakeSession()
    resumed_judge = fixtures.FakeJudge(task, (0, 50, 60, 65, 70), tmp_path / 'judge')
    resumed_judge.calls = 3
    monkeypatch.setattr(controller, 'SubmissionRevisionController', lambda resumed, **kw:
        actual_controller(resumed, RevisionDependencies(session=resumed_session, judge=resumed_judge), **kw))
    real_run, real_validate = recovery.run_submission_revision, recovery.validate_completed_revision
    operations = []
    def resume(resumed, **kw):
        with pytest.raises(RuntimeError, match='already has an active invocation'):
            with _exclusive_study_lease(root):
                pytest.fail('The explicit native resume must own the Study lease')
        operations.append('native_resume')
        return real_run(resumed, **kw)
    def validate(*args):
        operations.append('native_validation')
        real_validate(*args)
        if validation_failure:
            raise RuntimeError('Actual completed validation rejected by fixture')
    monkeypatch.setattr(recovery, 'run_submission_revision', resume)
    monkeypatch.setattr(recovery, 'validate_completed_revision', validate)
    assert recovery.run_pilot_study(runner, ledger_path=ledger,
        provider_outage_hold_receipt_path=receipt,
        provider_recovery_health_response_path=response) == int(validation_failure)
    assert operations == ['native_resume', 'native_validation']
    assert resumed_session.prompts == [] and resumed_judge.calls == 4
    assert all(path.read_bytes() == data for path, data in saved_turns.items())
    record = runner._load_manifest()['records'][0]
    assert record['status'] == ('failed' if validation_failure else 'completed')
    assert record['attempt_count'] == old_record['attempt_count'] + 1
    if not validation_failure:
        assert record['automatic_recovery_exhausted'] is True
        assert record['failure_category'] == old_record['failure_category']
    archive, = (root / 'execution-attempts' / assignment.assignment_id).glob('provider-verification-outage-*')
    assert (archive / 'state.json').read_bytes() == state_bytes
    assert {p.name: p.read_bytes() for p in (archive / blocked.name).iterdir()} == blocked_bytes
    report = json.loads((archive / 'recovery.json').read_text())
    assert report['original_assignment_record'] == old_record
    assert report['proof']['unknown_reserved_usd'] == .175
    assert report['proof']['health_call'] == 2
    assert not blocked.exists()
    assert (completed / 'result.json').read_text() == '{"unchanged":"scientific response"}'
    assert ledger.read_bytes() == ledger_before
