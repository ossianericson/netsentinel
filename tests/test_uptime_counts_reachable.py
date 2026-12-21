"""Uptime counts every sample where the host answered, slow or not (trust week, D6).

availability_monitor marks a host DEGRADED when it answers above the RTT
threshold; v2.8.0's uptime queries, the REST /uptime endpoint and the
uptime%[] trigger counted only UP, so a device that answered every ping slowly
showed 0 % uptime. All four now share REACHABLE_STATES.
"""
from __future__ import annotations

import time

import pytest

from modules.metric_store import MetricStore
from modules.metric_store_schema import REACHABLE_STATES

IP = "192.168.1.50"


@pytest.fixture()
def store():
    s = MetricStore(db_path=":memory:")
    now = int(time.time())
    # 2 UP, 1 DEGRADED (slow but answered), 1 DOWN in the last hour → 75 % up.
    for i, state in enumerate(("UP", "DEGRADED", "UP", "DOWN")):
        s.record_device_state(IP, None, None, state, rtt_ms=None if state == "DOWN" else 20.0,
                              ts=now - 600 + i * 60)
    yield s
    s.close()


def test_monitor_and_uptime_agree_on_what_reachable_means():
    from modules import availability_monitor
    assert set(availability_monitor._REACHABLE_STATES) == set(REACHABLE_STATES)


def test_uptime_pct_counts_degraded_as_up(store):
    assert store.query_uptime_pct(IP, hours=1) == 75.0


def test_uptime_table_counts_degraded_as_up(store):
    row = next(r for r in store.query_uptime_table([1.0]) if r["ip"] == IP)
    assert row["1.0"] == 75.0


def test_always_slow_device_is_fully_up():
    s = MetricStore(db_path=":memory:")
    now = int(time.time())
    for i in range(5):
        s.record_device_state(IP, None, None, "DEGRADED", rtt_ms=400.0, ts=now - 300 + i * 30)
    assert s.query_uptime_pct(IP, hours=1) == 100.0
    s.close()


def test_uptime_trigger_function_counts_degraded_as_up(store):
    from modules.trigger_expression import _eval_metric, _Metric
    assert _eval_metric(_Metric(func="uptime%", ip=IP, window_s=3600), store) == 75.0


def test_rest_uptime_endpoint_counts_degraded_as_up(monkeypatch):
    from modules import rest_api as m

    key = "testkey" + "a" * 57
    monkeypatch.setattr(m, "_KEYRING_OK", True)
    monkeypatch.setattr(m, "get_stored_api_key", lambda: key)

    class _Store:
        def query_device_state_since(self, ip, since):
            return [{"state": s, "rtt_ms": 20.0} for s in ("UP", "DEGRADED", "UP", "DOWN")]

    app = m.create_app(_Store())
    app.config["TESTING"] = True
    with app.test_client() as client:
        resp = client.get(f"/uptime/{IP}", headers={"X-API-Key": key})
    assert resp.status_code == 200
    assert resp.get_json()["uptime_pct"] == 75.0
