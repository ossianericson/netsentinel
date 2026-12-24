"""The header status badge follows the newest What's Wrong? result.

Live gap (2026-12-09 screenshot): the header read "✓ All clear" while What's
Wrong? on the same screen said "Diagnosis — HIGH: Connections are being cut
beyond your router". _update_overall_verdict() only read the scans and the
Health Check worker; the What's Wrong? result — already saved to
QSettings "diagnosis/history" by _save_diag_history() — never reached it.

Rule under test: the newest saved diagnosis raises the badge while it is fresh
(DIAG_BADGE_MAX_AGE_S, or until a newer run replaces it), never when it was
taken inside a settle window, and never lowers a level a scan already raised.
"""
from __future__ import annotations

import json
import time

import pytest

from modules.internet_state import InternetState

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QSettings  # noqa: E402

_KEY = "diagnosis/history"


@pytest.fixture
def history():
    """Write diagnosis/history for one test and restore it afterwards — the
    (organisation, application) QSettings file is shared across the session."""
    qs = QSettings("NetSentinel", "NetSentinel")
    saved = qs.value(_KEY)

    def _set(*entries):
        qs.setValue(_KEY, json.dumps(list(entries)))

    yield _set
    if saved is None:
        qs.remove(_KEY)
    else:
        qs.setValue(_KEY, saved)


def _entry(severity, age_s=60.0, settling=False):
    return {"ts": time.time() - age_s, "settling": settling, "severity": severity,
            "summary": "Connections are being cut beyond your router.", "findings": []}


class _Verdict:
    def update(self, text, level):
        self.text, self.level = text, level


@pytest.fixture
def header(qt_app):
    from PyQt6.QtWidgets import QApplication, QLabel
    from ui.monitor_state import _MonitorStateMixin

    class _Header(_MonitorStateMixin):
        def __init__(self):
            self._m1_result = None
            self._m2_result = self._m3_result = self._m4_result = self._m5_result = None
            self._diag_result = None
            self._internet = InternetState()
            self._last_scan_time = time.time()   # a scan has run: clean means "All clear"
            self._verdict = _Verdict()
            self._verdict_badge = QLabel()

    h = _Header()
    yield h
    h._verdict_badge.deleteLater()
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def test_latest_diagnosis_returns_fresh_entry_only(history):
    from ui.pages.diagnosis_page import DIAG_BADGE_MAX_AGE_S, latest_diagnosis
    history()
    assert latest_diagnosis() is None
    history(_entry("HIGH"))
    assert latest_diagnosis()["severity"] == "HIGH"
    history(_entry("HIGH", age_s=DIAG_BADGE_MAX_AGE_S + 60))
    assert latest_diagnosis() is None
    history(_entry("HIGH", settling=True))
    assert latest_diagnosis() is None


def test_fresh_high_diagnosis_turns_the_badge_red(history, header):
    from ui.nav.labels import NavLabel as L
    history(_entry("HIGH"))
    header._update_overall_verdict()
    assert header._verdict.level == "HIGH"
    assert "Action required" in header._verdict_badge.text()
    assert header._verdict_cause_page == L.WHATS_WRONG
    assert "beyond your router" in header._verdict.text


def test_critical_maps_to_high_and_medium_to_needs_attention(history, header):
    history(_entry("CRITICAL"))
    header._update_overall_verdict()
    assert header._verdict.level == "HIGH"
    history(_entry("MEDIUM"))
    header._update_overall_verdict()
    assert header._verdict.level == "MEDIUM"
    assert "Needs attention" in header._verdict_badge.text()


def test_stale_settling_or_superseded_results_leave_the_badge_alone(history, header):
    from ui.pages.diagnosis_page import DIAG_BADGE_MAX_AGE_S
    for entries in ([_entry("HIGH", age_s=DIAG_BADGE_MAX_AGE_S + 60)],
                    [_entry("HIGH", settling=True)],
                    [_entry("INFO"), _entry("HIGH", age_s=120)]):   # newest run was clean
        history(*entries)
        header._update_overall_verdict()
        assert header._verdict.level == "CLEAN", entries
        assert "All clear" in header._verdict_badge.text()


def test_diagnosis_never_lowers_a_scan_finding(history, header):
    from ui.nav.labels import NavLabel as L
    header._m1_result = {"plain_verdict": "1 high-risk device", "high_risk_count": 1}
    history(_entry("MEDIUM"))
    header._update_overall_verdict()
    assert header._verdict.level == "HIGH"
    assert header._verdict_cause_page == L.DEVICES
