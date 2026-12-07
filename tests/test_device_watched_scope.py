"""
MetricStore.is_device_watched() — the alert model v3 scope source (RULE-ALERT3).

A device is watched only by explicit user intent (known_device.alert_opt_in).
An IP is a lease, not an identity (RULE-ID1): the reference network has five
MACs at 192.168.68.63, one an old "infrastructure" row last seen months ago.
So an IP answers from the row(s) most recently seen there — never "any
historical row", which is how stale rows leaked importance before.
"""
from __future__ import annotations

import pytest

from modules.metric_store import MetricStore

IP = "192.168.68.63"


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "watched.db")
    yield s
    s.close()


def test_marked_mac_is_watched(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:01", ip=IP, ts=1000)
    store.set_device_alert_opt_in("aa:aa:aa:aa:aa:01", True)
    assert store.is_device_watched("aa:aa:aa:aa:aa:01")
    assert store.is_device_watched(IP)


def test_unmarked_device_is_not_watched(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:02", ip=IP, ts=1000)
    assert not store.is_device_watched(IP)
    assert not store.is_device_watched("aa:aa:aa:aa:aa:02")


def test_unknown_identifier_is_not_watched(store):
    assert not store.is_device_watched("10.9.9.9")


def test_stale_marked_row_at_the_ip_does_not_make_the_new_occupant_watched(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:03", ip=IP, ts=1000)
    store.set_device_alert_opt_in("aa:aa:aa:aa:aa:03", True)
    store.upsert_known_device("aa:aa:aa:aa:aa:04", ip=IP, ts=9000)   # new lease holder
    assert not store.is_device_watched(IP)
    assert store.is_device_watched("aa:aa:aa:aa:aa:03")              # by MAC, still yes


def test_tie_on_newest_row_is_watched_if_any_tied_row_is_marked(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:05", ip=IP, ts=5000)
    store.upsert_known_device("aa:aa:aa:aa:aa:06", ip=IP, ts=5000)
    store.set_device_alert_opt_in("aa:aa:aa:aa:aa:06", True)
    assert store.is_device_watched(IP)
