"""One NetSentinel at a time: a named mutex on Windows, a lock on a file elsewhere.

A `QLocalServer`-only single-instance guard (probe a socket, become the
server if nobody answers) has a TOCTOU race: two processes launched close
together can both pass the "nobody answered" probe before either binds the
server, and Qt's `QLocalServer.listen()` has no atomic "only one winner"
guarantee across processes. `CreateMutexW` does — the OS resolves ownership
of a named mutex atomically, so it is the correct primitive to gate "am I
allowed to become the running instance" (RULE-WIN16). `Global\\` is used so
the check is not sensitive to any per-session/per-package object-namespace
redirection a packaged (MSIX/Store) build might be subject to; on Windows,
regular interactive processes hold `SeCreateGlobalPrivilege` by default, but
if creating in the `Global\\` namespace is ever denied, this falls back to
the plain session-local namespace rather than treating denial as
"I'm the first instance".

On Linux and macOS the same holds for `flock()` on a file in the account's data
folder: the kernel gives it to one process and takes it back when that one ends,
in whatever way.

Per RULE-WIN11: never use the cached `ctypes.windll.<dll>.<func>` function
objects with implicit (32-bit-truncating) argument/return types — always a
local `WinDLL` with explicit `restype`/`argtypes`.
"""

import ctypes
import os
import sys
from typing import Any

ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5


def _create_mutex(kernel32, name: str):
    handle = kernel32.CreateMutexW(None, False, name)
    return handle, ctypes.get_last_error()  # type: ignore[attr-defined]  # Windows-only ctypes API


def server_name(name: str) -> str:
    """Where a second start knocks (QLocalServer). On Linux that is a file in /tmp, which is everybody's, so
    each account has its own."""
    return name if sys.platform == "win32" else f"{name}-{os.getuid()}"  # type: ignore[attr-defined,unused-ignore]


def _lock_a_file(name: str) -> "tuple[bool, Any]":
    import fcntl
    from modules.app_paths import get_app_data_dir
    try:
        file = open(get_app_data_dir() / f"{name}.lock", "w", encoding="utf-8")
    except OSError:
        return True, None       # it cannot be told, and that is no reason to stay closed
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined,unused-ignore]
    except BlockingIOError:
        file.close()
        return False, None
    except OSError:
        file.close()            # a file system without locks
        return True, None
    return True, file


def acquire_instance_mutex(name: str) -> "tuple[bool, Any]":
    """Claim `name` as this process's single-instance mutex.

    Returns `(is_first_instance, handle)`. The caller must keep `handle`
    referenced for the process lifetime and never close it — Windows
    releases it automatically on process exit, including a crash, which is
    exactly the desired self-healing behaviour for a prior instance that
    died without cleaning up.

    Elsewhere the handle is an open file with a lock on it, for which the same holds.
    """
    if sys.platform != "win32":
        return _lock_a_file(name)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [
        ctypes.c_void_p, ctypes.c_long, ctypes.c_wchar_p,
    ]

    handle, err = _create_mutex(kernel32, f"Global\\{name}")
    if not handle and err == ERROR_ACCESS_DENIED:
        # Global\ namespace denied (unexpected, but not fatal) — retry
        # session-local rather than silently assuming first-instance.
        handle, err = _create_mutex(kernel32, name)

    if not handle:
        # Could not create the mutex at all. Treat as "unknown" rather than
        # "first instance" — the caller falls back to the existing
        # QLocalServer probe/listen path, which is no worse than before.
        return True, None

    return (err != ERROR_ALREADY_EXISTS), handle
