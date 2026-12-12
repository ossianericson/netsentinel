"""
Tests for modules/metric_store_writes_device.py (_DeviceWritesMixin).

These methods are exercised indirectly by test_metric_store.py, test_device_tracker.py,
test_topology_snapshot.py, and test_rest_api.py — this file covers the mixin's
public surface directly to satisfy RULE-T1 (every module needs a test file).
"""
import time

import pytest

from modules.metric_store import MetricStore


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "test.db")
    yield s
    s.close()


class TestIpObservation:
    def test_record_and_read_back(self, store):
        store.record_ip_observation("aa:bb:cc:00:01:01", "10.0.0.1")
        rows = [tuple(r) for r in store.get_ip_history_stats("aa:bb:cc:00:01:01")]
        assert rows == [("10.0.0.1", 1)]

    def test_repeat_observation_increments_seen_count(self, store):
        store.record_ip_observation("aa:bb:cc:00:01:02", "10.0.0.2")
        store.record_ip_observation("aa:bb:cc:00:01:02", "10.0.0.2")
        rows = [tuple(r) for r in store.get_ip_history_stats("aa:bb:cc:00:01:02")]
        assert rows == [("10.0.0.2", 2)]

    def test_empty_mac_or_ip_is_noop(self, store):
        store.record_ip_observation("", "10.0.0.3")
        store.record_ip_observation("aa:bb:cc:00:01:03", "")
        assert store.get_ip_history_stats("aa:bb:cc:00:01:03") == []

    def test_get_total_seen_count_sums_across_ips(self, store):
        mac = "aa:bb:cc:00:01:04"
        store.record_ip_observation(mac, "10.0.0.4")
        store.record_ip_observation(mac, "10.0.0.4")
        store.record_ip_observation(mac, "10.0.0.5")
        assert store.get_total_seen_count(mac) == 3

    def test_get_total_seen_count_unknown_mac_is_zero(self, store):
        assert store.get_total_seen_count("aa:bb:cc:ff:ff:ff") == 0


class TestDeviceStability:
    def test_update_with_role(self, store):
        mac = "aa:bb:cc:00:02:01"
        store.upsert_known_device(mac, ip="10.0.1.1")
        store.update_device_stability(mac, scan_count=5, ip_stability=0.9, inferred_role="gateway")
        kd = store.get_known_devices()[mac]
        assert kd.scan_count == 5
        assert abs(kd.ip_stability - 0.9) < 1e-9
        assert kd.inferred_role == "gateway"

    def test_update_without_role_preserves_existing(self, store):
        mac = "aa:bb:cc:00:02:02"
        store.upsert_known_device(mac, ip="10.0.1.2")
        store.update_device_stability(mac, scan_count=5, ip_stability=0.9, inferred_role="server")
        store.update_device_stability(mac, scan_count=6, ip_stability=0.95, inferred_role=None)
        kd = store.get_known_devices()[mac]
        assert kd.scan_count == 6
        assert kd.inferred_role == "server"


class TestDeviceAnnotations:
    def test_save_and_get(self, store):
        store.save_device_annotations("aa:bb:cc:00:03:01", user_label="Office PC", room="Office")
        ann = store.get_device_annotations("aa:bb:cc:00:03:01")
        assert ann["user_label"] == "Office PC"

    def test_get_missing_returns_empty_dict(self, store):
        assert store.get_device_annotations("aa:bb:cc:ff:ff:fe") == {}

    def test_get_all_returns_every_mac(self, store):
        store.save_device_annotations("aa:bb:cc:00:03:02", user_label="A")
        store.save_device_annotations("aa:bb:cc:00:03:03", user_label="B")
        all_ann = store.get_all_device_annotations()
        assert all_ann["aa:bb:cc:00:03:02"]["user_label"] == "A"
        assert all_ann["aa:bb:cc:00:03:03"]["user_label"] == "B"

    def test_partial_update_preserves_other_fields(self, store):
        mac = "aa:bb:cc:00:03:04"
        store.save_device_annotations(
            mac,
            user_label="Office PC",
            location="Server Room",
            owner="IT Dept",
            asset_tag="AT-042",
            notes="Original note",
        )
        store.save_device_annotations(mac, notes="Only updating the note")
        ann = store.get_device_annotations(mac)
        assert ann["notes"] == "Only updating the note"
        assert ann["user_label"] == "Office PC"
        assert ann["location"] == "Server Room"
        assert ann["owner"] == "IT Dept"
        assert ann["asset_tag"] == "AT-042"


class TestDeviceChangeEvents:
    def test_record_and_get(self, store):
        store.record_device_change_event("aa:bb:cc:00:04:01", "ip_changed", "10.0.0.1", "10.0.0.2", "scan")
        evs = store.get_device_change_events("aa:bb:cc:00:04:01")
        assert len(evs) == 1
        assert evs[0]["event_type"] == "ip_changed"

    def test_empty_mac_is_noop(self, store):
        store.record_device_change_event("", "ip_changed", "1", "2", "scan")
        assert store.get_all_device_change_events() == []

    def test_get_all_across_macs(self, store):
        store.record_device_change_event("aa:bb:cc:00:04:02", "hostname_changed", "old", "new", "scan")
        store.record_device_change_event("aa:bb:cc:00:04:03", "hostname_changed", "old2", "new2", "scan")
        all_evs = store.get_all_device_change_events()
        macs = {e["mac"] for e in all_evs}
        assert {"aa:bb:cc:00:04:02", "aa:bb:cc:00:04:03"} <= macs

    def test_noop_change_is_not_recorded(self, store):
        """Device Identity Program Phase 1: old_value == new_value is a pure
        no-op write -- 47.5% of class_changed rows on the reference network
        were exactly this, from a writer that stamps old_value from an
        in-memory DeviceInfo that was often already equal to what it wrote.
        No row means the Timeline / device-detail audit trail stops rendering
        "Type identified" for a device whose type never actually changed."""
        mac = "aa:bb:cc:00:04:04"
        store.record_device_change_event(mac, "class_changed", "Router", "Router", "scan")
        assert store.get_device_change_events(mac) == []

    def test_noop_change_with_both_empty_is_not_recorded(self, store):
        mac = "aa:bb:cc:00:04:05"
        store.record_device_change_event(mac, "class_changed", "", "", "scan")
        assert store.get_device_change_events(mac) == []

    def test_real_change_is_still_recorded(self, store):
        """The guard must only suppress a true no-op -- a genuine change from
        one value to another (including from/to blank) must still be written."""
        mac = "aa:bb:cc:00:04:06"
        store.record_device_change_event(mac, "class_changed", "", "Router", "scan")
        store.record_device_change_event(mac, "class_changed", "Router", "Switch", "scan")
        evs = store.get_device_change_events(mac)
        assert len(evs) == 2


class TestTopologySnapshots:
    def test_save_and_get_last(self, store):
        store.save_topology_snapshot(1000, '{"a": 1}')
        row = store.get_last_topology_snapshot()
        assert row == (1000, '{"a": 1}')

    def test_get_last_returns_none_when_empty(self, store):
        assert store.get_last_topology_snapshot() is None

    def test_prune_keeps_only_latest_n(self, store):
        for ts in range(15):
            store.save_topology_snapshot(ts, "{}", keep=10)
        rows = store._execute_read("SELECT COUNT(*) FROM topology_snapshots")
        assert rows[0][0] <= 10


class TestKnownDeviceWrites:
    def test_upsert_and_authorize(self, store):
        mac = "aa:bb:cc:00:05:01"
        store.upsert_known_device(mac, ip="10.0.2.1", vendor="Cisco")
        store.set_device_authorized(mac, False)
        kd = store.get_known_devices()[mac]
        assert kd.is_authorized is False

    def test_record_device_state(self, store):
        store.record_device_state("10.0.2.2", "aa:bb:cc:00:05:02", "host", "UP", rtt_ms=5.0)

    def test_record_device_event_rejects_invalid_type(self, store):
        with pytest.raises(ValueError):
            store.record_device_event("10.0.2.3", "NOT_A_TYPE")

    def test_hostname_resolved_at_round_trips(self, store):
        """Part 2/L8: the TTL hostname cache needs this timestamp read back exactly."""
        mac = "aa:bb:cc:00:05:03"
        store.upsert_known_device(mac, ip="10.0.2.4", hostname="mypc", hostname_resolved_at=1000)
        kd = store.get_known_devices()[mac]
        assert kd.hostname_resolved_at == 1000

    def test_hostname_resolved_at_defaults_to_none_when_never_passed(self, store):
        mac = "aa:bb:cc:00:05:04"
        store.upsert_known_device(mac, ip="10.0.2.5")
        kd = store.get_known_devices()[mac]
        assert kd.hostname_resolved_at is None

    def test_hostname_resolved_at_none_preserves_prior_value(self, store):
        """A cache-hit scan must not pass hostname_resolved_at at all (None), so
        COALESCE preserves the original resolution timestamp -- otherwise the
        TTL clock would reset on every scan and never expire."""
        mac = "aa:bb:cc:00:05:05"
        store.upsert_known_device(mac, ip="10.0.2.6", hostname="mypc", hostname_resolved_at=1000)
        store.upsert_known_device(mac, ip="10.0.2.6", hostname="mypc", hostname_resolved_at=None)
        kd = store.get_known_devices()[mac]
        assert kd.hostname_resolved_at == 1000


class TestUpsertKeepsWhatItWasNotGiven:
    """An omitted column means "I don't know", never "reset it".

    VALUES(COALESCE(?, 0.0)) turned an omitted argument into 0.0 before the ON
    CONFLICT clause saw it, so COALESCE(excluded.x, x) could never keep the
    stored value. A vendor lookup or an ordinary scan wiped the confidence.
    """

    def test_confidence_survives_an_upsert_that_omits_it(self, store):
        mac = "aa:bb:cc:00:05:11"
        store.upsert_known_device(mac, device_type="Mesh Network Node", confidence=0.9)
        store.upsert_known_device(mac, vendor="TP-Link")
        assert store.get_known_devices()[mac].confidence == 0.9

    def test_a_new_type_without_confidence_does_not_inherit_the_old_types(self, store):
        """0.9 was the evidence for "Mesh Network Node", not for "Smart Plug"."""
        mac = "aa:bb:cc:00:05:12"
        store.upsert_known_device(mac, device_type="Mesh Network Node", confidence=0.9)
        store.upsert_known_device(mac, device_type="Mesh Network Node")
        assert store.get_known_devices()[mac].confidence == 0.9, "same type, same evidence"
        store.upsert_known_device(mac, device_type="Smart Plug")
        assert store.get_known_devices()[mac].confidence == 0.0

    def test_randomized_mac_flag_survives_an_upsert_that_omits_it(self, store):
        mac = "aa:bb:cc:00:05:13"
        store.upsert_known_device(mac, mac_randomized=True)
        store.upsert_known_device(mac, device_type="Smartphone", confidence=0.6)
        assert store.get_known_devices()[mac].mac_randomized is True
        store.upsert_known_device(mac, mac_randomized=False)
        assert store.get_known_devices()[mac].mac_randomized is False

    def test_an_unauthorized_device_stays_so_when_the_flag_is_omitted(self, store):
        mac = "aa:bb:cc:00:05:14"
        store.upsert_known_device(mac)
        assert store.get_known_devices()[mac].is_authorized is True, "insert default"
        store.set_device_authorized(mac, False)
        store.upsert_known_device(mac, vendor="TP-Link")
        assert store.get_known_devices()[mac].is_authorized is False

    def test_last_seen_survives_an_upsert_that_omits_the_time(self, store):
        """Looking up a vendor is not seeing the device: it stays last seen when it was."""
        mac = "aa:bb:cc:00:05:15"
        five_days_ago = int(time.time()) - 5 * 86400
        store.upsert_known_device(mac, ip="10.0.2.15", ts=five_days_ago)
        store.upsert_known_device(mac, vendor="TP-Link")
        assert store.get_known_devices()[mac].last_seen == five_days_ago

    def test_a_new_row_without_a_time_is_first_and_last_seen_now(self, store):
        mac = "aa:bb:cc:00:05:16"
        before = int(time.time())
        store.upsert_known_device(mac)
        kd = store.get_known_devices()[mac]
        assert kd.first_seen == kd.last_seen
        assert before <= kd.last_seen <= int(time.time())

    def test_a_given_time_moves_last_seen_and_leaves_first_seen(self, store):
        mac = "aa:bb:cc:00:05:17"
        store.upsert_known_device(mac, ts=1000)
        store.upsert_known_device(mac, ts=2000)
        kd = store.get_known_devices()[mac]
        assert (kd.first_seen, kd.last_seen) == (1000, 2000)


class TestClassificationOverrides:
    def test_set_and_clear(self, store):
        mac = "aa:bb:cc:00:06:01"
        store.set_classification_override(mac, "Router")
        assert store.get_classification_override(mac) == "Router"
        store.clear_classification_override(mac)
        assert store.get_classification_override(mac) is None


class TestDeviceCapabilities:
    """known_device.capabilities — what a device can DO (schema v23).

    Deliberately separate from `services`, which service_mapper owns and fills
    with expected internet services ("Netflix", "Spotify"). Overloading that
    column would put protocol capabilities in the Inventory drawer's Services
    row, mixing two unrelated meanings.
    """

    def test_capability_is_recorded_and_read_back(self, store):
        mac = "aa:bb:cc:00:0c:01"
        store.upsert_known_device(mac, ip="10.0.0.11")
        store.record_device_capability(mac, "Cast target")
        assert store.get_device_capabilities(mac) == ["Cast target"]

    def test_capabilities_accumulate_across_observations(self, store):
        """The whole point: a device that casts AND does AirPlay keeps both.

        This is the union that replaces the old behaviour, where each new
        announcement overwrote the device's identity with a different guess.
        """
        mac = "aa:bb:cc:00:0c:02"
        store.upsert_known_device(mac, ip="10.0.0.12")
        store.record_device_capability(mac, "Cast target")
        store.record_device_capability(mac, "AirPlay audio")
        assert store.get_device_capabilities(mac) == ["AirPlay audio", "Cast target"]

    def test_repeat_capability_does_not_duplicate(self, store):
        mac = "aa:bb:cc:00:0c:03"
        store.upsert_known_device(mac, ip="10.0.0.13")
        for _ in range(4):
            store.record_device_capability(mac, "Spotify Connect")
        assert store.get_device_capabilities(mac) == ["Spotify Connect"]

    def test_empty_mac_or_capability_is_noop(self, store):
        mac = "aa:bb:cc:00:0c:04"
        store.upsert_known_device(mac, ip="10.0.0.14")
        store.record_device_capability(mac, "")
        store.record_device_capability("", "Cast target")
        assert store.get_device_capabilities(mac) == []

    def test_unknown_mac_reads_back_empty(self, store):
        assert store.get_device_capabilities("aa:bb:cc:00:0c:99") == []

    def test_capabilities_do_not_touch_the_services_column(self, store):
        """Regression: the two columns carry different meanings.

        service_mapper writes `services`; the Inventory drawer renders it as
        "Services: Netflix, YouTube". A capability write must leave it alone.
        """
        import json
        mac = "aa:bb:cc:00:0c:05"
        store.upsert_known_device(
            mac, ip="10.0.0.15", services=json.dumps(["Netflix", "Spotify"])
        )
        store.record_device_capability(mac, "Cast target")

        dev = store.get_known_devices()[mac]
        assert json.loads(dev.services) == ["Netflix", "Spotify"]
        assert store.get_device_capabilities(mac) == ["Cast target"]
