"""
Devices table right-click → "Alert me if this device goes down" (alert model v3,
Step 2). Under RULE-ALERT3 a device alerts only when the user marked it, and
the switch used to live only on the Inventory Changes page. It now sits on the
device row the user already right-clicks.

The table shows the MAC as scanned (often upper case); known_device keys are
lower case, and an UPDATE on a key that does not match changes nothing without
an error — so the test drives an upper-case MAC through the real menu slot.
"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QApplication, QMenu, QTableWidget, QTableWidgetItem, QWidget
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.metric_store import MetricStore
from ui.tabs_scan import _ScanTabsMixin

MAC = "aa:bb:cc:dd:ee:01"


class _Host(QWidget, _ScanTabsMixin):
    def __init__(self, store, mac_text: str):
        super().__init__()
        self._store = store
        self._m1_result = None
        self._m1_table = QTableWidget(1, 3, self)
        for col, text in enumerate(["192.168.68.51", "tv", mac_text]):
            self._m1_table.setItem(0, col, QTableWidgetItem(text))


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "menu.db")
    yield s
    s.close()


@pytest.fixture
def pick(monkeypatch):
    """Answer the next menu with the item whose text contains `wanted`."""
    seen = {}

    def _install(wanted: str):
        def _exec(menu, *_a, **_k):
            seen["items"] = {a.text(): a.isEnabled() for a in menu.actions() if a.text()}
            return next((a for a in menu.actions() if wanted in a.text()), None)
        monkeypatch.setattr(QMenu, "exec", _exec)
        return seen
    return _install


def _open_menu(host: _Host) -> None:
    host._m1_context_menu(QPoint(5, host._m1_table.rowViewportPosition(0) + 2))


def _close(host: _Host) -> None:
    host.deleteLater()
    app = QApplication.instance()
    for _ in range(3):
        app.processEvents()


def test_marking_from_the_devices_row_watches_the_device(store, pick):
    store.upsert_known_device(MAC, ip="192.168.68.51", ts=1000)
    host = _Host(store, MAC.upper())
    pick("Alert me if this device goes down")
    _open_menu(host)
    assert store.is_device_watched(MAC)

    seen = pick("Stop alerting on this device")
    _open_menu(host)
    assert "🔔  Stop alerting on this device" in seen["items"]
    assert not store.is_device_watched(MAC)
    _close(host)


def test_marked_device_is_watched_by_the_address_the_alert_engine_asks_with(store, pick):
    """The alert engine asks is_device_watched() with the monitor's IP, not the MAC.

    Found live 2026-12-07: a row written by enrichment before a crash had no IP
    (mac c2:23:92:d9:55:47, shown at .71), so marking it set the flag on a row no
    IP lookup could find, and the device would never have alerted.
    """
    store.upsert_known_device(MAC, device_type="Android Device", ts=1000)   # no IP
    host = _Host(store, MAC.upper())
    pick("Alert me if this device goes down")
    _open_menu(host)
    assert store.is_device_watched("192.168.68.51")
    _close(host)


def test_marking_never_overwrites_a_stored_address(store, pick):
    store.upsert_known_device(MAC, ip="192.168.68.99", ts=1000)
    host = _Host(store, MAC)                      # the table row says .51
    pick("Alert me if this device goes down")
    _open_menu(host)
    assert store.is_device_watched("192.168.68.99")
    assert not store.is_device_watched("192.168.68.51")
    _close(host)


def test_a_device_the_store_does_not_know_cannot_be_marked(store, pick):
    host = _Host(store, MAC)
    seen = pick("Alert me if this device goes down")
    _open_menu(host)
    assert seen["items"]["🔔  Alert me if this device goes down"] is False
    assert not store.is_device_watched(MAC)
    _close(host)
