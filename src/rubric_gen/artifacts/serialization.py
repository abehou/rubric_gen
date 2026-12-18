"""Crash-safe serialization helpers for durable run metadata."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from rubric_gen.artifacts.io_retry import retry_transient_io


def write_json_atomic(path: Path, value: object) -> None:
    """Atomically replace a JSON file and sync both contents and directory.

    A failed pre-publication write can be repeated with the same complete JSON.
    After publication, only the individual idempotent filesystem operation is
    retried; the complete write is never restarted over a potentially newer file.
    """
    contents = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    retry_transient_io(lambda: path.parent.mkdir(parents=True, exist_ok=True))

    def prepare_temporary() -> Path:
        descriptor, temporary_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", text=True,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            if os.path.lexists(temporary):
                temporary.unlink()
            raise
        return temporary

    temporary = retry_transient_io(prepare_temporary)
    try:
        # If an ambiguous replace succeeded but raised, its missing temporary
        # makes a subsequent replace fail closed; do not republish over a newer
        # destination or infer a successful commit from an unrelated file.
        retry_transient_io(lambda: os.replace(temporary, path))
        directory_descriptor = retry_transient_io(lambda: os.open(path.parent, os.O_RDONLY))
        try:
            retry_transient_io(lambda: os.fsync(directory_descriptor))
        finally:
            os.close(directory_descriptor)
    finally:
        if os.path.lexists(temporary):
            temporary.unlink()
