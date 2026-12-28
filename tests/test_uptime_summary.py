"""How much was up, and of how many devices? One answer on every page and in every report
(plan of 2026-12-21, G2). With a year of data the same home had 19, 15 and 21 devices, and Home
read "93.9% uptime" because the phones had slept."""
import re
import time

import pytest

from modules.metric_store import MetricStore

_NAS, _PHONE, _GONE, _INTERNET = "192.168.1.20", "192.168.1.30", "192.168.1.40", ("1.1.1.1", "8.8.8.8")


@pytest.fixture
def store(tmp_path):
    """A NAS that is always there, a phone that sleeps every other time, a guest who left ten days
    ago, and the two internet addresses that the app checks. 1.1.1.1 missed one check."""
    s = MetricStore(db_path=tmp_path / "home.db")
    now = int(time.time())
    for mac, ip, name, kind in (("00:11:32:aa:00:20", _NAS, "diskstation", "File / NAS Server"),
                                ("f0:18:98:aa:01:01", _PHONE, "iphone-anna", "iPhone / iPad"),
                                ("9a:00:00:00:00:01", _GONE, "guest", "Unknown Device")):
        s.upsert_known_device(mac, ip=ip, hostname=name, device_type=kind)
    for i in range(400):                        # 400 checks, 5 minutes apart: 33 hours
        ts = now - 60 - i * 300
        s.record_device_state(_NAS, "00:11:32:aa:00:20", "diskstation", "UP", 2.0, ts=ts)
        s.record_device_state(_PHONE, "f0:18:98:aa:01:01", "iphone-anna", "DOWN" if i % 2 else "UP", None, ts=ts)
        s.record_device_state(_INTERNET[0], None, None, "DOWN" if i == 5 else "UP", 12.0, ts=ts)
        s.record_device_state(_INTERNET[1], None, None, "UP", 12.0, ts=ts)
        for ip in (_NAS, _PHONE, *_INTERNET):
            s.record_rtt(ip, 5.0, 0.0, 1.0, ts=ts)
        s.record_device_state(_GONE, "9a:00:00:00:00:01", "guest", "UP", 5.0, ts=ts - 10 * 86400)
    yield s
    s.close()


def _words(html):
    return re.sub(r"\s+", " ", re.sub(r"<style.*?</style>|<[^>]+>", " ", html, flags=re.S))


def test_the_devices_are_those_of_the_home_that_were_checked(store):
    from modules.uptime_summary import average_uptime, devices_checked, internet_uptime
    rows = store.query_uptime_table()
    assert len(rows) == 5
    assert [r["ip"] for r in devices_checked(rows)] == [_NAS, _PHONE]
    assert average_uptime(rows) == pytest.approx(75.0, abs=0.2)
    assert len(devices_checked(rows, hours=720.0)) == 3        # the guest was here this month
    # One answer proves that the internet works, so the best of its addresses counts.
    assert internet_uptime(rows) == 100.0


def test_no_data_is_not_a_number():
    from modules.uptime_summary import average_uptime, devices_checked, internet_uptime
    rows = [{"ip": _GONE, "hostname": "guest", "24.0": None}, {"ip": "8.8.8.8", "hostname": None, "24.0": None}]
    for r in (rows, []):
        assert devices_checked(r) == [] and average_uptime(r) is None and internet_uptime(r) is None


def test_every_page_and_report_gives_the_same_answer(store, qt_app):
    from PyQt6.QtWidgets import QLabel
    from modules.report_scheduler import generate_status_report, generate_status_summary
    from ui.pages.history_page import HistoryPage, _HistoryRefreshWorker
    from ui.pages.uptime_page import UptimePage

    uptime, history = UptimePage(store=store), HistoryPage(store=None)
    uptime._refresh()
    history._update_kpis(_HistoryRefreshWorker(store, 24, "(all hosts)")._fetch())

    def tile(name):
        return uptime.findChild(QLabel, f"kpi_val_{name}").text()

    report, summary = _words(generate_status_report(store)), generate_status_summary(store)
    devices = {
        "Uptime & SLA": tile("DEVICES MONITORED"), "Availability History": history._kpi_hosts._val.text(),
        "status report": re.search(r"Devices Monitored (\d+)", report).group(1),
        "copied summary": re.search(r"over (\d+) device", summary).group(1),
    }
    average = {
        "Uptime & SLA": tile("FLEET AVG (24H)"), "Availability History": history._kpi_uptime._val.text(),
        "status report": re.search(r"Average Uptime \(24h\) ([\d.]+%)", report).group(1),
        "copied summary": re.search(r"last 24 hours: ([\d.]+%)", summary).group(1),
    }
    assert set(devices.values()) == {"2"}, devices
    assert len(set(average.values())) == 1, average
    uptime.deleteLater(); history.deleteLater()


def test_one_chosen_host_shows_its_own_uptime(store, qt_app):
    from ui.pages.history_page import HistoryPage, _HistoryRefreshWorker
    page = HistoryPage(store=None)
    page._update_kpis(_HistoryRefreshWorker(store, 24, "8.8.8.8")._fetch())
    assert page._kpi_uptime._val.text() == "100.0%"
    page.deleteLater()


def test_home_speaks_about_the_internet_not_about_sleeping_phones(store):
    """"93.9% uptime" under "Your network last week" read as ten hours without a network."""
    from modules.weekly_report import build_weekly_report_bullets
    first = build_weekly_report_bullets(store)[0]
    assert first == "Your internet was up 100.0% of the 1 day 9 hours NetSentinel was monitoring"


def test_a_sleeping_phone_is_not_called_degraded_or_critical(store, qt_app):
    """A phone that skips checks while it lies on the table made "Critical: 1" in every report
    and a red row on the page. The numbers stay, the judgement goes."""
    from PyQt6.QtWidgets import QLabel
    from modules.report_scheduler import generate_status_report
    from ui.pages.uptime_page import UptimePage
    page = UptimePage(store=store)
    page._refresh()
    said = {page._table.item(r, 0).text(): (page._table.item(r, 2).text(), page._table.cellWidget(r, 5).text())
            for r in range(page._table.rowCount())}
    assert said[_PHONE][0].startswith("50") and "SLEEPS" in said[_PHONE][1], said
    assert "HEALTHY" in said[_NAS][1]
    assert said[_GONE][0] == "—" and "NO DATA" in said[_GONE][1]      # a guest of last week is not "healthy"
    assert page.findChild(QLabel, "kpi_val_WORST DEVICE").text().endswith("(iphone-anna)")
    report = _words(generate_status_report(store))
    assert re.search(r"Healthy \(≥99%\) 1 Degraded 0 Critical \(&lt;95%\) 0", report), report[:400]
    assert "50." in report.split("iphone-anna")[1][:12]
    page.deleteLater()


def test_the_weekly_mail_lists_devices_and_judges_none_that_slept(store):
    from modules.digest_builder import _uptime_table
    table = _uptime_table(store)
    assert "diskstation" in table and "iphone-anna" in table
    assert "1.1.1.1" not in table and "8.8.8.8" not in table
    assert 'class="down"' not in table          # the phone slept, nothing was down
    for i in range(10):
        store.record_device_state(f"192.168.1.{50 + i}", None, f"tv-{i}", "UP", 2.0)
    table = _uptime_table(store)
    assert "The 10 lowest of 12 devices." in table and "guest" not in table


# ── A window that is longer than the history says nothing yet (2.9.3) ─────────

_ROUTER, _NEW_TV = "192.168.1.1", "192.168.1.60"


def _watched(tmp_path, name, **hours):
    """A home where each address was checked every ten minutes for so many hours, and always answered."""
    s = MetricStore(db_path=tmp_path / f"{name}.db")
    now = int(time.time())
    for host, since in hours.items():
        ip = {"router": _ROUTER, "tv": _NEW_TV, "internet": "1.1.1.1"}[host]
        for ts in range(now - int(since * 3600), now, 600 if since > 1 else 30):
            s.record_device_state(ip, None, host, "UP", 2.0, ts=ts)
    return s


def _shown(store):
    """{address: (24H, 7D, 30D)} as the page and as the report show them, and what the page says about a dash."""
    from modules.report_scheduler import generate_status_report
    from ui.pages.uptime_page import UptimePage
    page = UptimePage(store=store)
    page._refresh()
    on_page, tips = {}, {}
    for row in range(page._table.rowCount()):
        ip = page._table.item(row, 0).text()
        on_page[ip] = tuple(page._table.item(row, col).text() for col in (2, 3, 4))
        tips[ip] = [re.sub("<[^>]+>", " ", page._table.item(row, col).toolTip()).split() for col in (3, 4)]
    page.deleteLater()
    in_report = {ip: tuple(re.findall(r"<td[^>]*>([^<]*)</td>", rest)[:3]) for ip, rest in
                 re.findall(r"<tr><td>([\d.]+)</td><td>[^<]*</td>(.*?)</tr>", generate_status_report(store))}
    assert in_report == on_page
    return on_page, tips


def test_two_minutes_are_not_thirty_days(tmp_path, qt_app):
    """"Uptime 30D 100.0 %" stood there for every device two minutes after the first start."""
    store = _watched(tmp_path, "new", router=2 / 60, internet=2 / 60)
    shown, tips = _shown(store)
    assert shown == {_ROUTER: ("100.0%", "—", "—"), "1.1.1.1": ("100.0%", "—", "—")}
    assert " ".join(tips[_ROUTER][0]) == "Shown once there are 7 days of history. So far: 2 minutes."
    assert " ".join(tips[_ROUTER][1]) == "Shown once there are 30 days of history. So far: 2 minutes."
    store.close()


def test_a_column_fills_when_the_history_is_as_long(tmp_path, qt_app):
    """Each device by its own history: a TV of yesterday was not up for a month in an old home."""
    store = _watched(tmp_path, "old", router=8 * 24, tv=26)
    shown, tips = _shown(store)
    assert shown == {_ROUTER: ("100.0%", "100.0%", "—"), _NEW_TV: ("100.0%", "—", "—")}
    assert " ".join(tips[_ROUTER][1]).endswith("So far: 8 days.")
    assert " ".join(tips[_NEW_TV][0]).endswith("So far: 1 day.")
    store.close()


def test_the_month_does_not_wait_for_records_that_are_deleted(tmp_path, qt_app):
    """Records are kept for 30 days, and the PC was off over the weekend a month ago."""
    store = _watched(tmp_path, "month", router=27.5 * 24)
    assert _shown(store)[0] == {_ROUTER: ("100.0%", "100.0%", "100.0%")}
    store.close()


def test_a_verdict_rests_on_the_figures_that_are_shown(tmp_path, qt_app):
    """Down for an evening three days ago, and only the 24 hours can be seen: no "DEGRADED" beside 100 %."""
    from ui.pages.uptime_page import UptimePage
    store = _watched(tmp_path, "verdict", router=4 * 24)
    for ts in range(int(time.time()) - 76 * 3600, int(time.time()) - 60 * 3600, 60):
        store.record_device_state(_ROUTER, None, "router", "DOWN", None, ts=ts)
    page = UptimePage(store=store)
    page._refresh()
    assert page._table.item(0, 2).text() == "100.0%" and page._table.item(0, 3).text() == "—"
    assert "HEALTHY" in page._table.cellWidget(0, 5).text()
    page.deleteLater()
    store.close()


def test_the_weekly_mail_says_how_many_days_a_figure_covers(tmp_path):
    from modules.digest_builder import _uptime_table
    store = _watched(tmp_path, "mail", router=8 * 24, tv=50)
    words = _words(_uptime_table(store))
    assert "router 100.0% " in words and "tv 100.0% (2 days) " in words, words
    store.close()


def test_the_charts_count_devices_as_the_tile_above_them(tmp_path, qt_app):
    """15 devices in the tile, "the first 6 of 17 hosts" in the chart below it: the two internet
    addresses that the app checks were hosts there, without a word about what they are."""
    from ui.pages.history_page import HistoryPage, _HistoryRefreshWorker
    store = MetricStore(db_path=tmp_path / "count.db")
    now = int(time.time())
    for i in range(1, 16):
        for minute in range(5):
            store.record_rtt(f"192.168.1.{i}", 5.0, ts=now - minute * 60)
            store.record_device_state(f"192.168.1.{i}", None, None, "UP", 5.0, ts=now - minute * 60)
    for ip in _INTERNET:
        for minute in range(5):
            store.record_rtt(ip, 12.0, ts=now - minute * 60)
            store.record_device_state(ip, None, None, "UP", 12.0, ts=now - minute * 60)
    page = HistoryPage(store=None)
    page._on_history_data(_HistoryRefreshWorker(store, 24, "(all hosts)")._fetch())
    assert page._kpi_hosts._val.text() == "15"
    rtt, avail = page._rtt_card.ax, page._avail_card.ax
    for ax in (rtt, avail):
        assert ax.get_title().endswith(": the internet and the first 4 of 15 devices, choose one under Host"), ax.get_title()
    drawn = [t.get_text() for t in avail.get_yticklabels()][::-1]
    assert drawn == ["1.1.1.1 (internet)", "8.8.8.8 (internet)", "192.168.1.1", "192.168.1.2", "192.168.1.3", "192.168.1.4"]
    assert [t.get_text() for t in rtt.get_legend().get_texts()] == drawn
    offered = [page._host_combo.itemText(i) for i in range(page._host_combo.count())]
    assert offered[:4] == ["(all hosts)", "1.1.1.1 (internet)", "8.8.8.8 (internet)", "192.168.1.1"]
    assert offered[-1] == "192.168.1.15"

    # Choosing the internet asks for its address, and the answer keeps it chosen.
    page._host_combo.setCurrentIndex(2)
    assert page._chosen_host() == "8.8.8.8"
    page._on_history_data(_HistoryRefreshWorker(store, 24, page._chosen_host())._fetch())
    assert page._host_combo.currentText() == "8.8.8.8 (internet)"
    assert rtt.get_title() == "RTT History (ms)"
    page.deleteLater()
    store.close()
