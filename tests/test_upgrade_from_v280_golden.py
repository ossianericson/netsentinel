"""What a v2.8.0 profile must keep, and what must reach it, after the update to v2.9.0.

Session 25 (F2): the real v2.8.0 app made a profile in a small home network, then this
version started on it. Each test here is one thing that went wrong, or could.
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QSettings  # noqa: E402

_ROUTING_KEYS = ("notif/rule_routing", "notif/rule_routing_known", "notif/rule_routing_none")


@pytest.fixture
def qs(qt_app):
    settings = QSettings("NetSentinel", "NetSentinel")
    for key in _ROUTING_KEYS:
        settings.remove(key)
    yield settings
    for key in _ROUTING_KEYS:
        settings.remove(key)


def _page():
    from ui.pages.notifications_page import NotificationsPage
    return NotificationsPage()


# ── Channels the user narrowed in v2.8.0 also get the alert that is new ───────

def test_a_channel_with_host_down_gets_internet_down_after_the_update(qs):
    qs.setValue("notif/rule_routing", json.dumps({
        "telegram": ["HOST_DOWN", "ARP_SPOOF"], "email": ["NEW_CVE"], "toast": []}))
    page = _page()
    assert set(page._route_types_for("telegram")) == {"HOST_DOWN", "ARP_SPOOF", "INTERNET_DOWN"}
    assert page._route_types_for("email") == ["NEW_CVE"]     # asked for one thing only
    assert page._route_types_for("toast") == []              # everything, as before


def test_unticking_internet_down_afterwards_is_kept(qs):
    qs.setValue("notif/rule_routing", json.dumps({"toast": ["HOST_DOWN", "ARP_SPOOF"]}))
    page = _page()
    page._route_rule_checks["INTERNET_DOWN"].setChecked(False)
    assert set(_page()._route_types_for("toast")) == {"HOST_DOWN", "ARP_SPOOF"}


def test_a_channel_with_no_rules_stays_silent_after_a_restart(qs):
    page = _page()
    page._chk_route_all.click()          # the first channel: every rule off
    assert page._route_channel_disabled("toast")
    again = _page()
    assert again._route_channel_disabled("toast")
    assert not again._route_channel_disabled("email")


# ── Devices stored under a wrong brand are corrected without being scanned ────

def _store_with_v280_rows(tmp_path):
    """Rows as v2.8.0 wrote them (its offenders.json listed 3c:22:fb, an Apple range,
    as Google), and its marker that says stored devices were already re-checked."""
    from modules.metric_store import MetricStore
    store = MetricStore(tmp_path / "v280.db")
    store.upsert_known_device(
        "3c:22:fb:00:00:40", "192.168.77.40", "annas-iphone",
        "Google Nest / Nest Wifi / Google Wifi Router", "iPhone / iPad", ts=1_797_000_000)
    store.upsert_known_device(          # a type that only a scan could see
        "00:11:32:00:00:20", "192.168.77.20", "box", "Synology Incorporated",
        "Media Server", ts=1_797_000_000)
    store.set_meta("identity_reenrich_generation", "1")
    return store


def test_a_phone_stored_as_google_is_corrected_while_it_is_away(tmp_path):
    from modules.device_reenrichment import reenrich_known_devices
    store = _store_with_v280_rows(tmp_path)
    store.refresh_importance_tiers()
    assert store.get_device_importance_tier("192.168.77.40") == "critical"   # as an access point

    result = reenrich_known_devices(store)
    row = store.get_known_devices()["3c:22:fb:00:00:40"]
    assert row.vendor == "Apple"
    assert row.last_seen == 1_797_000_000            # a correction is not a sighting
    assert result.corrected_macs == ["3c:22:fb:00:00:40"]
    store.refresh_importance_tiers()
    assert store.get_device_importance_tier("192.168.77.40") != "critical"


def test_the_second_check_keeps_a_type_that_came_from_a_scan(tmp_path):
    from modules.device_reenrichment import reenrich_known_devices
    store = _store_with_v280_rows(tmp_path)
    reenrich_known_devices(store)
    assert store.get_known_devices()["00:11:32:00:00:20"].device_type == "Media Server"
    assert not reenrich_known_devices(store).ran      # once


# ── A group outage v2.8.0 never closed is not announced as "over" hours late ──

def _group_outage(tmp_path, now, states_after):
    from modules.metric_store import MetricStore
    store = MetricStore(tmp_path / "outage.db")
    store.record_alert_fired("Host Down", "(network)", "CRITICAL", "5 devices lost connectivity",
                             ts=now - 6 * 3600, rule_type="HOST_DOWN")
    for i, state in enumerate(states_after):
        store.record_device_state(f"192.168.77.{20 + i}", None, None, "DOWN", ts=now - 6 * 3600 + 60)
        store.record_device_state(f"192.168.77.{20 + i}", None, None, state, ts=now - 3600)
    store.record_device_state("8.8.8.8", None, None, "UP", ts=now - 3600)   # says nothing about home
    return store


def _alerts_on_first_cycle(store, now, hosts):
    from modules.alert_engine import AlertEngine
    from modules.alert_types import INCIDENT_RULE_TYPES
    from modules.scan_persistence import close_ended_network_outage
    close_ended_network_outage(store)
    engine = AlertEngine(store=store)
    engine.set_class_model(True)
    rules = engine.get_rules()
    for rule in rules:
        rule.enabled = rule.rule_type == "HOST_DOWN"
    engine.set_rules(rules)
    engine.load_open_incidents(store.get_open_incidents(INCIDENT_RULE_TYPES))
    up = {h: "UP" for h in hosts}
    return engine.evaluate_cycle({"ts": now, "states": up, "rtts": {h: 3.0 for h in hosts}})


def test_a_group_outage_that_ended_long_ago_is_closed_without_a_message(tmp_path):
    import time
    now = int(time.time())
    store = _group_outage(tmp_path, now, ["UP", "DEGRADED", "UP", "DOWN"])
    assert _alerts_on_first_cycle(store, now, [f"192.168.77.{i}" for i in range(20, 24)]) == []


def test_a_group_outage_still_on_at_closing_time_gets_its_recovery(tmp_path):
    import time
    now = int(time.time())
    store = _group_outage(tmp_path, now, ["DOWN", "DOWN", "DOWN", "UP"])
    fired = _alerts_on_first_cycle(store, now, [f"192.168.77.{i}" for i in range(20, 24)])
    assert [(a.host, a.is_resolution) for a in fired] == [("(network)", True)]


def test_the_app_checks_for_it_before_it_restores_open_outages():
    from pathlib import Path
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    assert source.index("close_ended_network_outage(store)") < source.index("alerts.load_open_incidents(")
