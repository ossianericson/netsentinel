"""Start a built NetSentinel and prove that it runs: window open and on the screen, no crash,
clean log.

`--smoke` only imports modules. This starts the real app the way a user does, waits,
and fails when the process ends, shows no window, or writes to its crash or
exception log. Used by .github/workflows/branch-windows.yml on a throwaway machine;
it ends only the process it started.

`--end setup` ends it the way an update does: the window goes to the tray, then Windows'
Restart Manager asks the app to close, as Inno Setup does. The app has to end by itself, note a
clean end and leave its own files alone.

Usage:
    python tools/installed_app_check.py "C:\\Program Files\\NetSentinel\\NetSentinel.exe"
    python tools/installed_app_check.py EXE --seconds 40 --end setup
    python tools/installed_app_check.py EXE --package FAMILY_NAME!NetSentinel     (from the Store)
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_CRASH_LOGS = ("netsentinel_crash.log", "netsentinel_exceptions.log")
_APP_LOG = "netsentinel_app.log"
_WM_CLOSE = 0x0010
_MAIN_WINDOW = "Network Security Scanner"       # in its title; the start picture is only "NetSentinel"

def app_data_dir(package: str = "") -> Path:
    if package:     # Windows gives a packaged app a private copy of this folder
        family = package.split("!")[0]
        return Path(os.environ["LOCALAPPDATA"]) / "Packages" / family / "LocalCache" / "Local" / "NetSentinel"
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


def off_screen(window: tuple, room: tuple) -> bool:
    """True when the top or left edge of ``window`` lies outside ``room`` (both left, top, right,
    bottom): the title bar, with Scan and Close in it, cannot be reached. A window's invisible
    resize border may lie outside on the left."""
    return window[0] < room[0] - 16 or window[1] < room[1] - 1


def open_windows(pids: set[int]) -> tuple[list[tuple], tuple]:
    """([(title, rectangle or None when maximized, handle)] of the visible windows of these
    processes, the rectangle of the desktop without the taskbar). Windows only."""
    import ctypes.wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
    proto = ctypes.WINFUNCTYPE(  # type: ignore[attr-defined]
        ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    user32.EnumWindows.argtypes = [proto, ctypes.wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [ctypes.wintypes.HWND]
    user32.IsZoomed.argtypes = [ctypes.wintypes.HWND]
    user32.GetWindowRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
    user32.SystemParametersInfoW.argtypes = [
        ctypes.wintypes.UINT, ctypes.wintypes.UINT, ctypes.c_void_p, ctypes.wintypes.UINT]
    found: list[tuple] = []

    def _edges(rect) -> tuple:
        return rect.left, rect.top, rect.right, rect.bottom

    def _visit(hwnd, _lparam) -> bool:
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value:
                rect = ctypes.wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                found.append((buf.value, None if user32.IsZoomed(hwnd) else _edges(rect), hwnd))
        return True

    callback = proto(_visit)
    user32.EnumWindows(callback, 0)
    room = ctypes.wintypes.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(room), 0)     # SPI_GETWORKAREA
    return found, _edges(room)


class StartedByWindows:
    """The app from its package, with the parts of subprocess.Popen that are used here."""

    returncode = None

    def __init__(self, package: str, exe: str):
        import psutil

        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{package}"])
        until = time.monotonic() + 60
        while time.monotonic() < until:
            for process in psutil.process_iter(["exe"]):
                if process.info["exe"] and Path(process.info["exe"]) == Path(exe):
                    self._process, self.pid = process, process.pid
                    return
            time.sleep(0.1)
        raise SystemExit("PROBLEM: Windows did not start the packaged app")

    def poll(self):
        return None if self._process.is_running() else 0

    def kill(self) -> None:
        self._process.kill()

    def wait(self, timeout: float) -> None:
        self._process.wait(timeout)


def unpacked_copies() -> set[Path]:
    """The folders that one-file programs have unpacked themselves into."""
    return set(Path(tempfile.gettempdir()).glob("_MEI*"))


def close_like_setup(exe: str) -> tuple[list[str], int]:
    """Ask the program to close the way Inno Setup does, through Windows' Restart Manager.

    Returns (what the Restart Manager sees, its answer: 0 when the program closed by itself).
    """
    import ctypes.wintypes

    w = ctypes.wintypes

    class ProcessInfo(ctypes.Structure):       # RM_PROCESS_INFO
        _fields_ = [("pid", w.DWORD), ("started", w.FILETIME), ("name", w.WCHAR * 256),
                    ("service", w.WCHAR * 64), ("kind", ctypes.c_int), ("status", w.ULONG),
                    ("session", w.DWORD), ("restartable", w.BOOL)]

    rm = ctypes.WinDLL("rstrtmgr")  # type: ignore[attr-defined]
    session, key = w.DWORD(), ctypes.create_unicode_buffer(33)
    if rm.RmStartSession(ctypes.byref(session), 0, key):
        raise OSError("the Restart Manager did not start")
    try:
        rm.RmRegisterResources(session, 1, (w.LPCWSTR * 1)(exe), 0, None, 0, None)
        needed, count, reasons = w.UINT(), w.UINT(16), w.DWORD()
        found = (ProcessInfo * 16)()
        rm.RmGetList(session, ctypes.byref(needed), ctypes.byref(count), found, ctypes.byref(reasons))
        seen = [f"{p.name} (process {p.pid}, kind {p.kind})" for p in found[:count.value]]
        return seen, rm.RmShutdown(session, 0, None)
    finally:
        rm.RmEndSession(session)


def last_session_was_clean(data: Path) -> bool | None:
    records = sorted((data / "sessions").glob("*.json"), key=lambda p: p.stat().st_mtime)
    return json.loads(records[-1].read_text(encoding="utf-8")).get("clean_exit") if records else None


def end_like_setup(exe: str, proc, windows: list[tuple], data: Path) -> list[str]:
    """Close the window, then ask the app in the tray to end. Returns what was wrong."""
    import ctypes

    files = sum(1 for p in Path(exe).parent.rglob("*") if p.is_file())
    for _title, _rect, handle in windows:
        ctypes.WinDLL("user32").PostMessageW(ctypes.c_void_p(handle), _WM_CLOSE, 0, 0)  # type: ignore[attr-defined]
    time.sleep(5)
    print("after the window was closed the app", "ended" if proc.poll() is not None else "is in the tray")
    began = time.monotonic()
    seen, answer = close_like_setup(exe)
    while proc.poll() is None and time.monotonic() - began < 45:
        time.sleep(0.2)
    print(f"Setup sees {seen}; answer {answer} after {time.monotonic() - began:.1f} s")
    problems = []
    if proc.poll() is None:
        problems.append("the app did not end when Setup asked it to")
    elif last_session_was_clean(data) is not True:
        problems.append("the next start will say that the app closed unexpectedly")
    left = sum(1 for p in Path(exe).parent.rglob("*") if p.is_file())
    if left < files:
        problems.append(f"{files - left} of {files} files of the installed app are gone")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("exe")
    parser.add_argument("--seconds", type=int, default=90)
    parser.add_argument("--end", choices=("kill", "setup"), default="kill")
    parser.add_argument("--package", default="")
    args = parser.parse_args(argv)

    import psutil

    data = app_data_dir(args.package)
    before = {name: _size(data / name) for name in (*_CRASH_LOGS, _APP_LOG)}
    unpacked = unpacked_copies()
    began = time.monotonic()
    proc = StartedByWindows(args.package, args.exe) if args.package else subprocess.Popen([args.exe])
    problems: list[str] = []
    windows: list[tuple] = []

    def _its_windows() -> tuple[list[tuple], tuple]:
        # A one-file build runs the app in a child of the started process.
        return open_windows({proc.pid} | {c.pid for c in psutil.Process(proc.pid).children(recursive=True)})

    try:
        appeared = opened = None
        while time.monotonic() - began < args.seconds:
            time.sleep(0.25)
            if proc.poll() is not None:
                break
            if opened is None and sys.platform == "win32":
                titles = [title for title, _rect, _handle in _its_windows()[0]]
                if titles and appeared is None:
                    appeared = time.monotonic() - began
                if any(_MAIN_WINDOW in title for title in titles):
                    opened = time.monotonic() - began
        if proc.poll() is not None:
            problems.append(f"the app ended by itself with exit code {proc.returncode}")
        elif sys.platform == "win32":
            windows, room = _its_windows()
            print("start picture after", f"{appeared:.1f} s," if appeared else "never,",
                  "window open after", f"{opened:.1f} s:" if opened else "never:",
                  [w[:2] for w in windows], "on a desktop of", room)
            if not windows:
                problems.append("no window is open")
            problems += [f"{title!r} starts off the screen: {rect} on {room}"
                         for title, rect, _handle in windows if rect and off_screen(rect, room)]
            new = unpacked_copies() - unpacked
            print("unpacked into the temp folder:", sorted(p.name for p in new) or "nothing")
            if new and list(Path(args.exe).parent.glob("app-*")):
                problems.append("a folder build unpacked itself into the temp folder")
            if args.end == "setup":
                problems += end_like_setup(args.exe, proc, windows, data)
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
