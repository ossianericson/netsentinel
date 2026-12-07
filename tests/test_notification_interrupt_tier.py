"""
Who gets interrupted — pop-ups and phone pushes only for what matters.

Decision (owner, 2026-12-07): an alert *interrupts* (toast / push / email) only
when it is Critical, security-relevant, or about infrastructure / a target the
user explicitly watches. Everything else still lands in Alert History (the
inbox) — persistence is not the router's job and is untouched. A channel on
which the user picked specific rules keeps exactly those (an explicit ask).

Recoveries: a "back to normal" is delivered on a channel only if that channel
delivered the matching problem. Before, resolutions skipped every filter, so a
problem below the floor still produced a "fixed" pop-up for something never shown.
"""
from __future__ import annotations

from modules.alert_types import AlertFired, INTERRUPT_RULE_TYPES
from modules.notification_router import NotificationRouter, ToastChannel


def _alert(rule_type, severity="WARNING", host="h", resolution=False, name=None):
    return AlertFired(
        rule_name=name or rule_type.title(), rule_type=rule_type, host=host,
        message="m", severity="HEALTHY" if resolution else severity, ts=1,
        is_resolution=resolution,
    )


def _router(**toast_kw):
    toast_kw.setdefault("enabled", True)
    toast_kw.setdefault("min_severity", "WARNING")
    r = NotificationRouter()
    r.set_channels([ToastChannel(**toast_kw)])
    shown = []
    r.set_toast_callback(shown.append)
    return r, shown


def test_interrupt_set_is_security_and_infrastructure():
    for rt in ("ARP_SPOOF", "ROGUE_DHCP", "INFRA_UNREACHABLE", "MESH_DEGRADED",
               "HOST_DOWN", "SERVICE_DOWN"):
        assert rt in INTERRUPT_RULE_TYPES
    for rt in ("NEW_DEVICE", "DEVICE_GONE", "NEW_OPEN_PORT", "MODEM_SIGNAL_DROP",
               "JITTER_HIGH", "IP_CHURN", "TREND_FORECAST", "GRADE_REGRESSION"):
        assert rt not in INTERRUPT_RULE_TYPES


def test_inbox_only_warning_does_not_pop_up():
    r, shown = _router()
    r.dispatch(_alert("NEW_DEVICE"))
    r.dispatch(_alert("MODEM_SIGNAL_DROP"))
    assert shown == []


def test_infrastructure_warning_pops_up():
    r, shown = _router()
    r.dispatch(_alert("MESH_DEGRADED"))
    assert len(shown) == 1


def test_any_critical_pops_up():
    r, shown = _router()
    r.dispatch(_alert("NEW_OPEN_PORT", severity="CRITICAL"))
    assert len(shown) == 1


def test_explicit_rule_pick_on_a_channel_is_honoured():
    r, shown = _router(rule_types=["NEW_DEVICE"])
    r.dispatch(_alert("NEW_DEVICE"))
    assert len(shown) == 1


def test_recovery_of_a_problem_never_shown_is_not_shown():
    r, shown = _router()
    r.dispatch(_alert("MODEM_SIGNAL_DROP"))                  # inbox only
    r.dispatch(_alert("MODEM_SIGNAL_DROP", resolution=True))
    assert shown == []


def test_recovery_of_a_shown_problem_is_shown_once():
    r, shown = _router()
    r.dispatch(_alert("MESH_DEGRADED"))
    r.dispatch(_alert("MESH_DEGRADED", resolution=True))
    r.dispatch(_alert("MESH_DEGRADED", resolution=True))     # stray duplicate
    assert [a.is_resolution for a in shown] == [False, True]
