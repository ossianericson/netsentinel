"""
First-run tour text matches how alerts work since v2.6.0 (audit T1).

Step 3 must say a row can be named, retyped and watched (audit D3, RULE-ALERT3).
Step 5 must not promise an alert for every outage: a device going offline alerts
only for a device the user marked, and the default-on set is new devices and
the router, mesh and modem (modules.alert_suppressor.DEFAULT_ENABLED_RULES).
"""
from __future__ import annotations

import pytest

from modules.alert_suppressor import DEFAULT_ENABLED_RULES


@pytest.fixture
def steps(monkeypatch):
    captured = {}

    class _Chain:
        def __init__(self, _dash, steps, **_kw):
            captured["steps"] = steps

        def start(self):
            pass  # nothing is shown

    monkeypatch.setattr("ui.widgets.coach_mark.CoachMarkChain", _Chain)
    from ui.guided_tour import GuidedTour

    class _Dash:
        pass

    GuidedTour(_Dash())._launch()
    return captured["steps"]


def test_step_three_says_what_a_row_can_do(steps):
    body = steps[2]["body"]
    assert "name it" in body
    assert "correct its type" in body
    assert "alert when it goes offline" in body


def test_step_five_states_the_opt_in_device_rule(steps):
    body = steps[4]["body"]
    assert "outage is detected" not in body
    assert "only if you marked it on Devices" in body
    assert "new device joins" in body


def test_step_five_names_only_alerts_that_are_on_by_default():
    # The sentence's claims, tied to the shipped default-on set.
    assert {"New Device", "Infrastructure Unreachable", "Mesh Degraded",
            "Modem Signal Drop"} <= DEFAULT_ENABLED_RULES
    assert "Host Down" in DEFAULT_ENABLED_RULES   # watch-scoped: marked devices only
