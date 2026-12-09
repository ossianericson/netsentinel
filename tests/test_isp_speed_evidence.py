"""
ISP report and complaint quote a real Speed Test, never the Health Check's 2 MB probe.

Product-surface audit step 3a. The probe reads ~60 Mbps on a ~490 Mbps line, and these
texts are sent to the ISP. The handlers on the Network Grade page read the newest
successful Speed Test of the last 7 days and the per-server medians of the last 30 days
from Speed Test history and pass them to modules/report_isp. RULE-T7: the real handlers,
on a stand-in host (they are also called unbound).
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QApplication, QDialog, QWidget
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.metric_store_schema import SpeedTestPoint


def _pt(mbps, age_days, server="Telenor AB", ping=12.0):
    return SpeedTestPoint(ts=int(time.time() - age_days * 86400), download_mbps=mbps,
                          upload_mbps=90.0, ping_ms=ping, server_name=server,
                          server_city="Stockholm", server_country="Sweden")


_HISTORY = [
    _pt(214.6, 1, server="SUNET"),
    _pt(583.0, 10), _pt(575.0, 12), _pt(590.0, 14),
    _pt(0.0, 2, server="PVDataNet", ping=1_800_000.0),   # failed: never evidence
]


class _Host(QWidget):
    """Only what the ISP handlers read."""

    def __init__(self, history):
        super().__init__()
        self._store = MagicMock()
        self._store.query_speed_test_history.return_value = history
        self._diag_result = SimpleNamespace(download_mbps=61.3)   # the 2 MB probe
        self._m1_result = {"high_risk_count": 0, "devices": []}
        self._logger_worker = None
        self._last_benchmark_result = None


@pytest.fixture
def host():
    h = _Host(_HISTORY)
    yield h
    h.deleteLater()
    for _ in range(3):
        QApplication.instance().processEvents()


def test_evidence_and_medians_come_from_speed_test_history(host):
    from ui.tabs_analysis_isp import _speed_test_evidence
    ev, medians = _speed_test_evidence(host)
    assert ev is not None and ev.mbps == 214.6 and ev.server_name == "SUNET"
    assert [(m.server_name, m.tests) for m in medians] == [("Telenor AB", 3), ("SUNET", 1)]


def test_no_store_means_no_evidence():
    from ui.tabs_analysis_isp import _speed_test_evidence

    class _Bare:
        """A host with no store at all."""
    assert _speed_test_evidence(_Bare()) == (None, [])


def test_a_store_error_means_no_evidence_not_a_crash(host):
    from ui.tabs_analysis_isp import _speed_test_evidence
    host._store.query_speed_test_history.side_effect = OSError("database is locked")
    assert _speed_test_evidence(host) == (None, [])


def test_complaint_handler_passes_the_speed_test_not_the_probe(host, monkeypatch):
    import modules.report_isp as report_isp
    from ui import tabs_analysis_isp as isp
    from ui.widgets.toast import ToastManager

    seen = {}
    monkeypatch.setattr(isp, "run_dialog", lambda dlg: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(report_isp, "generate_isp_complaint_text",
                        lambda **kw: seen.update(kw) or "text")
    monkeypatch.setattr(ToastManager, "show", lambda *a, **k: None)

    isp._AnalysisIspMixin._copy_isp_complaint(host)

    assert seen["download_evidence"].mbps == 214.6
    assert [m.server_name for m in seen["speed_medians"]] == ["Telenor AB", "SUNET"]


def test_report_handler_passes_the_speed_test_not_the_probe(host, monkeypatch, tmp_path):
    import modules.report_exporter as report_exporter
    from ui import tabs_analysis_isp as isp

    seen = {}
    monkeypatch.setattr(isp, "run_dialog", lambda dlg: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(isp.QFileDialog, "getSaveFileName",
                        lambda *a, **k: (str(tmp_path / "r.html"), ""))
    monkeypatch.setattr(report_exporter, "save_isp_report",
                        lambda **kw: seen.update(kw) or tmp_path / "r.html")
    monkeypatch.setattr(isp.webbrowser, "open", lambda *a, **k: None)

    isp._AnalysisIspMixin._export_isp_report(host)

    assert seen["download_evidence"].mbps == 214.6
    assert [m.server_name for m in seen["speed_medians"]] == ["Telenor AB", "SUNET"]


def test_forum_post_handler_quotes_the_speed_test_not_the_probe(host, monkeypatch):
    from ui import tabs_analysis_isp as isp
    from ui.widgets.toast import ToastManager

    monkeypatch.setattr(ToastManager, "show", lambda *a, **k: None)
    clipboard = QApplication.clipboard()
    clipboard.setText("")

    isp._AnalysisIspMixin._copy_isp_reddit_post(host)

    md = clipboard.text()
    row = next(line for line in md.splitlines() if line.startswith("| Download speed |"))
    assert row.startswith("| Download speed | 214.6 Mbps — Speed Test, SUNET")
    assert "61.3" not in md, "the 2 MB probe must not be quoted"


def test_complaint_handler_passes_the_plan_speed(host, monkeypatch):
    """Step 3c: with a plan set (Settings → Internet plan) the complaint quotes it."""
    from PyQt6.QtCore import QSettings

    import modules.report_isp as report_isp
    from ui import tabs_analysis_isp as isp
    from ui.widgets.toast import ToastManager

    qs = QSettings("NetSentinel", "NetSentinel")
    qs.setValue("traffic/plan_speed_mbps", 500.0)
    seen = {}
    monkeypatch.setattr(isp, "run_dialog", lambda dlg: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(report_isp, "generate_isp_complaint_text",
                        lambda **kw: seen.update(kw) or "text")
    monkeypatch.setattr(ToastManager, "show", lambda *a, **k: None)
    try:
        isp._AnalysisIspMixin._copy_isp_complaint(host)
    finally:
        qs.remove("traffic/plan_speed_mbps")

    assert seen["plan_mbps"] == 500.0
