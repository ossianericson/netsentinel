"""ARP identity triage — app wiring, saved marks, and the background watch's
verdict/dot (RULE-DBG5: drives the real producers, nothing hand-fed).

The reference case is the owner's 2026-12-11 event: DHCP handed
192.168.68.63 from a Samsung device to the Galaxy Tab A8 and ARP Spoof Watch
called it a "Classic MITM attack pattern".
"""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6")

import app as app_module  # noqa: E402
from modules.alert_engine import AlertEngine, AlertRule  # noqa: E402
from modules.arp_monitor import SpoofEvent  # noqa: E402
from modules.arp_watch import ArpWatchReport  # noqa: E402
from modules.metric_store import MetricStore  # noqa: E402
from ui import scan_settings  # noqa: E402

TAB, SAMSUNG, IP = "ce:61:8e:b7:91:5b", "64:e7:d8:6f:81:de", "192.168.68.63"
PRIVACY = "2a:11:22:33:44:55"


@pytest.fixture(autouse=True)
def _clean_settings():
    from PyQt6.QtCore import QSettings

    qs = QSettings("NetSentinel", "NetSentinel")
    for key in ("arp/known_identity_changes", "arp/identity_triage"):
        qs.remove(key)
    yield
    for key in ("arp/known_identity_changes", "arp/identity_triage"):
        qs.remove(key)


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "wiring.db")
    s.upsert_known_device(TAB, ip="192.168.68.59", hostname="Galaxy-Tab-A8")
    s.upsert_known_device(SAMSUNG, ip=IP, hostname="Samsung", vendor="Samsung")
    for ip in ("192.168.68.59", "192.168.68.61"):
        s.record_ip_observation(TAB, ip)
    for mac in (SAMSUNG, "02:a8:f1:3b:93:40", "dc:a6:32:2c:41:c7"):
        s.record_ip_observation(mac, IP)
    yield s
    s.close()


def _engine():
    return AlertEngine(rules=[AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0)])


def _takeover(new=TAB, ip=IP):
    return SpoofEvent(event_type="IP_TAKEOVER", attacker_mac=new, attacker_ip=ip,
                      victim_ip=ip, original_mac=SAMSUNG, verdict="ARP SPOOF: ...")


# ── Saved marks ──────────────────────────────────────────────────────────────

def test_marks_round_trip_normalised_and_deduplicated():
    scan_settings.add_known_identity_change(IP, TAB.upper())
    scan_settings.add_known_identity_change(IP, TAB)
    marks = scan_settings.get_known_identity_changes()
    assert [(m["ip"], m["mac"]) for m in marks] == [(IP, TAB)]
    assert marks[0]["added_ts"] > 0


def test_corrupt_marks_value_reads_as_empty():
    from PyQt6.QtCore import QSettings

    QSettings("NetSentinel", "NetSentinel").setValue("arp/known_identity_changes", "{not json")
    assert scan_settings.get_known_identity_changes() == []


def test_triage_flag_defaults_on():
    assert scan_settings.is_arp_identity_triage_enabled() is True


# ── app.py wiring ────────────────────────────────────────────────────────────

def test_wired_engine_reads_history_from_the_real_store(store):
    engine = _engine()
    app_module._wire_arp_identity_context(engine, store)
    evt = _takeover()
    assert engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt])) == []
    assert evt.assessment.classification == "ADDRESS_REASSIGNED"


def test_a_mark_saved_after_wiring_applies_to_the_next_event(store):
    engine = _engine()
    app_module._wire_arp_identity_context(engine, store)
    scan_settings.add_known_identity_change("192.168.68.40", PRIVACY)
    evt = _takeover(new=PRIVACY, ip="192.168.68.40")
    assert engine.evaluate_arp_watch_checks(ArpWatchReport(events=[evt])) == []
    assert evt.assessment.suppressed


def test_flag_off_restores_the_old_alert(store):
    from PyQt6.QtCore import QSettings

    QSettings("NetSentinel", "NetSentinel").setValue("arp/identity_triage", False)
    engine = _engine()
    app_module._wire_arp_identity_context(engine, store)
    fired = engine.evaluate_arp_watch_checks(ArpWatchReport(events=[_takeover()]))
    assert [(a.rule_type, a.severity) for a in fired] == [("ARP_SPOOF", "WARNING")]


# ── Background watch: verdict and red dot follow the triage ──────────────────

class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, *_a, **_k):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class _Worker:
    def __init__(self):
        self.probe_done, self.error = _Signal(), _Signal()


class _Window:
    def __init__(self):
        from unittest.mock import MagicMock

        self.dots, self.states = [], []
        self._home_page = MagicMock()

    def _surface_alert_in_app(self, _alert):
        pass

    def _set_flyout_dot(self, label, color):
        self.dots.append((label, color))

    def _nav_set_scan_state(self, label, state, ts=None, error=None, verdict=None):
        self.states.append((str(label), state, verdict))


def test_harmless_change_does_not_turn_the_watch_dot_red(store):
    engine = _engine()
    app_module._wire_arp_identity_context(engine, store)
    window, worker = _Window(), _Worker()
    app_module._wire_arp_watch(window, worker, engine, store)

    worker.probe_done.emit(ArpWatchReport(events=[_takeover()]))

    assert window.dots == []
    (_label, state, verdict), = window.states
    assert state == "fresh"
    assert "No ARP spoofing" in verdict


def test_gateway_hijack_still_turns_the_watch_dot_red(store):
    from ui.styles import RED

    engine = _engine()
    app_module._wire_arp_identity_context(engine, store)
    window, worker = _Window(), _Worker()
    app_module._wire_arp_watch(window, worker, engine, store)
    evt = _takeover()
    evt.event_type = "GATEWAY_HIJACK"

    worker.probe_done.emit(ArpWatchReport(events=[evt]))

    assert window.dots == [("ARP Spoof Watch", RED)]
    assert window.states[-1][2] == "1 ARP spoofing event(s)"
