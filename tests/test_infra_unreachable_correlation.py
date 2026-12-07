"""
INFRA_UNREACHABLE must report the network, not this PC's own connection.

Measured on the reference network (2026-11-01 and 11-05): the ZTE modem and the
Deco were each reported CRITICAL "not responding" within the same minute. Their
errors were WinError 10051/10065 — *this PC* had no route (sleep/resume, Wi-Fi
drop), not the devices. RULE-SURF2: "NetSentinel can't see X" is an app-health
condition, never a network alert.

  1. With no usable local link, a failed poll is not evidence about the device:
     nothing fires, and the episode re-arms so the device must fail again on a
     live link before it is reported.
  2. One outage is one alert: while one device's incident is open, a second
     device that stops answering is downstream of the same outage (the modem is
     reached *through* the Deco) and is not announced separately. If the first
     recovers and the second is still down, the second is genuinely news.
"""
from __future__ import annotations

from modules.alert_engine import AlertEngine, AlertRule


def _engine():
    return AlertEngine(rules=[
        AlertRule(name="Infra Unreachable", rule_type="INFRA_UNREACHABLE", cooldown_s=0),
    ])


def _poll(eng, key, down, ts, link=True, label=None):
    return eng.evaluate_infra_unreachable_checks(
        key, down, label=label or key, reason="", ts=ts, local_link_up=link,
    )


def _firings(alerts):
    return [a for a in alerts if not a.is_resolution]


def test_pc_offline_is_not_a_device_outage():
    eng = _engine()
    out = []
    for i in range(5):
        out += _poll(eng, "modem", True, 1000 + i * 30, link=False)
    assert out == []


def test_pc_offline_rearms_the_episode():
    eng = _engine()
    out = _poll(eng, "modem", True, 1000, link=False)
    out += _poll(eng, "modem", True, 1030, link=False)
    out += _poll(eng, "modem", True, 1060, link=True)   # 1 observation on a live link
    assert out == [], "offline observations must not count toward the gate"
    out += _poll(eng, "modem", True, 1090, link=True)
    assert len(_firings(out)) == 1


def test_second_device_in_same_outage_is_not_announced_separately():
    eng = _engine()
    out = []
    for i in range(3):
        out += _poll(eng, "deco", True, 1000 + i * 30)
        out += _poll(eng, "modem", True, 1010 + i * 30)
    fired = _firings(out)
    assert len(fired) == 1
    assert fired[0].host == "deco"


def test_second_device_alerts_once_first_recovers_and_it_is_still_down():
    eng = _engine()
    out = []
    for i in range(2):
        out += _poll(eng, "deco", True, 1000 + i * 30)
        out += _poll(eng, "modem", True, 1010 + i * 30)
    out += _poll(eng, "deco", False, 1100)
    out += _poll(eng, "modem", True, 1110)
    assert len(_firings(out)) == 1, "re-armed: must fail again on its own first"
    out += _poll(eng, "modem", True, 1140)
    fired = _firings(out)
    assert [a.host for a in fired] == ["deco", "modem"]
