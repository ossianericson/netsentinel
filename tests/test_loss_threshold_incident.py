"""
LOSS_THRESHOLD speaks once per incident (RULE-ALERT2).

Measured on the reference network (2026-12-01 → 12-07): 71 CRITICAL "Packet
Loss" alerts, re-firing every ~8 min per host (.59 / .63 / .74) for the whole of
each outage, and not one resolution — the rule had no "it's over" path, so it
could neither close an incident nor sit in INCIDENT_RULE_TYPES.

Contract: the first cycle with rtt < 0 opens an incident; while it stays open the
same (rule, host) is re-announced only as a reminder every
INCIDENT_REMINDER_SECONDS; the first cycle that measures an RTT again for that
host fires one resolution and closes it.
"""
from __future__ import annotations

import time

import pytest

from modules.alert_engine import AlertEngine, AlertRule

HOST = "192.168.68.59"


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


def _engine() -> AlertEngine:
    return AlertEngine(store=None, rules=[
        AlertRule(name="Packet Loss", rule_type="LOSS_THRESHOLD", cooldown_s=300),
    ])


def _cycle(eng: AlertEngine, clock: _Clock, rtt: float, state: str = "DOWN"):
    return eng.evaluate_cycle({
        "ts": int(clock.now), "states": {HOST: state}, "rtts": {HOST: rtt},
    })


def _firings(alerts):
    return [a for a in alerts if not a.is_resolution]


def _resolutions(alerts):
    return [a for a in alerts if a.is_resolution]


def test_ongoing_loss_alerts_once_not_every_cooldown(clock):
    eng = _engine()
    fired = []
    # Three hours of a host that stops answering, polled every ~67 s like the
    # availability monitor does — the shape that produced a firing per ~8 min.
    for _ in range(160):
        fired += _cycle(eng, clock, -1.0)
        clock.now += 67
    assert len(_firings(fired)) == 1


def test_measured_rtt_again_fires_one_resolution_with_the_duration(clock):
    eng = _engine()
    fired = _cycle(eng, clock, -1.0)
    clock.now += 2 * 3600 + 5 * 60
    fired += _cycle(eng, clock, -1.0)
    fired += _cycle(eng, clock, 4.2, state="UP")
    clock.now += 67
    fired += _cycle(eng, clock, 4.0, state="UP")      # still healthy: nothing more
    res = _resolutions(fired)
    assert len(res) == 1
    assert res[0].rule_type == "LOSS_THRESHOLD"
    assert res[0].host == HOST
    assert res[0].downtime_s == 2 * 3600 + 5 * 60
    assert "2h 5m" in res[0].message
    assert "Packet Loss::" + HOST not in eng._open_incidents


def test_a_new_loss_after_recovery_alerts_again(clock):
    eng = _engine()
    fired = _cycle(eng, clock, -1.0)
    clock.now += 600
    fired += _cycle(eng, clock, 3.0, state="UP")
    clock.now += 600                                   # past the plain cooldown
    fired += _cycle(eng, clock, -1.0)
    assert len(_firings(fired)) == 2
    assert len(_resolutions(fired)) == 1


def test_host_missing_from_a_cycle_is_not_a_recovery(clock):
    eng = _engine()
    fired = _cycle(eng, clock, -1.0)
    clock.now += 67
    fired += eng.evaluate_cycle({"ts": int(clock.now), "states": {}, "rtts": {}})
    assert _resolutions(fired) == []
    assert HOST in eng._loss_since


def test_still_losing_after_the_reminder_interval_reminds_once(clock):
    from modules.alert_types import INCIDENT_REMINDER_SECONDS
    eng = _engine()
    fired = _cycle(eng, clock, -1.0)
    clock.now += INCIDENT_REMINDER_SECONDS + 1
    fired += _cycle(eng, clock, -1.0)
    assert len(_firings(fired)) == 2


def test_open_loss_incident_survives_a_restart_and_still_resolves(clock):
    """load_open_incidents() must restore _loss_since too, or a host that came
    back while the app was closed never resolves and mutes its next episode."""
    eng = _engine()
    went_quiet = int(clock.now) - 1800
    eng.load_open_incidents([{
        "dedup_key": f"Packet Loss::{HOST}", "rule_type": "LOSS_THRESHOLD",
        "ts": went_quiet,
    }])
    fired = _cycle(eng, clock, -1.0)                   # still lost: no re-announce
    assert _firings(fired) == []
    clock.now += 67
    fired += _cycle(eng, clock, 2.0, state="UP")
    res = _resolutions(fired)
    assert len(res) == 1
    assert res[0].downtime_s == int(clock.now) - went_quiet
