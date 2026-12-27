"""One keyboard-and-mouse lock for what Automizer does on its own: wake runs, nudges and taught-picture clicks.

The Automizer server, the overlay and the phone server are separate processes, so the lock is a locked byte in a file.
Windows frees it by itself if the process that holds it dies."""
from __future__ import annotations

import contextlib
import msvcrt
from pathlib import Path

LOCK_FILE = Path.home() / ".automizer" / "input.lock"
BUSY = "Automizer is already typing or clicking (another wake run, nudge or popup click); try again in a moment"


def acquire(path: Path | None = None):
    """The open, locked file, or None when somebody else holds it."""
    path = path or LOCK_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def release(handle) -> None:
    if handle is None:
        return
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except (OSError, ValueError):
        pass                                        # closing the file frees it anyway
    handle.close()


@contextlib.contextmanager
def held(path: Path | None = None):
    """`with held() as mine:` where `mine` is False when somebody else is using the keyboard and mouse."""
    handle = acquire(path)
    try:
        yield handle is not None
    finally:
        release(handle)
