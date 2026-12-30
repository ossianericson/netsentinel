"""The app closes during an automatic speed test (RULE-SHUT1).

netsentinel_shutdown.log, 2026-12-30: "ProactiveProbeWorker(scheduled_speedtest) still running after 1500ms wait". The
test never heard of the stop, so the close waited its full 3 seconds and then cut it off, and speedtest.exe ran on
without the app. Now each of the three backends ends at once, no other one is tried, and nothing is saved or reported.
"""
from __future__ import annotations

import inspect
import platform
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from modules import firewall_rules, speed_tester
from modules import speed_tester_backends as m

ROOT = Path(__file__).resolve().parents[1]
SOON = 1.5      # seconds; closing the app has 3 for everything


class _Stop:
    """is_stopping() of a worker that is told to stop ``after`` seconds from the first time somebody asks."""

    def __init__(self, after: float = 0.2):
        self.after, self.since = after, None

    def __call__(self) -> bool:
        self.since = self.since or time.monotonic()
        return time.monotonic() - self.since >= self.after


def _stops(run) -> float:
    began = time.monotonic()
    with pytest.raises(m.SpeedTestStopped):
        run()
    return time.monotonic() - began


# ── Ookla's program ──────────────────────────────────────────────────────────

_TALKS = ("import time\nwhile True:\n"
          "    print('{\"type\":\"download\",\"download\":{\"bandwidth\":1000000}}', flush=True); time.sleep(.01)")
_SILENT = "import time; time.sleep(60)"


@pytest.fixture
def ookla(monkeypatch):
    """A real process in the place of speedtest.exe. Returns the ones that were started."""
    platform.system()       # it asks a program itself the first time
    started, real = [], subprocess.Popen

    def program(code):
        def start(_cmd, **kw):
            started.append(real([sys.executable, "-c", code], **kw))
            return started[-1]
        monkeypatch.setattr(m.subprocess, "Popen", start)
        return started
    yield program
    for process in started:
        if process.poll() is None:
            process.kill()


@pytest.mark.parametrize("code", [_TALKS, _SILENT], ids=["it measures", "it says nothing"])
def test_the_program_of_ookla_is_ended_at_once(ookla, code):
    started = ookla(code)
    took = _stops(lambda: m._run_ookla_cli(Path("speedtest.exe"), None, None, should_stop=_Stop()))
    assert took < SOON
    assert len(started) == 1 and started[0].poll() is not None, "speedtest.exe runs on without the app"


# ── speedtest-cli ────────────────────────────────────────────────────────────

def _library(monkeypatch, **does):
    made = []

    class Client:
        def __init__(self, secure=False, **kw):
            self.said, self.shutdown_event = kw, kw.get("shutdown_event")
            self.results = types.SimpleNamespace(ping=12.0)
            made.append(self)

        def get_servers(self, *_a):
            return {}

        def get_best_server(self):
            return {"latency": 12.0, "sponsor": "Acme", "name": "Springfield", "country": "US"}

        def download(self, threads=None):
            return 120_000_000.0

        def upload(self, threads=None, pre_allocate=True):
            return 40_000_000.0

    for name, what in does.items():
        setattr(Client, name, what)
    fake = types.ModuleType("speedtest")
    fake.Speedtest, fake.NoMatchedServers = Client, type("NoMatchedServers", (Exception,), {})
    monkeypatch.setitem(sys.modules, "speedtest", fake)
    return made


def test_speedtest_cli_is_told_to_stop_and_not_waited_for(monkeypatch):
    ended = threading.Event()

    def download(self, threads=None):
        self.shutdown_event.wait(20)
        ended.set()
        return 1.0
    made = _library(monkeypatch, download=download)
    assert _stops(lambda: m._run_speedtest_cli(None, None, should_stop=_Stop())) < SOON
    assert made[0].shutdown_event.is_set() and ended.wait(2), "its streams would load on"


def test_speedtest_cli_is_not_waited_for_while_it_looks_for_a_server(monkeypatch):
    """There the library looks at nothing: it waits up to 30 s for an answer."""
    never = threading.Event()
    _library(monkeypatch, get_servers=lambda self, *_a: never.wait(20))
    assert _stops(lambda: m._run_speedtest_cli(None, None, should_stop=_Stop())) < SOON
    never.set()


def test_the_real_library_takes_the_event():
    speedtest = pytest.importorskip("speedtest")
    assert "shutdown_event" in inspect.signature(speedtest.Speedtest.__init__).parameters


# ── Pure Python ──────────────────────────────────────────────────────────────

_SERVERS = [m.SpeedServer("7", "ISP", "Oslo", "NO", "host:8080", 9.0)]


class _Line:
    """An answer of a server that never ends: 1 KB every 10 ms, or not one byte."""

    def __init__(self, blocked=None):
        self.blocked, self.reads = blocked, 0

    def __call__(self, *_a, **_kw):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def read(self, _n=0):
        self.reads += 1
        self.blocked.wait(20) if self.blocked else time.sleep(0.01)
        return b"x" * 1024


def test_the_streams_of_pure_python_end_with_the_stop(monkeypatch):
    line, told = _Line(), []

    def stop_once_it_loads() -> bool:
        """Not after a fixed time: the streams load the certificates first, and a busy PC needs longer for that."""
        if line.reads:
            told.append(time.monotonic())
        return bool(told)
    monkeypatch.setattr(m.urllib.request, "urlopen", line)
    _stops(lambda: m._run_python_test(None, None, fetch_servers=lambda limit: _SERVERS, should_stop=stop_once_it_loads))
    assert time.monotonic() - told[0] < SOON
    time.sleep(0.3)
    before = line.reads
    time.sleep(0.3)
    assert before and line.reads == before, "the streams load on"


def test_the_stop_reaches_the_upload_of_pure_python_too(monkeypatch):
    line = _Line()
    monkeypatch.setattr(m, "_measure_download_python", lambda *_a, **_kw: 90.0)
    monkeypatch.setattr(m.urllib.request, "urlopen", line)
    assert _stops(lambda: m._run_python_test(None, None, fetch_servers=lambda limit: _SERVERS, should_stop=_Stop())) < SOON


def test_pure_python_is_not_waited_for_while_a_server_is_silent(monkeypatch):
    never = threading.Event()
    monkeypatch.setattr(m.urllib.request, "urlopen", _Line(blocked=never))
    assert _stops(lambda: m._run_python_test(None, None, fetch_servers=lambda limit: _SERVERS, should_stop=_Stop())) < SOON
    assert _stops(lambda: m._run_python_test(None, None, fetch_servers=lambda limit: never.wait(20), should_stop=_Stop())) < SOON
    never.set()


# ── All of it ────────────────────────────────────────────────────────────────

@pytest.fixture
def cascade(monkeypatch):
    """run_test() with three backends that only note that they were asked."""
    monkeypatch.setattr(firewall_rules, "ensure_app_rules", lambda: None)
    monkeypatch.setattr(firewall_rules, "ensure_ookla_rules", lambda _cli: None)
    monkeypatch.setattr(speed_tester, "_find_ookla_cli", lambda: "speedtest")
    asked = []
    for name in ("_run_ookla_cli", "_run_speedtest_cli", "_run_python_test"):
        def backend(*_a, _name=name, **_kw):
            asked.append(_name)
            raise RuntimeError("no answer")
        monkeypatch.setattr(speed_tester, name, backend)
    return asked


@pytest.mark.parametrize("nth", [0, 1, 2, 3])
def test_no_other_backend_is_tried_after_a_stop(cascade, nth):
    """Also when what the stop broke looks like an ordinary failure."""
    with pytest.raises(m.SpeedTestStopped if nth < 3 else RuntimeError):
        speed_tester.run_test(should_stop=lambda: len(cascade) >= nth)
    assert cascade == ["_run_ookla_cli", "_run_speedtest_cli", "_run_python_test"][:nth]


def test_a_backend_that_was_stopped_is_the_last_one(cascade, monkeypatch):
    def stopped(*_a, **_kw):
        raise m.SpeedTestStopped()
    monkeypatch.setattr(speed_tester, "_run_ookla_cli", stopped)
    with pytest.raises(m.SpeedTestStopped):
        speed_tester.run_test(should_stop=lambda: False)
    assert cascade == []


def test_looking_for_a_server_near_the_saved_place_is_not_waited_for(monkeypatch):
    never = threading.Event()
    monkeypatch.setattr(speed_tester, "fetch_servers", lambda **_kw: never.wait(20))
    assert _stops(lambda: speed_tester.resolve_server_id(preferred_location="Stockholm", should_stop=_Stop())) < SOON
    never.set()


def _result():
    return m.SpeedTestResult(100.0, 50.0, 10.0, "S", "C", "SE", backend="Ookla CLI")


def test_nothing_is_saved_after_a_stop(monkeypatch):
    from modules.scheduled_speed_test import run_scheduled_speed_test
    store = MagicMock()
    store.query_speed_test_history.return_value = store.query_modem_signal_log.return_value = []
    monkeypatch.setattr(speed_tester, "run_test", lambda **_kw: _result())
    with pytest.raises(m.SpeedTestStopped):         # the stop came with the last line of the test
        run_scheduled_speed_test(store, should_stop=lambda: True)
    store.record_speed_test.assert_not_called()
    run_scheduled_speed_test(store, should_stop=lambda: False)
    store.record_speed_test.assert_called_once()


def test_the_worker_ends_with_the_app_and_reports_nothing(qt_app, ookla, cascade, monkeypatch):
    """The whole chain as app.py builds it, with the worker of the automatic test and a real process."""
    from modules.scheduled_speed_test import run_scheduled_speed_test
    from ui.shutdown import drain_workers
    from workers.proactive_probe_worker import ProactiveProbeWorker

    started = ookla(_TALKS)
    monkeypatch.setattr(speed_tester, "_run_ookla_cli", m._run_ookla_cli)
    store = MagicMock()
    store.query_speed_test_history.return_value = store.query_modem_signal_log.return_value = []
    worker = ProactiveProbeWorker(probe=lambda: run_scheduled_speed_test(store, should_stop=worker.is_stopping))
    told = []
    worker.probe_done.connect(told.append)
    worker.error.connect(told.append)
    worker.start()
    end = time.monotonic() + 10
    while not started and time.monotonic() < end:
        time.sleep(0.01)
    began = time.monotonic()
    assert drain_workers([worker], deadline_s=3.0) == []
    assert time.monotonic() - began < SOON
    for _ in range(3):
        qt_app.processEvents()
    assert started[0].poll() is not None and told == [] and cascade == []
    store.record_speed_test.assert_not_called()
    worker.deleteLater()


def test_app_py_hands_the_stop_to_the_test_and_to_the_search_before_it():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    probe = source.split("def _run_scheduled_speed_test_with_preference():", 1)[1].split("scheduled_speedtest_worker = ", 1)[0]
    assert probe.count("should_stop=scheduled_speedtest_worker.is_stopping") == 2


# ── The Run button ───────────────────────────────────────────────────────────

def test_a_test_that_nobody_stops_runs_as_before(monkeypatch):
    """No thread of its own, and the library gets what it always got."""
    where = []

    def download(self, threads=None):
        where.append(threading.current_thread())
        return 120_000_000.0
    made = _library(monkeypatch, download=download)
    result = m._run_speedtest_cli(None, None)
    assert (result.download_mbps, result.upload_mbps, result.backend) == (120.0, 40.0, "speedtest-cli")
    assert where == [threading.current_thread()] and made[0].said == {}


def test_an_automatic_test_that_nobody_stops_gives_its_result_and_its_errors(monkeypatch):
    _library(monkeypatch)
    assert m._run_speedtest_cli(None, None, should_stop=lambda: False).download_mbps == 120.0

    def refused(self, *_a):
        raise TimeoutError("timed out")
    _library(monkeypatch, get_servers=refused)
    with pytest.raises(RuntimeError, match="timed out"):
        m._run_speedtest_cli(None, None, should_stop=lambda: False)


@pytest.mark.parametrize("ends_with", [SystemExit, KeyboardInterrupt])
def test_a_test_that_ends_its_thread_does_not_leave_the_caller_waiting(monkeypatch, ends_with):
    """Neither is an Exception. Without an answer the caller would look at an unfinished test for ever."""
    monkeypatch.setattr(threading, "excepthook", lambda _args: None)     # the thread ends with it too

    def work():
        raise ends_with()
    gives_up = time.monotonic() + 5
    with pytest.raises(ends_with):
        m.run_until_stopped(work, lambda: time.monotonic() > gives_up)
