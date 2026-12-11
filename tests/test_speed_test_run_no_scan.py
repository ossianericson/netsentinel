"""
Run Speed Test runs a speed test, and only a speed test.

The Speed Test page's Run button also emitted ``scan_requested``, which app.py wires to
``_start_full_scan`` for every page's "Run Scan" empty-state CTA (RULE-UX5) — so every
speed test also started a full network scan, competing with the test for the line. The
command palette's "Run Speed Test" emitted only ``scan_requested``, so it started a scan
and no speed test at all.
"""
from __future__ import annotations

import pytest

from ui.pages.speed_test_page import SpeedTestPage


def _pump():
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


@pytest.fixture
def page(monkeypatch, tmp_path):
    from modules.metric_store import MetricStore
    store = MetricStore(db_path=tmp_path / "speed.db")
    monkeypatch.setattr(SpeedTestPage, "_fetch_servers", lambda self: None)
    # On the class, before construction: the Run button connects the bound method in
    # __init__, and a real _run_test starts a real speed test in a QThread.
    runs = []
    monkeypatch.setattr(SpeedTestPage, "_run_test", lambda self: runs.append(True))
    p = SpeedTestPage(store=store)
    p._runs = runs
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted by Qt
    _pump()
    store.close()


def test_run_button_starts_a_speed_test_and_no_network_scan(page):
    scans = []
    page.scan_requested.connect(lambda: scans.append(True))
    page._btn_run.click()
    assert page._runs == [True]
    assert scans == [], "Run Speed Test must not start a full network scan"


class _FakeSpeedPage:
    def __init__(self):
        self.starts = 0
        self.scan_emits = 0
        page = self

        class _Sig:
            def emit(self):
                page.scan_emits += 1
        self.scan_requested = _Sig()

    def start_test(self):
        self.starts += 1


class _PaletteHost:
    def __init__(self):
        self._speed_test_page = _FakeSpeedPage()
        self.navigated = []

    def _nav_rail_go_to(self, label):
        self.navigated.append(label)


@pytest.mark.parametrize("action", ["Run Speed Test", "Start Speed Test"])
def test_palette_run_speed_test_starts_the_test_not_a_scan(action):
    from ui.nav.builder import _NavBuilderMixin
    from ui.nav.labels import NavLabel as L

    host = _PaletteHost()
    _NavBuilderMixin._on_palette_action(host, action)

    assert host.navigated == [L.SPEED_TEST]
    assert host._speed_test_page.starts == 1
    assert host._speed_test_page.scan_emits == 0
