"""
One notice per incident — a condition that stays true must not re-alert every cooldown.

Measured on the reference network (2026-07 → 2026-12): MODEM_SIGNAL_DROP stored
146 firings against ~46 real episodes, MESH_DEGRADED re-fired every ~8 min for one
1-of-5-nodes outage (7 alerts in 50 min). Cause: `_fire_if_cooled` only spaces
repeats by `rule.cooldown_s`, so an unresolved condition re-alerts forever.

Contract: for a rule type that has a resolution path (INCIDENT_RULE_TYPES), the
first firing opens an incident; while it stays open the same (rule, host) is only
re-announced as a reminder every INCIDENT_REMINDER_SECONDS; the resolution closes
it so the next occurrence alerts immediately.
"""
from __future__ import annotations

import time

import pytest

from modules.alert_engine import AlertEngine, AlertRule
from modules.alert_types import INCIDENT_REMINDER_SECONDS, INCIDENT_RULE_TYPES


class _Clock:
    def __init__(self, start: float = 1_790_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "time", c)
    return c


def _mesh_engine() -> AlertEngine:
    return AlertEngine(store=None, rules=[
        AlertRule(name="Mesh Degraded", rule_type="MESH_DEGRADED", min_consecutive=1, cooldown_s=300),
    ])


def _firings(alerts):
    return [a for a in alerts if not a.is_resolution]


def test_incident_types_cover_every_rule_with_a_resolution_path():
    assert {
        "HOST_DOWN", "SERVICE_DOWN", "JITTER_HIGH", "MESH_DEGRADED",
        "MODEM_SIGNAL_DROP", "IP_CHURN", "RTT_ANOMALY", "INFRA_UNREACHABLE",
        "DNS_LATENCY", "LOSS_THRESHOLD",
    } <= INCIDENT_RULE_TYPES
    # Event rules have no "it's over" signal — they must keep plain cooldowns.
    assert "NEW_DEVICE" not in INCIDENT_RULE_TYPES
    assert "NEW_OPEN_PORT" not in INCIDENT_RULE_TYPES


def test_ongoing_condition_alerts_once_not_every_cooldown(clock):
    eng = _mesh_engine()
    fired = []
    # 3 hours of a node staying offline, polled every 5 minutes
    for _ in range(36):
        fired += eng.evaluate_mesh_checks(unit_count=5, online_count=4)
        clock.now += 300
    assert len(_firings(fired)) == 1


def test_still_open_after_reminder_interval_reminds_once(clock):
    eng = _mesh_engine()
    fired = eng.evaluate_mesh_checks(unit_count=5, online_count=4)
    clock.now += INCIDENT_REMINDER_SECONDS + 1
    fired += eng.evaluate_mesh_checks(unit_count=5, online_count=4)
    assert len(_firings(fired)) == 2


def test_resolution_closes_incident_so_next_occurrence_alerts(clock):
    eng = _mesh_engine()
    fired = eng.evaluate_mesh_checks(unit_count=5, online_count=4)
    clock.now += 600
    fired += eng.evaluate_mesh_checks(unit_count=5, online_count=5)   # recovered
    clock.now += 600                                                   # past cooldown
    fired += eng.evaluate_mesh_checks(unit_count=5, online_count=3)   # new outage
    assert len(_firings(fired)) == 2
    assert len([a for a in fired if a.is_resolution]) == 1


def test_event_rule_keeps_plain_cooldown(clock):
    """NEW_DEVICE has no resolution, so the incident hold must not apply to it."""
    from types import SimpleNamespace as NS
    eng = AlertEngine(store=None, rules=[
        AlertRule(name="New Device", rule_type="NEW_DEVICE", cooldown_s=3600),
    ])
    dev = NS(mac="aa:bb:cc:00:00:01", ip="192.168.1.50", hostname="tv", vendor="")
    fired = eng.evaluate_tracker_result(NS(new_devices=[dev], gone_devices=[]))
    clock.now += 3601
    fired += eng.evaluate_tracker_result(NS(new_devices=[dev], gone_devices=[]))
    assert len(fired) == 2
