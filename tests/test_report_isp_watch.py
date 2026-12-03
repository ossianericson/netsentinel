"""ISP Accountability Report carries the connection-watch evidence (item 11).

The watch is the strongest evidence NetSentinel has for "ping is fine but the
line drops connections": a timestamped layer-by-layer timeline, the lost-SYN
rate and the modem's readings at each drop. The ISP report and the complaint
email are what users actually send to their ISP, so the evidence goes there.
"""
from __future__ import annotations

import datetime

import pytest

from modules import report_isp
from modules.layer_watch import CAT_TCP, CAT_LOAD
from modules.root_cause_types import HIGH, LOW, CorrelatedFinding, CorrelationResult

_TS = datetime.datetime(2026, 12, 2, 9, 4, 0).timestamp()
_TIMELINE = ("Connection watch: 60 rounds over 2 min, 9 failed\n"
             "TCP connects: 180 · lost-SYN rate 76% (40 retried, ≥900 ms · 97 not connected within 3 s)\n"
             "09:04:10–09:04:22 (7 checks) TCP connect to internet failed (ping OK) <beyond router>")
_MODEM = ["09:04:10 connections — LTE B7 RSRP −101 dBm SINR 2 dB · NR n78 SINR −3 dB (reading 12 s before)"]


def _watch_result(**kw):
    base = dict(
        findings=[CorrelatedFinding(source="Connection Watch", category=CAT_TCP, severity=HIGH,
                                    headline="Connections are being cut beyond your router",
                                    detail="d", remediation="r"),
                  CorrelatedFinding(source="Speed", category="Other", severity=LOW,
                                    headline="Unrelated finding", detail="d", remediation="r")],
        metrics={"lost_syn_pct": 75.6},
        watch_timeline=_TIMELINE,
        watch_modem=list(_MODEM),
    )
    base.update(kw)
    return CorrelationResult(**base)


def _section(html_text: str) -> str:
    start = html_text.index("Connection Watch")
    return html_text[start:start + 4000]


def test_report_has_a_connection_watch_section():
    out = report_isp.generate_isp_report(connection_watch=_watch_result(), watch_ts=_TS)
    sec = _section(out)
    assert "2 December 2026" in sec and "09:04" in sec
    assert "76%" in sec                                     # lost-SYN rate, rounded
    assert "Connections are being cut beyond your router" in sec
    assert "Unrelated finding" not in sec                    # only the watch's own findings


def test_report_timeline_is_escaped_and_kept_line_by_line():
    sec = _section(report_isp.generate_isp_report(connection_watch=_watch_result(), watch_ts=_TS))
    assert "&lt;beyond router&gt;" in sec and "<beyond router>" not in sec
    assert "09:04:10–09:04:22 (7 checks)" in sec
    assert "<pre" in sec


def test_report_lists_the_modem_reading_at_each_drop():
    sec = _section(report_isp.generate_isp_report(connection_watch=_watch_result(), watch_ts=_TS))
    assert "LTE B7 RSRP −101 dBm SINR 2 dB" in sec


def test_report_without_a_watch_has_no_watch_section():
    assert "Connection Watch" not in report_isp.generate_isp_report()
    no_watch = _watch_result(watch_timeline="", watch_modem=[], metrics={})
    assert "Connection Watch" not in report_isp.generate_isp_report(connection_watch=no_watch)


def test_save_passes_the_watch_through(tmp_path):
    out = report_isp.save_isp_report(tmp_path / "r.html", connection_watch=_watch_result(),
                                     watch_ts=_TS)
    assert "Connection Watch" in out.read_text(encoding="utf-8")


def test_report_exporter_reexport_accepts_the_watch(tmp_path):
    from modules.report_exporter import save_isp_report
    out = save_isp_report(tmp_path / "r.html", connection_watch=_watch_result(), watch_ts=_TS)
    assert "76%" in out.read_text(encoding="utf-8")


def test_complaint_text_cites_the_watch():
    text = report_isp.generate_isp_complaint_text(connection_watch=_watch_result(), watch_ts=_TS)
    line = next(x for x in text.splitlines() if "lost their first packet" in x)
    assert "76%" in line and "2 December 2026" in line
    assert any("Connections are being cut beyond your router" in x for x in text.splitlines())
    assert any("LTE B7 RSRP −101 dBm" in x for x in text.splitlines())


def test_complaint_text_without_a_watch_is_unchanged():
    def body(**kw):      # line 0 is the current date and time
        return report_isp.generate_isp_complaint_text(**kw).splitlines()[1:]
    assert body() == body(connection_watch=_watch_result(watch_timeline="", watch_modem=[], metrics={}))


def test_load_finding_counts_as_watch_evidence():
    res = _watch_result(findings=[CorrelatedFinding(
        source="Connection Watch", category=CAT_LOAD, severity=HIGH,
        headline="Connections fail much more often when the line is busy", detail="d",
        remediation="r")])
    assert "line is busy" in _section(report_isp.generate_isp_report(connection_watch=res, watch_ts=_TS))


# ── What's Wrong? → ISP report wiring ────────────────────────────────────────

@pytest.fixture
def diag_page(qt_app, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from ui.pages import diagnosis_page as dp
    monkeypatch.setattr(dp, "_save_diag_history", lambda result, **kw: None)
    p = dp.DiagnosisPage()
    yield p
    p.deleteLater()
    for _ in range(3):
        QApplication.instance().processEvents()


def test_page_offers_its_last_watch_as_evidence(diag_page):
    assert diag_page.last_watch_evidence() is None
    diag_page._run_started_ts = _TS
    diag_page._show_result(_watch_result())
    res, ts = diag_page.last_watch_evidence()
    assert res.watch_timeline == _TIMELINE and ts == _TS


def test_page_without_a_watch_offers_nothing(diag_page):
    diag_page._run_started_ts = _TS
    diag_page._show_result(_watch_result(watch_timeline="", watch_modem=[]))
    assert diag_page.last_watch_evidence() is None


def test_isp_mixin_reads_the_watch_from_whats_wrong(diag_page):
    from ui.tabs_analysis_isp import _whats_wrong_watch

    class _Host:
        """Any host works: the complaint/report handlers are also called unbound."""
    host = _Host()
    assert _whats_wrong_watch(host) == (None, None)            # no page attached
    host._diagnosis_page = diag_page
    diag_page._run_started_ts = _TS
    diag_page._show_result(_watch_result())
    res, ts = _whats_wrong_watch(host)
    assert res is not None and ts == _TS
