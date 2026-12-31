"""A lock file every running server holds, so a restore can tell one runs.

Servers hold it shared, so several can still run side by side. A restore
needs it exclusive. The operating system releases it when the process ends,
even when it is killed, so a crash never leaves a stale lock behind.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows has no flock.
    fcntl = None

LOCK_FILE = "server.lock"


class ServerRunning(Exception):
    pass


class LockUnsupported(Exception):
    pass


@contextmanager
def shared(data_dir: Path) -> Iterator[None]:
    """Held by a server for as long as it runs."""
    if fcntl is None:
        yield
        return
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / LOCK_FILE).open("a") as file:
        fcntl.flock(file, fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(file, fcntl.LOCK_UN)


@contextmanager
def exclusive(data_dir: Path) -> Iterator[None]:
    """Hold the lock alone, or raise ServerRunning when a server holds it."""
    if fcntl is None:
        raise LockUnsupported
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / LOCK_FILE).open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ServerRunning from None
        try:
            yield
        finally:
            fcntl.flock(file, fcntl.LOCK_UN)
