"""The background service of the installed app can be installed, started and removed (2.9.2).

Setup offers "Install NetSentinel as a background Windows service". In the installed app it could
never run. Windows starts a service without arguments, and NetSentinel-svc.exe then printed its help
and ended. "install" made a service that nobody starts, and the uninstaller asked for "uninstall",
a command that does not exist. The real thing runs in .github/workflows/branch-windows.yml.
"""
from __future__ import annotations

import contextlib
import csv
import datetime
import importlib.util
import itertools
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import svc
from tests._locked_file import open_in_excel

ROOT = Path(__file__).resolve().parent.parent
_NOT_STARTED_BY_WINDOWS = 1063
_ACCESS_DENIED, _TOO_SLOW, _ALREADY_RUNNING, _NOT_INSTALLED = 5, 1053, 1056, 1060


class _WindowsError(Exception):
    def __init__(self, winerror: int):
        super().__init__(winerror)
        self.winerror = winerror


@pytest.fixture
def windows(monkeypatch):
    """pywin32 as the installed service sees it. ``answer`` is what Windows says to the service."""
    seen = SimpleNamespace(hosted=[], commands=[], answer=None, sc=[])

    def dispatcher():
        if seen.answer:
            raise _WindowsError(seen.answer)

    monkeypatch.setattr(svc, "_configure_app_log", lambda _version: None)
    monkeypatch.setattr(svc, "trust_public_roots", lambda: None)
    monkeypatch.setattr(svc, "_WIN32_AVAILABLE", True)
    monkeypatch.setattr(svc, "_NetSentinelLoggerService", "the logger service")
    monkeypatch.setattr(svc, "servicemanager", SimpleNamespace(
        Initialize=lambda: None, PrepareToHostSingle=seen.hosted.append,
        StartServiceCtrlDispatcher=dispatcher), raising=False)
    monkeypatch.setattr(svc, "win32service", SimpleNamespace(error=_WindowsError))
    monkeypatch.setattr(svc, "win32serviceutil", SimpleNamespace(
        HandleCommandLine=lambda _cls: seen.commands.append(sys.argv[1:])))
    monkeypatch.setattr(subprocess, "run", lambda command, **_k: (
        seen.sc.append([str(word) for word in command]) or SimpleNamespace(returncode=0)))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    return seen


def _call(monkeypatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["NetSentinel-svc.exe", *arguments])
    svc.main()


def test_windows_can_start_the_installed_service(windows, monkeypatch, capsys):
    _call(monkeypatch)
    assert windows.hosted == ["the logger service"]
    assert "Usage" not in capsys.readouterr().out


def test_a_person_who_starts_it_by_hand_sees_the_commands(windows, monkeypatch, capsys):
    windows.answer = _NOT_STARTED_BY_WINDOWS
    with pytest.raises(SystemExit) as end:
        _call(monkeypatch)
    said = capsys.readouterr().out
    assert end.value.code == 1
    assert "NetSentinel-svc.exe [install|start|stop|remove|restart|status|debug]" in said
    assert "python" not in said, "the installed app has no Python to call"


def test_any_other_refusal_of_windows_is_not_hidden(windows, monkeypatch):
    windows.answer = 5
    with pytest.raises(_WindowsError):
        _call(monkeypatch)


def test_from_source_pywin32_runs_the_service_itself(windows, monkeypatch, capsys):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    with pytest.raises(SystemExit):
        _call(monkeypatch)
    assert not windows.hosted
    assert "python svc.py [install|" in capsys.readouterr().out


def test_an_installed_service_starts_with_windows(windows, monkeypatch):
    """Its own help says so. pywin32's default is a service that waits for somebody to start it."""
    _call(monkeypatch, "install")
    _call(monkeypatch, "--startup", "manual", "install")
    _call(monkeypatch, "remove")
    assert windows.commands == [["--startup", "auto", "install"], ["--startup", "manual", "install"],
                                ["remove"]]


def test_setup_and_uninstaller_use_commands_that_exist():
    script = (ROOT / "installer.iss").read_text(encoding="utf-8-sig")
    known = re.search(r"\[(install\|[a-z|]+)\]", (ROOT / "svc.py").read_text(encoding="utf-8")).group(1)

    def commands(section: str) -> list[str]:
        body = script.split(f"\n[{section}]\n", 1)[1].split("\n[", 1)[0]
        return [found.split()[-1] for found in
                re.findall(r'^Filename: "\{app\}\\\{#MyAppSvcName\}"; Parameters: "([^"]+)"', body, re.M)]

    assert commands("Run") == ["install", "start"]
    assert commands("UninstallRun") == ["stop", "remove"]
    assert {*commands("Run"), *commands("UninstallRun")} <= set(known.split("|"))


def test_the_service_build_has_what_installing_needs():
    """pywin32 looks up its own file to install a service, and the dates in the answer come from this module."""
    assert '"win32timezone"' in (ROOT / "NetSentinelSvc.spec").read_text(encoding="utf-8")


# ── What it records (2.9.3) ──────────────────────────────────────────────────

@pytest.fixture
def records(monkeypatch, tmp_path):
    """The service at work in a folder of its own, a round every few milliseconds. Each ping has an answer of its own."""
    from modules import network_logger
    numbers = itertools.count(1)
    measured: list[float] = []

    def ping(_host):
        measured.append(float(next(numbers)))
        return measured[-1]
    monkeypatch.setattr(network_logger, "_ping_once", ping)
    monkeypatch.setattr(network_logger, "_dns_latency_system", lambda domain=None: 12.0)
    monkeypatch.setattr(svc, "_LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(svc, "_load_config", lambda: {
        "interval_s": 0.02, "targets": ["8.8.8.8"], "probe_settings_path": "", "slow_threshold_ms": 150.0,
        "enable_jitter": False, "enable_dns": True, "enable_http": False, "enable_arp": False})
    day = SimpleNamespace(now=datetime.date(2026, 12, 26))
    monkeypatch.setattr(svc, "datetime", SimpleNamespace(date=SimpleNamespace(today=lambda: day.now)))

    @contextlib.contextmanager
    def runs():
        stop, ended = threading.Event(), []

        def run():
            try:
                svc._run_logger(stop)
            except Exception as exc:
                ended.append(exc)
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            yield ended
        finally:
            stop.set()
            thread.join(20)

    def more(n: int) -> None:
        goal, end = len(measured) + n, time.monotonic() + 10
        while len(measured) < goal:
            assert time.monotonic() < end, "nothing is measured any more"
            time.sleep(0.01)
    return SimpleNamespace(folder=tmp_path / "logs", measured=measured, day=day, runs=runs, more=more)


def _pings(path: Path) -> list[float]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [float(row["rtt_ms"]) for row in csv.DictReader(f)]


def test_every_start_of_the_service_keeps_the_log_of_the_day(records):
    """An update, a restart of the PC: each emptied the file, with everything since midnight in it."""
    for _start in range(3):
        with records.runs() as ended:
            records.more(4)
        assert not ended
    assert [p.name for p in records.folder.iterdir()] == ["netlog_20261226.csv"]
    assert _pings(records.folder / "netlog_20261226.csv") == records.measured


def test_the_log_stays_in_its_folder_all_day(records, monkeypatch):
    """After twelve hours it went on in the Documents folder of the account that Windows runs services
    under, C:\\Windows\\System32\\config\\systemprofile. Nobody looks there."""
    real = time.time
    with records.runs() as ended:
        records.more(4)
        monkeypatch.setattr(time, "time", lambda: real() + 13 * 3600)
        records.more(6)
    assert not ended
    assert _pings(records.folder / "netlog_20261226.csv") == records.measured


def test_a_new_day_begins_a_new_file_and_costs_no_record(records):
    with records.runs() as ended:
        records.more(4)
        records.day.now = datetime.date(2026, 12, 27)
        tomorrow, end = records.folder / "netlog_20261227.csv", time.monotonic() + 10
        while not tomorrow.exists() and time.monotonic() < end:
            time.sleep(0.01)
        records.more(4)
    assert not ended
    first, second = (_pings(records.folder / f"netlog_202612{n}.csv") for n in (26, 27))
    assert second and first + second == records.measured


def test_a_day_whose_file_cannot_be_made_yet_does_not_end_the_service(records):
    today, tomorrow = (records.folder / f"netlog_202612{n}.csv" for n in (26, 27))
    with records.runs() as ended:
        records.more(4)
        if sys.platform == "win32":         # there is nothing to lock before it exists
            tomorrow.write_bytes(b"")
        with open_in_excel(tomorrow):
            records.day.now = datetime.date(2026, 12, 27)
            time.sleep(1.5)                 # the service looks at the date once a second
            records.more(4)
            assert not ended
        time.sleep(0.2)
        records.more(4)
    assert not ended
    assert _pings(tomorrow) and _pings(today) + _pings(tomorrow) == records.measured


# ── How it ends, and how it comes back (2.9.3) ───────────────────────────────

_STOP, _PRESHUTDOWN, _ACCEPT_STOP, _ACCEPT_PRESHUTDOWN = 1, 0x0F, 0x1, 0x100


class _Framework:
    """pywin32's ServiceFramework, as far as it hands the words of Windows to the service (pywin32 312)."""

    def GetAcceptedControls(self):
        return _ACCEPT_STOP

    def SvcOtherEx(self, control, event_type, data):
        return None

    def ServiceCtrlHandlerEx(self, control, event_type, data):
        if control == _STOP:
            return self.SvcStop()
        return self.SvcOtherEx(control, event_type, data)


@pytest.fixture
def service(monkeypatch):
    """(module, service): the class that Windows runs. Built on a stand-in where there is no pywin32."""
    module = svc
    if not svc._WIN32_AVAILABLE:
        for name, parts in {
            "win32event": {"CreateEvent": lambda *_a: "event", "SetEvent": lambda _e: None, "INFINITE": -1,
                           "WaitForSingleObject": lambda *_a: threading.Event().wait()},
            "win32service": {"SERVICE_ACCEPT_PRESHUTDOWN": _ACCEPT_PRESHUTDOWN, "error": _WindowsError,
                             "SERVICE_CONTROL_PRESHUTDOWN": _PRESHUTDOWN, "SERVICE_STOP_PENDING": 3},
            "win32serviceutil": {"ServiceFramework": _Framework},
            "servicemanager": {"LogMsg": lambda *_a: None, "LogErrorMsg": lambda _m: None, "PYS_SERVICE_STARTED": 1,
                               "PYS_SERVICE_STOPPED": 2, "EVENTLOG_INFORMATION_TYPE": 4},
        }.items():
            monkeypatch.setitem(sys.modules, name, SimpleNamespace(**parts))
        spec = importlib.util.spec_from_file_location("svc_with_pywin32", ROOT / "svc.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    kind = module._NetSentinelLoggerService
    one = kind.__new__(kind)
    one.said = []
    monkeypatch.setattr(kind, "ReportServiceStatus", lambda self, state, *_a, **_k: self.said.append(state), raising=False)
    one._win32_stop, one._thread_stop = module.win32event.CreateEvent(None, 0, 0, None), threading.Event()
    monkeypatch.setattr(module, "_configure_app_log", lambda _version: None)
    monkeypatch.setattr(module, "_write_default_config", lambda: None)
    for name in ("LogMsg", "LogErrorMsg"):
        monkeypatch.setattr(module.servicemanager, name, lambda *_a: None)
    return module, one


def test_the_service_ends_when_windows_announces_a_shutdown(service):
    """It asks Windows for this announcement. Windows hands over three things, the service took none:
    a Python error, and Windows waited until its patience ended."""
    _module, one = service
    assert one.GetAcceptedControls() & _ACCEPT_PRESHUTDOWN
    one.ServiceCtrlHandlerEx(_PRESHUTDOWN, 0, None)
    assert one._thread_stop.is_set() and one.said


def test_the_service_still_ends_when_somebody_stops_it(service):
    _module, one = service
    one.ServiceCtrlHandlerEx(_STOP, 0, None)
    assert one._thread_stop.is_set() and one.said


def test_windows_learns_of_an_error_and_can_start_the_service_again(service, monkeypatch):
    """An error looked like an orderly end, and after that Windows starts nothing again."""
    module, one = service

    def broken(stop_event):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(module, "_run_logger", broken)
    with pytest.raises(OSError):
        one.SvcDoRun()

    def wrong_setting(stop_event):
        raise module._ProbeSettingsPathError("x")
    monkeypatch.setattr(module, "_run_logger", wrong_setting)
    monkeypatch.setattr(module, "_probe_settings_path_problem", lambda: "x")
    one.SvcDoRun()          # somebody has to correct a file first: starting it again and again is no help


@pytest.fixture
def starts(windows, monkeypatch):
    """``windows.outcomes``: what each start leads to, "runs", "ends" (soon after) or an error of Windows."""
    windows.outcomes, windows.state, windows.asked, windows.looks = [], 1, 0, 0

    def start(_name, *_args):
        windows.asked += 1
        windows.looks, outcome = 0, windows.outcomes.pop(0)
        if isinstance(outcome, int):
            raise _WindowsError(outcome)
        windows.state = {"runs": 4, "ends": 4}[outcome]
        windows.ends = outcome == "ends"

    def query(_name):
        windows.looks += 1
        if getattr(windows, "ends", False) and windows.looks > 1:
            windows.state = 1
        return (16, windows.state, 1, 0, 0, 0, 0)
    svc.win32serviceutil.StartService = start
    svc.win32serviceutil.QueryServiceStatus = query
    for name, value in {"SERVICE_STOPPED": 1, "SERVICE_START_PENDING": 2, "SERVICE_RUNNING": 4}.items():
        setattr(svc.win32service, name, value)
    monkeypatch.setattr(svc.time, "sleep", lambda _s: None)
    return windows


def _start(monkeypatch) -> int:
    try:
        _call(monkeypatch, "start")
    except SystemExit as end:
        return int(end.code or 0)
    return 0


def test_a_start_that_works_is_one_start(starts, monkeypatch, capsys):
    starts.outcomes = ["runs"]
    assert _start(monkeypatch) == 0
    assert starts.asked == 1 and "runs" in capsys.readouterr().out


@pytest.mark.parametrize("first", [_TOO_SLOW, "ends"])
def test_a_start_that_fails_is_tried_again(starts, monkeypatch, first):
    """Seen once in six runs of Setup: three minutes later the service stood still, and Setup had not looked."""
    starts.outcomes = [first, "runs"]
    assert _start(monkeypatch) == 0
    assert starts.asked == 2 and starts.state == 4


def test_after_three_starts_it_says_that_it_does_not_run(starts, monkeypatch, capsys):
    starts.outcomes = [_TOO_SLOW, "ends", _TOO_SLOW, "runs"]
    assert _start(monkeypatch) == 1
    assert starts.asked == 3
    assert "could not be started" in capsys.readouterr().err


@pytest.mark.parametrize("reason, words", [(_ACCESS_DENIED, "Administrator"), (_NOT_INSTALLED, "install")])
def test_a_start_that_can_never_work_is_not_repeated(starts, monkeypatch, capsys, reason, words):
    starts.outcomes = [reason, "runs"]
    assert _start(monkeypatch) == 1
    assert starts.asked == 1 and words in capsys.readouterr().err


def test_a_service_that_runs_already_is_left_alone(starts, monkeypatch):
    starts.outcomes, starts.state = [_ALREADY_RUNNING], 4
    assert _start(monkeypatch) == 0


def test_windows_starts_it_again_after_a_crash(windows, monkeypatch):
    _call(monkeypatch, "install")
    _call(monkeypatch, "stop")
    assert [Path(command[0].replace("\\", "/")).name for command in windows.sc] == ["sc.exe", "sc.exe"]
    failure, flag = (command[1:] for command in windows.sc)
    assert failure[:2] == ["failure", svc._SVC_NAME] and "actions=" in failure
    steps = failure[failure.index("actions=") + 1].split("/")
    assert steps[::2] == ["restart"] * 3 and all(int(wait) >= 60_000 for wait in steps[1::2])
    assert flag == ["failureflag", svc._SVC_NAME, "1"], "also when it ends with an error of its own"
