"""Tests for modules/single_instance.py (RULE-WIN16).

The Windows-only behavioral tests exercise the real, unmocked CreateMutexW
syscall (RULE-WIN11: at least one test must hit the real path) — a named
mutex is one of the most basic Win32 primitives and is safe to acquire twice
from the same test process to observe the ERROR_ALREADY_EXISTS round-trip.
"""

import ctypes
import os
import subprocess
import sys
from pathlib import Path

import pytest

from modules.single_instance import (
    ERROR_ACCESS_DENIED,
    acquire_instance_mutex,
    server_name,
)

ROOT = Path(__file__).resolve().parent.parent


def test_import():
    from modules import single_instance  # noqa: F401


@pytest.mark.skipif(sys.platform == "win32", reason="a lock on a file, for Linux and macOS")
class TestLinuxAndMac:
    """There was no guard at all: whoever opened NetSentinel from the menu while it ran in the tray got a second one,
    with the same database and every alert twice (seen in a container, 2026-12-29)."""

    @pytest.fixture(autouse=True)
    def folder(self, monkeypatch, tmp_path):
        monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
        return tmp_path

    def test_the_second_one_is_told(self):
        first, handle = acquire_instance_mutex("NetSentinel_pytest")
        assert first and handle
        assert acquire_instance_mutex("NetSentinel_pytest") == (False, None)
        handle.close()
        assert acquire_instance_mutex("NetSentinel_pytest")[0], "the next one after it is the first again"

    def test_a_killed_one_leaves_nothing_behind(self, folder):
        holder = subprocess.Popen([sys.executable, "-c", (
            "import sys, time; sys.path.insert(0, sys.argv[1]); import modules.app_paths as p; from pathlib import Path\n"
            "p.get_app_data_dir = lambda: Path(sys.argv[2])\n"
            "from modules.single_instance import acquire_instance_mutex as a\n"
            "got = a('NetSentinel_pytest'); print(got[0], flush=True); time.sleep(60)"), str(ROOT), str(folder)],
            stdout=subprocess.PIPE, text=True)
        assert holder.stdout.readline() == "True\n"
        assert not acquire_instance_mutex("NetSentinel_pytest")[0]
        holder.kill()
        holder.wait(5)
        assert acquire_instance_mutex("NetSentinel_pytest")[0]

    def test_a_folder_that_cannot_be_written_does_not_keep_the_app_closed(self, monkeypatch):
        monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: Path("/proc/nowhere"))
        assert acquire_instance_mutex("NetSentinel_pytest") == (True, None)

    def test_each_account_has_its_own_door(self, monkeypatch):
        """/tmp is everybody's: the second account could neither open nor remove the first one's."""
        mine = server_name("NetSentinel")
        monkeypatch.setattr(os, "getuid", lambda: 4711)
        assert server_name("NetSentinel") != mine and "4711" in server_name("NetSentinel")


def test_windows_keeps_the_name_that_older_versions_listen_on(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert server_name("NetSentinel_SingleInstance_v1") == "NetSentinel_SingleInstance_v1"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only mutex API")
def test_second_acquire_in_same_process_reports_not_first():
    name = "NetSentinel_SingleInstance_pytest_real"
    is_first_1, h1 = acquire_instance_mutex(name)
    is_first_2, h2 = acquire_instance_mutex(name)
    try:
        assert is_first_1 is True
        assert is_first_2 is False
        assert h1 and h2
    finally:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        if h1:
            k32.CloseHandle(h1)
        if h2:
            k32.CloseHandle(h2)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only mutex API")
def test_global_namespace_access_denied_falls_back_to_local(monkeypatch):
    calls = []

    def _fake_create_mutex_w(_sec, _initial, name):
        calls.append(name)
        if name.startswith("Global\\"):
            ctypes.set_last_error(ERROR_ACCESS_DENIED)
            return 0
        ctypes.set_last_error(0)
        return 12345  # fake non-null handle

    class _FakeKernel32:
        pass

    fake = _FakeKernel32()
    fake.CreateMutexW = _fake_create_mutex_w  # plain function -> attr-assignable
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: fake)

    is_first, handle = acquire_instance_mutex("NetSentinel_pytest_fallback")

    assert is_first is True
    assert handle == 12345
    assert calls == [
        "Global\\NetSentinel_pytest_fallback",
        "NetSentinel_pytest_fallback",
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only mutex API")
def test_creation_failure_treated_as_unknown_not_first(monkeypatch):
    def _fake_create_mutex_w(_sec, _initial, _name):
        ctypes.set_last_error(0)
        return 0  # every attempt fails to create a handle

    class _FakeKernel32:
        pass

    fake = _FakeKernel32()
    fake.CreateMutexW = _fake_create_mutex_w
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: fake)

    is_first, handle = acquire_instance_mutex("NetSentinel_pytest_nohandle")

    # Ambiguous outcome: no crash, caller falls back to the QLocalServer
    # probe/listen path rather than skipping the guard outright.
    assert is_first is True
    assert handle is None
