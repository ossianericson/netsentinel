"""
Network Grade, Download Speed — graded from a Speed Test, and its buttons run one.

Product-surface audit step 3a. The grade's Download Speed used to come from the Health
Check's 2 MB single-stream probe, which reads ~60 Mbps on a ~490 Mbps line. It now comes
only from the newest successful Speed Test of the last 7 days. "Fix this →" on a failing
Download row, and "Run Speed Test" in the Not-measured box, run a Speed Test in place
(without leaving the page) and show its state: Running Speed Test… / Done — grade
again / Speed Test failed. RULE-T7: driven through the real grade table.
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtWidgets import QApplication, QWidget
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.metric_store_schema import SpeedTestPoint
from ui.tabs_analysis import _AnalysisTabsMixin


class _FakeSpeedPage(QObject):
    test_completed = pyqtSignal(object)
    test_failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = 0

    def start_test(self):
        self.starts += 1


def _speed_point(mbps, age_s=3600.0):
    return SpeedTestPoint(ts=int(time.time() - age_s), download_mbps=mbps, upload_mbps=50.0,
                          ping_ms=12.0, server_name="Telenor AB", server_city="Stockholm",
                          server_country="Sweden")


class _Host(QWidget, _AnalysisTabsMixin):
    """The real grade tab; Dashboard collaborators outside it are mocks."""

    def __init__(self, history):
        super().__init__()
        self.navigated, self.diag_starts = [], 0
        self._diag_worker = None
        self._tab = self._build_benchmark_tab()
        self._tab.setParent(self)
        self._logger_worker = None
        # The Health Check's 2 MB probe — must never be what Download is graded on.
        self._diag_result = SimpleNamespace(download_mbps=600.0, ping_results=[], dns_results=[])
        # One rated device, so the grade has something measured and lists what it lacks.
        self._risk_assessments = [SimpleNamespace(severity="INFO", insufficient_data=False)]
        self._m2_result = self._m3_result = None
        self._alert_engine = None
        self._store = MagicMock()
        self._store.query_last_grade.return_value = None
        self._store.query_previous_grade.return_value = None
        self._store.query_speed_test_history.return_value = history
        self._speed_test_page = _FakeSpeedPage(self)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        mock = MagicMock(name=name)
        object.__setattr__(self, name, mock)
        return mock

    def _nav_rail_go_to(self, label):
        self.navigated.append(label)

    def _start_diagnostics(self):
        self.diag_starts += 1

    def download_row(self):
        t = self._bm_table
        return next((r for r in range(t.rowCount()) if t.item(r, 0).text() == "Download Speed"),
                    None)

    def download_button(self):
        return self._bm_table.cellWidget(self.download_row(), 5)


def _pump():
    for _ in range(3):
        QApplication.instance().processEvents()


def _make(history):
    h = _Host(history)
    h._run_benchmark()
    return h


@pytest.fixture
def host():
    h = _make([_speed_point(8.2)])      # a 8.2 Mbps Speed Test grades Download "F"
    yield h
    h.deleteLater()
    _pump()


@pytest.fixture
def untested():
    h = _make([])
    yield h
    h.deleteLater()
    _pump()


def test_download_is_graded_from_the_speed_test_not_the_probe(host):
    t = host._bm_table
    assert t.item(host.download_row(), 2).text() == "8.2 Mbps"


def test_without_a_recent_speed_test_download_is_not_measured(untested):
    assert untested.download_row() is None, "the 600 Mbps probe must not grade Download"
    assert untested._bm_missing_box._speed_btn is not None


def test_download_fix_runs_a_speed_test_in_place(host):
    btn = host.download_button()
    assert btn is not None and btn.text().startswith("Fix this")

    btn.click()

    assert host.navigated == []
    assert host._speed_test_page.starts == 1
    assert host.diag_starts == 0, "the Health Check does not measure the line's speed"
    assert btn.text() == "Running Speed Test…" and not btn.isEnabled()


def test_when_the_speed_test_is_done_the_button_grades_again(host, monkeypatch):
    btn = host.download_button()
    btn.click()

    host._speed_test_page.test_completed.emit(object())
    _pump()

    assert btn.text() == "Done — grade again" and btn.isEnabled()
    host._speed_test_page.test_failed.emit("late")    # one-shot: a later run is not this one
    _pump()
    assert btn.text() == "Done — grade again"
    regraded = []
    monkeypatch.setattr(host, "_run_benchmark", lambda: regraded.append(True))
    btn.click()
    assert regraded == [True]
    assert host._speed_test_page.starts == 1, "grading again must not start another test"


def test_a_failed_speed_test_says_so_on_the_button(host):
    btn = host.download_button()
    btn.click()

    host._speed_test_page.test_failed.emit("server stopped responding")
    _pump()

    from ui import worker_error_catalogue as WE
    assert btn.text() == "Speed Test failed" and btn.isEnabled()
    # RULE-A2: what failed, why, what next — the translated catalogue entry.
    assert WE.SPEED_TEST.what in btn.toolTip()


def test_not_measured_box_runs_a_speed_test(untested):
    box = untested._bm_missing_box
    box._speed_btn.click()

    assert untested._speed_test_page.starts == 1
    assert box._speed_btn.text() == "Running Speed Test…"

    untested._speed_test_page.test_completed.emit(object())
    _pump()

    assert box._speed_btn.isEnabled()
    assert box.status_label.text() == "Speed Test done — grade again to include it."


def test_not_measured_box_shows_a_failed_speed_test(untested):
    box = untested._bm_missing_box
    box._speed_btn.click()

    untested._speed_test_page.test_failed.emit("server stopped responding")
    _pump()

    from ui import worker_error_catalogue as WE
    assert box._speed_btn.isEnabled()
    assert WE.SPEED_TEST.what in box.status_label.text()


# ── 3b: Download is scored against the plan or the user's usual speed ────────

_DAY = 86400.0
# The owner's seven tests before the 2026-12-05 214.6 Mbps result (median 486.3).
_PRIOR = [409.3, 488.17, 168.55, 192.56, 495.09, 490.73, 486.3]


def _owner_history():
    return [_speed_point(214.56)] + [_speed_point(mbps, age_s=(20 + i) * _DAY)
                                     for i, mbps in enumerate(_PRIOR)]


def _download_cells(h):
    t, row = h._bm_table, h.download_row()
    return t.item(row, 3).text(), t.item(row, 4).text()


def test_download_verdict_names_the_usual_speed_it_was_compared_with():
    h = _make(_owner_history())
    try:
        ideal, verdict = _download_cells(h)
        assert verdict == "215 Mbps — 44 % of your usual 486 Mbps (median of last 7 tests)"
        assert ideal == "≥ 80 % of usual"
        # 90 days of history were read for the baseline, not just the 7-day evidence window.
        hours = [c.kwargs.get("hours") for c in h._store.query_speed_test_history.call_args_list]
        assert 90 * 24.0 in hours
    finally:
        h.deleteLater()
        _pump()


def test_download_verdict_names_the_plan_when_one_is_set():
    from PyQt6.QtCore import QSettings
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.setValue("traffic/plan_speed_mbps", 500.0)
    h = None
    try:
        h = _make(_owner_history())
        assert _download_cells(h)[1] == "215 Mbps — 43 % of your 500 Mbps plan"
    finally:
        qs.remove("traffic/plan_speed_mbps")
        if h is not None:
            h.deleteLater()
        _pump()


def test_one_speed_test_is_graded_on_fixed_bands_and_says_there_is_no_baseline():
    h = _make([_speed_point(214.56)])
    try:
        assert _download_cells(h)[1].endswith("No baseline yet — run 3 Speed Tests, or set your "
                                              "plan speed in Settings → Internet plan.")
    finally:
        h.deleteLater()
        _pump()
