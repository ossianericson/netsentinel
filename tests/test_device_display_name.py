"""
MetricStore.get_device_display_name() — the name an alert uses for a device
(alert model v3, Step 2: "Living-room TV went offline", not "192.168.68.51").

Order: custom_name > hostname > device type > vendor. Placeholders a scanner
leaves behind ("Unknown Device", "in-addr") are not names. An IP is a lease,
not an identity (RULE-ID1): it answers from the row(s) most recently seen
there, and when those disagree it returns None so the caller shows the bare
address rather than guessing a claimant.
"""
from __future__ import annotations

import pytest

from modules.metric_store import MetricStore

IP = "192.168.68.51"


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "names.db")
    yield s
    s.close()


def test_custom_name_wins(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:01", ip=IP, hostname="tv-01",
                              vendor="Samsung", device_type="Smart TV", ts=1000)
    store.update_device_ha_info("aa:aa:aa:aa:aa:01", custom_name="Living-room TV")
    assert store.get_device_display_name(IP) == "Living-room TV"
    assert store.get_device_display_name("aa:aa:aa:aa:aa:01") == "Living-room TV"


@pytest.mark.parametrize("hostname, vendor, device_type, expected", [
    ("PS5-D79FFE", "Sony Interactive Entertainment", "Games Console", "PS5-D79FFE"),
    (None, "Samsung", "Smart TV", "Smart TV"),
    ("in-addr", "Samsung", "Smart TV", "Smart TV"),          # reverse-DNS zone label
    (None, "Espressif Inc.", "Unknown Device", "Espressif"),      # one spelling per brand (v2.9.3)
    (None, "Unknown", "Unknown Device", None),               # nothing to name it by
])
def test_falls_back_hostname_then_type_then_vendor(store, hostname, vendor,
                                                   device_type, expected):
    store.upsert_known_device("aa:aa:aa:aa:aa:02", ip=IP, hostname=hostname,
                              vendor=vendor, device_type=device_type, ts=1000)
    assert store.get_device_display_name(IP) == expected


def test_stale_row_at_the_ip_does_not_name_the_new_occupant(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:03", ip=IP, hostname="old-laptop", ts=1000)
    store.upsert_known_device("aa:aa:aa:aa:aa:04", ip=IP, device_type="Tablet", ts=9000)
    assert store.get_device_display_name(IP) == "Tablet"


def test_tied_rows_that_agree_share_the_name(store):
    # Reference network: two MACs tied for newest at .59, both "Tablet".
    store.upsert_known_device("aa:aa:aa:aa:aa:05", ip=IP, device_type="Tablet", ts=5000)
    store.upsert_known_device("aa:aa:aa:aa:aa:06", ip=IP, device_type="Tablet", ts=5000)
    assert store.get_device_display_name(IP) == "Tablet"


def test_tied_rows_that_disagree_name_nobody(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:07", ip=IP, hostname="PS4-C8208A", ts=5000)
    store.upsert_known_device("aa:aa:aa:aa:aa:08", ip=IP, device_type="Smart TV", ts=5000)
    assert store.get_device_display_name(IP) is None


def test_unknown_identifier_has_no_name(store):
    assert store.get_device_display_name("10.9.9.9") is None


# ── Type corrections and the Devices Name column (audit D3) ─────────────────

def test_type_correction_outranks_the_classifier_type(store):
    # A PS4 the classifier called "Router / Gateway", corrected by the user.
    store.upsert_known_device("aa:aa:aa:aa:aa:09", ip=IP, vendor="Sony",
                              device_type="Router / Gateway", ts=1000)
    store.set_classification_override("aa:aa:aa:aa:aa:09", "Games Console")
    assert store.get_device_display_name(IP) == "Games Console"
    assert store.get_device_display_name("aa:aa:aa:aa:aa:09") == "Games Console"


def test_device_names_marks_which_names_the_user_gave(store):
    store.upsert_known_device("aa:aa:aa:aa:aa:10", ip="192.168.68.58",
                              hostname="Kitchen-Audio", vendor="Google", ts=1000)
    store.update_device_ha_info("aa:aa:aa:aa:aa:10", custom_name="Kitchen speaker")
    store.upsert_known_device("aa:aa:aa:aa:aa:11", ip="192.168.68.68", vendor="Sony",
                              device_type="Router / Gateway", ts=1000)
    store.set_classification_override("aa:aa:aa:aa:aa:11", "Games Console")
    store.upsert_known_device("aa:aa:aa:aa:aa:12", ip="192.168.68.70",
                              hostname="iPad", ts=1000)
    store.upsert_known_device("aa:aa:aa:aa:aa:13", ip="192.168.68.71",
                              vendor="Unknown", device_type="Unknown Device", ts=1000)

    names = store.get_device_names()

    assert names["aa:aa:aa:aa:aa:10"] == ("Kitchen speaker", True)
    assert names["aa:aa:aa:aa:aa:11"] == ("Games Console", False)
    assert names["aa:aa:aa:aa:aa:12"] == ("iPad", False)
    assert "aa:aa:aa:aa:aa:13" not in names        # nothing to name it by


def test_device_names_keys_are_lowercase_macs(store):
    store.upsert_known_device("AA:AA:AA:AA:AA:14", ip=IP, hostname="nas", ts=1000)
    assert store.get_device_names().get("aa:aa:aa:aa:aa:14") == ("nas", False)
