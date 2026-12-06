"""The systematic sweep pays for the full UIA dialog scan only when a window appeared.

WHY THIS EXISTS
---------------
The pre-run sweep took 53 min (2026-12-05/06) against a 5 min plan. Measured from
systematic.log: ~1,940 control actions x 1.4 s, with no outliers. Of that 1.4 s,
0.55 s is fixed sleep (Esc settle + --pause) and ~0.83 s is ONE call made after
every control: MonkeyTester._dismiss_blocking_dialogs() starts with
Desktop(backend="uia").windows(), timed at 0.83 s median even with 3 top-level
windows on the desktop. A native EnumWindows snapshot costs ~0.1 ms.

A dialog the click opened is a new top-level window, so the full scan only needs
to run when the set of visible top-level windows grew since the last full scan.
Coverage is unchanged: every control is still clicked, and every new window still
gets the full scan (file pickers, modals, the Windows shutdown prompt).

Plain import with a skip when pywinauto is missing, so these run in the default
suite like tests/test_monkey_chrome_coverage.py.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def systematic():
    spec = importlib.util.spec_from_file_location(
        "systematic_test_mod", REPO / "tools" / "systematic_test.py"
    )
    mod = importlib.util.module_from_spec(spec)
    argv = sys.argv
    sys.argv = ["systematic_test.py"]
    try:
        spec.loader.exec_module(mod)
    except ImportError:
        pytest.skip("pywinauto/psutil not installed (dev-only dependency)")
    except SystemExit:
        pass  # argparse ran; module object is still populated
    finally:
        sys.argv = argv
    return mod


@pytest.fixture
def tester(systematic, monkeypatch):
    """A SystematicTester with no app; the desktop is a list of snapshots."""
    t = object.__new__(systematic.SystematicTester)
    t._dialog_baseline = None
    t.full_scans = 0
    snapshots = []

    def _snap():
        return snapshots[0] if len(snapshots) == 1 else snapshots.pop(0)

    def _full_scan(self):
        self.full_scans += 1

    monkeypatch.setattr(systematic, "_visible_top_level_windows", _snap)
    monkeypatch.setattr(systematic._mt.MonkeyTester, "_dismiss_blocking_dialogs", _full_scan)
    t.snapshots = snapshots
    return t


def _set_desktop(t, *sets):
    t.snapshots[:] = [frozenset(s) for s in sets]


def test_first_call_always_runs_the_full_scan(tester):
    _set_desktop(tester, {1, 2, 3})
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 1


def test_unchanged_desktop_skips_the_full_scan(tester):
    _set_desktop(tester, {1, 2, 3})
    tester._dismiss_blocking_dialogs()
    tester._dismiss_blocking_dialogs()
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 1


def test_a_window_closing_does_not_trigger_a_scan(tester):
    _set_desktop(tester, {1, 2, 3})
    tester._dismiss_blocking_dialogs()
    _set_desktop(tester, {1, 2})
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 1


def test_a_new_window_triggers_the_full_scan(tester):
    """The click opened a dialog: it is a new top-level window."""
    _set_desktop(tester, {1, 2, 3})
    tester._dismiss_blocking_dialogs()
    _set_desktop(tester, {1, 2, 3, 99})
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 2


def test_a_window_the_scan_left_open_does_not_rescan_every_control(tester):
    """The baseline is taken AFTER the full scan, so a window the scan chose not
    to close (an editor, the app's own palette) is not re-scanned forever."""
    _set_desktop(tester, {1, 2, 3})
    tester._dismiss_blocking_dialogs()          # baseline {1,2,3}
    _set_desktop(tester, {1, 2, 3, 50}, {1, 2, 3, 50})
    tester._dismiss_blocking_dialogs()          # 50 is new -> scan, baseline {1,2,3,50}
    tester._dismiss_blocking_dialogs()          # unchanged -> skip
    assert tester.full_scans == 2


def test_a_dialog_the_scan_closed_is_scanned_again_when_it_reappears(tester):
    _set_desktop(tester, {1, 2}, {1, 2})
    tester._dismiss_blocking_dialogs()          # baseline {1,2}
    _set_desktop(tester, {1, 2, 7}, {1, 2})     # dialog 7 open; the scan closes it
    tester._dismiss_blocking_dialogs()
    _set_desktop(tester, {1, 2, 7}, {1, 2})     # same dialog shown again
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 3


def test_snapshot_failure_falls_back_to_the_full_scan(tester, systematic, monkeypatch):
    def _boom():
        raise OSError("EnumWindows failed")

    monkeypatch.setattr(systematic, "_visible_top_level_windows", _boom)
    tester._dismiss_blocking_dialogs()
    tester._dismiss_blocking_dialogs()
    assert tester.full_scans == 2


def test_real_snapshot_returns_the_visible_top_level_windows(systematic):
    """Unmocked native path (RULE-WIN11 corollary): EnumWindows must answer."""
    if sys.platform != "win32":
        pytest.skip("Windows-only API")
    wins = systematic._visible_top_level_windows()
    assert isinstance(wins, frozenset)
    assert wins, "a Windows desktop always has at least one visible top-level window"
    assert all(isinstance(h, int) and h > 0 for h in wins)
