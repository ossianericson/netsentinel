"""The scan churn and the harness start-up must not fail without saying so.

WHY THIS EXISTS
---------------
2026-12-27: 95 of 113 churn attempts ended in "button_not_found" because v2.8.0 had renamed six
buttons, and the phase still read exit 0. In the same run the opening sweep ended after 1 s with
no reason in any log.

Runs in the default suite; skips when pywinauto is missing (dev-only dependency).
"""
import ast
import importlib.util
import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
_LOG = logging.getLogger("scan-labels-test")


@pytest.fixture(scope="module")
def churn():
    spec = importlib.util.spec_from_file_location(
        "scan_navigate_labels_mod", REPO / "tools" / "scan_navigate_test.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod   # dataclasses look their module up here
    try:
        spec.loader.exec_module(mod)
    except (ImportError, SystemExit):
        pytest.skip("pywinauto/psutil not installed (dev-only dependency)")
    finally:
        sys.modules.pop(spec.name, None)
    return mod


@pytest.fixture
def tester(churn, tmp_path):
    return churn.ScanNavigateTester(churn.ScanNavConfig(seed=1, output_dir=str(tmp_path)))


def test_every_scan_button_label_is_in_the_ui():
    tree = ast.parse((REPO / "tools" / "scan_navigate_test.py").read_text(encoding="utf-8"))
    targets = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                   and getattr(n.targets[0], "id", "") == "_SCAN_TARGETS")
    texts = set()
    for path in (REPO / "ui").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                texts.add(node.value)
    gone = [(t["page"], b) for t in targets for b in t["buttons"] if b not in texts]
    assert not gone, f"No such button text in ui/: {gone}"


class _Button:
    element_info = SimpleNamespace(control_type="Button", automation_id="")

    def __init__(self, text):
        self.text, self.clicks = text, 0

    def window_text(self):
        return self.text

    def is_visible(self):
        return True

    is_enabled = is_visible

    def click_input(self):
        self.clicks += 1


def test_a_button_that_appears_late_is_clicked(churn, monkeypatch):
    monkeypatch.setattr(churn.time, "sleep", lambda _s: None)
    btn, reads = _Button("Update Feeds"), []
    win = SimpleNamespace(descendants=lambda: reads.append(1) or ([btn] if len(reads) > 2 else []))
    assert churn._find_and_click_button(win, ["Update Feeds"], _LOG) == "Update Feeds"
    assert btn.clicks == 1


def test_a_miss_names_the_buttons_that_were_there(churn, caplog):
    win = SimpleNamespace(descendants=lambda: [_Button("SYN Scan")])
    assert churn._find_and_click_button(win, ["Old name"], _LOG, wait_s=0) is None
    assert "SYN Scan" in caplog.text


class _Edit(_Button):
    element_info = SimpleNamespace(control_type="Edit", automation_id="")

    def set_edit_text(self, text):
        self.text = text


def test_a_field_that_appears_late_is_filled(churn, monkeypatch):
    monkeypatch.setattr(churn.time, "sleep", lambda _s: None)
    edit, reads = _Edit(""), []
    win = SimpleNamespace(descendants=lambda: reads.append(1) or ([edit] if len(reads) > 2 else []))
    assert churn._fill_edit_field(win, "192.0.2.1", _LOG) is True
    assert edit.text == "192.0.2.1"


def test_a_scan_without_its_address_does_not_count_as_started(churn, tester, monkeypatch):
    monkeypatch.setattr(churn, "_SCAN_TARGETS",
                        [{"page": "Port Scan (UDP)", "buttons": ["UDP Scan"], "prefill": "x"}])
    monkeypatch.setattr(churn, "_navigate_to_page", lambda *a: True)
    monkeypatch.setattr(churn, "_fill_edit_field", lambda *a: False)
    clicked = []
    monkeypatch.setattr(churn, "_find_and_click_button", lambda *a: clicked.append(a))
    assert tester._do_scan_navigate(1).action == "field_not_filled"
    assert clicked == [] and tester.scans_never_started() == ["Port Scan (UDP)"]


@pytest.mark.parametrize("app_rc, started, expected", [(0, {}, 3), (0, {"Home": 1}, 0), (1, {}, 1)])
def test_a_scan_that_never_started_fails_the_phase(churn, tester, tmp_path, monkeypatch,
                                                   app_rc, started, expected):
    summary = tmp_path / "monkey_summary.json"
    summary.write_text('{"crashes": 0}', encoding="utf-8")
    monkeypatch.setattr(churn._mt.MonkeyTester, "run", lambda self: app_rc)
    tester._tried, tester._started = {"Home": 2}, started
    assert tester.run() == expected
    assert json.loads(summary.read_text(encoding="utf-8")) == {
        "crashes": 0, "scans_never_started": [] if started else ["Home"]}


class _Dying:
    def __init__(self, exc=None, code=None):
        self.pid, self.exc, self.code = 4242, exc, code

    def wait(self, timeout=None):
        if self.exc:
            raise self.exc
        return self.code


def test_access_denied_while_a_process_ends_does_not_end_the_run(churn, monkeypatch):
    mt = churn._mt
    denied = _Dying(mt.psutil.AccessDenied(4242))
    left = [True, True, False]
    monkeypatch.setattr(mt.psutil, "pid_exists", lambda _p: left.pop(0) if left else False)
    assert mt._wait_gone([denied, _Dying(code=15)], 5)[1] == []
    monkeypatch.setattr(mt.psutil, "pid_exists", lambda _p: True)
    assert mt._wait_gone([denied], 0) == ([], [denied])
    stuck = _Dying(mt.psutil.TimeoutExpired(1))
    assert mt._wait_gone([stuck], 0) == ([], [stuck])


def test_an_error_that_ends_the_harness_is_in_the_phase_log(churn, tester, tmp_path, monkeypatch):
    def _boom():
        raise RuntimeError("no window station")
    monkeypatch.setattr(tester, "run", _boom)
    assert tester.run_logged() == 1
    text = "".join(p.read_text(encoding="utf-8") for p in tmp_path.glob("*.log"))
    assert "\nTraceback (most recent call last):" in text and "no window station" in text


@pytest.mark.parametrize("tool", ["monkey_test", "monkey_mouse_test", "scan_navigate_test",
                                  "systematic_test"])
def test_every_launcher_uses_run_logged(tool):
    src = (REPO / "tools" / f"{tool}.py").read_text(encoding="utf-8")
    assert "(cfg).run_logged())" in src and "(cfg).run())" not in src


def test_the_churn_has_its_own_memory_limit(churn):
    """A healthy scanning run peaks near 900 MB; at 800 the warning meant nothing."""
    assert churn._build_parser().parse_args(["--source"]).mem_limit == 1100
