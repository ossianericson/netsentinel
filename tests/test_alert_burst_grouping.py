"""
One scan, one notice — bursts are summarised, not announced item by item.

Measured on the reference network:
  * 2026-09-06 08:23:55 — 7 NEW_OPEN_PORT alerts in the same second (one sweep).
  * 2026-07-29 18:07:50 — 13 DEVICE_GONE alerts in the same second, including
    01:00:5e:7f:ff:fa @ 239.255.255.250 — the SSDP *multicast* group, not a device.
    13 devices do not leave a home network in one second; the scan missed them.
"""
from __future__ import annotations

from types import SimpleNamespace as NS

from modules.alert_engine import AlertEngine, AlertRule


def _dev(i, mac=None, ip=None, hostname=""):
    return NS(mac=mac or f"aa:bb:cc:00:00:{i:02x}", ip=ip or f"192.168.68.{50 + i}",
              hostname=hostname or f"dev{i}", vendor="")


def _tracker(new=(), gone=(), total=20):
    return NS(new_devices=list(new), gone_devices=list(gone), total_known=total)


# ── NEW_OPEN_PORT ──────────────────────────────────────────────────────────────

def _port_engine():
    return AlertEngine(rules=[AlertRule(name="New Open Port", rule_type="NEW_OPEN_PORT",
                                        cooldown_s=3600)])


def test_port_sweep_burst_becomes_one_summary():
    eng = _port_engine()
    report = NS(new_ports=[("192.168.68.60", 22), ("192.168.68.60", 445),
                           ("192.168.68.53", 8443), ("192.168.68.51", 80)])
    fired = eng.evaluate_port_sweep_checks(report)
    assert len(fired) == 1
    msg = fired[0].message
    assert "4 new open ports" in msg
    assert "192.168.68.60" in msg and "192.168.68.51" in msg


def test_summarised_ports_do_not_realert_individually_next_sweep():
    eng = _port_engine()
    report = NS(new_ports=[("10.0.0.2", 22), ("10.0.0.3", 22), ("10.0.0.4", 22)])
    eng.evaluate_port_sweep_checks(report)
    assert eng.evaluate_port_sweep_checks(report) == []


def test_one_or_two_new_ports_still_alert_individually():
    eng = _port_engine()
    fired = eng.evaluate_port_sweep_checks(NS(new_ports=[("10.0.0.2", 22), ("10.0.0.3", 80)]))
    assert len(fired) == 2


# ── NEW_DEVICE ─────────────────────────────────────────────────────────────────

def test_new_device_burst_becomes_one_summary():
    eng = AlertEngine(rules=[AlertRule(name="New Device", rule_type="NEW_DEVICE")])
    fired = eng.evaluate_tracker_result(_tracker(new=[_dev(i) for i in range(6)]))
    assert len(fired) == 1
    assert "6 new devices" in fired[0].message


def test_multicast_is_never_a_new_device():
    eng = AlertEngine(rules=[AlertRule(name="New Device", rule_type="NEW_DEVICE")])
    mc = _dev(1, mac="01:00:5e:7f:ff:fa", ip="239.255.255.250")
    assert eng.evaluate_tracker_result(_tracker(new=[mc])) == []


def test_the_first_scan_ever_raises_no_new_device_alert():
    """The devices were already on the network: "19 new devices joined" is not true."""
    eng = AlertEngine(rules=[AlertRule(name="New Device", rule_type="NEW_DEVICE")])
    first = _tracker(new=[_dev(i) for i in range(6)])
    first.is_baseline = True
    assert eng.evaluate_tracker_result(first) == []
    later = _tracker(new=[_dev(9)])
    later.is_baseline = False
    assert len(eng.evaluate_tracker_result(later)) == 1


# ── DEVICE_GONE ────────────────────────────────────────────────────────────────

def test_mass_departure_is_a_scan_gap_not_thirteen_alerts():
    eng = AlertEngine(rules=[AlertRule(name="Device Gone", rule_type="DEVICE_GONE")])
    assert eng.evaluate_tracker_result(_tracker(gone=[_dev(i) for i in range(13)])) == []


def test_multicast_and_broadcast_never_leave():
    eng = AlertEngine(rules=[AlertRule(name="Device Gone", rule_type="DEVICE_GONE")])
    gone = [_dev(1, mac="01:00:5e:7f:ff:fa", ip="239.255.255.250"),
            _dev(2, mac="ff:ff:ff:ff:ff:ff", ip="192.168.68.255")]
    assert eng.evaluate_tracker_result(_tracker(gone=gone)) == []


def test_a_single_departure_still_alerts():
    eng = AlertEngine(rules=[AlertRule(name="Device Gone", rule_type="DEVICE_GONE")])
    assert len(eng.evaluate_tracker_result(_tracker(gone=[_dev(1)]))) == 1
