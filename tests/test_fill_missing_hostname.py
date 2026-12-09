"""
MetricStore.fill_missing_hostname() — audit Decision 1 (option 2).

DeviceTracker.process_scan() writes known_device before mesh/plugin enrichment
runs, so a name the Deco app or a router plugin knows ("Kitchen-Audio") never
reached the database: the Devices Name column, the device popover and alert
wording fell back to the type ("Streaming Stick").

The fill is an enrichment, not an inventory write: it only ever fills a
hostname that is missing (NULL, blank, or a reverse-DNS placeholder the naming
code already ignores), never overwrites a real one, never creates a row, and is
keyed by MAC only (RULE-ID1).
"""
from __future__ import annotations

import pytest

from modules.metric_store import MetricStore

MAC = "54:60:09:ee:10:2a"
IP = "192.168.68.58"


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "fill.db")
    yield s
    s.close()


def test_fills_a_null_hostname_so_the_device_is_named(store):
    store.upsert_known_device(MAC, ip=IP, device_type="Streaming Stick", ts=1000)
    assert store.get_device_display_name(MAC) == "Streaming Stick"

    assert store.fill_missing_hostname(MAC, "Kitchen-Audio") is True

    assert store.get_device_display_name(MAC) == "Kitchen-Audio"
    assert store.get_device_display_name(IP) == "Kitchen-Audio"


@pytest.mark.parametrize("placeholder", ["", "  ", "in-addr", "arpa", "ip6", "local", "IN-ADDR"])
def test_fills_a_blank_or_reverse_dns_placeholder(store, placeholder):
    # The reference DB holds "in-addr" for six devices; the naming code
    # already skips it, so it is a missing name, not a real one.
    store.upsert_known_device(MAC, ip=IP, hostname=placeholder,
                              device_type="Streaming Stick", ts=1000)
    assert store.fill_missing_hostname(MAC, "Kitchen-Audio") is True
    assert store.get_device_display_name(MAC) == "Kitchen-Audio"


def test_never_overwrites_a_real_hostname(store):
    # Guard pinned here; covered by slice 1's WHERE clause.
    store.upsert_known_device(MAC, ip=IP, hostname="PS5-D79FFE", ts=1000)
    assert store.fill_missing_hostname(MAC, "Kitchen-Audio") is False
    assert store.get_device_display_name(MAC) == "PS5-D79FFE"


def test_never_creates_a_row_for_an_unknown_mac(store):
    # The inventory has one writer (DeviceTracker.process_scan); this is enrichment.
    assert store.fill_missing_hostname(MAC, "Kitchen-Audio") is False
    assert store.get_device_names() == {}


@pytest.mark.parametrize("mac, name", [("", "Kitchen-Audio"), (MAC, ""), (MAC, "   ")])
def test_blank_input_is_a_no_op(store, mac, name):
    store.upsert_known_device(MAC, ip=IP, device_type="Streaming Stick", ts=1000)
    assert store.fill_missing_hostname(mac, name) is False
    assert store.get_device_display_name(MAC) == "Streaming Stick"
