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
    from PyQt6.QtCore import QSettings
    from ui.pages.diagnosis_page import DiagnosisPage
    # _show_result() saves "diagnosis/history" to the session-shared settings file,
    # and the header badge now reads it — put back whatever was there.
    qs = QSettings("NetSentinel", "NetSentinel")
    saved_history = qs.value("diagnosis/history")
    page = DiagnosisPage()
    yield page
    if saved_history is None:
        qs.remove("diagnosis/history")
    else:
        qs.setValue("diagnosis/history", saved_history)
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
    assert diag_page._verdict_title.text() == "Diagnosis — High"   # RULE-A3 label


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
    # The result keeps the whole watch and draws it as 30 marks (keep_all).
    assert len(diag_page._watch_result_ladder._history["tcp"]) == 60
    assert len(diag_page._watch_result_ladder.strip_cells("tcp")) == 30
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


def test_the_page_opens_with_the_time_that_its_symptom_takes(diag_page):
    """"My internet is slow" is chosen when the page opens, and the page promised 30 seconds for
    a check that takes two minutes."""
    assert diag_page._symptom == "slow"
    assert "2 minutes" in diag_page._duration_hint.text()


@pytest.mark.parametrize("size", [(870, 480), (560, 700)])
def test_nothing_overlaps_in_a_small_window(diag_page, size):
    """The symptom buttons lay over the line below them, and over each other."""
    from tests._small_window import small_window
    with small_window(diag_page, size) as faults:
        for symptom in diag_page._symptom_btns:
            diag_page.preset_symptom(symptom)
            assert faults() == [], symptom
            tile, run = diag_page._symptom_btns["slow"], diag_page._run_btn
            assert run.y() - tile.geometry().bottom() >= 12, "squeezed together"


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


# ---------------------------------------------------------------------------
# What's Wrong? trust & polish fixes (2026-12-09)
# ---------------------------------------------------------------------------

class _FakeDiagWorker:
    """Stands in for DiagnosisWorker: records construction, never runs anything."""
    made: list = []

    def __init__(self, *args, **kw):
        from unittest.mock import MagicMock
        self.kw = kw
        self.started = False
        self.progress = self.watch_round = MagicMock()
        self.finished = MagicMock()
        type(self).made.append(self)

    def start(self):
        self.started = True

    def stop(self):
        pass  # nothing started

    def quit(self):
        pass  # nothing started

    def wait(self, *a):
        return True

    def deleteLater(self):
        pass  # plain object — nothing to delete


def test_run_diagnosis_starts_a_diagnosis_and_no_network_scan(diag_page, monkeypatch):
    """RULE-UX5: scan_requested means "start a full network scan" (app.py wires it to
    _start_full_scan). Run Diagnosis emitted it, so every diagnosis also flushed the
    DNS/ARP caches and swept the subnet while the connection watch was measuring."""
    from workers import diagnosis_worker as dw
    _FakeDiagWorker.made = []
    monkeypatch.setattr(dw, "DiagnosisWorker", _FakeDiagWorker)
    scans = []
    diag_page.scan_requested.connect(lambda: scans.append(True))
    diag_page.preset_symptom("noconn")
    diag_page._start()
    assert _FakeDiagWorker.made and _FakeDiagWorker.made[0].started
    assert scans == [], "Run Diagnosis must not start a full network scan"
    diag_page._worker = None


def _verify_with(diag_page, monkeypatch, result):
    """Run "Verify this fix" with a worker that finishes at once with ``result``."""
    from workers import diagnosis_worker as dw

    class _Done(_FakeDiagWorker):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            self._cb = None
            self.finished = self

        def connect(self, cb):            # worker.finished.connect(_on_done)
            self._cb = cb

        def start(self):
            self._cb(result)

    monkeypatch.setattr(dw, "DiagnosisWorker", _Done)
    # _Done is no thread, so there is nothing to keep (test_lost_worker_golden.py has the real one).
    monkeypatch.setattr("workers.base_worker.keep_until_finished", lambda thread: None)
    # Parented, so the diag_page fixture's deleteLater() frees them (RULE-WIN4).
    btn, lbl = QPushButton("▶  Verify this fix", diag_page), QLabel("", diag_page)
    diag_page._run_verify("Connections Cut Beyond Router", btn, lbl)
    return btn, lbl


def test_verify_that_returns_no_result_never_says_fixed(diag_page, monkeypatch):
    """RULE-SURF1: the worker emits None on error/cancel. That read as "no findings",
    so a failed re-check showed a green "✓ Fixed!"."""
    btn, lbl = _verify_with(diag_page, monkeypatch, None)
    assert "Fixed" not in lbl.text()
    assert "Couldn't check" in lbl.text()
    assert btn.isEnabled()


def test_verify_still_reports_fixed_and_still_present(diag_page, monkeypatch):
    from modules.root_cause_correlator import CorrelationResult, CorrelatedFinding
    _, lbl = _verify_with(diag_page, monkeypatch, CorrelationResult(findings=[]))
    assert lbl.text() == "✓ Fixed!"
    still = CorrelationResult(findings=[CorrelatedFinding(
        source="Connection Watch", category="Connections Cut Beyond Router", severity="HIGH",
        headline="x", detail="", remediation="")])
    _, lbl = _verify_with(diag_page, monkeypatch, still)
    assert lbl.text().startswith("Still present")


def test_verdict_title_uses_canonical_severity_labels(diag_page):
    """RULE-A3: only Info / Warning / High / Critical may be shown — never MEDIUM/LOW."""
    from modules.root_cause_correlator import CorrelationResult, CorrelatedFinding
    for raw, shown in (("MEDIUM", "Warning"), ("CRITICAL", "Critical"), ("LOW", "Info")):
        result = CorrelationResult(findings=[CorrelatedFinding(
            source="s", category="c", severity=raw, headline="h", detail="", remediation="")],
            global_severity=raw, plain_summary="p")
        diag_page._show_result(result)
        assert diag_page._verdict_title.text() == f"Diagnosis — {shown}"
        chips = [lbl.text() for lbl in diag_page._hero_card_container.findChildren(QLabel)]
        assert shown in chips and raw not in chips


def test_back_link_names_the_dashboard(diag_page):
    texts = [b.text() for b in diag_page.findChildren(QPushButton)]
    assert "← Dashboard" in texts
    assert "← Overview" not in texts   # the page was renamed; the link said otherwise


def test_live_view_hint_only_for_symptoms_that_watch(diag_page):
    for key in ("dropping", "slow", "other"):
        diag_page.preset_symptom(key)
        assert not diag_page._watch_hint.isHidden(), key
        assert "every 2 seconds" in diag_page._watch_hint.text()
    for key in ("noconn", "service_unreachable"):
        diag_page.preset_symptom(key)
        assert diag_page._watch_hint.isHidden(), key


def test_live_view_hint_shows_its_whole_text(diag_page):
    """Added with addWidget(..., alignment=AlignCenter) the wrapped hint was sized at its
    narrow sizeHint() width but given the height of a full-width block: the first two
    short lines showed and the rest was clipped with no ellipsis (RULE-UI2)."""
    diag_page.resize(1500, 1060)
    diag_page.preset_symptom("dropping")
    diag_page.grab()  # lays the hidden page out without show() (RULE-WIN5)
    hint = diag_page._watch_hint
    assert hint.width() >= 480, hint.width()
    assert hint.height() >= hint.heightForWidth(hint.width()), (
        hint.width(), hint.height(), hint.heightForWidth(hint.width()))


def test_result_cards_keep_their_natural_height(diag_page):
    """With "Other findings" collapsed nothing on the result page could absorb spare
    height, so Qt spread it into the cards: a tall empty "You reported" line, a tall
    verdict card and a tall Share card (the gaps in the live screenshot)."""
    diag_page.resize(1500, 1060)
    diag_page._symptom = "dropping"
    diag_page._show_result(_corr_result())
    # grab() lays the hidden page out without show() — showEvent starts a 600 ms
    # single-shot that would outlive this test's widget (RULE-WIN5).
    diag_page.grab()
    for name in ("_symptom_ctx_lbl", "_verdict_card", "_share_card"):
        w = getattr(diag_page, name)
        assert w.height() < w.sizeHint().height() + 20, (name, w.height(), w.sizeHint().height())


def test_result_ladder_shows_the_whole_watch(diag_page):
    """A 2-minute watch is 60 rounds; the result ladder kept only the last 30, so a
    drop in the first minute was counted in the summary but missing from the strip."""
    from modules import layer_watch as lw
    from ui.widgets.connection_ladder import HISTORY
    for i in range(2 * HISTORY):
        r = lw.ProbeRound(ts=1_000.0 + 2 * i, gateway_ping=True, modem_tcp=True,
                          public_ping=True, dns_system=True, dns_direct=True,
                          tcp_internet=(i != 3), web_check=True)
        diag_page._on_watch_round(lw.WatchUpdate(
            round=r, layer=lw.LAYER_HEALTHY, untestable=frozenset(), elapsed_s=2.0 * i,
            total_s=120.0, drops=0, lost_syn_pct=None, last_drop=None, context={}))
    assert "fail" in diag_page._watch_result_ladder.strip_cells("tcp")
