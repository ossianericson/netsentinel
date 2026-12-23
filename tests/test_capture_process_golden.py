"""The two captures of every scan (STP, broadcast traffic) run in a process of their own.

On Linux that process was a copy of the running app, with a copy of every pipe that another
thread had just opened to start a command. Such a command could not "end" before the capture
did: `arp` ran into its time limit, and the scan found the router and nothing else. In a
simulated week that was 4 of 12 scans. Windows and macOS always start a fresh process.
"""
import ast
import os
import select
import sys
import time
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication

import workers.scan_worker as scan_worker

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _capture_until_stopped(*args):
    """Stands in for the capture itself. The last argument is the stop flag."""
    args[-1].wait(30)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot copy a process")
@pytest.mark.parametrize("worker_name, target, arguments", [
    ("Module2Worker", "_stp_scan_process_target", {"gateway_mac": None, "duration": 30}),
    ("Module3Worker", "_storm_scan_process_target", {"duration": 30}),
])
def test_a_capture_does_not_hold_up_a_command_that_is_just_starting(
        app, monkeypatch, worker_name, target, arguments):
    monkeypatch.setattr(scan_worker, target, _capture_until_stopped)
    read_end, write_end = os.pipe()      # what subprocess opens to start a command
    worker = getattr(scan_worker, worker_name)(**arguments)
    running = []
    worker.status.connect(running.append)      # sent as soon as the process has started
    worker.start()
    try:
        limit = time.monotonic() + 60
        while not running and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.02)
        assert running, "the capture did not start"

        os.close(write_end)              # the command has started; its caller waits for this
        ended, _, _ = select.select([read_end], [], [], 10)
        assert ended, "the capture holds a copy of another command's pipe"
        assert worker.isRunning(), "the capture was over already, so this proves nothing"
    finally:
        worker.stop()
        over = worker.wait(60_000)
        os.close(read_end)
        app.processEvents()
    assert over


def test_every_process_of_the_app_is_started_fresh():
    """One place decides how a process starts; app.py only lets the packed program find it."""
    places = []
    for path in [ROOT / "app.py", ROOT / "cli.py", ROOT / "svc.py",
                 *(p for d in ("modules", "ui", "workers") for p in (ROOT / d).rglob("*.py"))]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef):
                continue
            for node in ast.walk(func):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                         else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
                if any(n.split(".")[0] == "multiprocessing" for n in names):
                    places.append((path.name, func.name))
        for node in ast.walk(tree):
            assert not (isinstance(node, ast.Attribute) and node.attr in ("fork", "forkpty")
                        and isinstance(node.value, ast.Name) and node.value.id == "os"), path.name
            assert not (isinstance(node, ast.Name) and node.id == "ProcessPoolExecutor"), path.name
    assert places == [("scan_worker.py", "_fresh_process")]
    assert scan_worker._fresh_process().get_start_method() == "spawn"
