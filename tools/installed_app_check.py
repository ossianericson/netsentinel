"""Start a built NetSentinel and prove that it runs: window open, no crash, clean log.

`--smoke` only imports modules. This starts the real app the way a user does, waits,
and fails when the process ends, shows no window, or writes to its crash or
exception log. Used by .github/workflows/branch-windows.yml on a throwaway machine;
it ends only the process it started.

Usage:
    python tools/installed_app_check.py "C:\\Program Files\\NetSentinel\\NetSentinel.exe"
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

_CRASH_LOGS = ("netsentinel_crash.log", "netsentinel_exceptions.log")
_APP_LOG = "netsentinel_app.log"


def app_data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "NetSentinel"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "NetSentinel"


def _size(path: Path) -> int:
    return path.stat().st_size if path.exists() else 0


def new_text(path: Path, before: int) -> str:
    """What was added to a log since `before` bytes; all of it when it was rotated."""
    if not path.exists():
        return ""
    data = path.read_bytes()
    return (data[before:] if len(data) >= before else data).decode("utf-8", errors="replace")


def log_problems(text: str) -> list[str]:
    """Lines that mean something broke, not that a network was unreachable."""
    return [ln for ln in text.splitlines()
            if any(mark in ln for mark in ("Traceback", " ERROR ", " CRITICAL "))]


def window_titles(pids: set[int]) -> list[str]:
    """Titles of the visible windows of these processes (Windows only)."""
    import ctypes.wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    proto = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]
        ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    user32.EnumWindows.argtypes = [proto, ctypes.wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
    titles: list[str] = []

    def _visit(hwnd, _lparam) -> bool:
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value:
                titles.append(buf.value)
        return True

    callback = proto(_visit)
    user32.EnumWindows(callback, 0)
    return titles


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("exe")
    parser.add_argument("--seconds", type=int, default=90)
    args = parser.parse_args(argv)

    import psutil

    data = app_data_dir()
    before = {name: _size(data / name) for name in (*_CRASH_LOGS, _APP_LOG)}
    proc = subprocess.Popen([args.exe])
    problems: list[str] = []
    try:
        time.sleep(args.seconds)
        if proc.poll() is not None:
            problems.append(f"the app ended by itself with exit code {proc.returncode}")
        elif sys.platform == "win32":
            # A one-file build runs the app in a child of the started process.
            pids = {proc.pid} | {c.pid for c in psutil.Process(proc.pid).children(recursive=True)}
            titles = window_titles(pids)
            print("windows:", titles)
            if not titles:
                problems.append("no window is open")
    finally:
        if proc.poll() is None:
            for child in psutil.Process(proc.pid).children(recursive=True):
                child.kill()
            proc.kill()
            proc.wait(timeout=30)

    for name in _CRASH_LOGS:
        added = new_text(data / name, before[name]).strip()
        if added:
            problems.append(f"{name} was written:\n{added}")
    app_log = new_text(data / _APP_LOG, before[_APP_LOG])
    problems += [f"{_APP_LOG}: {ln}" for ln in log_problems(app_log)]
    print("\n".join(app_log.splitlines()[-60:]))
    print("\n".join(f"PROBLEM: {p}" for p in problems) or "OK: started, window open, no crash")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
