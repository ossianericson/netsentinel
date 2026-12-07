"""
Alert model v3, Step 2 — device alerts name the device, not the address.

"192.168.68.51 has gone offline" told the owner nothing they could act on.
With a namer wired (app.py: MetricStore.get_device_display_name, v3 only) a
device alert reads "Living-room TV (192.168.68.51) went offline", and the
recovery says how long it lasted: "… is back online after 34 min."

The address stays in the text (technical detail is never hidden) and stays the
alert's `host`, so cooldown and acknowledgement keys are unchanged.
"""
from __future__ import annotations

import pytest

from modules.alert_engine import AlertEngine, AlertRule

WATCHED = "192.168.68.20"
NAMES = {WATCHED: "Living-room TV"}
T0 = 1_800_000_000


def _engine(*rules: AlertRule, namer=NAMES.get) -> AlertEngine:
    eng = AlertEngine(store=None, rules=list(rules))
    eng.set_watch_scope(lambda host: True, lambda: set())
    eng.set_class_model(True)
    if namer is not None:
        eng.set_device_namer(namer)
    return eng


def _cycle(eng: AlertEngine, ts: int, state: str, host: str = WATCHED):
    return eng.evaluate_cycle({
        "ts": ts,
        "states": {host: state},
        "rtts": {host: -1.0 if state == "DOWN" else 5.0},
    })


def test_host_down_names_the_device_and_keeps_the_address():
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    [alert] = _cycle(eng, T0, "DOWN")
    assert alert.message.startswith("Living-room TV (192.168.68.20) went offline")
    assert alert.host == WATCHED


@pytest.mark.parametrize("down_s, after", [
    (40, "less than a minute"),
    (34 * 60 + 20, "34 min"),
    (2 * 3600 + 5 * 60, "2 h 5 min"),
    (3 * 3600, "3 h"),
])
def test_recovery_says_back_online_after_how_long(down_s, after):
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    _cycle(eng, T0, "DOWN")
    [resolution] = _cycle(eng, T0 + down_s, "UP")
    assert resolution.message == f"Living-room TV (192.168.68.20) is back online after {after}."


LABEL = "Living-room TV (192.168.68.20)"


def test_packet_loss_and_its_recovery_name_the_device():
    eng = _engine(AlertRule(name="Packet Loss", rule_type="LOSS_THRESHOLD"))
    [alert] = eng.evaluate_cycle({"ts": T0, "states": {WATCHED: "UP"},
                                  "rtts": {WATCHED: -1.0}})
    assert alert.message.startswith(LABEL)
    [resolution] = _cycle(eng, T0 + 12 * 60, "UP")
    assert resolution.message.startswith(LABEL)


def test_slow_and_degraded_name_the_device():
    eng = _engine(
        AlertRule(name="High RTT", rule_type="RTT_THRESHOLD", threshold_ms=50),
        AlertRule(name="Host Degraded", rule_type="HOST_DEGRADED"),
    )
    fired = eng.evaluate_cycle({"ts": T0, "states": {WATCHED: "DEGRADED"},
                                "rtts": {WATCHED: 400.0}})
    assert len(fired) == 2
    assert all(a.message.startswith(LABEL) for a in fired)


def test_flapping_names_the_device():
    eng = _engine(AlertRule(name="Host Flapping", rule_type="FLAP",
                            flap_count=3, flap_window_s=600))
    fired = []
    for i, state in enumerate(["UP", "DOWN", "UP", "DOWN"]):
        fired += _cycle(eng, T0 + i * 60, state)
    flaps = [a for a in fired if a.rule_type == "FLAP"]
    assert flaps and flaps[0].message.startswith(LABEL)


def test_simultaneous_outage_lists_devices_by_name():
    others = [f"192.168.68.{n}" for n in (30, 31, 32, 33)]   # default threshold 5
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"))
    fired = eng.evaluate_cycle({
        "ts": T0,
        "states": {h: "DOWN" for h in [WATCHED, *others]},
        "rtts": {h: -1.0 for h in [WATCHED, *others]},
    })
    [summary] = fired
    assert LABEL in summary.message


def _boom(host):
    raise RuntimeError("db locked")


@pytest.mark.parametrize("namer", [None, lambda host: None, _boom],
                         ids=["no-namer", "no-name", "lookup-fails"])
def test_without_a_name_the_alert_shows_the_bare_address(namer):
    eng = _engine(AlertRule(name="Host Down", rule_type="HOST_DOWN"), namer=namer)
    [alert] = _cycle(eng, T0, "DOWN")
    assert alert.message.startswith("192.168.68.20 went offline")


def test_legacy_wording_is_unchanged_without_the_class_model():
    eng = AlertEngine(store=None, rules=[AlertRule(name="Host Down", rule_type="HOST_DOWN")])
    [alert] = _cycle(eng, T0, "DOWN")
    assert alert.message.startswith("192.168.68.20 has gone offline and is not responding")
    [resolution] = _cycle(eng, T0 + 40, "UP")
    assert resolution.message == "192.168.68.20 is back online — was unreachable for 40s."


def test_router_recovery_reads_minutes_not_raw_seconds():
    eng = AlertEngine(store=None, rules=[AlertRule(
        name="Infra Unreachable", rule_type="INFRA_UNREACHABLE", cooldown_s=0)])
    eng.set_class_model(True)
    for i in range(2):                                    # confirmed at T0 + 30
        eng.evaluate_infra_unreachable_checks("modem-1", True, label="ZTE MC889",
                                              reason="timeout", ts=T0 + i * 30)
    [resolution] = eng.evaluate_infra_unreachable_checks(
        "modem-1", False, label="ZTE MC889", ts=T0 + 30 + 16 * 60 + 10)
    assert resolution.message == "ZTE MC889 is responding again after 16 min."
