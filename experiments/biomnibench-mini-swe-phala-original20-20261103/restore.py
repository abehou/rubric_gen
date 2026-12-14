"""Restore explicitly selected idle-study, case and provider archives at original paths."""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from rubric_gen.runtime.process_environment import install_controlled_process_environment
install_controlled_process_environment()
from rubric_gen.runtime.agents.workspaces import TaskWorkspace
from rubric_gen.artifacts.serialization import write_json_atomic
from checkpoints import verify_gzip

IDENTITY = ('assignment_id', 'task_id', 'replicate', 'solver_id',
            'condition_id', 'execution_order', 'experiment_dir')
TERMINAL = {'completed', 'failed', 'invalid'}


def _metadata(path):
    verify_gzip(path, path.stat().st_size)
    with tarfile.open(path, 'r:gz') as archive:
        return json.load(archive.extractfile('checkpoint-record.json'))


def _archived_study(path):
    with tarfile.open(path, 'r:gz') as archive:
        return json.load(archive.extractfile('study.json'))


def _record(study, assignment_id):
    found = [record for record in study['records'] if record['assignment_id'] == assignment_id]
    if len(found) != 1:
        raise ValueError('Published case does not match exactly one native study record')
    return found[0]


def _case_identity(metadata, study):
    record = metadata['record']
    previous = _record(study, metadata['assignment_id'])
    if any(key not in record or record[key] != previous.get(key) for key in IDENTITY):
        raise ValueError('Published case identity differs from the idle native study')
    relative = Path(record['experiment_dir'])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Native case relative path escapes its study')
    if Path(metadata['case_dir']) != Path(metadata['study_dir']) / relative:
        raise ValueError('Published case path differs from native study record')
    if record['status'] not in TERMINAL:
        raise ValueError('Case archive does not contain a published terminal record')


def _validate_workspace(metadata):
    value = metadata.get('live_workspace_dir')
    if not value:
        return None
    task = TaskWorkspace(Path(metadata['task_dir_for_partial_restore']), Path(value))
    task.validate()
    canonical = task.data_dir.resolve(strict=True)
    if str(canonical) != metadata['readonly_data_source_for_partial_restore']:
        raise ValueError('Canonical source no longer matches the checkpoint')
    if metadata['member_roots'].get('live-root') != str(Path(value).parent):
        raise ValueError('Workspace differs from the archived live root')
    return task


def _targets(metadata, allowed):
    result = []
    for name, value in metadata['member_roots'].items():
        relative, destination = Path(name), Path(value)
        if (relative.is_absolute() or '..' in relative.parts or not destination.is_absolute()
                or '..' in destination.parts
                or not any(destination.resolve().is_relative_to(root) for root in allowed)):
            raise ValueError('Checkpoint target is outside its recorded allowed root')
        if os.path.lexists(destination):
            raise FileExistsError(f'Restore never overwrites existing native state: {destination}')
        result.append((relative, destination))
    return result


def _install(path, metadata, *, allowed, staging_root):
    targets = _targets(metadata, allowed)
    task = _validate_workspace(metadata)
    with tempfile.TemporaryDirectory(prefix='restore-', dir=staging_root) as temporary:
        stage = Path(temporary)
        with tarfile.open(path, 'r:gz') as archive:
            # Standard filter rejects traversal, special files and escaping links.
            archive.extractall(stage, filter='data')
        for relative, _ in targets:
            source = stage / relative
            if not source.exists() and not source.is_symlink():
                raise ValueError(f'Checkpoint member is missing: {relative}')
        if task:
            workspace = stage / 'live-root' / task.workspace_dir.relative_to(task.workspace_dir.parent)
            if os.path.lexists(workspace / 'data'):
                raise FileExistsError('Archived partial workspace unexpectedly contains input data')
            # Match native create(): restore an independent regular input copy.
            shutil.copytree(task.data_dir, workspace / 'data')
            if not (workspace / 'instruction.md').exists():
                shutil.copy2(task.instruction_path, workspace / 'instruction.md')
        for relative, destination in targets:
            destination.parent.mkdir(parents=True, exist_ok=True)
            source = stage / relative
            try:
                os.replace(source, destination)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                # The retained pilot group lives on NFS while staging is SSD.
                # Finish a standard copy beside its destination, then publish
                # by a rename on that filesystem; native paths stay unchanged.
                with tempfile.TemporaryDirectory(prefix='.restore-', dir=destination.parent) as adjacent:
                    copied = Path(adjacent) / 'member'
                    if source.is_symlink():
                        copied.symlink_to(os.readlink(source), target_is_directory=source.is_dir())
                    elif source.is_dir():
                        shutil.copytree(source, copied, symlinks=True)
                    else:
                        shutil.copy2(source, copied)
                    os.replace(copied, destination)
    return {'archive': str(path), 'kind': metadata['kind'],
            'restored_roots': [str(path) for _, path in targets],
            'assignment_id': metadata.get('assignment_id'),
            'canonical_inputs_restored': bool(task)}


def restore_archives(archive_paths, *, allowed_roots, staging_root, receipt_root=None):
    """Owner must be idle. Pick one idle shared snapshot per lost study explicitly.

    Completion is replayed only from individually published case archives. Live
    home study-manifest copies are monitoring snapshots and are never read here.
    """
    staging_root = Path(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)
    allowed = tuple(Path(path).resolve() for path in allowed_roots)
    entries = [(Path(path), _metadata(Path(path))) for path in archive_paths]
    shared, cases, providers = [], [], []
    for item in entries:
        kind = item[1]['kind']
        if kind == 'native_shared_study':
            if item[1].get('snapshot_phase') != 'workers_idle':
                raise ValueError('Shared study archive is not an idle snapshot')
            shared.append(item)
        elif kind == 'native_case':
            cases.append(item)
        elif kind == 'provider_journals':
            providers.append(item)
        else:
            raise ValueError('Unknown checkpoint kind')
    studies = {}
    case_keys = set()
    for path, metadata in shared:
        root = metadata['study_dir']
        if root in studies:
            raise ValueError('Select only one idle shared snapshot per study')
        studies[root] = _archived_study(path)
    for _, metadata in cases:
        root, assignment = metadata['study_dir'], metadata['assignment_id']
        if (root, assignment) in case_keys:
            raise ValueError('Select only one published archive per case')
        case_keys.add((root, assignment))
        if root not in studies:
            studies[root] = json.loads((Path(root) / 'study.json').read_text())
        _case_identity(metadata, studies[root])
        _validate_workspace(metadata)
    # A final idle snapshot can mention many completed cases. Require their
    # actual published case archives; a live control snapshot is insufficient.
    for root, study in studies.items():
        for record in study['records']:
            if record['status'] in TERMINAL and (root, record['assignment_id']) not in case_keys:
                if not (Path(root) / record['experiment_dir'] / 'manifest.json').is_file():
                    raise ValueError('Terminal study record has no selected archive or preserved native case')
    destinations = []
    for _, metadata in entries:
        for _, destination in _targets(metadata, allowed):
            if any(destination == other or destination.is_relative_to(other)
                   or other.is_relative_to(destination) for other in destinations):
                raise ValueError('Selected archives have overlapping native destinations')
            destinations.append(destination)
    receipt_root = Path(receipt_root or staging_root.parent / 'restore-receipts') / str(time.time_ns())
    receipt_root.mkdir(parents=True)
    results = []
    for path, metadata in shared + cases + providers:
        if metadata['kind'] == 'native_shared_study':
            # Preserve the exact original idle manifest separately from replay.
            with tarfile.open(path, 'r:gz') as archive:
                (receipt_root / (path.name + '.study.json')).write_bytes(
                    archive.extractfile('study.json').read())
        result = _install(path, metadata, allowed=allowed, staging_root=staging_root)
        if metadata['kind'] == 'native_case':
            study_path = Path(metadata['study_dir']) / 'study.json'
            study = json.loads(study_path.read_text())
            _case_identity(metadata, study)
            previous = _record(study, metadata['assignment_id'])
            result['previous_record'] = dict(previous)
            previous.clear()
            previous.update(metadata['record'])
            write_json_atomic(study_path, study)
            result['published_record_replayed'] = metadata['record']
        results.append(result)
        write_json_atomic(receipt_root / 'restore.json', {'status': 'restoring', 'archives': results})
    receipt = {'status': 'restored', 'archives': results, 'receipt_dir': str(receipt_root),
               'partial_turn_recovery': 'Native resume retains scored rounds; a failed current solver turn may restart'}
    write_json_atomic(receipt_root / 'restore.json', receipt)
    return receipt


def restore_archive(archive_path, **kwargs):
    return restore_archives([archive_path], **kwargs)['archives'][0]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path, nargs='+')
    args = parser.parse_args()
    plan = json.loads((HERE / 'plan.json').read_text())
    control = Path(plan['control_root'])
    with (control / '.owner.lock').open('a') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(restore_archives(args.archives,
            allowed_roots=(Path(plan['ssd_root']), Path(plan['pilot_study_root'])),
            staging_root=Path(plan['ssd_root']) / 'restore-tmp',
            receipt_root=control / 'restores')))
