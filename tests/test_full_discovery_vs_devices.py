"""Full Device Discovery says which devices the Devices list does not show (trust week, D4).

Discovery never writes the inventory (DeviceTracker.process_scan is its single
writer), so its count can differ from the Devices count. The page must say
which devices only it found instead of leaving two silent, different numbers.
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from PyQt6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem

from modules.combined_discovery import (
    DiscoveredDevice,
    DiscoveryResult,
    missing_from_device_list,
)


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


def test_device_listed_by_mac_or_ip_is_not_missing():
    found = [
        DiscoveredDevice(ip="192.168.1.10", mac="AA-BB-CC-00-00-10"),  # listed by MAC, other format
        DiscoveredDevice(ip="192.168.1.11", mac="aa:bb:cc:00:00:11"),  # listed by IP only (new MAC)
        DiscoveredDevice(ip="192.168.1.12", mac=""),                   # no MAC, IP not listed
        DiscoveredDevice(ip="192.168.1.13", mac="aa:bb:cc:00:00:13"),  # not listed at all
    ]
    missing = missing_from_device_list(
        found, listed_macs={"aa:bb:cc:00:00:10", "", "—"}, listed_ips={"192.168.1.11", "—"},
    )
    assert missing == {"192.168.1.12", "192.168.1.13"}


def _stub(devices_rows):
    from ui.scan_enrichment import ScanEnrichmentMixin

    class _Stub(ScanEnrichmentMixin):
        pass

    stub = _Stub()
    stub._recon_disc_table = QTableWidget(0, 6)
    stub._disc_status = MagicMock()
    stub._nav_set_scan_state = MagicMock()
    stub._store = None
    if devices_rows is not None:
        stub._m1_table = QTableWidget(len(devices_rows), 3)
        for r, (ip, mac) in enumerate(devices_rows):
            stub._m1_table.setItem(r, 0, QTableWidgetItem(ip))
            stub._m1_table.setItem(r, 2, QTableWidgetItem(mac))
    return stub


def _result():
    return DiscoveryResult(cidr="192.168.1.0/24", methods_used=["icmp-ping"], devices=[
        DiscoveredDevice(ip="192.168.1.1", mac="aa:bb:cc:00:00:01"),
        DiscoveredDevice(ip="192.168.1.50", mac="aa:bb:cc:00:00:50"),
    ])


def test_page_marks_devices_only_found_here_and_says_how_many():
    stub = _stub([("192.168.1.1", "aa:bb:cc:00:00:01")])
    stub._on_discovery_result(_result())

    col = {stub._recon_disc_table.item(r, 0).text(): stub._recon_disc_table.item(r, 5).text()
           for r in range(stub._recon_disc_table.rowCount())}
    assert col == {"192.168.1.1": "Yes", "192.168.1.50": "Only found here"}
    last = stub._disc_status.setText.call_args[0][0]
    assert "1 of them is not in your Devices list" in last


def test_page_makes_no_claim_before_a_devices_scan():
    stub = _stub(None)
    res = _result()
    stub._on_discovery_result(res)

    assert {stub._recon_disc_table.item(r, 5).text()
            for r in range(stub._recon_disc_table.rowCount())} == {"—"}
    stub._disc_status.setText.assert_called_once_with(res.plain_verdict)
