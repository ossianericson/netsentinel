"""Connection watch × modem readings: timeline, findings, worker, results card."""
from __future__ import annotations

import pytest

from modules import layer_watch as lw
from modules import layer_watch_findings as lwf
from modules.layer_watch import ProbeRound

from tests.test_modem_context import _pt


def _round(ts, **kw):
    f = dict(gateway_ping=True, modem_tcp=True, public_ping=True, dns_system=True,
             dns_direct=True, tcp_internet=True, web_check=True)
    f.update(kw)
    return ProbeRound(ts=ts, **f)


def _watch_with_drop(samples):
    rounds = [_round(1000.0 + 2 * i, tcp_internet=(i not in (10, 11))) for i in range(30)]
    res = lw.build_result(rounds, duration_s=60, modem_host="192.168.254.1")
    res.modem_samples = samples
    return res


def test_timeline_shows_modem_reading_under_each_drop():
    from modules import layer_watch_findings as f
    text = f.format_timeline(_watch_with_drop([_pt(1010, lte_snr=-3.0)]))
    lines = text.splitlines()
    i = next(n for n, line in enumerate(lines) if "TCP connect to internet failed" in line)
    assert lines[i + 1].strip().startswith("modem: 4G B7 RSRP -85 SINR -3.0")
    assert lines[i + 1].endswith("(reading 10 s before)")


def test_timeline_without_modem_samples_is_unchanged():
    from modules import layer_watch_findings as f
    assert "modem:" not in f.format_timeline(_watch_with_drop([]))


def test_beyond_router_finding_carries_modem_readings():
    found = lwf.watch_findings(_watch_with_drop([_pt(1010, lte_snr=-3.0)]))
    tcp = next(x for x in found if x.category == lw.CAT_TCP)
    assert "Modem at the drops:" in tcp.detail
    assert "SINR -3.0" in tcp.detail


def test_correlate_exposes_modem_lines_for_the_card():
    from modules.root_cause_correlator import correlate
    res = correlate(layer_watch=_watch_with_drop([_pt(1010)]))
    assert len(res.watch_modem) == 1
    assert res.watch_modem[0].startswith(
        __import__("datetime").datetime.fromtimestamp(1020.0).strftime("%H:%M:%S"))


def test_worker_attaches_recent_modem_readings_to_the_watch(monkeypatch):
    from modules import layer_watch as lwm
    from workers.diagnosis_worker import DiagnosisWorker
    from tests.test_diagnosis_worker import _cleanup, _run_body_collect, _stub_heavy_steps
    from unittest.mock import MagicMock
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(lwm, "run_watch", lambda **kw: _watch_with_drop([]))
    store = MagicMock()
    store.get_recent_alerts.return_value = []
    store.query_modem_signal_log.return_value = [_pt(1010, lte_snr=-3.0)]
    w = DiagnosisWorker(symptom="dropping", store=store)
    results, _ = _run_body_collect(w)
    assert store.query_modem_signal_log.called
    assert "modem:" in results[0].watch_timeline
    _cleanup(w)


def test_worker_without_store_still_finishes(monkeypatch):
    from modules import layer_watch as lwm
    from workers.diagnosis_worker import DiagnosisWorker
    from tests.test_diagnosis_worker import _cleanup, _run_body_collect, _stub_heavy_steps
    _stub_heavy_steps(monkeypatch)
    monkeypatch.setattr(lwm, "run_watch", lambda **kw: _watch_with_drop([]))
    w = DiagnosisWorker(symptom="dropping", store=None)
    results, _ = _run_body_collect(w)
    assert results[0] is not None
    _cleanup(w)


@pytest.fixture
def diag_page(qt_app):
    from PyQt6.QtWidgets import QApplication
    from ui.pages.diagnosis_page import DiagnosisPage
    from ui.pages import diagnosis_page as dp
    orig = dp._save_diag_history
    dp._save_diag_history = lambda r, **kw: None
    p = DiagnosisPage()
    yield p
    dp._save_diag_history = orig
    p.deleteLater()
    app = QApplication.instance()
    for _ in range(3):
        app.processEvents()


def test_watch_card_shows_modem_at_the_drops(diag_page):
    from modules.root_cause_correlator import correlate
    upd = lw.WatchUpdate(round=_round(1000.0), layer=lw.LAYER_HEALTHY, untestable=frozenset(),
                         elapsed_s=60, total_s=120, drops=1, lost_syn_pct=0.0, last_drop=None,
                         context={})
    diag_page._on_watch_round(upd)
    diag_page._symptom = "dropping"
    diag_page._show_result(correlate(layer_watch=_watch_with_drop([_pt(1010, lte_snr=-3.0)])))
    assert not diag_page._watch_modem.isHidden()
    assert "SINR -3.0" in diag_page._watch_modem.text()
    assert diag_page._watch_modem.text().startswith("Modem at the drops")


def test_watch_card_hides_modem_line_without_readings(diag_page):
    from modules.root_cause_correlator import correlate
    upd = lw.WatchUpdate(round=_round(1000.0), layer=lw.LAYER_HEALTHY, untestable=frozenset(),
                         elapsed_s=60, total_s=120, drops=0, lost_syn_pct=0.0, last_drop=None,
                         context={})
    diag_page._on_watch_round(upd)
    diag_page._symptom = "dropping"
    diag_page._show_result(correlate(layer_watch=_watch_with_drop([])))
    assert diag_page._watch_modem.isHidden()
