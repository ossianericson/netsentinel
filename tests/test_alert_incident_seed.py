"""
Open incidents survive a restart.

`AlertEngine._open_incidents` is in-memory. Before this, a condition still true
when the app restarted was announced again as soon as the rule's plain cooldown
(seeded by `load_last_fired`) ran out — the one-notice-per-incident contract
(tests/test_alert_incident_model.py) only held within a single session.

Contract: `MetricStore.get_open_incidents()` returns the still-open incident
firings from `alert_fired` (newest firing per dedup key, unresolved, no later
resolution row, younger than the reminder interval, incident rule types only);
`AlertEngine.load_open_incidents()` restores both the open incident AND the
check's own `*_since` entry, so the first healthy reading after the restart
closes the incident through the normal resolution path. Restoring only the
incident would leave it open forever when the condition ended while the app was
closed, muting a genuinely new episode as a "reminder".
"""
from __future__ import annotations

import time

import pytest

from modules.alert_engine import AlertEngine, AlertRule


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


def _mesh_open_row(ts: float) -> dict:
    return {"dedup_key": "Mesh Degraded::mesh", "rule_type": "MESH_DEGRADED", "ts": int(ts)}


class TestEngineSeed:
    def test_still_true_after_restart_is_not_announced_again(self, clock):
        eng = _mesh_engine()
        # Fired 10 min before the restart — past the rule's 300 s cooldown.
        eng.load_open_incidents([_mesh_open_row(clock.now - 600)])
        fired = eng.evaluate_mesh_checks(unit_count=5, online_count=4)
        assert _firings(fired) == []

    def test_first_healthy_reading_after_restart_closes_the_incident(self, clock):
        """The condition ended while the app was closed: the restored incident
        must close on the first healthy reading, or the next genuine episode is
        muted as a 'reminder' for up to INCIDENT_REMINDER_SECONDS."""
        eng = _mesh_engine()
        eng.load_open_incidents([_mesh_open_row(clock.now - 600)])
        healed = eng.evaluate_mesh_checks(unit_count=5, online_count=5)
        assert [a.is_resolution for a in healed] == [True]
        clock.now += 3600
        again = eng.evaluate_mesh_checks(unit_count=5, online_count=4)
        assert len(_firings(again)) == 1

    def test_ignores_event_rules_and_malformed_rows(self):
        eng = _mesh_engine()
        eng.load_open_incidents([
            {"dedup_key": "New Device::aa:bb", "rule_type": "NEW_DEVICE", "ts": 1},
            {"dedup_key": None, "rule_type": "MESH_DEGRADED", "ts": 1},
            {"dedup_key": "Mesh Degraded::mesh", "rule_type": "MESH_DEGRADED", "ts": "x"},
            "not-a-dict",
        ])
        eng.load_open_incidents(None)  # must not raise
        assert eng._open_incidents == set()
        assert eng._mesh_degraded_since == {}

    def test_every_incident_type_maps_to_a_real_since_dict(self):
        """Drift guard: a rule type added to INCIDENT_RULE_TYPES without a
        mapping would raise inside app.py's non-fatal wrapper and silently drop
        every restored incident."""
        from modules.alert_engine import _INCIDENT_SINCE_ATTR
        from modules.alert_types import INCIDENT_RULE_TYPES
        eng = _mesh_engine()
        assert set(_INCIDENT_SINCE_ATTR) == set(INCIDENT_RULE_TYPES)
        for attr in _INCIDENT_SINCE_ATTR.values():
            assert isinstance(getattr(eng, attr), dict), attr


# ── MetricStore.get_open_incidents ────────────────────────────────────────────

from modules.alert_types import INCIDENT_RULE_TYPES  # noqa: E402
from modules.metric_store import MetricStore  # noqa: E402


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "seed.db")
    yield s
    s.close()


def _fire(store, name, host, ts, rule_type, resolution=False):
    store.record_alert_fired(
        name, host, "HEALTHY" if resolution else "WARNING", "msg",
        ts=ts, rule_type=rule_type, dedup_key=f"{name}::{host}",
        is_resolution=resolution,
    )


class TestStoreOpenIncidents:
    def test_returns_an_unresolved_incident_firing(self, store):
        now = int(time.time())
        _fire(store, "Mesh Degraded", "mesh", now - 600, "MESH_DEGRADED")
        assert store.get_open_incidents(INCIDENT_RULE_TYPES) == [
            {"dedup_key": "Mesh Degraded::mesh", "rule_type": "MESH_DEGRADED", "ts": now - 600},
        ]

    def test_resolved_incident_is_not_returned(self, store):
        now = int(time.time())
        _fire(store, "Mesh Degraded", "mesh", now - 600, "MESH_DEGRADED")
        _fire(store, "Mesh Degraded", "mesh", now - 300, "MESH_DEGRADED", resolution=True)
        assert store.get_open_incidents(INCIDENT_RULE_TYPES) == []

    def test_older_than_the_window_is_not_returned(self, store):
        """Past one reminder interval the reminder is due anyway — and the
        reference DB holds 22 never-stamped MODEM_SIGNAL_DROP rows from October."""
        now = int(time.time())
        _fire(store, "Modem Signal Drop", "modem", now - 90_000, "MODEM_SIGNAL_DROP")
        assert store.get_open_incidents(INCIDENT_RULE_TYPES, max_age_s=86400) == []

    def test_a_later_unstamped_resolution_row_still_closes_it(self, store):
        """resolved_ts is stamped on one row per resolution, so an older firing
        can stay NULL after its episode ended. A later resolution row for the
        same key means the incident is over, stamped or not."""
        now = int(time.time())
        _fire(store, "Modem Signal Drop", "modem", now - 900, "MODEM_SIGNAL_DROP")
        _fire(store, "Modem Signal Drop", "modem", now - 800, "MODEM_SIGNAL_DROP")
        _fire(store, "Modem Signal Drop", "modem", now - 700, "MODEM_SIGNAL_DROP", resolution=True)
        assert store.get_open_incidents(INCIDENT_RULE_TYPES) == []

    def test_one_row_per_key_newest_firing(self, store):
        now = int(time.time())
        _fire(store, "Host Down", "10.0.0.9", now - 900, "HOST_DOWN")
        _fire(store, "Host Down", "10.0.0.9", now - 100, "HOST_DOWN")
        assert store.get_open_incidents(INCIDENT_RULE_TYPES) == [
            {"dedup_key": "Host Down::10.0.0.9", "rule_type": "HOST_DOWN", "ts": now - 100},
        ]

    def test_event_rule_types_are_not_returned(self, store):
        now = int(time.time())
        _fire(store, "New Device", "aa:bb:cc:dd:ee:ff", now - 60, "NEW_DEVICE")
        assert store.get_open_incidents(INCIDENT_RULE_TYPES) == []


# ── End to end + startup wiring ───────────────────────────────────────────────

def test_restart_round_trip_through_the_real_store(store, clock):
    """No hand-built rows (RULE-DBG5): what the store returns is what the
    engine accepts, and the still-open incident stays quiet after restart."""
    _fire(store, "Mesh Degraded", "mesh", int(clock.now) - 600, "MESH_DEGRADED")
    eng = _mesh_engine()
    eng.load_open_incidents(store.get_open_incidents(INCIDENT_RULE_TYPES))
    assert _firings(eng.evaluate_mesh_checks(unit_count=5, online_count=4)) == []


def test_app_seeds_open_incidents_at_startup():
    """app.py must feed the store's open incidents to the engine, beside the
    cooldown seed — otherwise the whole feature is dead code at runtime."""
    import ast
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    calls = [
        n for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and n.func.attr == "load_open_incidents"
    ]
    assert calls, "app.py never calls AlertEngine.load_open_incidents()"
    arg = calls[0].args[0]
    assert isinstance(arg, ast.Call) and getattr(arg.func, "attr", "") == "get_open_incidents"
