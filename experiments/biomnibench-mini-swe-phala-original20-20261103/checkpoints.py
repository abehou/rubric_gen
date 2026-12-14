"""Bounded terminal-case checkpoint spool; never removes native study artifacts."""
from __future__ import annotations

import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import tarfile
import threading
import time

from rubric_gen.artifacts.serialization import write_json_atomic


def verify_gzip(path: Path, expected_bytes: int):
    if path.stat().st_size != expected_bytes:
        raise ValueError('Checkpoint size differs from receipt')
    with gzip.open(path, 'rb') as source:
        while source.read(1024 * 1024):
            pass  # Reading to EOF validates the gzip CRC.


class CheckpointSpool:
    def __init__(self, scratch: Path, control: Path, *, limit_bytes=1024**3,
                 free_reserve_bytes=750_000_000, stop=None):
        self.scratch, self.control = Path(scratch), Path(control)
        self.limit_bytes, self.reserve = limit_bytes, free_reserve_bytes
        self.stop = stop or threading.Event()
        self._lock = threading.Lock()
        self._journal_lock = threading.Lock()

    def publish(self, name: str, roots: list[tuple[str, Path]], metadata: dict):
        if Path(name).name != name or not name.endswith('.tar.gz'):
            raise ValueError('Checkpoint name must be a safe gzip basename')
        temporary_root = self.scratch / 'checkpoint-tmp'
        temporary_root.mkdir(parents=True, exist_ok=True)
        temporary = temporary_root / (name + '.partial')
        # Solver inputs stay at their original NFS path and are not archived.
        def retained(member):
            parts = Path(member.name).parts
            if 'workspace' in parts:
                index = parts.index('workspace')
                if len(parts) > index + 1 and parts[index + 1] == 'data':
                    return None
            return member
        with self._lock:
            with tarfile.open(temporary, 'w:gz', compresslevel=1, dereference=False) as archive:
                for member, path in roots:
                    if not path.exists():
                        raise FileNotFoundError(f'Declared checkpoint root is missing: {path}')
                    archive.add(path, arcname=member, filter=retained)
                info = tarfile.TarInfo('checkpoint-record.json')
                body = json.dumps(metadata, indent=2).encode()
                info.size = len(body)
                archive.addfile(info, io.BytesIO(body))
            size = temporary.stat().st_size
            verify_gzip(temporary, size)
            if size > self.limit_bytes:
                raise RuntimeError(f'One checkpoint exceeds the bounded home spool: {temporary}')
            spool = self.control / 'checkpoints'
            spool.mkdir(parents=True, exist_ok=True)
            with (self.control / '.checkpoint-spool.lock').open('a') as lease:
                fcntl.flock(lease, fcntl.LOCK_EX)
                while (sum(p.stat().st_size for p in spool.glob('*.tar.gz')) + size > self.limit_bytes
                       or shutil.disk_usage(self.control).free < size + self.reserve):
                    write_json_atomic(self.control / 'checkpoint-wait.json', {
                        'status': 'waiting_for_verified_export', 'archive': name, 'bytes': size})
                    if self.stop.wait(5):
                        raise RuntimeError(f'Checkpoint remains safely on SSD pending export: {temporary}')
                destination = spool / name
                partial = spool / (name + '.copying')
                with temporary.open('rb') as source, partial.open('wb') as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
                    target.flush()
                    os.fsync(target.fileno())
                verify_gzip(partial, size)
                partial.replace(destination)
                descriptor = os.open(spool, os.O_RDONLY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
                receipt = {**metadata, 'archive': str(destination), 'archive_bytes': size,
                           'created_epoch': time.time(), 'gzip_crc_verified': True}
                write_json_atomic(self.control / 'checkpoint-receipts' / (name + '.json'), receipt)
                temporary.unlink()
                return receipt

    def case(self, runner, assignment):
        manifest = runner._load_manifest()
        record = next(r for r in manifest['records'] if r['assignment_id'] == assignment.assignment_id)
        if record['status'] not in {'completed', 'failed', 'invalid'}:
            return None
        case = runner._experiment_dir(assignment)
        if record['status'] == 'completed' and not case.is_dir():
            raise FileNotFoundError(f'Completed native case is missing: {case}')
        # Setup can fail before the controller creates its case directory. Such
        # failed/invalid records are durable metadata, not fictitious file roots.
        roots = [('native-case', case)] if case.exists() else []
        native = case / 'manifest.json'
        input_source = None
        task_dir = None
        live_workspace = None
        if native.is_file():
            value = json.loads(native.read_text())
            live = value.get('live_workspace_dir')
            if isinstance(live, str) and Path(live).is_dir():
                # Include the sibling .agent-state/mini-swe checkpoint and action
                # journals for an idle failed case, not only workspace contents.
                roots.append(('live-root', Path(live).parent))
                # Native TaskWorkspace.create makes a regular copy at live/data.
                # Its resolve() points into disposable SSD storage, not to the
                # canonical input. Record the actual native task source instead.
                task_dir = str(Path(value['task_dir']).resolve(strict=True))
                input_source = str((Path(task_dir) / 'environment/data').resolve(strict=True))
                live_workspace = str(Path(live).resolve(strict=True))
        name = 'case--' + assignment.assignment_id + '--' + str(time.time_ns()) + '.tar.gz'
        receipt = self.publish(name, roots, {
            'kind': 'native_case', 'assignment_id': assignment.assignment_id,
            'status': record['status'], 'study_dir': str(runner.root), 'case_dir': str(case),
            'record': record, 'member_roots': {name: str(path) for name, path in roots},
            'readonly_data_source_for_partial_restore': input_source,
            'task_dir_for_partial_restore': task_dir,
            'live_workspace_dir': live_workspace,
            'restore': 'Restore each member root at its recorded absolute path; do not rewrite native metadata',
        })
        # Monitoring only: another thread may have completed a case that has
        # not published its archive yet. Recovery replays per-case receipts.
        write_json_atomic(self.control / 'study-manifests' / (runner.experiment.experiment_id + '.json'), manifest)
        return receipt

    def shared_study(self, runner):
        # Called after preparation and after that study's workers become idle.
        roots = [(p.name, p) for p in runner.root.iterdir()
                 if p.name not in {'experiments', '.study.lock'}]
        receipt = self.publish('study--' + runner.experiment.experiment_id + '--' + str(time.time_ns()) + '.tar.gz', roots, {
            'kind': 'native_shared_study', 'snapshot_phase': 'workers_idle',
            'study_dir': str(runner.root),
            'experiment_id': runner.experiment.experiment_id,
            'member_roots': {name: str(path) for name, path in roots}})
        write_json_atomic(self.control / 'study-manifests' / (runner.experiment.experiment_id + '.json'), runner._load_manifest())
        return receipt

    def provider_journals(self, transport, *, idle=False):
        """Preserve finished HTTP journals independently of native case archives."""
        with self._journal_lock:
            index = self.control / 'provider-checkpoint-index.json'
            seen = set(json.loads(index.read_text())['call_numbers']) if index.is_file() else set()
            with transport.ledger.connection() as connection:
                rows = [dict(row) for row in connection.execute(
                    'SELECT number,status,error_type FROM calls WHERE status != ? ORDER BY number', ('pending',))]
            selected = []
            for row in rows:
                directory = Path(transport.evidence_root) / f'call-{row["number"]:06d}'
                if row['number'] in seen or not directory.is_dir():
                    continue
                finished = (directory / 'response.json').is_file() or (directory / 'error.json').is_file()
                if finished or idle or row['error_type'] == 'InterruptedOwner':
                    selected.append((row, directory))
            if not selected:
                return None
            roots = [('provider/' + directory.name, directory) for _, directory in selected]
            numbers = [row['number'] for row, _ in selected]
            receipt = self.publish(f'provider--{numbers[0]:06d}-{numbers[-1]:06d}--{time.time_ns()}.tar.gz', roots, {
                'kind': 'provider_journals', 'call_numbers': numbers,
                'member_roots': {name: str(path) for name, path in roots}})
            seen.update(numbers)
            write_json_atomic(index, {'call_numbers': sorted(seen)})
            return receipt
