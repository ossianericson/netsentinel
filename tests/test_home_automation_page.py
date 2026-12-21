"""Tests for ui/pages/home_automation_page.py"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


def _make_store(tmp_path):
    from modules.metric_store import MetricStore
    return MetricStore(db_path=tmp_path / "test.db")


@pytest.fixture
def page(tmp_path):
    from ui.pages.home_automation_page import HomeAutomationPage
    store = _make_store(tmp_path)
    p = HomeAutomationPage(store=store)
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    store.close()


def test_import():
    from ui.pages.home_automation_page import HomeAutomationPage  # noqa: F401


def test_instantiation(page):
    assert page is not None


def test_widget_is_not_none(page):
    assert page is not None


def test_on_scan_result_does_not_crash(page):
    """Injecting scan results should not crash."""
    result = {"devices": []}
    slot = getattr(page, "on_scan_result", None)
    if slot:
        slot(result)
    assert page is not None


def test_ha_scan_match_counts_as_seeing_the_device(page):
    """The HA scan got an answer from the device, so last_seen moves to now."""
    import time
    from modules.ha_detector import HaMatch

    mac = "00:17:88:00:00:01"
    page._store.upsert_known_device(mac, ip="192.168.1.80", ts=1000)
    before = int(time.time())
    page._on_ha_scan_done([HaMatch(
        ip="192.168.1.80", mac=mac, ha_type="hue_bridge", confidence="high",
        detail=None, label="Philips Hue Bridge", answered=True)])

    kd = page._store.get_known_devices()[mac]
    assert kd.device_type == "Philips Hue Bridge"
    assert kd.last_seen >= before


def test_mac_lookup_does_not_count_as_seeing_the_device(page):
    mac = "00:17:88:00:00:02"
    page._store.upsert_known_device(mac, ip="192.168.1.81", ts=1000)
    page._on_mac_lookup_done(mac, "Philips")

    kd = page._store.get_known_devices()[mac]
    assert (kd.vendor, kd.last_seen) == ("Philips", 1000)
