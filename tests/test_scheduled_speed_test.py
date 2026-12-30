"""Tests for modules/scheduled_speed_test.py (Sprint 3)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from modules.speed_tester_backends import SpeedTestResult


def _history_point(download_mbps: float):
    p = MagicMock()
    p.download_mbps = download_mbps
    return p


def test_import():
    from modules.scheduled_speed_test import run_scheduled_speed_test, ScheduledSpeedTestResult
    assert run_scheduled_speed_test is not None
    assert ScheduledSpeedTestResult is not None


def test_run_scheduled_speed_test_persists_and_returns_history():
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = [
        _history_point(740.0), _history_point(735.0), _history_point(742.0), _history_point(745.0),
    ]
    fake_result = SpeedTestResult(
        download_mbps=94.0, upload_mbps=40.0, ping_ms=12.0,
        server_name="Test ISP", server_city="Testville", server_country="US",
        backend="test",
    )

    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result):
        result = run_scheduled_speed_test(store)

    assert result.download_mbps == 94.0
    assert result.prior_downloads == [740.0, 735.0, 742.0, 745.0]
    store.record_speed_test.assert_called_once()
    kwargs = store.record_speed_test.call_args.kwargs
    assert kwargs["download_mbps"] == 94.0
    assert kwargs["upload_mbps"] == 40.0


def _sinr_point(sinr):
    p = MagicMock()
    p.nr5g_sinr = sinr
    return p


def test_run_scheduled_speed_test_returns_modem_sinr_context():
    """V6 Sprint 5.2 — current + prior SINR readings ride along so
    evaluate_baseline_metrics() can distinguish a radio problem from an ISP
    problem."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = []
    store.query_modem_signal_log.return_value = [
        _sinr_point(1.0), _sinr_point(18.0), _sinr_point(19.0), _sinr_point(17.5),
    ]
    fake_result = SpeedTestResult(
        download_mbps=94.0, upload_mbps=40.0, ping_ms=12.0,
        server_name="Test ISP", server_city="Testville", server_country="US",
        backend="test",
    )

    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result):
        result = run_scheduled_speed_test(store)

    assert result.current_sinr == 1.0
    assert result.prior_sinr == [18.0, 19.0, 17.5]


def test_run_scheduled_speed_test_handles_no_modem_data():
    """No modem plugin installed → query_modem_signal_log() returns [] →
    current_sinr is None and prior_sinr is empty (no crash)."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = []
    store.query_modem_signal_log.return_value = []
    fake_result = SpeedTestResult(
        download_mbps=100.0, upload_mbps=10.0, ping_ms=5.0,
        server_name="", server_city="", server_country="",
        backend="test",
    )
    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result):
        result = run_scheduled_speed_test(store)

    assert result.current_sinr is None
    assert result.prior_sinr == []


def test_run_scheduled_speed_test_forwards_server_id():
    """A resolved server_id (pinned server or location-search result) must reach
    speed_tester.run_test(), so scheduled/background tests benefit from the same
    location correction manual tests do — not silently ignore it (the original bug:
    scheduled tests always called run_test() with no server_id)."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = []
    store.query_modem_signal_log.return_value = []
    fake_result = SpeedTestResult(
        download_mbps=94.0, upload_mbps=40.0, ping_ms=12.0,
        server_name="Telia", server_city="Stockholm", server_country="Sweden",
        backend="test",
    )

    with patch(
        "modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result
    ) as mock_run_test:
        run_scheduled_speed_test(store, server_id="42", preferred_location="stockholm")

    mock_run_test.assert_called_once_with(server_id="42", preferred_location="stockholm", should_stop=None)


def test_run_scheduled_speed_test_server_id_defaults_to_none():
    """No server_id passed → run_test() still receives None (today's fully-automatic
    behavior) — no regression for callers that don't pass a preference."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = []
    store.query_modem_signal_log.return_value = []
    fake_result = SpeedTestResult(
        download_mbps=10.0, upload_mbps=5.0, ping_ms=20.0,
        server_name="", server_city="", server_country="",
        backend="test",
    )

    with patch(
        "modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result
    ) as mock_run_test:
        run_scheduled_speed_test(store)

    mock_run_test.assert_called_once_with(server_id=None, preferred_location=None, should_stop=None)


def test_prior_downloads_queried_before_persisting():
    """Prior history must not include the just-run test (order matters)."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    call_order = []
    store.query_speed_test_history.side_effect = lambda **_: (
        call_order.append("query"), []
    )[1]
    store.record_speed_test.side_effect = lambda **_: call_order.append("record")

    fake_result = SpeedTestResult(
        download_mbps=100.0, upload_mbps=10.0, ping_ms=5.0,
        server_name="", server_city="", server_country="",
        backend="test",
    )
    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result):
        run_scheduled_speed_test(store)

    assert call_order == ["query", "record"]


# ── S1 (product-surface audit 2026-12-08): a failed scheduled test measured nothing ──

def _run_with(download_mbps, ping_ms):
    from modules.scheduled_speed_test import run_scheduled_speed_test

    store = MagicMock()
    store.query_speed_test_history.return_value = [_history_point(740.0)] * 4
    store.query_modem_signal_log.return_value = []
    fake = SpeedTestResult(
        download_mbps=download_mbps, upload_mbps=0.11, ping_ms=ping_ms,
        server_name="PVDataNet", server_city="Stockholm", server_country="SE", backend="test",
    )
    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake):
        return store, run_scheduled_speed_test(store)


def test_a_failed_scheduled_test_is_still_saved_but_marked_failed():
    store, result = _run_with(1.85, 1_800_000.0)
    store.record_speed_test.assert_called_once()
    assert result.failed is True


def test_a_real_scheduled_test_is_not_marked_failed():
    _store, result = _run_with(94.0, 12.0)
    assert result.failed is False


def test_a_failed_scheduled_test_never_reaches_the_speed_drop_check(qt_app):
    """A server that stopped answering is not a speed drop: app.py must not hand a
    failed result to evaluate_baseline_metrics (1.85 Mbps vs a 740 Mbps baseline would
    otherwise raise a Critical 'speed dropped' alert)."""
    from types import SimpleNamespace
    from PyQt6.QtCore import QObject, pyqtSignal
    import app as app_module
    from modules.scheduled_speed_test import ScheduledSpeedTestResult

    class _Worker(QObject):
        probe_done = pyqtSignal(object)
        error = pyqtSignal(str)

    class _Page(QObject):
        auto_speedtest_changed = pyqtSignal(bool, int)

    worker, page = _Worker(), _Page()
    window = SimpleNamespace(_speed_test_page=page, _surface_alert_in_app=MagicMock(),
                             _home_page=MagicMock())
    alerts = MagicMock()
    alerts.evaluate_baseline_metrics.return_value = []
    try:
        app_module._wire_speedtest_scheduling(window, worker, alerts, MagicMock())

        worker.probe_done.emit(ScheduledSpeedTestResult(
            download_mbps=1.85, upload_mbps=0.2, ping_ms=1_800_000.0,
            prior_downloads=[740.0] * 4))
        alerts.evaluate_baseline_metrics.assert_not_called()

        worker.probe_done.emit(ScheduledSpeedTestResult(
            download_mbps=16.5, upload_mbps=14.5, ping_ms=81.0,
            prior_downloads=[740.0] * 4, low_accuracy=True))
        alerts.evaluate_baseline_metrics.assert_not_called()

        worker.probe_done.emit(ScheduledSpeedTestResult(
            download_mbps=94.0, upload_mbps=40.0, ping_ms=12.0,
            prior_downloads=[740.0] * 4, server_name="Telenor AB",
            prior_servers=["Telenor AB"] * 4))
        alerts.evaluate_baseline_metrics.assert_called_once()
        # 3d — the servers travel with the speeds, so the check can compare like with like.
        kwargs = alerts.evaluate_baseline_metrics.call_args.kwargs
        assert kwargs["server_name"] == "Telenor AB"
        assert kwargs["prior_servers"] == ["Telenor AB"] * 4
    finally:
        worker.deleteLater()
        page.deleteLater()


def test_run_scheduled_speed_test_reports_the_server_of_each_test():
    """3d — the alert can only compare like with like if it knows which server each
    prior test ran on, and which server this one ran on."""
    from modules.scheduled_speed_test import run_scheduled_speed_test

    def pt(dl, server):
        p = MagicMock()
        p.download_mbps, p.server_name = dl, server
        return p

    store = MagicMock()
    store.query_speed_test_history.return_value = [pt(100.0, "Telenor AB"), pt(400.0, None)]
    store.query_modem_signal_log.return_value = []
    fake_result = SpeedTestResult(
        download_mbps=94.0, upload_mbps=40.0, ping_ms=12.0,
        server_name="Telenor AB", server_city="Stockholm", server_country="SE",
        backend="test",
    )
    with patch("modules.scheduled_speed_test.speed_tester.run_test", return_value=fake_result):
        result = run_scheduled_speed_test(store)

    assert result.server_name == "Telenor AB"
    assert result.prior_downloads == [100.0, 400.0]
    assert result.prior_servers == ["Telenor AB", ""]


def test_a_pure_python_result_is_marked_low_accuracy():
    """The last-resort backend read 16.5 Mbps on a line Ookla measured at 138 (2026-12-12),
    so its number must not be compared with the history as if the line had slowed down."""
    from modules import scheduled_speed_test as sst
    from modules.speed_tester import SpeedTestResult

    def scheduled(backend):
        store = MagicMock()
        store.query_speed_test_history.return_value = []
        store.query_modem_signal_log.return_value = []
        result = SpeedTestResult(16.5, 14.5, 81.0, "S", "C", "DK", backend=backend)
        with patch.object(sst.speed_tester, "run_test", return_value=result):
            return sst.run_scheduled_speed_test(store)

    assert scheduled("Pure-Python").low_accuracy is True
    assert scheduled("Ookla CLI").low_accuracy is False


# ── The modem reading that goes with an automatic test ────────────────────────────────

def _reading(age_s=20, **extra):
    import time
    return {"ts": int(time.time()) - age_s, "from_last_run": False, "network_type": "ENDC",
            "signal_bars": 5, "nr5g_rsrp_dbm": -74.0, "nr5g_sinr_db": 0.5, "nr5g_band": "n78",
            "lte_rsrp_dbm": -70.0, "lte_snr_db": -0.8, "lte_band": "LTE BAND 20", **extra}


def _saved_with(monkeypatch, tmp_path, before, after=None):
    """Run an automatic test into a real database; `after` replaces the reading during the test."""
    from modules.metric_store import MetricStore
    from modules.network_infrastructure import hw_state
    from modules.scheduled_speed_test import run_scheduled_speed_test

    monkeypatch.setattr(hw_state, "modem_signal", before)

    def _test(**_kw):
        if after is not None:
            hw_state.modem_signal = after
        return SpeedTestResult(download_mbps=240.0, upload_mbps=40.0, ping_ms=20.0, server_name="Telia",
                               server_city="Stockholm", server_country="SE", backend="test")

    monkeypatch.setattr("modules.scheduled_speed_test.speed_tester.run_test", _test)
    store = MetricStore(db_path=tmp_path / "speed.db")
    try:
        run_scheduled_speed_test(store)
        return store.query_speed_test_history(hours=1.0)[0]
    finally:
        store.close()


def test_an_automatic_test_is_saved_with_the_modem_reading(monkeypatch, tmp_path):
    """Only the Run button saved it: with an hourly test, nearly every row had no signal."""
    p = _saved_with(monkeypatch, tmp_path, _reading())
    assert (p.network_type, p.nr5g_rsrp, p.nr5g_sinr, p.nr5g_band) == ("ENDC", -74.0, 0.5, "n78")
    assert (p.lte_rsrp, p.lte_snr, p.lte_band) == (-70.0, -0.8, "LTE BAND 20")


def test_a_test_at_the_start_of_the_app_takes_the_first_answer_of_the_modem(monkeypatch, tmp_path):
    """The automatic test starts with the app, before the modem has been asked."""
    p = _saved_with(monkeypatch, tmp_path, _reading(from_last_run=True), after=_reading())
    assert p.nr5g_rsrp == -74.0


def test_an_old_modem_reading_is_not_saved_as_this_tests_own(monkeypatch, tmp_path):
    for old in (None, _reading(from_last_run=True), _reading(age_s=3600)):
        p = _saved_with(monkeypatch, tmp_path, old)
        assert p.network_type is None and p.nr5g_rsrp is None and p.lte_rsrp is None
