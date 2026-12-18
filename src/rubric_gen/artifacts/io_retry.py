"""Bounded retries for concrete transient filesystem errors only."""

from __future__ import annotations

import errno
import os
import time
from collections.abc import Callable
from typing import TypeVar


T = TypeVar("T")
TRANSIENT_IO_ERRNOS = frozenset({errno.EINTR, 512})
IO_ATTEMPTS = 3


def retry_transient_io(operation: Callable[[], T]) -> T:
    """Retry the same safe filesystem operation at most three total times.

    Callers must not pass model calls, subprocess launches, or a mutation whose
    completion would be unsafe to repeat. Other exceptions propagate unchanged.
    """
    for attempt in range(IO_ATTEMPTS):
        try:
            return operation()
        except OSError as exc:
            if exc.errno not in TRANSIENT_IO_ERRNOS or attempt == IO_ATTEMPTS - 1:
                raise
            time.sleep(0.05)
    raise AssertionError("unreachable")


def transient_lstat(path) -> os.stat_result:
    """Repeat metadata acquisition without omitting or changing an entry."""
    return retry_transient_io(lambda: os.lstat(path))
