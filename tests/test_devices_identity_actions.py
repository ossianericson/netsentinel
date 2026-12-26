"""
Devices table: the device is the unit (product-surface audit 2026-12-08, Step 2).

D1  Double-click opens the device popover, looked up by the row's MAC — never
    the admin-only Port Scan page.
D2  Geolocation and AbuseIPDB are offered only for a public internet address;
    neither service can answer for a home-network address.
D3  "Rename…" and "Change type…" sit at the top of the row menu, and a Name
    column (the same name alerts use, RULE-ALERT3) is shown first. Names the
    user typed are in full colour, names the app worked out are grey.

Driven through the real mixin slots and a real MetricStore; only the modal
dialogs' exec() and the menu's exec() are answered by the test.
"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QApplication, QDialog, QLineEdit, QMenu, QTableWidgetItem, QWidget
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.metric_store import MetricStore
from ui import styles as _s
from ui.tabs_helpers import _add_row
from ui.tabs_scan import _M1_NAME_COL, _ScanTabsMixin

MAC = "5c:93:a2:5c:47:19"
LAN_IP = "192.168.68.68"


class _Popover:
    def __init__(self):
        self.calls = []

    def show_for(self, key, pos):
        self.calls.append(key)


class _Host(QWidget, _ScanTabsMixin):
    def __init__(self, store, rows):
        super().__init__()
        self._store = store
        self._m1_result = None
        self._m1_chip = "all"
        self._m1_search = QLineEdit(self)
        self._m1_table = self._m1_build_table()
        self._m1_table.setParent(self)
        self._device_popover = _Popover()
        self.navigated = []
        # As _m1_populate_device_table does: a sorted table moves a row while
        # its cells are still being written.
        self._m1_table.setSortingEnabled(False)
        for ip, host, mac, dtype in rows:
            _add_row(self._m1_table,
                     [ip, host, mac, "Sony", "CLEAN", dtype, "", "", ""], "CLEAN")
        self._m1_table.setSortingEnabled(True)

    def row_of(self, ip):
        return next(r for r in range(self._m1_table.rowCount())
                    if self._m1_table.item(r, 0).text() == ip)

    def _nav_rail_go_to(self, label):
        self.navigated.append(label)

    def _count_unidentified(self):
        pass  # a tile of the Dashboard — not under test


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "identity.db")
    yield s
    s.close()


@pytest.fixture
def menu_items(monkeypatch):
    """Record the next menu's items; answer it with the item containing `wanted`."""
    seen = {}

    def _install(wanted: str = "\0"):
        def _exec(menu, *_a, **_k):
            seen["items"] = [(a.text(), a.isEnabled()) for a in menu.actions() if a.text()]
            return next((a for a in menu.actions() if wanted in a.text()), None)
        monkeypatch.setattr(QMenu, "exec", _exec)
        return seen
    return _install


@pytest.fixture
def dialog(monkeypatch):
    """Answer the next modal dialog with `fill(dlg)`."""
    def _install(fill):
        def _run(dlg):
            try:
                return fill(dlg)
            finally:
                dlg.deleteLater()
        monkeypatch.setattr("ui.dialog_utils.run_dialog", _run)
    return _install


def _open_menu(host, row=0):
    host._m1_context_menu(QPoint(5, host._m1_table.rowViewportPosition(row) + 2))


def _texts(seen):
    return [t for t, _ in seen["items"]]


def _name_cell(host, row=0):
    return host._m1_table.item(row, _M1_NAME_COL)


def _close(host):
    host.deleteLater()
    app = QApplication.instance()
    for _ in range(3):
        app.processEvents()


# ── D1 ───────────────────────────────────────────────────────────────────────

def test_double_click_opens_the_device_by_its_mac_not_port_scan(store):
    host = _Host(store, [(LAN_IP, "PS4-C8208A", MAC.upper(), "Router / Gateway")])
    host._m1_row_double_clicked(host._m1_table.model().index(0, 3))
    assert host._device_popover.calls == [MAC]
    assert host.navigated == []
    _close(host)


def test_double_click_on_a_row_without_mac_falls_back_to_the_address(store):
    host = _Host(store, [(LAN_IP, "—", "?", "Unknown Device")])
    host._m1_row_double_clicked(host._m1_table.model().index(0, 0))
    assert host._device_popover.calls == [LAN_IP]
    _close(host)


# ── D2 ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ip, offered", [
    ("192.168.68.58", False),
    ("100.64.0.7", False),      # carrier-grade NAT: not private, not public either
    ("169.254.10.1", False),
    ("?", False),
    ("8.8.8.8", True),
])
def test_internet_lookups_are_offered_only_for_public_addresses(store, menu_items, ip, offered):
    host = _Host(store, [(ip, "x", MAC, "Phone")])
    seen = menu_items()
    _open_menu(host)
    texts = " | ".join(_texts(seen))
    assert ("Geolocation" in texts) is offered
    assert ("AbuseIPDB" in texts) is offered
    assert "Port Scan" in texts
    _close(host)


# ── D3 menu ──────────────────────────────────────────────────────────────────

def test_rename_and_change_type_lead_the_menu(store, menu_items):
    store.upsert_known_device(MAC, ip=LAN_IP, vendor="Sony",
                              device_type="Router / Gateway", ts=1000)
    host = _Host(store, [(LAN_IP, "PS4-C8208A", MAC.upper(), "Router / Gateway")])
    seen = menu_items()
    _open_menu(host)
    assert seen["items"][0] == ("✏  Rename…", True)
    assert seen["items"][1] == ("🏷  Change type…  (Router / Gateway)", True)
    _close(host)


def test_a_device_the_store_does_not_know_cannot_be_renamed(store, menu_items):
    host = _Host(store, [(LAN_IP, "PS4-C8208A", MAC, "Router / Gateway")])
    seen = menu_items()
    _open_menu(host)
    assert seen["items"][0] == ("✏  Rename…", False)
    assert seen["items"][1][1] is False
    _close(host)


def test_rename_shows_the_new_name_without_a_rescan(store, menu_items, dialog):
    store.upsert_known_device(MAC, ip=LAN_IP, hostname="Kitchen-Audio", ts=1000)
    host = _Host(store, [(LAN_IP, "Kitchen-Audio", MAC.upper(), "Speaker")])
    host._m1_refresh_names()
    assert _name_cell(host).text() == "Kitchen-Audio"
    assert not _name_cell(host).toolTip()

    def _fill(dlg):
        dlg._name.setText("Kitchen speaker")
        dlg._save()
        return QDialog.DialogCode.Accepted
    dialog(_fill)
    menu_items("Rename")
    _open_menu(host)

    assert store.get_device_display_name(LAN_IP) == "Kitchen speaker"
    assert _name_cell(host).text() == "Kitchen speaker"
    assert _name_cell(host).foreground().color() == QColor(_s.TEXT_PRIMARY)
    assert "The name you gave this device" in _name_cell(host).toolTip()
    _close(host)


@pytest.mark.parametrize("hostname, given, kind, vendor, shown, is_a_name", [
    ("Kitchen-Audio", None, "Smart Speaker", "Sonos, Inc.", "Kitchen-Audio", True),
    ("Kitchen-Audio", "Kitchen speaker", "Smart Speaker", "Sonos, Inc.", "Kitchen speaker", True),
    (None, None, "Smart Speaker", "Sonos, Inc.", "Smart Speaker", False),       # its type, for want of a name
    (None, None, "Unknown Device", "TP-Link Corporation Limited", "TP-Link", False),        # its maker
])
def test_the_name_is_the_brightest_word_in_the_row(store, hostname, given, kind, vendor, shown, is_a_name):
    """What people look for was grey, and all around it was white. A type or a maker that stands
    in for a missing name stays grey."""
    store.upsert_known_device(MAC, ip=LAN_IP, hostname=hostname, vendor=vendor, device_type=kind, ts=1000)
    if given:
        store.update_device_ha_info(MAC, custom_name=given)
    host = _Host(store, [(LAN_IP, hostname or "—", MAC, kind)])
    from modules.device_naming import brand_name
    host._m1_table.setItem(0, 3, QTableWidgetItem(brand_name(vendor)))
    host._m1_refresh_names()
    name = _name_cell(host)
    assert name.text() == shown
    assert name.foreground().color() == QColor(_s.TEXT_PRIMARY if is_a_name else _s.TEXT_SECONDARY)
    assert (name.font().weight() > host._m1_table.item(0, 2).font().weight()) is is_a_name
    _close(host)


def test_change_type_shows_at_once_and_names_the_device(store, menu_items, dialog):
    store.upsert_known_device(MAC, ip=LAN_IP, vendor="Sony",
                              device_type="Router / Gateway", ts=1000)
    host = _Host(store, [(LAN_IP, "—", MAC.upper(), "Router / Gateway")])

    def _fill(dlg):
        dlg._combo.setCurrentText("Games Console")
        dlg._set_override()
        return QDialog.DialogCode.Accepted
    dialog(_fill)
    menu_items("Change type")
    _open_menu(host)

    assert host._m1_table.item(0, 5).text() == "Games Console"
    assert _name_cell(host).text() == "Games Console"
    _close(host)


def test_a_failed_type_save_is_reported_and_keeps_the_dialog_open(store, monkeypatch):
    from ui.widgets.inventory_dialogs import _TypeOverrideDialog
    shown = []
    monkeypatch.setattr("ui.widgets.toast.ToastManager.show",
                        lambda msg, *a, **k: shown.append(msg))

    def _boom(*_a, **_k):
        raise OSError("database is locked")
    monkeypatch.setattr(store, "set_classification_override", _boom)
    dlg = _TypeOverrideDialog(MAC, "Router / Gateway", None, store)
    dlg._set_override()
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert shown and "Could not save" in shown[0]
    dlg.deleteLater()


# ── D3 Name column ───────────────────────────────────────────────────────────

def test_name_column_is_shown_first(store):
    host = _Host(store, [])
    hdr = host._m1_table.horizontalHeader()
    assert hdr.visualIndex(_M1_NAME_COL) == 0
    assert host._m1_table.horizontalHeaderItem(_M1_NAME_COL).text() == "Name"
    assert host._m1_table.horizontalHeaderItem(0).text() == "IP Address"
    _close(host)


def test_search_matches_the_name(store):
    store.upsert_known_device(MAC, ip=LAN_IP, ts=1000)
    store.update_device_ha_info(MAC, custom_name="Living-room PS4")
    host = _Host(store, [(LAN_IP, "PS4-C8208A", MAC, "Games Console"),
                         ("192.168.68.70", "iPad", "aa:aa:aa:aa:aa:70", "Tablet")])
    host._m1_refresh_names()
    host._m1_search.setText("living-room")
    host._m1_apply_filter()
    assert not host._m1_table.isRowHidden(host.row_of(LAN_IP))
    assert host._m1_table.isRowHidden(host.row_of("192.168.68.70"))
    _close(host)


# ── D1 popover: no internet lookup offered for a home-network address ───────

@pytest.mark.parametrize("key, known, offered", [
    (MAC, True, False),                   # stored device at 192.168.68.68
    ("192.168.68.99", False, False),      # unknown LAN address
    ("8.8.8.8", False, True),             # unknown public address (Connections page)
])
def test_popover_offers_threat_intel_only_for_public_addresses(store, key, known, offered):
    from ui.widgets.device_popover import DevicePopover
    if known:
        store.upsert_known_device(MAC, ip=LAN_IP, hostname="PS4-C8208A", ts=1000)
    pop = DevicePopover()
    pop.set_store(store)
    pop._populate(key)
    assert pop._ti_btn.isVisibleTo(pop) is offered
    pop.deleteLater()


# ── D3 in the By Node view ──────────────────────────────────────────────────

def test_by_node_headers_span_from_the_name_column_and_names_survive(store):
    from PyQt6.QtWidgets import QPushButton
    from ui.scan_enrichment import ScanEnrichmentMixin

    class _GroupHost(_Host, ScanEnrichmentMixin):
        def __init__(self, store, rows):
            super().__init__(store, rows)
            self._m1_group_btn = QPushButton(self)
            self._m1_sat_expanded = {}   # as Dashboard.__init__: nothing clicked yet

        def _m1_update_group_btn(self):
            pass  # button label only

    store.upsert_known_device(MAC, ip=LAN_IP, ts=1000)
    store.update_device_ha_info(MAC, custom_name="Living-room PS4")
    host = _GroupHost(store, [(LAN_IP, "PS4-C8208A", MAC, "Games Console")])
    t = host._m1_table
    t.setItem(0, 6, QTableWidgetItem("Living room"))

    host._regroup_m1_by_satellite()

    assert t.columnSpan(0, _M1_NAME_COL) == t.columnCount()
    assert "Living room" in t.item(0, _M1_NAME_COL).text()
    assert t.item(1, _M1_NAME_COL).text() == "Living-room PS4"
    assert t.item(1, _M1_NAME_COL).foreground().color() == QColor(_s.TEXT_PRIMARY)

    host._m1_toggle_sat_section(0, _M1_NAME_COL)          # collapse
    assert t.item(0, _M1_NAME_COL).text().lstrip().startswith("▶")
    assert t.isRowHidden(1)
    _close(host)


def _by_node_host(store):
    """A By Node table with one section nobody has clicked yet — the state every
    section is in right after the regroup draws it (expanded)."""
    from PyQt6.QtWidgets import QPushButton
    from ui.scan_enrichment import ScanEnrichmentMixin

    class _ByNodeHost(_Host, ScanEnrichmentMixin):
        def __init__(self, store, rows):
            super().__init__(store, rows)
            self._m1_group_btn = QPushButton(self)
            self._m1_sat_expanded = {}   # as Dashboard.__init__: nothing clicked yet

        def _m1_update_group_btn(self):
            pass  # button label only

        def _m1_refresh_scan_summary(self):
            pass  # header text and KPI tiles — not under test

    host = _ByNodeHost(store, [(LAN_IP, "PS4-C8208A", MAC, "Games Console")])
    t = host._m1_table
    t.setItem(0, 6, QTableWidgetItem("Living room"))
    host._regroup_m1_by_satellite()
    assert not t.isRowHidden(1), "precondition: the regroup draws the section expanded"
    return host, t


def test_by_node_first_click_on_a_section_collapses_it(store):
    """Bug: the regroup draws an untouched section expanded, but the toggle read a
    missing entry as collapsed, so the first click 'expanded' it and nothing moved."""
    host, t = _by_node_host(store)

    host._m1_toggle_sat_section(0, _M1_NAME_COL)

    assert t.isRowHidden(1), "the first click must collapse the section"
    assert t.item(0, _M1_NAME_COL).text().lstrip().startswith("▶")
    _close(host)


def test_by_node_clearing_the_search_keeps_an_untouched_section_expanded(store):
    """Same mismatch on the clear-filter path: every section nobody clicked folded."""
    host, t = _by_node_host(store)

    host._filter_m1_by_nl("")

    assert not t.isRowHidden(1), "clearing the search must not collapse an untouched section"
    _close(host)
