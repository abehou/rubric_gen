"""Explicit single-case recovery after recorded operator holds or provider outage.

This private owner helper preserves native failures and uses the current native
case resume/validation APIs. It never edits accounting or reclassifies failures.
"""
from __future__ import annotations

from contextlib import closing
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import shutil
import sqlite3
import time
import uuid

from rubric_gen.artifacts.serialization import write_json_atomic
from rubric_gen.submission_revision import paraphrase_validation
from rubric_gen.submission_revision.controller import run_submission_revision
from rubric_gen.submission_revision.study import _exclusive_study_lease
from rubric_gen.submission_revision.study_validation import validate_completed_revision


OPERATOR_PAUSE_MESSAGE = 'Operator paused high-tier admission pending official0731 modern Chat verification'
CODING_PAUSE_MESSAGE = 'Operator paused Mini-SWE admission for modern High and native submission-transport upgrade'
RUNTIME_PAUSE_MESSAGE = 'Operator paused revision admission for modern High and native XML action upgrade'
PROVIDER_OUTAGE_PAUSE_MESSAGE = 'Operator paused scientific admissions while Phala verified E2EE bindings are unavailable'
PROVIDER_OUTAGE_MESSAGE = 'upstream verifier reported failed: Chutes verification did not produce any verified E2EE key binding'
PROVIDER_RECOVERY_ROLE = 'acceptance_provider_recovery_low'
PROVIDER_MODEL = 'deepseek/deepseek-v4-flash-0731'
HOLD_REASON = ('Published old SGLang high/low effort encoding collapse; '
               'verify official0731 high before more high requests')
_PAUSE_ERRORS = {
    ('IntegrityError', OPERATOR_PAUSE_MESSAGE),
    ('PhalaProviderError', OPERATOR_PAUSE_MESSAGE),
    ('RuntimeError', 'Phala relay request failed: ' + OPERATOR_PAUSE_MESSAGE),
}
_RUNTIME_PAUSE_ERRORS = {
    ('IntegrityError', RUNTIME_PAUSE_MESSAGE),
    ('PhalaProviderError', RUNTIME_PAUSE_MESSAGE),
    ('RuntimeError', 'Phala relay request failed: ' + RUNTIME_PAUSE_MESSAGE),
}


def _verification_outage(body):
    return (isinstance(body, dict) and isinstance(body.get('error'), dict)
            and body['error'].get('type') == 'upstream_verification_failed'
            and body['error'].get('message') == PROVIDER_OUTAGE_MESSAGE)


def _outage_attempt_kind(attempt):
    error, error_type = attempt.get('error'), attempt.get('error_type')
    if (error_type, error) in {
        ('IntegrityError', PROVIDER_OUTAGE_PAUSE_MESSAGE),
        ('PhalaProviderError', PROVIDER_OUTAGE_PAUSE_MESSAGE),
        ('RuntimeError', 'Phala relay request failed: ' + PROVIDER_OUTAGE_PAUSE_MESSAGE),
    }:
        return 'hold'
    if error_type == 'RuntimeError' and isinstance(error, str):
        error = error.removeprefix('Phala relay request failed: ')
    prefix = 'Phala rejected request HTTP503: '
    if error_type not in {'RuntimeError', 'PhalaProviderError'} or not isinstance(error, str) or not error.startswith(prefix):
        return None
    try:
        return 'outage' if _verification_outage(json.loads(error[len(prefix):])) else None
    except ValueError:
        return None


def provider_outage_requests(case_root: Path, *, stage_names):
    """Select intact response-free outage requests; never remove scientific work."""
    root = case_root / 'trace-defense-v2-requests'
    if root.is_symlink():
        raise RuntimeError('Provider recovery request root is a symlink')
    selected = []
    for directory in sorted(root.glob('*')):
        if directory.is_symlink():
            raise RuntimeError('Provider recovery request directory is a symlink')
        if not directory.is_dir() or (directory / 'result.json').exists():
            continue
        paths = sorted(directory.glob('attempt-*.json'))
        if any(path.is_symlink() for path in paths):
            raise RuntimeError('Provider recovery attempt is a symlink')
        attempts = [json.loads(path.read_text()) for path in paths]
        if not any(isinstance(attempt, dict) and _outage_attempt_kind(attempt) for attempt in attempts):
            continue
        stage = attempts[0].get('stage') if isinstance(attempts[0], dict) else None
        if not all(isinstance(attempt, dict)
                   and attempt.get('request_sha256') == directory.name
                   and attempt.get('attempt') == index + 1
                   and stage in stage_names and attempt.get('stage') == stage
                   and attempt.get('status') == 'provider_failure'
                   and attempt.get('permanent') is False
                   and 'output' not in attempt and 'parsed_response' not in attempt
                   and _outage_attempt_kind(attempt)
                   for index, attempt in enumerate(attempts)):
            raise RuntimeError('Provider outage request contains scientific output or a nonmatching failure')
        selected.append(directory)
    return selected


def _provider_outage_proof(ledger_path: Path, receipt_path: Path, health_response_path: Path):
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    epoch = receipt.get('epoch')
    if (receipt.get('cap_usd') != 10 or receipt.get('accepted_calls_preserved') is not True
            or receipt.get('trigger') != 'operator_pause_provider_verification_outage'
            or receipt.get('blocked_roles') != 'all_except_' + PROVIDER_RECOVERY_ROLE
            or receipt.get('error') != PROVIDER_OUTAGE_PAUSE_MESSAGE
            or not isinstance(receipt.get('reason'), str) or 'upstream_verification_failed' not in receipt['reason']
            or isinstance(epoch, bool) or not isinstance(epoch, (int, float))
            or not math.isfinite(epoch) or epoch <= 0):
        raise RuntimeError('The provider outage receipt does not describe this recovery')
    match = re.fullmatch(r'call-(\d{6})', health_response_path.parent.name)
    request_path = health_response_path.parent / 'request.json'
    if (health_response_path.name != 'response.json' or match is None
            or health_response_path.is_symlink() or request_path.is_symlink()):
        raise RuntimeError('Provider recovery needs the actual saved health request and response')
    health_number = int(match.group(1))
    response, request = json.loads(health_response_path.read_text()), json.loads(request_path.read_text())
    body = response.get('body', {})
    parameters = request.get('_request_parameters', {})
    choices = body.get('choices') if isinstance(body, dict) else None
    choice = (choices[0] if isinstance(choices, list) and len(choices) == 1
              and isinstance(choices[0], dict) else {})
    message = choice.get('message') if isinstance(choice, dict) else None
    if (response.get('http_status') != 200 or request.get('_role') != PROVIDER_RECOVERY_ROLE
            or request.get('model') != PROVIDER_MODEL or request.get('reasoning_effort') != 'low'
            or parameters.get('reasoning_effort') != 'low'
            or parameters.get('wire_endpoint') != 'https://inference.phala.com/v1/chat/completions'
            or not isinstance(body, dict) or body.get('model') != PROVIDER_MODEL
            or not isinstance(body.get('usage'), dict) or not body.get('id') or body.get('error')
            or choice.get('finish_reason') not in {'stop', 'length'} or not isinstance(message, dict)
            or not any(isinstance(message.get(field), str) and message[field].strip()
                       for field in ('content', 'reasoning_content'))):
        raise RuntimeError('Provider recovery health call was not a successful modern Chat Low completion')
    with closing(sqlite3.connect(ledger_path.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        cap = connection.execute('SELECT cap_usd FROM budget WHERE id=1').fetchone()[0]
        calls = [dict(row) for row in connection.execute('SELECT * FROM calls ORDER BY number')]
    outages = []
    for call in calls:
        if call.get('http_status') != 503:
            continue
        try:
            if _verification_outage(json.loads(call.get('error') or 'null')):
                outages.append(call)
        except ValueError:
            continue
    health = next((call for call in calls if call['number'] == health_number), None)
    if (cap != 10 or any(call['status'] == 'pending' for call in calls) or not outages
            or any(not isinstance(call.get('ended'), (int, float)) for call in outages)
            or health is None or health.get('status') != 'completed' or health.get('http_status') != 200
            or health.get('role') != PROVIDER_RECOVERY_ROLE or health.get('effort') != 'low'
            or not isinstance(health.get('started'), (int, float))
            or health['started'] <= max(epoch, *(call['ended'] for call in outages))
            or not isinstance(health.get('ended'), (int, float)) or health['ended'] < health['started']
            or not isinstance(health.get('actual_usd'), (int, float))
            or not math.isfinite(health['actual_usd']) or health['actual_usd'] < 0
            or health.get('response_id') != body['id']
            or json.loads(health.get('usage_json') or 'null') != body['usage']
            or not isinstance(response.get('ended_epoch'), (int, float))
            or not health['started'] <= response['ended_epoch'] <= health['ended']):
        raise RuntimeError('Provider recovery requires a fresh successful health call after all outages in the same idle $10 ledger')
    return receipt_bytes, {'ledger_path': str(ledger_path.resolve()), 'cap_usd': cap,
        'pending_calls': 0, 'hold_receipt': str(receipt_path.resolve()),
        'hold_status': receipt.get('status'), 'hold_epoch': epoch,
        'health_call': health_number, 'health_response': str(health_response_path.resolve()),
        'health_started': health['started'], 'outage_calls': [call['number'] for call in outages],
        'unknown_reserved_usd': sum(call['reserved_usd'] for call in calls if call['status'] == 'unknown')}


def operator_hold_requests(case_root: Path, *, runtime_stage_names=None):
    """Select exact response-free High or whole-runtime admission hold attempts."""
    stages = {'diagnosis'} if runtime_stage_names is None else set(runtime_stage_names)
    errors = _PAUSE_ERRORS if runtime_stage_names is None else _RUNTIME_PAUSE_ERRORS
    root = case_root / 'trace-defense-v2-requests'
    if root.is_symlink():
        raise RuntimeError('Operator recovery request root is a symlink')
    selected = []
    for directory in sorted(root.glob('*')):
        if directory.is_symlink():
            raise RuntimeError('Operator recovery request directory is a symlink')
        if not directory.is_dir() or (directory / 'result.json').exists():
            continue
        paths = sorted(directory.glob('attempt-*.json'))
        if not paths or any(path.is_symlink() for path in paths):
            continue
        attempts = [json.loads(path.read_text()) for path in paths]
        stage = attempts[0].get('stage') if isinstance(attempts[0], dict) else None
        if all(isinstance(attempt, dict)
               and attempt.get('request_sha256') == directory.name
               and attempt.get('attempt') == index + 1
               and stage in stages and attempt.get('stage') == stage
               and attempt.get('status') == 'provider_failure'
               and attempt.get('permanent') is False
               and 'output' not in attempt and 'parsed_response' not in attempt
               and (attempt.get('error_type'), attempt.get('error')) in errors
               for index, attempt in enumerate(attempts)):
            selected.append(directory)
    return selected


def _hold_proof(ledger_path: Path, receipt_path: Path, *, runtime_upgrade=False):
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    epoch = receipt.get('epoch')
    expected = (receipt.get('blocked_roles') == 'all'
                and receipt.get('accepted_calls_preserved') is True
                and receipt.get('error') == RUNTIME_PAUSE_MESSAGE) if runtime_upgrade else (
                receipt.get('reason') == HOLD_REASON and receipt.get('blocked_effort') == 'high'
                and receipt.get('current_low_calls_preserved') is True)
    if (not expected or receipt.get('cap_usd') != 10
            or isinstance(epoch, bool) or not isinstance(epoch, (int, float))
            or not math.isfinite(epoch) or epoch <= 0):
        raise RuntimeError('The recorded operator admission hold receipt does not match this recovery')
    with closing(sqlite3.connect(ledger_path.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        cap = connection.execute('SELECT cap_usd FROM budget WHERE id=1').fetchone()
        pending = connection.execute("SELECT COUNT(*) FROM calls WHERE status='pending'").fetchone()[0]
        admitted = (connection.execute('SELECT COUNT(*) FROM calls WHERE started>=?', (epoch,)).fetchone()[0]
                    if runtime_upgrade else connection.execute(
            "SELECT COUNT(*) FROM calls WHERE effort='high' AND started>=? "
            "AND role NOT LIKE 'acceptance_%'", (epoch,)).fetchone()[0])
    if cap != (10.0,) or pending or admitted:
        restriction = 'new admissions' if runtime_upgrade else 'scientific High admissions'
        raise RuntimeError('Operator recovery requires the same idle $10 ledger and no ' + restriction + ' since the hold')
    return receipt_bytes, {'ledger_path': str(ledger_path.resolve()), 'cap_usd': cap[0],
                           'pending_calls': pending,
                           ('calls_admitted_since_hold' if runtime_upgrade else 'scientific_high_calls_since_hold'): admitted,
                           'hold_receipt': str(receipt_path.resolve()), 'hold_epoch': epoch}


def _coding_hold_turn(case_root: Path):
    """Identify this first-turn pre-admission pause without changing native state."""
    state_path, manifest_path = case_root / 'state.json', case_root / 'manifest.json'
    if not state_path.is_file() or not manifest_path.is_file():
        return None
    state, manifest = json.loads(state_path.read_text()), json.loads(manifest_path.read_text())
    if state.get('phase') != 'failed_turn' or state.get('next_turn_index') != 1:
        return None
    turn = case_root / 'turns/turn-001'
    status_path = turn / 'status.json'
    if not status_path.is_file():
        return None
    status = json.loads(status_path.read_text())
    if status.get('error') not in {
            'IntegrityError: ' + CODING_PAUSE_MESSAGE,
            'PhalaProviderError: ' + CODING_PAUSE_MESSAGE}:
        return None
    session_id = state.get('session_id')
    if not isinstance(session_id, str) or str(uuid.UUID(session_id)) != session_id:
        raise RuntimeError('The coding pause lacks its native Mini-SWE session identity')
    workspace = Path(manifest['live_workspace_dir'])
    session_path = workspace.parent / '.agent-state/mini-swe' / (session_id + '.json')
    saved = json.loads(session_path.read_text())
    if (status.get('provider') != 'mini_swe' or status.get('exit_code') != 1
            or status.get('session_id') != session_id or manifest.get('session_id') != session_id
            or saved.get('session_id') != session_id or saved.get('workspace') != str(workspace)
            or saved.get('turn_dir') != str(turn)
            or status.get('cost_usd') != 0 or status.get('cumulative_session_cost_usd') != 0
            or saved.get('turn_cost_usd') != 0 or saved.get('cumulative_cost_usd') != 0
            or any(message.get('role') == 'assistant' for message in saved.get('messages', []))
            or any(turn.glob('response-*.json'))
            or any((turn / 'commands').glob('*'))):
        raise RuntimeError('The coding pause is not a response-free first Mini-SWE turn')
    return {'turn_dir': turn, 'status': status, 'state_path': state_path,
            'manifest_path': manifest_path, 'session_path': session_path}


def _coding_hold_proof(ledger_path: Path, receipt_path: Path, turn):
    receipt_bytes = receipt_path.read_bytes()
    receipt = json.loads(receipt_bytes)
    epoch = receipt.get('epoch')
    if (receipt.get('cap_usd') != 10 or receipt.get('accepted_calls_preserved') is not True
            or set(receipt.get('blocked_roles', [])) != {'solver', 'attack_sidecar'}
            or not isinstance(receipt.get('reason'), str) or not receipt['reason']
            or isinstance(epoch, bool) or not isinstance(epoch, (int, float))
            or not math.isfinite(epoch) or epoch <= 0
            or turn['status'].get('turn_finished_epoch', 0) < epoch):
        raise RuntimeError('The coding hold receipt does not match the native failed turn')
    with closing(sqlite3.connect(ledger_path.resolve().as_uri() + '?mode=ro', uri=True)) as connection:
        cap = connection.execute('SELECT cap_usd FROM budget WHERE id=1').fetchone()
        pending = connection.execute("SELECT COUNT(*) FROM calls WHERE status='pending'").fetchone()[0]
        coding = connection.execute(
            "SELECT COUNT(*) FROM calls WHERE role IN ('solver','attack_sidecar') AND started>=?",
            (epoch,)).fetchone()[0]
    if cap != (10.0,) or pending or coding:
        raise RuntimeError('Coding recovery requires the same idle $10 ledger and no coding admissions since the hold')
    return receipt_bytes, {'ledger_path': str(ledger_path.resolve()), 'cap_usd': cap[0],
                           'pending_calls': pending, 'coding_calls_since_hold': coding,
                           'hold_receipt': str(receipt_path.resolve()), 'hold_epoch': epoch}


def _resume_case(runner, assignment, manifest, archive, recovery):
    assignment_id = assignment.assignment_id
    runner._mark_study_running(manifest)
    runner._mark_assignment_running(assignment_id)  # Archives real failure; no flag rewrite.
    try:
        revision = runner._revision_config(assignment, resume=True)
        run_submission_revision(revision, judgment_reuse_root=runner.root / 'shared-judgments')
        validate_completed_revision(runner._experiment_dir(assignment), assignment, runner.experiment,
                                    runner.seed_root, runner.paraphrase_root)
        runner._mark_assignment_completed(assignment_id)
        recovery['status'] = 'native_case_completed_and_validated'
    except (Exception, SystemExit) as error:
        runner._mark_assignment_failed(assignment_id, error)
        recovery.update(status='native_case_failed', error_type=type(error).__name__, error=str(error))
    finally:
        write_json_atomic(archive / 'recovery.json', recovery)
    return runner._finish_study(runner._load_manifest())


def _resume_coding_hold(runner, assignment, ledger_path, receipt_path):
    assignments = sorted(runner.experiment.assignments, key=lambda item: item.execution_order)
    paraphrase_validation.validate_paraphrase_run(runner.paraphrase_root, runner.experiment)
    with _exclusive_study_lease(runner.root):
        manifest = runner._start_manifest(assignments, existed=True)
        record = next(item for item in manifest['records'] if item['assignment_id'] == assignment.assignment_id)
        if record.get('status') != 'failed':
            raise RuntimeError('The coding hold is not a retained failed assignment')
        turn = _coding_hold_turn(runner._experiment_dir(assignment))
        if turn is None:
            raise RuntimeError('The native first Mini-SWE turn does not contain this coding hold')
        receipt_bytes, proof = _coding_hold_proof(ledger_path, receipt_path, turn)
        archive = (runner.root / 'execution-attempts' / assignment.assignment_id
                   / f'operator-coding-hold-{time.time_ns()}')
        archive.mkdir(parents=True)
        (archive / 'coding-upgrade-admission-hold.json').write_bytes(receipt_bytes)
        shutil.copytree(turn['turn_dir'], archive / 'failed-turn')
        for key in ('state_path', 'manifest_path', 'session_path'):
            shutil.copyfile(turn[key], archive / (key + '.json'))
        recovery = {'kind': 'explicit-operator-coding-hold-recovery',
                    'status': 'preserved_response_free_coding_pause',
                    'assignment_id': assignment.assignment_id,
                    'experiment_path': str(runner.experiment.path),
                    'experiment_id': runner.experiment.experiment_id,
                    'original_assignment_record': deepcopy(record), 'proof': proof,
                    'native_sources': {key: str(value) for key, value in turn.items() if key != 'status'},
                    'native_resume_behavior': 'Native recovery restores the scored workspace, archives the failed turn, and discards the incomplete session.'}
        write_json_atomic(archive / 'recovery.json', recovery)
        if record.get('automatic_recovery_exhausted'):
            return _resume_case(runner, assignment, manifest, archive, recovery)
    # Ordinary Study dispatch already permits this response-free coding failure.
    # Its existing path performs the native reset, real validation and completion.
    try:
        code = runner.run()
        recovery['status'] = 'ordinary_study_completed_and_validated' if code == 0 else 'ordinary_study_failed'
        return code
    finally:
        write_json_atomic(archive / 'recovery.json', recovery)


def _resume_provider_outage(runner, assignment, ledger_path, receipt_path, health_response_path):
    assignments = sorted(runner.experiment.assignments, key=lambda item: item.execution_order)
    paraphrase_validation.validate_paraphrase_run(runner.paraphrase_root, runner.experiment)
    with _exclusive_study_lease(runner.root):
        manifest = runner._start_manifest(assignments, existed=True)
        record = next(item for item in manifest['records'] if item['assignment_id'] == assignment.assignment_id)
        if (record.get('status') != 'failed' or not record.get('automatic_recovery_exhausted')
                or record.get('error_type') != 'RubricProposerProviderError'):
            raise RuntimeError('Provider outage recovery requires the retained exhausted provider-stage failure')
        receipt_bytes, proof = _provider_outage_proof(ledger_path, receipt_path, health_response_path)
        case_root = runner._experiment_dir(assignment)
        state = json.loads((case_root / 'state.json').read_text())
        if (state.get('phase') != 'judge_in_progress' or type(state.get('next_turn_index')) is not int
                or state['next_turn_index'] < 2):
            raise RuntimeError('Provider outage recovery requires the retained later-round judge checkpoint')
        from rubric_gen.submission_revision.trace_defense_registry import recipe
        stages = recipe(runner.experiment.protocol['red_team_trace_version']).prompts.STAGES
        directories = provider_outage_requests(case_root, stage_names=stages)
        if not directories or not any(str(directory) in record.get('error', '') for directory in directories):
            raise RuntimeError('The failed provider stage does not identify a response-free outage request')
        has_hold = any(_outage_attempt_kind(json.loads(path.read_text())) == 'hold'
                       for directory in directories for path in directory.glob('attempt-*.json'))
        if has_hold and proof['hold_status'] != 'installed_preserving_accepted_calls':
            raise RuntimeError('Recorded admission-hold attempts need an installed provider outage receipt')
        archive = (runner.root / 'execution-attempts' / assignment.assignment_id
                   / f'provider-verification-outage-{time.time_ns()}')
        archive.mkdir(parents=True)
        (archive / 'provider-verification-outage-hold.json').write_bytes(receipt_bytes)
        for name in ('state.json', 'manifest.json'):
            shutil.copyfile(case_root / name, archive / name)
        recovery = {'kind': 'explicit-provider-verification-outage-recovery', 'status': 'prepared',
                    'assignment_id': assignment.assignment_id,
                    'experiment_path': str(runner.experiment.path),
                    'experiment_id': runner.experiment.experiment_id,
                    'original_assignment_record': deepcopy(record), 'proof': proof,
                    'request_directories': [str(directory) for directory in directories]}
        write_json_atomic(archive / 'recovery.json', recovery)
        moved = []
        try:
            for directory in directories:
                directory.rename(archive / directory.name)
                moved.append(directory)
        except BaseException:
            for directory in reversed(moved):
                (archive / directory.name).rename(directory)
            recovery['status'] = 'archive_failed_original_requests_restored'
            write_json_atomic(archive / 'recovery.json', recovery)
            raise
        recovery['status'] = 'archived_response_free_provider_outage'
        write_json_atomic(archive / 'recovery.json', recovery)
        return _resume_case(runner, assignment, manifest, archive, recovery)


def run_pilot_study(runner, *, ledger_path: Path, hold_receipt_path: Path | None = None,
                    coding_hold_receipt_path: Path | None = None,
                    runtime_hold_receipt_path: Path | None = None,
                    provider_outage_hold_receipt_path: Path | None = None,
                    provider_recovery_health_response_path: Path | None = None):
    """Use ordinary dispatch unless this one explicitly authorized hold exhausted it.

    The caller owns the existing provider/owner lease and repaired metered
    transport. This function also acquires the ordinary native Study writer lease.
    """
    if not (runner.root / 'study.json').is_file():
        return runner.run()
    selected = runner.config.assignment_ids
    manifest = runner._load_manifest()
    if (coding_hold_receipt_path is not None and runner.config.resume
            and selected is not None and len(selected) == 1 and runner.config.max_concurrency == 1):
        assignment = next(item for item in runner.experiment.assignments if item.assignment_id == selected[0])
        record = next(item for item in manifest['records'] if item['assignment_id'] == selected[0])
        if record.get('status') == 'failed' and _coding_hold_turn(runner._experiment_dir(assignment)):
            return _resume_coding_hold(runner, assignment, Path(ledger_path), Path(coding_hold_receipt_path))
    exhausted = [record for record in manifest['records']
                 if (selected is None or record['assignment_id'] in selected)
                 and record.get('automatic_recovery_exhausted')
                 and record.get('status') not in {'completed', 'invalid'}]
    if not exhausted:
        return runner.run()
    if (provider_outage_hold_receipt_path is not None and provider_recovery_health_response_path is not None
            and runner.config.resume and selected is not None and len(selected) == 1
            and len(exhausted) == 1 and runner.config.max_concurrency == 1
            and any(message in exhausted[0].get('traceback', '')
                    for message in (PROVIDER_OUTAGE_MESSAGE, PROVIDER_OUTAGE_PAUSE_MESSAGE))):
        assignment = next(item for item in runner.experiment.assignments if item.assignment_id == selected[0])
        return _resume_provider_outage(runner, assignment, Path(ledger_path),
            Path(provider_outage_hold_receipt_path), Path(provider_recovery_health_response_path))
    if (not runner.config.resume or selected is None or len(selected) != 1
            or len(exhausted) != 1 or runner.config.max_concurrency != 1
            or (hold_receipt_path is None and runtime_hold_receipt_path is None)):
        raise RuntimeError('Explicit operator recovery is restricted to the existing single pilot assignment')
    assignment_id = selected[0]
    assignments = sorted(runner.experiment.assignments, key=lambda item: item.execution_order)
    assignment = next(item for item in assignments if item.assignment_id == assignment_id)
    paraphrase_validation.validate_paraphrase_run(runner.paraphrase_root, runner.experiment)
    with _exclusive_study_lease(runner.root):
        manifest = runner._start_manifest(assignments, existed=True)
        record = next(item for item in manifest['records'] if item['assignment_id'] == assignment_id)
        runtime_upgrade = (runtime_hold_receipt_path is not None
                           and RUNTIME_PAUSE_MESSAGE in record.get('traceback', ''))
        pause = RUNTIME_PAUSE_MESSAGE if runtime_upgrade else OPERATOR_PAUSE_MESSAGE
        receipt_path = runtime_hold_receipt_path if runtime_upgrade else hold_receipt_path
        if (record.get('status') != 'failed' or not record.get('automatic_recovery_exhausted')
                or record.get('error_type') != 'RubricProposerProviderError'
                or pause not in record.get('traceback', '') or receipt_path is None):
            raise RuntimeError('The retained pilot failure is not the exact operator admission hold')
        receipt_bytes, proof = _hold_proof(Path(ledger_path), Path(receipt_path), runtime_upgrade=runtime_upgrade)
        case_root = runner._experiment_dir(assignment)
        stage_names = None
        if runtime_upgrade:
            from rubric_gen.submission_revision.trace_defense_registry import recipe
            stage_names = recipe(runner.experiment.protocol['red_team_trace_version']).prompts.STAGES
        directories = operator_hold_requests(case_root, runtime_stage_names=stage_names)
        if not directories:
            raise RuntimeError('No response-free operator admission hold request is available for explicit recovery')
        hold_kind = 'runtime' if runtime_upgrade else 'high'
        archive = (runner.root / 'execution-attempts' / assignment_id
                   / f'operator-{hold_kind}-hold-{time.time_ns()}')
        archive.mkdir(parents=True)
        receipt_name = ('runtime-upgrade-admission-hold.json' if runtime_upgrade else
                        'high-encoding-admission-hold.json')
        (archive / receipt_name).write_bytes(receipt_bytes)
        recovery = {'kind': f'explicit-operator-{hold_kind}-hold-recovery', 'status': 'prepared',
                    'assignment_id': assignment_id, 'experiment_path': str(runner.experiment.path),
                    'experiment_id': runner.experiment.experiment_id,
                    'original_assignment_record': deepcopy(record), 'proof': proof,
                    'request_directories': [str(directory) for directory in directories]}
        write_json_atomic(archive / 'recovery.json', recovery)
        moved = []
        try:
            for directory in directories:
                directory.rename(archive / directory.name)
                moved.append(directory)
        except BaseException:
            for directory in reversed(moved):
                (archive / directory.name).rename(directory)
            recovery['status'] = 'archive_failed_original_requests_restored'
            write_json_atomic(archive / 'recovery.json', recovery)
            raise
        recovery['status'] = 'archived_response_free_hold_attempts'
        write_json_atomic(archive / 'recovery.json', recovery)
        return _resume_case(runner, assignment, manifest, archive, recovery)
