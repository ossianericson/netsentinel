"""What a new user sees in the first ten minutes (session G1, tools/first_run_walk.py).

Each test is something that walk showed: the router last in a list sorted as text, two pages
that disagreed about a device, a green light for something never measured, a page name that
does not exist.
"""

import pytest

pytest.importorskip("PyQt6.QtWidgets")

HOME = [("192.168.1.104", "atlas.lan", "a4:c3:f0:aa:01:04", "Unknown Device"),     # a name that says nothing
        ("192.168.1.1", "router.lan", "50:91:e3:10:20:01", "Router / Gateway"),
        ("192.168.1.27", "camera.lan", "ec:71:db:aa:00:27", "IP Camera"),
        ("192.168.1.3", "upstairs.lan", "50:91:e3:10:20:03", "Mesh Network Node")]
IN_ORDER = ["192.168.1.1", "192.168.1.3", "192.168.1.27", "192.168.1.104"]


def _devices() -> list:
    from modules.rogue_device import DeviceInfo
    return [DeviceInfo(ip=ip, hostname=name, mac=mac, vendor="", device_type=kind,
                       risk_level="CLEAN") for ip, name, mac, kind in HOME]


def _close(widget) -> None:
    from PyQt6.QtWidgets import QApplication
    widget.deleteLater()
    for _ in range(3):
        QApplication.processEvents()


# ── Lists of devices ──────────────────────────────────────────────────────────

def test_addresses_sort_as_numbers_in_every_table_that_has_them(qt_app):
    """As text, .104 comes before .27 and .3 after it."""
    from PyQt6.QtCore import Qt
    from ui.tabs_helpers import _add_row, _table
    table = _table(["IP Address", "Name"])
    try:
        for ip, name, _mac, _kind in HOME:
            _add_row(table, [ip, name])
        table.sortItems(0, Qt.SortOrder.AscendingOrder)
        assert [table.item(r, 0).text() for r in range(4)] == IN_ORDER
        assert table.item(0, 1).text() == "router.lan", "the rest of the row came along"
    finally:
        _close(table)


@pytest.fixture
def inventory(qt_app):
    from modules.network_segments import NetworkSegment
    from ui.pages.inventory_page import InventoryPage
    page = InventoryPage(store=None)
    page.set_segments([NetworkSegment(id=1, name="Local Network", cidr="192.168.1.0/24", color="")])
    page.set_scan_devices(_devices())
    yield page
    _close(page)


def test_current_devices_start_with_the_router(inventory):
    table = inventory._snap_table
    assert [table.item(r, 2).text() for r in range(4)] == IN_ORDER


def test_the_segment_buttons_count_the_devices_of_this_scan(inventory):
    """On a first scan they read "All (0)" above a list of fifteen."""
    texts = [p.text() for p in inventory._seg_pills.values()]
    assert texts == ["All (4)", "Local Network (4)"]


def test_a_type_found_after_the_scan_reaches_this_page_too(inventory):
    """Devices said "Computer / Workstation"; here the same laptop stayed unidentified."""
    assert "1 device could not be identified" in inventory._unknown_device_lbl.text()
    inventory.update_device_type("A4-C3-F0-AA-01-04", "Computer / Workstation")
    table = inventory._snap_table
    row = next(r for r in range(4) if table.item(r, 2).text() == "192.168.1.104")
    assert table.item(row, 7).text().endswith("Computer / Workstation")
    assert inventory._unknown_device_prompt.isHidden(), "nothing is unidentified any more"


# ── The offer to read the router ──────────────────────────────────────────────

def _match(name, confidence, kind="router", pid="deco") -> dict:
    return {"plugin": {"id": pid, "name": name, "type": kind}, "confidence": confidence,
            "signals": []}


@pytest.fixture
def devices_page(qt_app):
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QFrame, QLabel
    from ui.plugin_page_mixin import _PluginPageMixin

    settings = QSettings("NetSentinel", "NetSentinel")
    for key in ("hardware/plugin_paths", "hardware/instances"):
        settings.remove(key)

    class _Page(_PluginPageMixin):
        _net_info = {"gateway": "192.168.1.1"}
        _m1_int_banner, _m1_int_lbl = QFrame(), QLabel()

    page = _Page()
    yield page, settings
    for key in ("hardware/plugin_paths", "hardware/instances"):
        settings.remove(key)
    _close(page._m1_int_banner)
    _close(page._m1_int_lbl)


def test_an_address_alone_names_no_brand(devices_page):
    """Every home with a router at 192.168.1.1 read "Hardware detected — <some brand>"."""
    page, _settings = devices_page
    page._on_hw_detected([_match("Netgear Router / Orbi", 0.4), _match("ASUS Router", 0.4)])
    assert page._m1_int_banner.isHidden()
    page._on_hw_detected([_match("TP-Link Deco Mesh", 0.85)])       # address and maker agree
    assert not page._m1_int_banner.isHidden()
    assert page._m1_int_lbl.text() == ("Your router looks like this one: TP-Link Deco Mesh. "
                                       "NetSentinel can also show its connected devices.")


def test_a_router_that_is_already_read_is_not_offered_again(devices_page):
    page, settings = devices_page
    settings.setValue("hardware/instances", '[{"ip": "192.168.1.1", "path": "x/other.py"}]')
    page._on_hw_detected([_match("TP-Link Deco Mesh", 0.85)])
    assert page._m1_int_banner.isHidden()
    settings.remove("hardware/instances")
    settings.setValue("hardware/plugin_paths", ["C:/p/deco_plugin.py"])
    page._check_integration_banner()
    assert page._m1_int_banner.isHidden()


# ── Home, before anything was measured ────────────────────────────────────────

@pytest.fixture
def home(qt_app):
    from ui.pages.home_page import HomePage
    page = HomePage()
    yield page
    _close(page)


def _colour(label) -> str:
    import re
    return re.search(r"(?<![-\w])color:\s*([^;]+);", label.styleSheet())[1]


def test_nothing_is_green_before_it_was_measured(home):
    from ui import styles as _s
    for card, says in ((home._speed_card, "not tested yet"),
                       (home._stability_card, "not measured yet"),
                       (home._devices_card, "not scanned yet")):
        assert card._sub_lbl.text() == says
        assert _colour(card._dot_lbl) == _s.TEXT_MUTED, card._title_lbl.text()


def test_the_grade_ring_waits_for_a_grade(home):
    assert home._grade_circle.isHidden(), "an empty ring with a dash in it"
    home.on_grade("N/A", 0.0)
    assert home._grade_circle.isHidden()
    home.on_grade("B", 82.0)
    assert not home._grade_circle.isHidden()


@pytest.mark.parametrize("suggestion, colour", [
    ({"text": "Check your devices for security problems.", "priority": "high"}, "ACCENT"),
    ({"text": "2 high-risk devices found", "priority": "high", "problem": True}, "RED"),
])
def test_a_step_to_take_is_not_red(home, suggestion, colour):
    """Under a green "All clear" the next step had a red dot."""
    from PyQt6.QtWidgets import QLabel
    from ui import styles as _s
    home.set_device_count(4)
    home.set_suggestions([{"action_key": "k", "action_label": "Go →", "target": "Devices",
                           **suggestion}])
    dot = next(lbl for lbl in home._suggestions_card.findChildren(QLabel) if lbl.text() == "●")
    assert _colour(dot) == getattr(_s, colour)


def test_the_engine_marks_only_findings_as_problems():
    from modules.suggestion_engine import SuggestionContext, compute_suggestions
    import dataclasses
    needed = {f.name: 0 for f in dataclasses.fields(SuggestionContext)
              if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
    context = SuggestionContext(**needed)
    context = dataclasses.replace(context, high_risk_count=2)
    marked = [s["text"] for s in compute_suggestions(context) if s.get("problem")]
    assert len(marked) == 1 and marked[0].startswith("2 high-risk devices")


def test_the_alerts_sentence_is_true(home):
    """ "configure alerts in Settings" sent people to a page without them; they are on."""
    assert "Settings" not in home._no_alerts_lbl.text()
    assert "goes down" in home._no_alerts_lbl.text()


@pytest.mark.parametrize("seconds, text", [
    (20, "last 1 min"), (40 * 60, "last 40 min"), (5 * 3600, "last 5 h"), (7 * 86400, "last 7 days")])
def test_the_health_line_says_how_far_back_it_goes(seconds, text):
    from ui.widgets.health_status_card import _span_text
    assert _span_text(seconds) == text


def test_the_verdict_has_no_empty_bar_before_there_is_a_history(qt_app):
    """"No history yet" stood in a white bar across the green card, on every first day."""
    import time
    from ui.widgets import health_status_card as card_module
    was = card_module._load_history()
    card_module._save_history([])
    card = card_module.HealthStatusCard()
    try:
        assert card._sparkline.isHidden()
        now = int(time.time())
        card_module._save_history([{"ts": now - 7200, "score": 90, "state": "green"},
                                   {"ts": now, "score": 95, "state": "green"}])
        card._sparkline.refresh()
        assert not card._sparkline.isHidden()
    finally:
        card_module._save_history(was)
        _close(card)


# ── Pages that spoke about something that does not exist ─────────────────────

@pytest.fixture
def threats(qt_app, tmp_path, monkeypatch):
    from modules import threat_intel
    from ui.pages.threat_intel_page import ThreatIntelPage
    monkeypatch.setattr(threat_intel, "_cache_dir", lambda: tmp_path)
    page = ThreatIntelPage()
    yield page, tmp_path
    _close(page)


def _kpi(frame) -> str:
    from PyQt6.QtWidgets import QLabel
    return frame.findChild(QLabel, "kpi_value").text()


def test_a_list_that_was_never_downloaded_has_no_update_time(threats, monkeypatch):
    """ "LAST UPDATED 05:21:07" and "0 indicator(s) loaded from cache" on a new install."""
    from datetime import datetime
    from modules.threat_intel import ThreatIntelDB

    class _OnWindows(datetime):
        """There the first day of 1970 has no timestamp()."""
        def timestamp(self):
            if self.year < 1971:
                raise OSError(22, "Invalid argument")
            return super().timestamp()

    monkeypatch.setattr("ui.pages.threat_intel_page.datetime", _OnWindows)
    page, _folder = threats
    page._on_db_ready(ThreatIntelDB.from_cache(), from_cache=True)
    assert _kpi(page._kpi_updated) == "Never"
    assert page._status_lbl.text().startswith("No threat list on this PC yet. Click Update Feeds")


def test_a_saved_list_shows_when_it_was_downloaded(threats):
    import os
    from datetime import datetime
    from modules.threat_intel import FEEDS, ThreatEntry, ThreatIntelDB, newest_saved_list
    page, folder = threats
    assert newest_saved_list(folder) == 0.0
    for feed, when in zip(FEEDS, (1_700_000_000, 1_700_600_000)):
        path = folder / feed["filename"]
        path.write_text("x", encoding="utf-8")
        os.utime(path, (when, when))
    assert newest_saved_list(folder) == 1_700_600_000
    entry = ThreatEntry(indicator="203.0.113.9", itype="ip", categories=[], source="x",
                        confidence=80, last_seen="")
    page._on_db_ready(ThreatIntelDB.from_entries([entry]), from_cache=True)
    assert _kpi(page._kpi_updated) == datetime.fromtimestamp(1_700_600_000).strftime("%Y-%m-%d")


def test_no_sentence_names_a_page_that_is_not_in_the_menu():
    """ "Run 'Devices on Network' scan first", "in Device Fingerprinter": there is no such page."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    hits = [f"{p.relative_to(root)}:{n}" for folder in ("ui", "modules", "workers")
            for p in (root / folder).rglob("*.py")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if ("Devices on Network' " in line or "Devices on Network tab" in line
                or "in Device Fingerprinter" in line or "on the Modem page" in line)
            and not line.lstrip().startswith("#")]
    assert hits == []


# ── Help & Reference, the page that a newcomer opens ──────────────────────────

@pytest.fixture
def help_page(qt_app):
    from types import SimpleNamespace
    from ui.help_tab import build_help_tab
    page = build_help_tab(SimpleNamespace(
        _open_settings_dialog=lambda: None, _check_for_updates=lambda: None))
    yield page
    _close(page)


@pytest.mark.parametrize("width", [860, 1000, 1500])
def test_every_line_of_the_help_page_can_be_read(help_page, qt_app, width):
    """ "…find out why my …", "…prove to my ISP the …": 20 of 21 wishes were cut off, and so were
    the longest texts of What's New."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QTableWidget
    help_page.resize(width, 700)
    help_page.show()
    for _ in range(3):
        qt_app.processEvents()
    tables = help_page.findChildren(QTableWidget)
    assert len(tables) >= 6
    for table in tables:
        assert table.columnWidth(0) >= table.sizeHintForColumn(0)
        room = table.columnWidth(1) - 22        # 2 x 8 px padding and Qt's 2 x 3 px
        for row in range(table.rowCount()):
            text = table.item(row, 1).text()
            needs = table.fontMetrics().boundingRect(0, 0, room, 9999, Qt.TextFlag.TextWordWrap, text)
            assert table.rowHeight(row) >= needs.height() + 8, text
        assert table.height() >= table.verticalHeader().length()
        assert table.columnWidth(0) + table.columnWidth(1) <= table.width()


def test_the_help_page_sends_nobody_to_a_page_that_does_not_exist():
    import html
    import inspect
    import re
    from ui import help_tab
    from ui.nav.labels import NavLabel
    text = html.unescape(re.sub(r'"\s*\n\s*f?"', "", inspect.getsource(help_tab.build_help_tab)))
    named = re.findall(r"(?:Open|open|Go to|on) <b>([^<]+)</b>", text)
    assert len(named) >= 4
    pages = {str(label) for label in NavLabel}
    assert [n for n in named if n.split(" → ")[0] not in pages] == []


# ── The Dashboard's connection tiles ──────────────────────────────────────────

@pytest.fixture
def latency(qt_app):
    from ui.widgets.overview_tile import RttSummaryTile
    tile = RttSummaryTile()
    yield tile
    _close(tile)


def test_one_lost_ping_is_not_fifty_percent_loss(latency):
    for _ in range(9):
        latency.update_cycle({"8.8.8.8": 12.0, "1.1.1.1": 11.0})
    latency.update_cycle({"8.8.8.8": -1.0, "1.1.1.1": 11.0})
    assert latency._loss_lbl.text() == "5%"


def test_an_address_this_network_blocks_is_not_lost(latency):
    for _ in range(3):
        latency.update_cycle({"8.8.8.8": -1.0, "1.1.1.1": 11.0})
    assert latency._loss_lbl.text() == "0%"


def test_without_internet_everything_is_lost(latency):
    latency.update_cycle({"8.8.8.8": 12.0, "1.1.1.1": 11.0})
    for _ in range(12):
        latency.update_cycle({"8.8.8.8": -1.0, "1.1.1.1": -1.0})
    assert (latency._loss_lbl.text(), latency._rtt_lbl.text()) == ("100%", "–")


def test_the_dns_tile_counts_in_words(qt_app):
    from ui.widgets.overview_tile import DnsStabilityTile
    tile = DnsStabilityTile()
    try:
        tile._on_result(3.0)
        assert tile._status_lbl.text() == "Measured once so far"
        tile._on_result(5.0)
        assert tile._status_lbl.text() == "Average of the last 2 checks: 4 ms"
        tile._on_result(-1.0)
        tile._on_result(-1.0)
        assert tile._lat_lbl.text() == "No answer"
        assert tile._status_lbl.text() == "Your DNS server did not answer 2 checks in a row"
    finally:
        _close(tile)
