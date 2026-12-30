"""Everyday use (plan of 2026-12-21, G2), found with a year of data and by reading every message
that people see as somebody who has never heard of RTT. Each test fails on the code before it."""
import re
import sys
import time

import pytest

from modules.metric_store import MetricStore

_DAY = 86400


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "home.db")
    yield s
    s.close()


def _home_with_guests(store, here=3, gone=5):
    """`here` devices from the last scan and `gone` guests of the last year, whose absence was
    found long ago."""
    now = int(time.time())
    for i in range(here):
        store.upsert_known_device(f"00:11:32:aa:00:{i:02x}", ip=f"192.168.1.{10 + i}",
                                  hostname=f"device-{i}", ts=now - 60)
        store.set_presence_state(f"00:11:32:aa:00:{i:02x}", "present")
    for i in range(gone):
        left = now - (20 + 30 * i) * _DAY
        store.upsert_known_device(f"9a:00:00:00:00:{i:02x}", ip=f"192.168.1.{130 + i}",
                                  hostname=f"guest-{i}", ts=left)
        store.set_presence_state(f"9a:00:00:00:00:{i:02x}", "absent", gone_notified_ts=left + 3700)
    return now


# ── How many devices: those that are there, not every guest of the year ───────

def test_a_quiet_day_names_the_devices_that_are_there(store):
    """The message called a method that the store does not have, so it always said "0 devices"."""
    from modules.quiet_notifier import ENABLED_KEY, NOTIFY_HOUR_KEY, check_and_maybe_notify
    _home_with_guests(store)
    said = check_and_maybe_notify(store, {ENABLED_KEY: True, NOTIFY_HOUR_KEY: 0}.get, lambda k, v: None)
    assert said.device_count == 3
    assert said.sub_text.startswith("3 devices ")


def test_the_share_card_counts_the_devices_that_are_there(store):
    from modules.diagnostic_card import build_card_data, build_card_data_from_diagnosis
    _home_with_guests(store)
    for card in (build_card_data(None, None, store), build_card_data_from_diagnosis(None, store)):
        assert card.device_count == 3
        assert "  3 devices  " in card.score_line, card.score_line


def test_the_browser_dashboard_knows_who_is_there(store):
    """It counted every device ever seen, and called each of them "authorized", strangers too:
    nothing in the app ever sets that."""
    from modules.web_dashboard import build_html
    _home_with_guests(store)
    rows = store.query_known_devices_summary()
    assert [r["on_network"] for r in rows] == [True] * 3 + [False] * 5
    page = build_html("key")
    assert "devs.filter(d => d.on_network).length" in page
    assert "authorized" not in page.lower()


def test_a_database_from_before_presence_counts_the_devices_of_the_last_day(store):
    now = int(time.time())
    store.upsert_known_device("00:11:32:aa:00:01", ip="192.168.1.10", ts=now - 3600)
    store.upsert_known_device("9a:00:00:00:00:01", ip="192.168.1.130", ts=now - 40 * _DAY)
    assert store.count_devices_on_network() == 1


def test_the_weekly_summary_counts_like_the_weekly_mail(store, qt_app):
    """ "Alerts fired" had the "back online" messages in it, "Known devices" every guest."""
    from modules.digest_builder import build_digest_html
    from ui.pages.notif_extra_channels import _NotifExtraChannelsMixin
    now = _home_with_guests(store)
    for i in range(3):
        store.record_alert_fired("Host Down", "192.168.1.10", "CRITICAL", "device-0 went offline",
                           ts=now - i * _DAY - 1000, rule_type="HOST_DOWN")
        store.record_alert_fired("Host Down", "192.168.1.10", "HEALTHY", "device-0 is back online",
                           ts=now - i * _DAY - 500, rule_type="HOST_DOWN", is_resolution=True)
    page = type("Page", (_NotifExtraChannelsMixin,), {})()
    page._store = store
    text = page._generate_weekly_summary()
    assert re.search(r"Alerts:\s+3\n", text) and re.search(r"Devices on the network:\s+3\n", text), text
    assert re.search(r'Alerts</div><div class="value">3<', build_digest_html(store))


# ── Inventory Changes: who joined and who left ────────────────────────────────

def test_an_update_does_not_report_every_guest_of_the_year_as_gone_today(store):
    """Before v2.6.0 a row had no presence. The first scan after the update read that as "never
    reported": "18 device(s) gone" in the status bar and 18 LEFT rows with today's time."""
    from modules.device_tracker import DeviceTracker
    now = int(time.time())
    here = {"mac": "00:11:32:aa:00:01", "ip": "192.168.1.10", "hostname": "nas"}
    store.upsert_known_device(here["mac"], ip=here["ip"], hostname="nas", ts=now - 7200)
    for i in range(5):
        mac, left = f"9a:00:00:00:00:{i:02x}", now - (3 + 30 * i) * _DAY
        store.upsert_known_device(mac, ip=f"192.168.1.{130 + i}", ts=left)
        if left > now - 30 * _DAY:      # the store forgets events after a month
            store.record_device_event(f"192.168.1.{130 + i}", "LEFT", mac=mac, ts=left + 3700)
    # One that left while the old version was still running, and was not reported yet
    store.upsert_known_device("9a:00:00:00:00:99", ip="192.168.1.199", ts=now - 5000)
    tracker = DeviceTracker(store)
    first = tracker.process_scan([here])
    assert [d.mac for d in first.gone_devices] == ["9a:00:00:00:00:99"]
    (left,) = store.query_device_events(hours=1, event_types=["LEFT"])
    assert left.detail == "Last seen " + time.strftime("%d %b %H:%M", time.localtime(now - 5000))
    assert len(store.query_device_events(hours=1, event_types=["LEFT"])) == 1
    assert store.count_devices_on_network() == 1
    assert tracker.process_scan([here]).gone_devices == []


@pytest.fixture
def no_filter_chosen_yet(qt_app, store_setting):
    store_setting("inventory/event_types", "")


@pytest.fixture
def inventory(store, no_filter_chosen_yet):
    """The page after a normal day: one device joined, one left, and 40 slow answers."""
    from ui.pages.inventory_page import InventoryPage
    now = int(time.time())
    for i, name in enumerate(("iphone-anna", "guest", "camera", "nas")):
        store.upsert_known_device(f"00:11:32:aa:00:{i:02x}", ip=f"192.168.1.{30 + i}", hostname=name)
    store.record_device_event("192.168.1.30", "JOINED", mac="00:11:32:aa:00:00", ts=now - 4000)
    store.record_device_event("192.168.1.31", "LEFT", mac="00:11:32:aa:00:01", ts=now - 3000)
    for i in range(20):
        store.record_device_event("192.168.1.32", "DEGRADED", mac="00:11:32:aa:00:02", ts=now - 2000 - i * 60)
        store.record_device_event("192.168.1.32", "RECOVERED", mac="00:11:32:aa:00:02", ts=now - 1990 - i * 60)
    made = []

    def make():
        page = InventoryPage(store=store)
        page.show()
        made.append(page)
        return page

    yield make
    for page in made:
        page.close(); page.deleteLater()


def _listed(page):
    return [page._table.item(r, 2).text() for r in range(page._table.rowCount())]


def test_inventory_changes_shows_first_who_joined_and_who_left(inventory):
    """186 of the 188 rows of a day were slow answers of the same few devices (Ossian's choice of
    2026-12-24: joined and left only, the rest one click away, and the choice is remembered)."""
    page = inventory()
    assert sorted(_listed(page)) == ["JOINED", "LEFT"]
    assert page._filter_note.isVisible()
    assert page._filter_note.text().startswith("40 other events are hidden by the filter above.")
    page._filter_note.linkActivated.emit("all")
    assert len(_listed(page)) == 42 and not page._filter_note.isVisible()
    assert all(box.isChecked() for box in page._type_checks.values())
    page._type_checks["DEGRADED"].setChecked(False)
    assert len(_listed(page)) == 22
    again = inventory()             # the next start of the app
    assert len(_listed(again)) == 22 and not again._type_checks["DEGRADED"].isChecked()


def test_an_empty_list_of_changes_says_why(store, no_filter_chosen_yet):
    from ui.pages.inventory_page import InventoryPage
    store.upsert_known_device("00:11:32:aa:00:02", ip="192.168.1.32", hostname="camera")
    store.record_device_event("192.168.1.32", "DEGRADED", mac="00:11:32:aa:00:02")
    page = InventoryPage(store=store)
    page.show()
    assert page._content_stack.currentIndex() == 1 and _listed(page) == []
    assert page._filter_note.text().startswith(
        "No device joined or left in the last 24 hours. 1 other event is hidden by the filter above.")
    page.close(); page.deleteLater()


def test_show_all_shows_all(inventory, store):
    """Also what a chosen tag leaves out, and the tag then looks as it is: not chosen."""
    page = inventory()
    store.update_device_ha_info("00:11:32:aa:00:01", tags="kids")
    page._refresh()
    page._tag_chips["kids"].setChecked(True)
    assert _listed(page) == ["LEFT"] and "Show all" in page._filter_note.text()
    assert page._tag_chips["kids"].styleSheet() == page._tag_chip_style(True)
    page._filter_note.linkActivated.emit("all")
    assert len(_listed(page)) == 42 and page._filter_note.isHidden()
    assert not page._tag_chips["kids"].isChecked()
    assert page._tag_chips["kids"].styleSheet() == page._tag_chip_style(False)


def test_an_address_opens_its_device_also_when_the_list_shows_a_name(inventory, store):
    """ "View" on an alert, the command palette, the device card and the DHCP page bring an address.
    It was compared with the name in the list, so for every named device nothing happened."""
    page = inventory()
    page.select_device("192.168.1.31")
    assert page._table.item(page._table.currentRow(), 3).text() == "guest"
    assert page._device_drawer.isVisible() and page._device_drawer._mac_lbl.text() == "00:11:32:aa:00:01"
    page.select_device("192.168.1.32")          # its events are of a kind that is not shown
    assert page._table.item(page._table.currentRow(), 3).text() == "camera"
    assert page._device_drawer._mac_lbl.text() == "00:11:32:aa:00:02"
    page.select_device("192.168.1.33")          # known, and nothing ever happened to it
    assert page._device_drawer._mac_lbl.text() == "00:11:32:aa:00:03"


# ── What happened, in words and with a name ───────────────────────────────────

_EVENTS = (("JOINED", "iphone-anna joined"), ("LEFT", "iphone-anna left"),
           ("DOWN", "iphone-anna stopped answering"), ("UP", "iphone-anna is back"),
           ("DEGRADED", "iphone-anna answers slowly"), ("RECOVERED", "iphone-anna is back to normal"))


def _store_with(store, event_type):
    mac = "f0:18:98:aa:01:01"
    store.upsert_known_device(mac, ip="192.168.1.30", hostname="iphone-anna")
    store.record_device_event("192.168.1.30", event_type, mac=mac, detail="RTT 300 ms")
    store.record_alert_fired("Device Down", "192.168.1.20", "CRITICAL",
                             "diskstation stopped answering 5 min ago.  → Check its power  → Look at its cable",
                             rule_type="HOST_DOWN")
    return store


@pytest.mark.parametrize("event_type,sentence", _EVENTS)
def test_a_device_event_is_a_sentence_on_every_page(store, qt_app, event_type, sentence):
    """The Dashboard read "[device] 192.168.1.30 degraded" and "192.168.1.30 RECOVERED", the
    timeline "Device LEFT: 192.168.1.30", each with colours for event names that do not exist."""
    from PyQt6.QtWidgets import QLabel
    from ui import styles
    from ui.pages.timeline_page import TimelinePage
    from ui.widgets.overview_tile import EventFeedTile, RecentEventsTile
    _store_with(store, event_type)
    feed, recent, page = EventFeedTile(store=store), RecentEventsTile(store=store), TimelinePage(store)
    feed.refresh(); recent.refresh()
    said = {
        "event feed": [lbl.text() for lbl in feed._event_labels],
        "recent events": [lbl.text() for lbl in recent.findChildren(QLabel)],
        "timeline": [e.title for e in page._events],
    }
    for place, texts in said.items():
        assert any(sentence in t for t in texts), (place, texts)
        assert not any(event_type in t for t in texts), (place, texts)
    assert any("diskstation stopped answering 5 min ago." in t and "→" not in t for t in said["event feed"])
    assert not any("HOST_DOWN" in t for texts in said.values() for t in texts)
    good = event_type in ("JOINED", "UP", "RECOVERED")
    row = next(lbl for lbl in feed._event_labels if sentence in lbl.text())
    assert (styles.GREEN in row.styleSheet()) == good
    ev = next(e for e in page._events if e.title == sentence)
    assert ev.severity == ("info" if good else "warn") and "192.168.1.30" in ev.detail
    for w in (feed, recent, page):
        w.deleteLater()


def test_every_event_that_the_app_stores_has_words():
    """A new event type needs a sentence: nothing else may print the database's word."""
    from modules.availability_monitor import AvailabilityMonitor
    from ui.device_labels import DEVICE_EVENTS
    states = ("UP", "DOWN", "DEGRADED")
    derived = {AvailabilityMonitor._event_for_transition(a, b) for a in states for b in states}
    assert {"JOINED", "LEFT"} | derived <= set(DEVICE_EVENTS)


# ── The window never stands still without a word ──────────────────────────────

def test_the_window_stays_alive_while_the_pdf_is_made(store, qt_app, tmp_path, monkeypatch):
    """Edge needs two to four seconds to print the report, and the whole window waited for it."""
    import threading
    from pathlib import Path
    from PyQt6.QtTest import QTest
    from modules import report_exporter
    from tests._wait import until
    from ui.pages.reports_page import ReportsPage
    printed, started, said = threading.Event(), threading.Event(), []

    def slow_browser(path, **_k):
        started.set()
        printed.wait(5)
        Path(path).write_bytes(b"%PDF-1.4")

    monkeypatch.setattr(report_exporter, "save_pdf_report", slow_browser)
    monkeypatch.setattr("ui.pages.reports_page.QFileDialog.getSaveFileName",
                        staticmethod(lambda *a, **k: (str(tmp_path / "report.pdf"), "")))
    monkeypatch.setattr("ui.widgets.toast.ToastManager.show", staticmethod(lambda m, *a, **k: said.append(m)))
    page = ReportsPage(store)
    before = time.monotonic()
    page._export_pdf()
    assert time.monotonic() - before < 2, "the click did not come back until the PDF was there"
    until(started.is_set)
    QTest.qWait(50)
    assert not page._btn_pdf.isEnabled() and page._btn_pdf.text() == "Making the PDF…"
    assert said == []
    printed.set()
    until(page._btn_pdf.isEnabled)
    assert page._btn_pdf.text() == "Export PDF" and (tmp_path / "report.pdf").exists()
    assert len(said) == 1 and "report.pdf" in said[0]
    assert page._report_list.item(0).text() == str(tmp_path / "report.pdf")
    page.deleteLater()


# ── What's Wrong? ─────────────────────────────────────────────────────────────

@pytest.fixture
def a_line(monkeypatch):
    """What each step of a diagnosis finds; every step that gets no answer takes half a second."""
    from modules import network_diagnostics as nd
    state = {"router": True, "internet": False, "dns": True, "asked": []}

    def ping(host, stop_event=None):
        up = state["router"] if host == "192.168.1.1" else state["internet"]
        if not up:
            time.sleep(0.5)
        return (2.0 if up else -1.0), host

    def web(_url):
        if state["internet"] and state["dns"]:
            return 200, 20.0
        time.sleep(0.5)
        return 0, -1.0

    def asked(name, value):
        return lambda *a, **k: (state["asked"].append((name, k.get("max_hops"))), value)[1]

    monkeypatch.setattr(nd, "_ping_host", ping)
    monkeypatch.setattr(nd, "_http_check", web)
    monkeypatch.setattr(nd, "run_dns_benchmark", lambda stop_event=None: [
        nd.DnsResult("System DNS", "google.com", status="OK" if state["dns"] else "FAIL")])
    monkeypatch.setattr(nd, "_get_public_ip", asked("public ip", "203.0.113.7"))
    monkeypatch.setattr(nd, "_speed_test", asked("download", 50.0))
    monkeypatch.setattr(nd, "_dns_leak_test", asked("leak", nd.DnsLeakResult()))
    monkeypatch.setattr(nd, "_traceroute", asked("route", [nd.TraceHop(1, "192.168.1.1", 2.0)]))
    return state


def test_without_internet_the_answer_comes_soon(a_line):
    """ "I can't connect at all" took two and a half minutes on Windows: every step waited out its
    time limit, also those that cannot find anything without a connection."""
    from modules.network_diagnostics import scan
    start = time.monotonic()
    result = scan(gateway_ip="192.168.1.1")
    assert time.monotonic() - start < 1.8, "the checks ran one after the other"
    assert a_line["asked"] == []
    assert result.plain_verdict.startswith("❌ No internet connection. Your router answers, but nothing beyond")
    assert result.dns_leak.not_testable and "no internet connection" in result.dns_leak.plain_verdict
    a_line["router"] = False            # it may only ignore ping: the first hop of a route tells
    assert "Your router answers" in scan(gateway_ip="192.168.1.1").plain_verdict
    assert a_line["asked"] == [("route", 2)]


def test_dead_dns_is_not_called_no_internet(a_line):
    """Every ping came back and the page read "No internet connectivity detected"."""
    from modules.network_diagnostics import scan
    a_line.update(internet=True, dns=False)
    verdict = scan(gateway_ip="192.168.1.1").plain_verdict
    assert verdict.startswith("❌ The internet answers, but no web page opens: your DNS server")


def _diag(gateway=2.0, outside=12.0, web="OK", dns="OK"):
    from types import SimpleNamespace as N
    return N(gateway_ip="192.168.1.1", trace_hops=[], dns_leak=None, download_mbps=50.0,
             ping_results=[N(host="Gateway", ip="192.168.1.1", rtt_ms=gateway), N(host="1.1.1.1", ip="1.1.1.1", rtt_ms=outside)],
             http_results=[N(url="x", status=web)], dns_results=[N(server="System DNS", status=dns), N(server="Cloudflare", status=dns)])


def test_nothing_wrong_names_only_what_was_measured(qt_app):
    """After "I can't connect at all", which never listens for either, the page read "No broadcast
    storms · No rogue devices · No network loops"; without Npcap nothing can listen at all."""
    from modules.root_cause_correlator import correlate
    from ui.pages.diagnosis_page import DiagnosisPage
    page = DiagnosisPage(store=None)
    page.preset_symptom("noconn")
    page._show_result(correlate(diag_result=_diag()))
    said = page._verdict_text.text()
    assert "your router answers  ·  the internet answers  ·  website names are found (DNS)." in said
    assert "storm" not in said and "loop" not in said and "rogue" not in said.lower()
    assert said.startswith("This device is online. If only one app or website fails")
    from types import SimpleNamespace as N
    page.preset_symptom("dropping")
    result = correlate(diag_result=_diag(), storm_result=N(storm_level="CLEAN", top_sources=[], bcast_per_sec=0.0), stp_bpdus=[])
    page._show_result(result)
    assert "no broadcast storm  ·  no network loop." in page._verdict_text.text()
    result = correlate(diag_result=_diag(), storm_result=N(storm_level="UNKNOWN", top_sources=[], bcast_per_sec=0.0))
    result.not_checked = ["broadcast storms", "network loops"]
    page._show_result(result)
    needs = {"win32": "administrator rights and Npcap", "linux": "the right to listen to the network"}.get(
        sys.platform, "administrator rights")
    assert (f"Not checked: broadcast storms and network loops. That needs {needs}."
            in page._verdict_text.text())
    page.deleteLater()


def test_what_another_check_does_not_look_at_is_not_resolved(qt_app):
    """ "slow" found a fault; "I can't connect at all" does not test for it and read "1 resolved"."""
    from modules.root_cause_correlator import CorrelatedFinding, CorrelationResult
    from ui.pages.diagnosis_page import DiagnosisPage
    page = DiagnosisPage(store=None)
    page._symptom = "slow"
    page._show_result(CorrelationResult(findings=[CorrelatedFinding(
        source="s", category="c", severity="MEDIUM", headline="h", detail="", remediation="")]))
    page._symptom = "noconn"
    page._show_result(CorrelationResult())
    assert page._diff_lbl.isHidden()
    page._symptom = "slow"
    page._show_result(CorrelationResult(findings=[CorrelatedFinding(
        source="s", category="c", severity="MEDIUM", headline="h", detail="", remediation="")]))
    page._show_result(CorrelationResult())
    assert "1 resolved" in page._diff_lbl.text() and not page._diff_lbl.isHidden()
    page.deleteLater()


def test_a_dead_line_has_one_answer_in_the_words_of_the_alert():
    """Without internet the page gave three: the provider, "the internet link keeps dropping" and
    "new connections often need a second try"."""
    from modules import layer_watch as lw
    from modules.root_cause_correlator import correlate
    dead = [lw.ProbeRound(ts=1000 + 2 * i, gateway_ping=True, modem_tcp=None, public_ping=False,
                          dns_system=False, dns_direct=False, tcp_internet=False, web_check=False)
            for i in range(20)]
    result = correlate(diag_result=_diag(outside=-1.0, web="FAIL", dns="FAIL"),
                       layer_watch=lw.build_result(dead, duration_s=60))
    assert [f.category for f in result.findings] == ["External ISP Issue"]
    assert result.plain_summary.startswith("Your internet connection is down. Your router answers, but nothing beyond it does")
    # It came back during the watch: then the drops are news.
    back = dead[:10] + [lw.ProbeRound(ts=1020 + 2 * i, gateway_ping=True, modem_tcp=None, public_ping=True,
                                      dns_system=True, dns_direct=True, tcp_internet=True, web_check=True) for i in range(10)]
    result = correlate(diag_result=_diag(outside=-1.0, web="FAIL", dns="FAIL"),
                       layer_watch=lw.build_result(back, duration_s=60))
    assert "Internet Link Dropping (Modem or ISP)" in [f.category for f in result.findings]


def test_dead_dns_is_said_once_and_in_words(monkeypatch):
    """The answer read "DNS lookup failed on: System DNS, Cloudflare, Google", with "connections are
    being cut beyond your router" beside it: a name that is not found was counted as a lost packet."""
    from modules import layer_watch as lw
    from modules.root_cause_correlator import correlate
    monkeypatch.setattr("modules.utils_net.get_network_info", lambda: {"gateway": "192.168.1.1"})
    monkeypatch.setattr(lw, "find_modem_host", lambda *a, **k: None)

    def nothing_found(*_a, **_k):
        raise OSError("name not found")

    monkeypatch.setattr(lw.socket, "getaddrinfo", nothing_found)
    assert lw._resolve_context(None, None).tcp_targets == {"1.1.1.1": "1.1.1.1", "8.8.8.8": "8.8.8.8"}
    rounds = [lw.ProbeRound(ts=1000 + 2 * i, gateway_ping=True, modem_tcp=None, public_ping=True,
                            dns_system=False, dns_direct=False, tcp_internet=True, web_check=False) for i in range(20)]
    result = correlate(diag_result=_diag(web="FAIL", dns="FAIL"), layer_watch=lw.build_result(rounds, duration_s=60))
    assert [f.headline for f in result.findings] == ["Website names are not found: no DNS server answers"]
    assert result.findings[0].remediation.startswith("Restart your router")


def test_a_connection_that_failed_is_not_called_slow(qt_app, store):
    """ "6 connections timed step by step, 6 slow": all six had been refused within a second."""
    from types import SimpleNamespace
    from modules.connection_timing import SetupTiming
    from ui.pages.diagnosis_page import DiagnosisPage
    page = DiagnosisPage(store=store)
    refused = SetupTiming(ts=1.0, host="www.example.com", namelookup_ms=1, connect_ms=2, appconnect_ms=-1,
                          starttransfer_ms=-1, failed_stage="tls", failed_ms=9)
    slow = SetupTiming(ts=2.0, host="www.example.com", namelookup_ms=10, connect_ms=1060,
                       appconnect_ms=1100, starttransfer_ms=1140)
    page._watch_last = SimpleNamespace(elapsed_s=60.0, drops=0, lost_syn_pct=None)
    for timed, words in (([refused] * 2, "2 connections timed step by step, 2 failed"),
                         ([refused, slow, slow], "3 connections timed step by step, 1 failed, 2 slow")):
        page._watch_setups = timed
        page._show_watch_card()
        assert words + " — see" in page._watch_summary.text()
    page.deleteLater()


def test_no_answer_asks_for_a_button_that_is_not_there():
    """ "After making this change, click Rescan": these pages have "Run Again" and "Verify this fix"."""
    import inspect
    from modules import root_cause_correlator
    assert "Rescan" not in inspect.getsource(root_cause_correlator)


def test_one_lost_ping_is_no_dropped_connection():
    """One of 30 pings was lost on a home line, connections opened in the same second, and the
    answer was "High: The internet link keeps dropping (modem or ISP)"."""
    from modules import layer_watch as lw
    from modules.root_cause_correlator import correlate
    fine = dict(gateway_ping=True, modem_tcp=None, public_ping=True, dns_system=True, dns_direct=True,
                tcp_internet=True, web_check=True)
    rounds = [lw.ProbeRound(ts=1000 + 2 * i, **{**fine, **({"public_ping": False} if i == 9 else
                                                            {"gateway_ping": False} if i == 20 else {})})
              for i in range(30)]
    result = correlate(diag_result=_diag(), layer_watch=lw.build_result(rounds, duration_s=60))
    assert result.findings == [] and result.plain_summary.startswith("No drops in 60 s of watching")
    rounds[9] = lw.ProbeRound(ts=1018, **{**fine, "public_ping": False, "tcp_internet": False})
    result = correlate(diag_result=_diag(), layer_watch=lw.build_result(rounds, duration_s=60))
    assert [f.headline for f in result.findings] == ["The internet link dropped once (modem or ISP)"]
