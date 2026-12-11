"""ARP Spoof Watch page — rows follow the identity triage (RULE-T7).

Drives the real _on_arp_event() with a real QTableWidget and a real
AlertEngine wired through app._wire_arp_identity_context(), using the owner's
2026-12-11 reference event (DHCP moved 192.168.68.63 from a Samsung device to
the Galaxy Tab A8).
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel, QStackedWidget  # noqa: E402

import app as app_module  # noqa: E402
from modules.alert_engine import AlertEngine, AlertRule  # noqa: E402
from modules.arp_monitor import ARPScanResult, SpoofEvent  # noqa: E402
from modules.metric_store import MetricStore  # noqa: E402
from ui.tabs_helpers import _table  # noqa: E402
from ui.tabs_monitors import _MonitorTabsMixin, _arp_markable, _arp_window_verdict  # noqa: E402

TAB, SAMSUNG, IP = "ce:61:8e:b7:91:5b", "64:e7:d8:6f:81:de", "192.168.68.63"
_KEYS = ("arp/known_identity_changes", "arp/identity_triage")


class _Page(_MonitorTabsMixin):
    def __init__(self, engine, store):
        self._arp_table = _table(["Severity", "Type", "Attacker MAC", "Attacker IP",
                                  "Victim IP", "Original MAC", "Verdict"])
        self._arp_stack = QStackedWidget()
        self._arp_status = QLabel()
        self._alert_engine = engine
        self._store = store
        self._home_page = MagicMock()
        self.surfaced = []

    def _surface_alert_in_app(self, alert):
        self.surfaced.append(alert)


@pytest.fixture
def page(tmp_path):
    qs = QSettings("NetSentinel", "NetSentinel")
    for k in _KEYS:
        qs.remove(k)
    store = MetricStore(db_path=tmp_path / "page.db")
    store.upsert_known_device(TAB, ip="192.168.68.59", hostname="Galaxy-Tab-A8")
    store.upsert_known_device(SAMSUNG, ip=IP, hostname="Samsung", vendor="Samsung")
    for ip in ("192.168.68.59", "192.168.68.61"):
        store.record_ip_observation(TAB, ip)
    for mac in (SAMSUNG, "02:a8:f1:3b:93:40", "dc:a6:32:2c:41:c7"):
        store.record_ip_observation(mac, IP)
    engine = AlertEngine(rules=[AlertRule(name="arp", rule_type="ARP_SPOOF", cooldown_s=0)])
    app_module._wire_arp_identity_context(engine, store)
    p = _Page(engine, store)
    yield p
    for w in (p._arp_table, p._arp_stack, p._arp_status):
        w.deleteLater()
    for _ in range(3):
        QApplication.processEvents()
    store.close()
    for k in _KEYS:
        qs.remove(k)


def _evt(event_type="IP_TAKEOVER", new=TAB, old=SAMSUNG, ip=IP, **kw):
    return SpoofEvent(event_type=event_type, attacker_mac=new, attacker_ip=ip, victim_ip=ip,
                      original_mac=old, verdict="ARP SPOOF: ... Classic MITM attack pattern.", **kw)


def _row(page, r):
    return [page._arp_table.item(r, c).text() for c in range(page._arp_table.columnCount())]


def test_reference_event_is_an_info_row_with_a_plain_english_verdict(page):
    page._on_arp_event(_evt())
    sev, etype, *_rest, verdict = _row(page, 0)
    assert sev == "● Info"
    assert etype == "IP_TAKEOVER"
    assert "Galaxy-Tab-A8" in verdict and "not an attack" in verdict
    assert "ADDRESS_REASSIGNED" in page._arp_table.item(0, 0).toolTip()
    assert page.surfaced == []          # no alert, no pop-up


def test_gateway_hijack_is_a_critical_row_and_alerts(page):
    page._on_arp_event(_evt("GATEWAY_HIJACK"))
    assert _row(page, 0)[0] == "● Critical"
    assert [a.severity for a in page.surfaced] == ["CRITICAL"]


def test_dual_claim_recolours_the_earlier_harmless_row(page):
    page._on_arp_event(_evt())
    assert _row(page, 0)[0] == "● Info"
    page._on_arp_event(_evt("DUAL_CLAIM", new=SAMSUNG, old=TAB, concurrent_claim=True))
    assert _row(page, 1)[0] == "● Critical"
    assert _row(page, 0)[0] == "● Critical"


def test_marking_a_row_saves_the_pair_and_silences_the_next_takeover(page):
    from ui.scan_settings import get_known_identity_changes

    newcomer = "2a:11:22:33:44:55"
    page._on_arp_event(_evt(new=newcomer, ip="192.168.68.40"))
    assert _row(page, 0)[0] == "● Warning"          # unknown newcomer: uncertain
    event = page._arp_table.item(0, 0).data(0x0100)  # Qt.UserRole

    page._arp_mark_known_identity_change(0, event)

    assert [(m["ip"], m["mac"]) for m in get_known_identity_changes()] == [("192.168.68.40", newcomer)]
    assert _row(page, 0)[0] == "● Info"
    assert "known device identity change" in page._arp_status.text()
    page.surfaced.clear()
    page._on_arp_event(_evt(new=newcomer, ip="192.168.68.40"))
    assert _row(page, 1)[0] == "● Info"
    assert page.surfaced == []


def test_mitm_rows_cannot_be_marked(page):
    page._on_arp_event(_evt("GATEWAY_HIJACK"))
    page._on_arp_event(_evt(attacker_other_ips=["192.168.68.59"]))
    for r in range(2):
        assert not _arp_markable(page._arp_table.item(r, 0).data(0x0100))


def test_status_line_reassures_when_every_change_was_harmless(page):
    evt = _evt()
    page._on_arp_event(evt)
    result = ARPScanResult(events=[evt], plain_verdict="1 ARP spoofing event(s) detected. Classic MITM")
    assert _arp_window_verdict(result).startswith("No ARP spoofing detected.")
