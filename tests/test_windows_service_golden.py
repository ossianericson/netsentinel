"""The background service of the installed app can be installed, started and removed (2.9.2).

Setup offers "Install NetSentinel as a background Windows service". In the installed app it could
never run. Windows starts a service without arguments, and NetSentinel-svc.exe then printed its help
and ended. "install" made a service that nobody starts, and the uninstaller asked for "uninstall",
a command that does not exist. The real thing runs in .github/workflows/branch-windows.yml.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import svc

ROOT = Path(__file__).resolve().parent.parent
_NOT_STARTED_BY_WINDOWS = 1063


class _WindowsError(Exception):
    def __init__(self, winerror: int):
        super().__init__(winerror)
        self.winerror = winerror


@pytest.fixture
def windows(monkeypatch):
    """pywin32 as the installed service sees it. ``answer`` is what Windows says to the service."""
    seen = SimpleNamespace(hosted=[], commands=[], answer=None)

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
