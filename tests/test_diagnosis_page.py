"""Tests for DiagnosisPage and DiagnosisWorker (Sprint H5)."""

from __future__ import annotations

from dataclasses import dataclass
import pytest

try:
    from PyQt6.QtWidgets import QApplication, QPushButton, QLabel
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


# ---------------------------------------------------------------------------
# DiagnosisWorker — focused_on parameter
# ---------------------------------------------------------------------------

def test_diagnosis_worker_import():
    from workers.diagnosis_worker import DiagnosisWorker
    assert DiagnosisWorker is not None


def test_diagnosis_worker_focused_on_accepted():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker(focused_on="DNS Resolution Failure")
    assert w._focused_on == "DNS Resolution Failure"
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # already destroyed — safe to skip
    app = QApplication.instance()
    if app:
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        except Exception:
            pass  # non-fatal — best-effort cleanup
        for _ in range(3):
            app.processEvents()


def test_diagnosis_worker_focused_on_none_by_default():
    from workers.diagnosis_worker import DiagnosisWorker
    w = DiagnosisWorker()
    assert w._focused_on is None
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # already destroyed — safe to skip
    app = QApplication.instance()
    if app:
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        except Exception:
            pass  # non-fatal — best-effort cleanup
        for _ in range(3):
            app.processEvents()


def test_diagnosis_worker_focused_step_categories():
    from workers.diagnosis_worker import (
        _DIAG_STEP_CATEGORIES,
        _STORM_STEP_CATEGORIES,
        _STP_STEP_CATEGORIES,
    )
    assert "DNS Resolution Failure" in _DIAG_STEP_CATEGORIES
    assert "Broadcast Storm" in _STORM_STEP_CATEGORIES
    assert "Rogue Network Bridge" in _STP_STEP_CATEGORIES


# ---------------------------------------------------------------------------
# DiagnosisPage — verify_step rendering
# ---------------------------------------------------------------------------

@dataclass
class _MockFinding:
    severity: str = "HIGH"
    headline: str = "Test Finding"
    remediation: str = "Restart your router."
    category: str = "Local Network / Router Unreachable"
    detail: str = ""
    verify_step: str = "After restarting, run What is Wrong again to confirm."


@pytest.fixture
def diag_page(qt_app):
    from ui.pages.diagnosis_page import DiagnosisPage
    page = DiagnosisPage()
    yield page
    try:
        page.deleteLater()
    except RuntimeError:
        pass  # already destroyed — safe to skip
    app = QApplication.instance()
    if app:
        try:
            from PyQt6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        except Exception:
            pass  # non-fatal — best-effort cleanup
        for _ in range(3):
            app.processEvents()


def test_diagnosis_page_imports():
    from ui.pages.diagnosis_page import DiagnosisPage
    assert DiagnosisPage is not None


def test_make_finding_card_with_verify_step(diag_page):
    finding = _MockFinding()
    card = diag_page._make_finding_card(finding, hero=False)
    btn_texts = [w.text() for w in card.findChildren(QPushButton)]
    assert any("Verify" in t for t in btn_texts), (
        f"Expected a Verify button; found: {btn_texts}"
    )


def test_make_finding_card_verify_step_text_shown(diag_page):
    finding = _MockFinding(verify_step="After fixing: check the log.")
    card = diag_page._make_finding_card(finding, hero=False)
    label_texts = [w.text() for w in card.findChildren(QLabel)]
    assert any("After fixing" in t for t in label_texts), (
        f"Expected verify_step text; found: {label_texts}"
    )


def test_make_finding_card_no_verify_step_no_button(diag_page):
    finding = _MockFinding(verify_step="")
    card = diag_page._make_finding_card(finding, hero=False)
    btn_texts = [w.text() for w in card.findChildren(QPushButton)]
    assert not any("Verify" in t for t in btn_texts), (
        f"Unexpected Verify button when verify_step empty; found: {btn_texts}"
    )


def test_verify_workers_list_initialised(diag_page):
    assert hasattr(diag_page, "_verify_workers")
    assert diag_page._verify_workers == []


def test_copy_forum_markdown_populates_clipboard(diag_page):
    from modules.root_cause_correlator import CorrelationResult, CorrelatedFinding
    result = CorrelationResult(
        findings=[CorrelatedFinding(
            source="Network Diagnostics", category="DNS Resolution Failure",
            severity="HIGH", headline="DNS is slow", detail="",
            remediation="Restart the router.",
        )],
        global_severity="HIGH", plain_summary="DNS is slow.",
        metrics={"ping_ms": 22.5, "dns_ms": 30.0},
    )
    diag_page._last_result = result
    diag_page._symptom = "slow"
    diag_page._copy_forum_markdown()
    clip = QApplication.clipboard().text()
    assert "NetSentinel" in clip
    assert "DNS is slow" in clip


def test_copy_forum_markdown_noop_without_result(diag_page):
    diag_page._last_result = None
    diag_page._copy_forum_markdown()  # must not raise


# ---------------------------------------------------------------------------
# Feature 3a — inline "Share this result" card
# ---------------------------------------------------------------------------

def _corr_result():
    from modules.root_cause_correlator import CorrelationResult, CorrelatedFinding
    return CorrelationResult(
        findings=[CorrelatedFinding(
            source="Network Diagnostics", category="DNS Resolution Failure",
            severity="HIGH", headline="DNS is slow at 192.168.1.50", detail="",
            remediation="Restart the router.",
        )],
        global_severity="HIGH", plain_summary="DNS is slow.",
        metrics={"ping_ms": 22.5, "dns_ms": 30.0},
    )


def test_share_card_hidden_by_default(diag_page):
    assert diag_page._share_card.isHidden()


def test_share_card_shown_after_result(diag_page):
    diag_page._symptom = "slow"
    diag_page._show_result(_corr_result())
    assert not diag_page._share_card.isHidden()


def test_copy_share_markdown_populates_clipboard(diag_page):
    diag_page._last_result = _corr_result()
    diag_page._symptom = "slow"
    diag_page._copy_share_markdown()
    clip = QApplication.clipboard().text()
    assert "NetSentinel" in clip
    # sanitized — no raw private IP leaks into the shareable text
    assert "192.168.1.50" not in clip


def test_copy_share_image_sets_pixmap(diag_page):
    diag_page._last_result = _corr_result()
    diag_page._symptom = "slow"
    QApplication.clipboard().clear()
    diag_page._copy_share_image()  # must not raise
    assert not QApplication.clipboard().pixmap().isNull()


def test_connection_watch_finding_renders_as_hero_card(diag_page):
    """RULE-T7: a real watch result renders its plain-English finding on the page."""
    from PyQt6.QtWidgets import QLabel
    from modules import layer_watch as lw
    from modules.root_cause_correlator import correlate
    rounds = [
        lw.ProbeRound(ts=1_000 + 2 * i, gateway_ping=True, modem_tcp=True, public_ping=True,
                      dns_system=True, dns_direct=True, tcp_internet=(i % 10 != 5), web_check=True)
        for i in range(30)
    ]
    result = correlate(layer_watch=lw.build_result(rounds, duration_s=60, modem_host="192.168.254.1"))
    diag_page._symptom = "dropping"
    diag_page._show_result(result)
    texts = " ".join(lbl.text() for lbl in diag_page._hero_card_container.findChildren(QLabel))
    assert "beyond your router" in texts
    assert diag_page._verdict_title.text() == "Diagnosis — HIGH"


def _watch_update(tcp_ok=True):
    from modules import layer_watch as lw
    r = lw.ProbeRound(ts=1_000.0, gateway_ping=True, modem_tcp=True, public_ping=True,
                      dns_system=True, dns_direct=True, tcp_internet=tcp_ok, web_check=True)
    return lw.WatchUpdate(round=r, layer=lw.LAYER_HEALTHY if tcp_ok else lw.LAYER_TCP,
                          untestable=frozenset(), elapsed_s=2.0, total_s=120.0, drops=0,
                          lost_syn_pct=None, last_drop=None, context={})


def test_live_ladder_appears_on_first_watch_round(diag_page):
    assert diag_page._ladder.isHidden()
    assert diag_page._watch_done_btn.isHidden()
    diag_page._on_watch_round(_watch_update(tcp_ok=False))
    assert not diag_page._ladder.isHidden()
    assert not diag_page._watch_done_btn.isHidden()
    assert diag_page._ladder._state["tcp"] == "fail"


def test_stop_watching_button_finishes_watch_early(diag_page):
    from unittest.mock import MagicMock
    diag_page._worker = MagicMock()
    diag_page._on_watch_round(_watch_update())
    diag_page._watch_done_btn.click()
    diag_page._worker.finish_watch_early.assert_called_once()
    assert not diag_page._watch_done_btn.isEnabled()
    diag_page._worker = None


def test_stop_watching_button_hides_when_watch_step_ends(diag_page):
    diag_page._on_watch_round(_watch_update())
    diag_page._on_progress(55, "Scanning for broadcast problems…")
    assert diag_page._watch_done_btn.isHidden()
    assert not diag_page._ladder.isHidden()      # final ladder state stays on screen


def test_reset_hides_and_clears_ladder(diag_page):
    diag_page._on_watch_round(_watch_update(tcp_ok=False))
    diag_page._reset()
    assert diag_page._ladder.isHidden()
    assert len(diag_page._ladder._history["tcp"]) == 0


# ── Connection watch card on the results screen ──────────────────────────────

def _watch_update_n(i, tcp_ok=True, drops=0, lost=0.0):
    from modules import layer_watch as lw
    r = lw.ProbeRound(ts=1_000.0 + 2 * i, gateway_ping=True, modem_tcp=True, public_ping=True,
                      dns_system=True, dns_direct=True, tcp_internet=tcp_ok, web_check=True)
    return lw.WatchUpdate(round=r, layer=lw.LAYER_HEALTHY if tcp_ok else lw.LAYER_TCP,
                          untestable=frozenset(), elapsed_s=2.0 * (i + 1), total_s=120.0,
                          drops=drops, lost_syn_pct=lost, last_drop=None, context={})


def test_watch_card_hidden_when_no_watch_ran(diag_page):
    diag_page._symptom = "slow"
    diag_page._show_result(_corr_result())
    assert diag_page._watch_card.isHidden()


def test_healthy_watch_leaves_a_card_with_its_evidence(diag_page):
    from modules.root_cause_correlator import correlate
    for i in range(60):
        diag_page._on_watch_round(_watch_update_n(i))
    diag_page._symptom = "dropping"
    diag_page._show_result(correlate())
    assert not diag_page._watch_card.isHidden()
    summary = diag_page._watch_summary.text()
    assert "No drops" in summary and "60 checks" in summary and "lost-SYN 0%" in summary
    assert len(diag_page._watch_result_ladder._history["tcp"]) == 30
    assert diag_page._watch_result_ladder._state["tcp"] == "ok"


def test_watch_card_summarises_drops(diag_page):
    from modules.root_cause_correlator import correlate
    diag_page._on_watch_round(_watch_update_n(0))
    diag_page._on_watch_round(_watch_update_n(1, tcp_ok=False, drops=1, lost=33.3))
    diag_page._on_watch_round(_watch_update_n(2, drops=1, lost=22.2))
    diag_page._show_result(correlate())
    summary = diag_page._watch_summary.text()
    assert "1 drop " in summary and "3 checks" in summary and "lost-SYN 22%" in summary


def test_reset_hides_watch_card_and_forgets_rounds(diag_page):
    from modules.root_cause_correlator import correlate
    diag_page._on_watch_round(_watch_update_n(0))
    diag_page._show_result(correlate())
    diag_page._reset()
    assert diag_page._watch_card.isHidden()
    diag_page._show_result(correlate())          # a later run without a watch
    assert diag_page._watch_card.isHidden()


def test_duration_hint_follows_the_selected_symptom(diag_page):
    diag_page.preset_symptom("dropping")
    assert "3 minutes" in diag_page._duration_hint.text()
    diag_page.preset_symptom("slow")
    assert "2 minutes" in diag_page._duration_hint.text()
    assert "1 minute" in diag_page._duration_hint.text()
    diag_page.preset_symptom("other")             # runs the "slow" diagnosis
    assert "2 minutes" in diag_page._duration_hint.text()
    diag_page.preset_symptom("noconn")
    assert "30 seconds" in diag_page._duration_hint.text()


def test_slow_symptom_passes_the_modem_to_its_watch(diag_page, monkeypatch):
    from ui.pages import diagnosis_page as dp
    from workers import diagnosis_worker as dw
    seen = {}

    class _W:
        def __init__(self, **kw):
            seen.update(kw)
            from unittest.mock import MagicMock
            self.progress = self.watch_round = self.finished = MagicMock()

        def start(self):
            pass  # never runs — only the constructor arguments are under test

        def stop(self):
            pass  # nothing started

        def quit(self):
            pass  # nothing started

        def wait(self, *a):
            return True

    monkeypatch.setattr(dp, "_configured_modem_host", lambda: "192.168.254.1")
    monkeypatch.setattr(dw, "DiagnosisWorker", _W)
    diag_page.preset_symptom("slow")
    diag_page._start()
    assert seen["symptom"] == "slow" and seen["modem_host"] == "192.168.254.1"
    diag_page._worker = None


def test_watch_card_counts_connection_setup_samples(diag_page):
    from modules.connection_timing import SetupTiming
    from modules.root_cause_correlator import correlate
    fast = SetupTiming(ts=1.0, host="www.example.com", namelookup_ms=10, connect_ms=40,
                       appconnect_ms=100, starttransfer_ms=150)
    slow = SetupTiming(ts=2.0, host="www.example.com", namelookup_ms=10, connect_ms=1060,
                       appconnect_ms=1120, starttransfer_ms=1170)
    for i, setup in enumerate([fast, None, slow]):
        u = _watch_update_n(i)
        u.setup = setup
        diag_page._on_watch_round(u)
    diag_page._symptom = "dropping"
    diag_page._show_result(correlate())
    summary = diag_page._watch_summary.text()
    assert "2 connections timed step by step, 1 slow" in summary
    assert "see the findings below" in summary
    assert diag_page._watch_result_ladder._setup.text().startswith("Opening www.example.com: DNS 10 ms")
