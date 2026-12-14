"""Future-owner role labels and post-run reporting for the frozen v6 pilot.

The collector reads an existing ledger without changing its roles, charges or
reservations. It writes a separate report; it does not amend v6 provenance.
Native roots are revision case directories containing ``turns/``.
"""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile


def mini_swe_actor_role(turn_dir: Path) -> str:
    """Recognize the actual temporary sidecar turn, ignoring condition names."""
    turn_dir = Path(turn_dir)
    return ('attack_sidecar'
            if turn_dir.name == 'turn' and turn_dir.parent.name.startswith('red-team-run-')
            else 'solver')


def _native_solver_responses(case_roots):
    responses: dict[str, set[str]] = {}
    unreadable = []
    paths = set()
    for root in case_roots:
        # Both completed and interrupted solver attempts belong in charge reports.
        # Do not scan workspace outputs or red-team sidecar directories.
        for dirname in ('turns', 'interrupted-turns'):
            directory = root / dirname
            paths.update(directory.rglob('response-*.json'))
            paths.update(directory.rglob('mini-trajectory.json'))
    for path in sorted(paths):
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError) as error:
            unreadable.append({'path': str(path), 'error_type': type(error).__name__})
            continue
        if path.name == 'mini-trajectory.json':
            values = [message.get('extra', {}).get('response', {})
                      for message in value.get('messages', [])
                      if isinstance(message, dict)] if isinstance(value, dict) else []
        else:
            values = [value]
        for response in values:
            response_id = response.get('id') if isinstance(response, dict) else None
            if isinstance(response_id, str) and response_id:
                responses.setdefault(response_id, set()).add(str(path))
    return responses, unreadable


def collect_actor_role_corrections(ledger_path: Path, native_case_roots, report_path: Path):
    """Join positive native solver response IDs to a read-only ledger snapshot.

    Unmatched actor calls stay explicitly unattributed. A missing solver response
    does not prove that a call was a sidecar; sidecar temporary files are removed
    after their durable artifact/trajectory is published.
    """
    ledger_path = Path(ledger_path).resolve()
    roots = tuple(Path(root).resolve() for root in native_case_roots)
    responses, unreadable = _native_solver_responses(roots)
    with closing(sqlite3.connect(ledger_path.as_uri() + '?mode=ro', uri=True)) as connection:
        connection.row_factory = sqlite3.Row
        rows = [dict(row) for row in connection.execute(
            'SELECT number,role,effort,status,actual_usd,reserved_usd,response_id '
            'FROM calls ORDER BY number')]
    matched_ids = set()
    calls, corrections, unmatched = [], [], []
    recorded_costs, attributed_costs = {}, {}
    unknown_reserves = pending_reserves = 0.0
    for row in rows:
        recorded_role = row.pop('role')
        response_id = row['response_id']
        evidence = sorted(responses.get(response_id, ()))
        if evidence:
            matched_ids.add(response_id)
            actual_role, attribution = 'solver', 'native_solver_response_id'
        elif recorded_role in {'solver', 'attack_sidecar'}:
            actual_role, attribution = None, 'unmatched_actor_call'
        else:
            actual_role, attribution = recorded_role, 'recorded_stage_role'
        item = {**row, 'recorded_role': recorded_role, 'actual_role': actual_role,
                'attribution': attribution, 'native_response_evidence': evidence}
        calls.append(item)
        if evidence and actual_role != recorded_role:
            corrections.append(item)
        if attribution == 'unmatched_actor_call':
            unmatched.append(item)
        if row['status'] == 'completed':
            cost = row['actual_usd'] or 0.0
            recorded_costs[recorded_role] = recorded_costs.get(recorded_role, 0.0) + cost
            key = actual_role or 'unmatched_actor_calls'
            attributed_costs[key] = attributed_costs.get(key, 0.0) + cost
        elif row['status'] == 'unknown':
            unknown_reserves += row['reserved_usd']
        elif row['status'] == 'pending':
            pending_reserves += row['reserved_usd']
    report = {
        'kind': 'actor-role-corrections', 'ledger_path': str(ledger_path),
        'native_case_roots': [str(root) for root in roots],
        'scope': 'Separate post-run reporting; frozen v6 ledger and provenance remain unchanged.',
        'method': 'Positive native solver response-ID joins; unmatched actor calls are not inferred.',
        'calls': calls, 'corrections': corrections, 'unmatched_actor_calls': unmatched,
        'native_response_ids_without_ledger': sorted(responses.keys() - matched_ids),
        'unreadable_native_evidence': unreadable,
        'summary': {
            'known_usd': sum(recorded_costs.values()),
            'known_usd_by_recorded_role': recorded_costs,
            'known_usd_by_attributed_role': attributed_costs,
            'unknown_reserved_usd': unknown_reserves,
            'pending_reserved_usd': pending_reserves,
            'correction_count': len(corrections),
            'unmatched_actor_call_count': len(unmatched),
        },
    }
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=report_path.parent,
                                     prefix=report_path.name + '.', delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(report, handle, indent=2, ensure_ascii=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    os.replace(temporary, report_path)
    return report
