"""The systematic sweep must prove it reached a page before it reports on it.

WHY THIS EXISTS
---------------
_navigate_to() typed into the Ctrl+K palette, slept, and returned True without looking. Every
sweep therefore read "69/69" while the palette was still open on 56-63 of the 69 pages, and the
controls it clicked belonged to the palette and to whatever page was already showing.

Runs in the default suite; skips when pywinauto is missing (dev-only dependency).
"""
import importlib.util
import logging
import sys
from pathlib import Path

import pytest

from tests._fake_palette_desktop import FakePaletteDesktop

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def systematic():
    spec = importlib.util.spec_from_file_location(
        "systematic_test_nav_mod", REPO / "tools" / "systematic_test.py"
    )
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except ImportError:
        pytest.skip("pywinauto/psutil not installed (dev-only dependency)")
    return mod


@pytest.fixture
def make_tester(systematic, monkeypatch, tmp_path):
    def _make(desktop, pages, **cfg):
        desktop.install(monkeypatch, systematic._mt)
        t = object.__new__(systematic.SystematicTester)
        t.cfg = systematic.SystematicConfig(
            connect_only=True, pages=pages, output_dir=str(tmp_path), prevent_sleep=False,
            screenshots=False, **cfg)
        t.log = logging.getLogger("systematic-nav-test")
        t._win, t._proc, t._results = desktop, None, []
        t._stop = systematic.threading.Event()
        t.tested = []
        monkeypatch.setattr(t, "_alive", lambda: True)
        monkeypatch.setattr(t, "_attach", lambda: True)
        monkeypatch.setattr(t, "_dismiss_startup_overlays", lambda: None)
        monkeypatch.setattr(t, "_dismiss_blocking_dialogs", lambda: None)
        monkeypatch.setattr(t, "_focus_heartbeat", lambda: None)
        monkeypatch.setattr(t, "_get_controls", lambda: t.tested.append(desktop.page) or [])
        return t
    return _make


def test_a_page_the_sweep_did_not_reach_is_never_ok(make_tester):
    """The live fault: the main window takes the keyboard back after 4 letters."""
    desk = FakePaletteDesktop(page="Home", pages=["Notifications"], steal_after=4)
    t = make_tester(desk, ["Notifications"])
    res = t._test_page("Notifications")
    assert res.navigated is False
    assert "[NOT REACHED]" in res.summary() and "[OK]" not in res.summary()
    assert "'Noti'" in res.note, "the reason must say what the search box really held"
    assert t.tested == [], "controls of the wrong page were tested under this page's name"
    assert desk.text is None, "the palette was left open for the next page"


def test_a_reached_page_is_ok(make_tester):
    desk = FakePaletteDesktop(page="Home", pages=["Notifications"])
    t = make_tester(desk, ["Notifications"])
    res = t._test_page("Notifications")
    assert res.navigated is True and desk.page == "Notifications"
    assert "[OK]" in res.summary()


def test_a_palette_that_did_not_open_is_tried_once_more(make_tester):
    """run_20261215_203653: one lost Ctrl+K failed the whole post-soak sweep."""
    desk = FakePaletteDesktop(page="Home", pages=["IP Calculator"], drop_opens=1)
    t = make_tester(desk, ["IP Calculator"])
    assert t._test_page("IP Calculator").navigated is True
    assert desk.opens_sent == 2


def test_an_open_dropdown_does_not_cost_the_navigation(systematic, monkeypatch):
    """An open menu or dropdown swallows Ctrl+K: 16 of that run's 48 lost monkey navigations
    came straight after opening one, so the retry needs Esc, not just Ctrl+K again. Drives the
    shared helper: the sweep presses Esc before every page anyway, the random monkey does not."""
    desk = FakePaletteDesktop(page="Home", pages=["IP Calculator"], popup_open=True)
    desk.install(monkeypatch, systematic._mt)
    assert systematic._mt._navigate_via_palette(desk, "IP Calculator") == ""
    assert desk.page == "IP Calculator"


def test_a_palette_that_never_opens_is_still_not_reached(make_tester):
    desk = FakePaletteDesktop(page="Home", pages=["IP Calculator"], drop_opens=99)
    t = make_tester(desk, ["IP Calculator"])
    res = t._test_page("IP Calculator")
    assert res.navigated is False and "did not open" in res.note
    assert desk.opens_sent == 2, "one retry, not a loop"
    assert t.tested == []


def test_one_lost_navigation_does_not_take_the_next_page_with_it(make_tester):
    """Ctrl+K toggles, so a palette left open made the NEXT navigation fail as well."""
    desk = FakePaletteDesktop(page="Home", pages=["Notifications", "Devices"], steal_after=4)
    t = make_tester(desk, ["Notifications", "Devices"])
    assert t._test_page("Notifications").navigated is False
    assert t._test_page("Devices").navigated is True


def test_a_page_already_showing_is_left_and_navigated_to_for_real(make_tester):
    desk = FakePaletteDesktop(page="Home", pages=["Devices"])
    t = make_tester(desk, ["Home"])
    assert t._test_page("Home").navigated is True
    assert desk.visited == ["Dashboard", "Home"]


def test_a_page_already_showing_that_cannot_be_left_is_not_reached(make_tester):
    desk = FakePaletteDesktop(page="Home", ignores_enter=True)
    t = make_tester(desk, ["Home"])
    assert t._test_page("Home").navigated is False


def test_sweep_with_an_unreached_page_fails_and_names_it(make_tester, caplog, tmp_path):
    import json
    desk = FakePaletteDesktop(page="Home", pages=["Notifications", "Devices"], steal_after=4)
    t = make_tester(desk, ["Notifications", "Devices"])
    with caplog.at_level(logging.INFO):
        assert t.run() == 1
    assert "SYSTEMATIC TEST INCOMPLETE" in caplog.text
    assert "SYSTEMATIC TEST PASSED" not in caplog.text
    report = json.loads((tmp_path / "systematic_report.json").read_text(encoding="utf-8"))
    assert report["passed"] is False
    assert report["totals"]["pages_ok"] == 1
    assert report["totals"]["pages_not_reached"] == 1


def test_nav_only_visits_every_page_and_touches_no_control(make_tester, caplog):
    desk = FakePaletteDesktop(page="Home", pages=["Notifications", "Devices"])
    t = make_tester(desk, ["Notifications", "Devices"], nav_only=True)
    with caplog.at_level(logging.INFO):
        assert t.run() == 0
    assert desk.visited == ["Notifications", "Devices"]
    assert t.tested == []


def test_safe_pages_are_registered_pages(systematic):
    """"Overview" and "Active Monitors" outlived their rename: churn could never confirm them."""
    registered = set(systematic._discover_pages(skip_admin=False))
    assert [p for p in systematic._mt._SAFE_PAGES if p not in registered] == []


@pytest.fixture
def evidence(systematic, monkeypatch):
    """Records the screenshots taken and stands in for the live window list."""
    shots = []
    mt = systematic._mt
    monkeypatch.setattr(mt, "_palette_shot_taken", False)
    monkeypatch.setattr(mt, "_harness_log_dir", lambda: "phase_dir")
    monkeypatch.setattr(mt, "_screenshot", lambda label, _log, out: shots.append((label, out)))
    monkeypatch.setattr(mt, "_describe_app_windows", lambda _w: "main window BLOCKED; title='Oops'")
    return shots


def test_a_palette_that_does_not_open_leaves_evidence(make_tester, evidence, caplog):
    """Two sweeps (2026-12-27) lost 46 and 16 pages in a row, and the log could not say whether
    a dialog blocked Ctrl+K or the palette opened without being recognised."""
    desk = FakePaletteDesktop(page="Home", pages=["Notifications", "Devices"], drop_opens=4)
    t = make_tester(desk, ["Notifications", "Devices"])
    with caplog.at_level(logging.WARNING):
        t._test_page("Notifications")
        t._test_page("Devices")
    assert caplog.text.count("main window BLOCKED; title='Oops'") == 4, "every failed attempt"
    assert evidence == [("palette_not_open", "phase_dir")], "one screenshot per failure streak"


def test_a_new_failure_streak_gets_its_own_screenshot(make_tester, evidence):
    desk = FakePaletteDesktop(page="Home", pages=["Notifications", "Devices"], drop_opens=1)
    t = make_tester(desk, ["Notifications", "Devices"])
    assert t._test_page("Notifications").navigated is True      # opened on the retry
    desk.drop_opens = desk.opens_sent + 1
    assert t._test_page("Devices").navigated is True
    assert len(evidence) == 2


def test_failing_evidence_never_costs_the_navigation(make_tester, evidence, systematic, monkeypatch):
    def _boom(*_a):
        raise OSError("window closed while it was read")
    monkeypatch.setattr(systematic._mt, "_describe_app_windows", _boom)
    desk = FakePaletteDesktop(page="Home", pages=["Devices"], drop_opens=1)
    assert make_tester(desk, ["Devices"])._test_page("Devices").navigated is True


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 windows")
def test_another_programs_window_title_is_never_logged(systematic, monkeypatch):
    """These logs are pasted into chats: a browser's title says what the user was reading."""
    import ctypes
    import types
    user32 = ctypes.WinDLL("user32")
    user32.GetShellWindow.restype = ctypes.c_void_p
    shell = user32.GetShellWindow()             # Explorer's desktop: a real, titled window
    if not shell:
        pytest.skip("no desktop shell in this session")
    mt = systematic._mt
    monkeypatch.setattr(mt, "_get_foreground_hwnd", lambda: shell)
    monkeypatch.setattr(mt, "Desktop", lambda **_k: types.SimpleNamespace(windows=lambda **_k: []))
    text = mt._describe_app_windows(types.SimpleNamespace(handle=0x10))
    assert "Program Manager" not in text
    assert "(another program)" in text


# ── A dropdown left open must not cost the rest of the sweep (runs of 2026-12-26/27) ──

def test_pressing_escape_with_a_dropdown_open_keeps_the_shortcuts_alive(make_tester):
    """After Availability History's Host dropdown the sweep pressed Esc by taking the
    foreground first. Ctrl+K was dead from then on: 46 of 69 pages lost, in four sweeps."""
    desk = FakePaletteDesktop(page="Availability History", pages=["Inventory Changes"], popup_open=True)
    t = make_tester(desk, ["Inventory Changes"])
    t._dismiss_any_overlay()
    assert desk.popup_open is False
    assert desk.shortcuts_dead is False
    res = t._test_page("Inventory Changes")
    assert res.navigated is True and res.recovered is False


def test_dead_shortcuts_cost_no_page_and_are_reported(make_tester, caplog, tmp_path):
    import json
    desk = FakePaletteDesktop(page="Home", pages=["Devices", "Notifications"], shortcuts_dead=True)
    t = make_tester(desk, ["Devices", "Notifications"])
    with caplog.at_level(logging.INFO):
        assert t.run() == 0
    assert desk.visited == ["Devices", "Notifications"]
    assert "RECOVERED: Ctrl+K" in caplog.text
    assert "Reached only after reactivating the window: Devices" in caplog.text
    report = json.loads((tmp_path / "systematic_report.json").read_text(encoding="utf-8"))
    assert [p["recovered"] for p in report["pages"]] == [True, False]
    assert report["totals"]["pages_recovered"] == 1


def test_taking_the_foreground_closes_an_open_dropdown_first(systematic, monkeypatch):
    mt, order = systematic._mt, []

    class _User32:
        def __getattr__(self, name):
            return lambda *_a: order.append(name) or 0

    monkeypatch.setattr(mt, "_close_app_popups", lambda _h: order.append("popups closed"))
    monkeypatch.setattr(mt.ctypes, "windll", type("W", (), {"user32": _User32(), "kernel32": _User32()})())
    mt._force_foreground(0x10)
    assert order[0] == "popups closed" and "SetForegroundWindow" in order


def test_escape_is_never_sent_to_another_program(systematic, monkeypatch):
    mt, sent = systematic._mt, []
    monkeypatch.setattr(mt, "_app_popup_open", lambda _h: True)
    monkeypatch.setattr(mt, "_app_has_foreground", lambda _h: False)
    monkeypatch.setattr(mt, "_send_keys", sent.append)
    assert mt._close_app_popups(0x10) is False
    assert sent == []


@pytest.mark.parametrize("tool", ["monkey_test", "monkey_mouse_test", "scan_navigate_test",
                                  "systematic_test", "page_isolation_soak"])
def test_window_keys_never_take_the_foreground_themselves(tool):
    """type_keys() on the main window takes the foreground by default, past the popup check."""
    import ast
    tree = ast.parse((REPO / "tools" / f"{tool}.py").read_text(encoding="utf-8"))
    bad = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "type_keys"):
            continue
        if ast.unparse(node.func.value).split(".")[-1] not in ("win", "_win"):
            continue                         # a control, not the window
        if not any(k.arg == "set_foreground" and getattr(k.value, "value", None) is False
                   for k in node.keywords):
            bad.append(node.lineno)
    assert not bad, f"tools/{tool}.py lines {bad}: use _type_to_main(win, keys)"
