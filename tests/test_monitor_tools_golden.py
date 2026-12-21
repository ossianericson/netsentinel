"""Golden cases for the first Monitor pages (trust work, phase A2): known input, known answer.

Network Logger statistics, Uptime & SLA, Monitor Status, Service Heartbeat.
Each case reproduces a wrong answer v2.8.0 gave.
"""
from __future__ import annotations

import datetime
import time

import pytest

from modules.network_log_writer import LogEntry, _compute_summary, analyse_log

T0 = datetime.datetime(2026, 12, 21, 1, 0, 0)


def _entries(host, minutes_and_status, lag_s=0):
    return [LogEntry(timestamp=(T0 + datetime.timedelta(minutes=m, seconds=lag_s)).isoformat(),
                     host=host, rtt_ms=-1 if st == "FAIL" else 10.0, status=st)
            for m, st in minutes_and_status]


# ── Network Logger ────────────────────────────────────────────────────────────

def test_a_night_asleep_does_not_stretch_an_outage():
    """5 failed checks a minute apart are 5 minutes, whatever gap the log has elsewhere."""
    awake = [(m, "FAIL" if 10 <= m < 15 else "OK") for m in range(30)]
    morning = [(m, "OK") for m in range(510, 540)]
    [outage] = _compute_summary(_entries("1.1.1.1", awake + morning), "").outages
    assert outage.duration_s == 300          # the mean interval made this 45 minutes


def test_an_outage_cut_off_by_sleep_does_not_claim_the_night():
    log = [(0, "OK"), (1, "OK"), (2, "FAIL"), (3, "FAIL"), (510, "OK"), (511, "OK")]
    [outage] = _compute_summary(_entries("1.1.1.1", log), "").outages
    assert outage.duration_s == 60 + 120     # the last sample counts for 2 intervals at most


def _two_targets(fail_a, fail_b, minutes=60):
    a = _entries("1.1.1.1", [(m, "FAIL" if m in fail_a else "OK") for m in range(minutes)])
    b = _entries("8.8.8.8", [(m, "FAIL" if m in fail_b else "OK") for m in range(minutes)], lag_s=2)
    return _compute_summary([e for pair in zip(a, b) for e in pair], "")


def _titles(summary):
    return {f.title: f.detail for f in analyse_log(summary)}


def test_one_interruption_seen_by_two_targets_is_one_outage():
    found = _titles(_two_targets({10, 11}, {10, 11}))
    [title] = [t for t in found if "outage(s)" in t]
    assert title.startswith("1 outage(s)")
    assert found[title].startswith("Total downtime: 2.0 min")
    assert "All monitored hosts affected simultaneously" in found


def test_failures_hours_apart_are_not_simultaneous():
    assert "All monitored hosts affected simultaneously" not in _titles(_two_targets({5, 6}, {50, 51}))


def test_one_lost_ping_is_loss_and_two_in_a_row_are_an_outage():
    one = _compute_summary(_entries("1.1.1.1", [(m, "FAIL" if m == 5 else "OK") for m in range(100)]), "")
    assert (len(one.outages), one.uptime_pct) == (0, 99.0)
    two = _compute_summary(_entries("1.1.1.1", [(m, "FAIL" if m in (5, 6) else "OK") for m in range(100)]), "")
    assert [o.consecutive_fails for o in two.outages] == [2]


def test_scattered_loss_is_reported_although_it_is_no_outage():
    log = [(m, "FAIL" if m % 10 == 5 else "OK") for m in range(100)]
    found = analyse_log(_compute_summary(_entries("1.1.1.1", log), ""))
    assert [(f.category, f.title) for f in found] == [("Loss", "10.0% of pings lost one at a time")]


def test_fast_dns_beside_a_faster_ping_is_not_a_finding():
    s = _compute_summary(_entries("192.168.1.1", [(m, "OK") for m in range(10)]), "")
    s.avg_rtt_ms, s.avg_dns_ms = 3.0, 20.0
    assert [f.category for f in analyse_log(s)] == ["Clean"]


@pytest.mark.parametrize("pct,text", [(100.0, "100.0%"), (99.99, "99.9%"), (99.94, "99.9%"), (97.25, "97.2%"), (None, "—")])
def test_uptime_is_never_rounded_up_to_perfect(pct, text):
    from modules.network_log_writer import format_uptime
    assert format_uptime(pct) == text


def test_jitter_of_a_single_answer_is_not_measured(monkeypatch):
    from modules import network_logger as nl
    answers = iter([12.0, -1.0, -1.0])
    monkeypatch.setattr(nl, "_ping_once", lambda host: next(answers))
    assert nl._ping_jitter("1.1.1.1") == (12.0, -1.0)


def test_dns_latency_uses_the_fine_clock(monkeypatch):
    from modules import network_logger as nl
    ticks = iter([5.0, 5.0015])
    monkeypatch.setattr(nl.time, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(nl.time, "monotonic", lambda: 5.0)     # one 15.6 ms Windows tick
    monkeypatch.setattr(nl.socket, "getaddrinfo", lambda *a: [])
    assert nl._dns_latency_system("example.com") == pytest.approx(1.5)


def test_a_down_event_does_not_report_a_negative_time(tmp_path, monkeypatch):
    from modules import availability_monitor as am
    from modules.metric_store import MetricStore
    store = MetricStore(tmp_path / "t.db")
    replies = iter([10.0, -1.0])
    monkeypatch.setattr(am, "_ping", lambda host: next(replies))
    monitor = am.AvailabilityMonitor(store, [am.TargetConfig("192.168.1.9")])
    monitor.run_cycle()
    monitor.run_cycle()
    [event] = store.query_device_events()
    store.close()
    assert (event.event_type, event.detail) == ("DOWN", "no reply  prev=UP")


# ── Pages ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(tmp_path / "page.db")
    yield s
    s.close()


def _column(table, col):
    return [table.item(r, col).text() for r in range(table.rowCount())]


def test_uptime_sorts_by_number_and_opens_the_clicked_device(qapp, store):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QLabel
    from ui.pages.uptime_page import UptimePage
    now = int(time.time())
    for ip, down in (("192.168.1.10", 0), ("192.168.1.9", 50), ("192.168.1.2", 95)):
        for i in range(100):
            store.record_device_state(ip, None, None, "DOWN" if i < down else "UP", None, ts=now - 60 * i)
    page = UptimePage(store=store)
    page._refresh()
    table = page._table
    assert _column(table, 0) == ["192.168.1.2", "192.168.1.9", "192.168.1.10"]

    detail = page._build_uptime_detail(0)
    shown = [w.text() for w in detail.findChildren(QLabel)]
    assert "192.168.1.2" in shown and "5.0%" in shown

    table.sortItems(2, Qt.SortOrder.AscendingOrder)
    assert _column(table, 2) == ["5.0%", "50.0%", "100.0%"]
    assert "2 h of monitoring" in page._last_refresh_lbl.text()
    page.deleteLater()


def test_a_service_check_from_yesterday_shows_its_date():
    from ui.pages.service_page import _ts_label
    yesterday = datetime.datetime.now() - datetime.timedelta(days=1)
    assert _ts_label(int(yesterday.timestamp())) == yesterday.strftime("%Y-%m-%d %H:%M")
    assert len(_ts_label(int(time.time()))) == len("12:00:00")


def test_monitor_tiles_draw_only_their_own_alerts(qapp, store):
    from ui.pages.monitor_overview_page import MonitorOverviewPage
    store.record_device_event(ip="192.168.1.9", event_type="DOWN")
    store.record_alert_fired(rule_name="IoT Behavior Anomaly", host="192.168.1.9",
                             severity="WARNING", message="m")
    page = MonitorOverviewPage()
    page.set_store(store)
    assert page._tile_iot._evtsparkline._counts == [0, 0, 0, 0, 0, 1]
    for tile in (page._tile_arp, page._tile_cve, page._tile_ports):
        assert not any(tile._evtsparkline._counts) and tile._evtsparkline.isHidden()
    page.deleteLater()
