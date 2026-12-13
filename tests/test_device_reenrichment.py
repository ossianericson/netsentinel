"""
Tests for modules/device_reenrichment.py.

Every identity fix so far only affects FUTURE writes. The rows a user already
has keep whatever a previous build decided — measured on the reference network,
8 of 34 rows carried a vendor that disagreed with what `lookup_vendor()` answers
today, including one whose stored vendor was "Sonos" for a device whose IEEE
vendor is "Frontier Silicon Ltd", and three rows with a NULL device_type.

So a classifier fix silently does nothing for the install that needed it, until
something happens to rewrite each row. This pass closes that gap on upgrade.
"""
from __future__ import annotations

import pytest

from modules.metric_store import MetricStore


@pytest.fixture
def store(tmp_path):
    s = MetricStore(db_path=tmp_path / "reenrich.db")
    yield s
    s.close()


@pytest.fixture
def known_vendor(monkeypatch):
    """Pin vendor lookup so the test does not depend on the bundled IEEE data."""
    table = {
        "aa:bb:cc:00:01:01": "Intel Corporate",
        "aa:bb:cc:00:01:02": "Frontier Silicon Ltd",
        "aa:bb:cc:00:01:03": "Raspberry Pi",
        "aa:bb:cc:00:01:04": "",
    }
    monkeypatch.setattr(
        "modules.device_reenrichment.lookup_vendor",
        lambda mac, **_kw: table.get(mac.lower(), ""),
    )
    return table


class TestVendorHealing:
    def test_a_stale_vendor_is_corrected(self, store, known_vendor):
        """The measured case: stored "Sonos" for a Frontier Silicon device."""
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:02"
        store.upsert_known_device(mac, ip="10.0.0.2", vendor="Sonos",
                                  device_type="Streaming Stick")
        result = reenrich_known_devices(store)

        assert store.get_known_devices()[mac].vendor == "Frontier Silicon Ltd"
        assert result.vendors_corrected == 1

    def test_a_vendor_correction_changes_only_the_vendor(
        self, store, known_vendor
    ):
        """RULE-DB1: correcting a vendor must not re-authorize a device or
        wipe its label's confidence."""
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:02"
        store.upsert_known_device(mac, vendor="Sonos", confidence=0.9,
                                  device_type="Smart Speaker / Audio",
                                  mac_randomized=True, is_authorized=False)
        result = reenrich_known_devices(store)

        kd = store.get_known_devices()[mac]
        assert result.vendors_corrected == 1 and result.types_corrected == 0
        assert (kd.vendor, kd.confidence, kd.mac_randomized, kd.is_authorized) == (
            "Frontier Silicon Ltd", 0.9, True, False)

    def test_an_absent_ieee_answer_leaves_the_stored_vendor_alone(
        self, store, known_vendor
    ):
        """A randomized MAC has no IEEE vendor. Blanking a stored one on that
        basis would destroy information rather than correct it."""
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:04"
        store.upsert_known_device(mac, ip="10.0.0.4", vendor="Some Vendor",
                                  device_type="Smart TV")
        reenrich_known_devices(store)

        assert store.get_known_devices()[mac].vendor == "Some Vendor"


class TestClassificationHealing:
    def test_an_unknown_row_gains_a_type_the_current_rules_can_derive(
        self, store, known_vendor
    ):
        """The zero-confidence rows: an Intel NIC that no shipped rule could
        classify until the generic computer rule existed."""
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:01"
        store.upsert_known_device(mac, ip="10.0.0.1", vendor="Intel Corporate",
                                  device_type="Unknown Device")
        reenrich_known_devices(store)

        dev = store.get_known_devices()[mac]
        assert dev.device_type == "Computer / Workstation"
        assert dev.confidence > 0.0

    def test_a_wrong_label_is_replaced_when_the_evidence_supports_another(
        self, store, known_vendor
    ):
        """Barnens-rum: shown as Streaming Stick, is a Philips audio device."""
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:02"
        store.upsert_known_device(mac, ip="10.0.0.2", vendor="Sonos",
                                  device_type="Streaming Stick")
        reenrich_known_devices(store)

        assert store.get_known_devices()[mac].device_type == "Smart Speaker / Audio"

    def test_it_never_downgrades_an_informative_label_to_unknown(
        self, store, known_vendor
    ):
        """The safety property.

        A device with no vendor and no hostname can carry a real label from a
        product-specific announcement this pass cannot see (a printer known
        only from _ipp._tcp). Replacing that with "Unknown Device" on upgrade
        would read as data loss, and the next scan re-derives it properly
        anyway. Re-enrichment upgrades; it never blanks.
        """
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:04"
        store.upsert_known_device(mac, ip="10.0.0.4", vendor="",
                                  device_type="Print Server")
        reenrich_known_devices(store)

        assert store.get_known_devices()[mac].device_type == "Print Server"

    def test_a_user_override_is_never_touched(self, store, known_vendor):
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:01"
        store.upsert_known_device(mac, ip="10.0.0.1", vendor="Intel Corporate",
                                  device_type="Router / Gateway")
        store.set_classification_override(mac, "Router / Gateway")
        reenrich_known_devices(store)

        assert store.get_known_devices()[mac].device_type == "Router / Gateway"


class TestRunsOnce:
    def test_second_call_is_a_no_op(self, store, known_vendor):
        """Gated on a meta marker so it costs nothing on every later startup."""
        from modules.device_reenrichment import reenrich_known_devices

        store.upsert_known_device("aa:bb:cc:00:01:02", ip="10.0.0.2",
                                  vendor="Sonos", device_type="Streaming Stick")
        first = reenrich_known_devices(store)
        second = reenrich_known_devices(store)

        assert first.ran is True
        assert second.ran is False
        assert second.rows_examined == 0

    def test_force_reruns_regardless_of_the_marker(self, store, known_vendor):
        from modules.device_reenrichment import reenrich_known_devices

        store.upsert_known_device("aa:bb:cc:00:01:02", ip="10.0.0.2",
                                  vendor="Sonos", device_type="Streaming Stick")
        reenrich_known_devices(store)
        forced = reenrich_known_devices(store, force=True)

        assert forced.ran is True
        assert forced.rows_examined == 1

    def test_an_empty_inventory_is_harmless(self, store, known_vendor):
        from modules.device_reenrichment import reenrich_known_devices

        result = reenrich_known_devices(store)
        assert result.ran is True
        assert result.rows_examined == 0
        assert result.vendors_corrected == 0
        assert result.types_corrected == 0


class TestItStopsWhenAsked:
    """R5 item 2: the pass runs on a worker thread at startup, and with online lookups on
    each MAC that misses locally can block for seconds. Closing the app must not wait for
    the whole inventory, and a stopped pass must run again at the next startup."""

    def test_it_stops_between_rows_and_leaves_the_marker_unset(self, store, known_vendor):
        from modules.device_reenrichment import reenrich_known_devices

        for i in (1, 2, 3):
            store.upsert_known_device(f"aa:bb:cc:00:01:0{i}", ip=f"10.0.0.{i}")
        asked = []

        def stop_after_first_row():
            asked.append(True)
            return len(asked) > 1

        result = reenrich_known_devices(store, should_stop=stop_after_first_row)
        assert result.rows_examined == 1
        assert result.stopped is True
        rerun = reenrich_known_devices(store)          # not marked done, so it runs again
        assert rerun.ran is True and rerun.rows_examined == 3

    def test_a_pass_nobody_stops_is_not_marked_stopped(self, store, known_vendor):
        from modules.device_reenrichment import reenrich_known_devices

        store.upsert_known_device("aa:bb:cc:00:01:01", ip="10.0.0.1")
        result = reenrich_known_devices(store, should_stop=lambda: False)
        assert result.rows_examined == 1 and result.stopped is False
        assert reenrich_known_devices(store).ran is False


class TestItDoesNotDisturbPresence:
    def test_last_seen_is_preserved(self, store, known_vendor):
        """Re-enrichment is a data repair, not an observation.

        `upsert_known_device()` sets `last_seen` to now by default, so a naive
        repair marks every corrected device as just-seen — including ones that
        have been offline for days. That feeds presence episodes and the
        LEFT/RECOVERED edge triggers, so it would suppress a real "device gone"
        or manufacture a return. Measured: a plain upsert moved a 3-day-old
        `last_seen` forward by exactly 3 days.
        """
        import time
        from modules.device_reenrichment import reenrich_known_devices

        mac = "aa:bb:cc:00:01:02"
        three_days_ago = int(time.time()) - 86400 * 3
        store.upsert_known_device(mac, ip="10.0.0.2", vendor="Sonos",
                                  device_type="Streaming Stick",
                                  ts=three_days_ago)

        reenrich_known_devices(store)

        dev = store.get_known_devices()[mac]
        assert dev.vendor == "Frontier Silicon Ltd", "precondition: the row was repaired"
        assert dev.last_seen == three_days_ago, (
            f"last_seen moved {dev.last_seen - three_days_ago}s — the repair "
            f"reported the device as seen"
        )


class TestItAgreesWithWhatAScanWrites:
    """R7: the pass and a scan used to answer "what is this device's vendor" in
    different orders, so each undid the other. A scan lets offenders.json
    override the curated table and guesses from the hostname before the IEEE
    list; the pass asked lookup_vendor() alone. On the reference database every
    scan wrote "TP-Link (Deco mesh / RE series extenders)" and "Sony" back, and
    every pass "corrected" them to "TP-Link" and "Liteon Technology Corporation"
    again. Real scan, real offenders.json, real registry: no pinned lookup.
    """

    def test_a_pass_after_a_scan_changes_no_vendor(self, store, monkeypatch):
        import time

        import modules.rogue_device as rd
        from modules.device_reenrichment import reenrich_known_devices
        from modules.device_tracker import DeviceTracker
        from modules.utils import get_offenders_path

        # 3c:64:cf is in offenders.json AND the curated table; 5c:93:a2 is a
        # Liteon OUI that a scan names from its PS4 hostname instead.
        hosts = {"3c:64:cf:e0:27:02": ("10.0.0.20", "Deco-Office"),
                 "5c:93:a2:5c:47:19": ("10.0.0.21", "PS4-C8208A")}
        monkeypatch.setattr(rd, "_get_arp_table",
                            lambda: [(ip, mac) for mac, (ip, _h) in hosts.items()])
        monkeypatch.setattr(rd, "_get_default_gateway", lambda: None)
        monkeypatch.setattr(rd, "_get_ipv6_routers", lambda: set())

        class _Cached:  # a fresh hostname cache hit: no name resolution, no I/O
            def __init__(self, hostname):
                self.hostname, self.hostname_resolved_at = hostname, int(time.time())

        result = rd.scan(get_offenders_path(),
                         known_devices={m: _Cached(h) for m, (_ip, h) in hosts.items()})
        DeviceTracker(store).process_scan(result["devices"])
        written = {m: kd.vendor for m, kd in store.get_known_devices().items()}

        passed = reenrich_known_devices(store, force=True)

        assert {m: kd.vendor for m, kd in store.get_known_devices().items()} == written
        assert passed.vendors_corrected == 0


class TestItIsActuallyWired:
    """RULE-DBG5. This codebase has twice shipped a fix that ran nowhere — the
    v2.2.4 passive-observation MAC match had zero production callers, and the
    A4 arbiter was structurally bypassed. Both passed their own unit tests.

    `tools/debug_launch.py` constructs `Dashboard()` directly and never runs
    `main()`, so COMMIT GATE Step 3 cannot see this call site at all.
    """

    def test_app_main_calls_the_reenrichment_pass(self):
        import ast
        from pathlib import Path

        src = Path(__file__).resolve().parent.parent / "app.py"
        tree = ast.parse(src.read_text(encoding="utf-8"))

        called = any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "reenrich_known_devices"
            for node in ast.walk(tree)
        )
        assert called, (
            "app.py never calls reenrich_known_devices(), so every device row "
            "written by an earlier build keeps its stale vendor and label"
        )

    def test_it_runs_against_a_store_the_way_main_does(self, store, known_vendor):
        """The call site passes only the store; prove that signature works."""
        from modules.device_reenrichment import reenrich_known_devices

        store.upsert_known_device("aa:bb:cc:00:01:02", ip="10.0.0.2",
                                  vendor="Sonos", device_type="Streaming Stick")
        result = reenrich_known_devices(store)
        assert result.ran and result.rows_examined == 1


class TestItRunsOffTheGuiThread:
    """R5 item 2 (RULE 4): with online lookups on, a pass can block for seconds per MAC.
    app.py must hand it to ReenrichWorker as a job, not call it inline in main()."""

    def _tree(self):
        import ast
        from pathlib import Path
        src = Path(__file__).resolve().parent.parent / "app.py"
        return ast.parse(src.read_text(encoding="utf-8"))

    def test_the_pass_is_called_only_inside_a_job_that_takes_should_stop(self):
        import ast
        tree = self._tree()
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        jobs = [n for n in ast.walk(main)
                if isinstance(n, ast.FunctionDef) and n is not main]
        calls_in_jobs = {
            id(c) for j in jobs for c in ast.walk(j)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
            and c.func.id == "reenrich_known_devices"
        }
        all_calls = [c for c in ast.walk(main)
                     if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                     and c.func.id == "reenrich_known_devices"]
        assert all_calls, "app.py main() no longer runs the re-enrichment pass"
        assert all(id(c) in calls_in_jobs for c in all_calls), (
            "reenrich_known_devices() is called inline in main(): it blocks the GUI "
            "thread; pass it to ReenrichWorker as a job")
        assert all(any(k.arg == "should_stop" for k in c.keywords) for c in all_calls), (
            "the job must forward should_stop so closing the app ends the pass")

    def test_main_starts_a_reenrich_worker_and_registers_it(self):
        """closeEvent() stops only registered workers before os._exit(0)."""
        import ast
        tree = self._tree()
        assert "ReenrichWorker(" in ast.unparse(tree)
        registered = set()
        for loop in (n for n in ast.walk(tree) if isinstance(n, ast.For)):
            if "register_external_worker" in ast.unparse(loop) and isinstance(
                    loop.iter, (ast.Tuple, ast.List)):
                registered |= {e.id for e in loop.iter.elts if isinstance(e, ast.Name)}
        assert "_reenrich_worker" in registered


class TestItRespectsTheOnlineLookupSetting:
    """Privacy: this pass runs at startup over every stored device. It used to
    call lookup_vendor(mac) with the online tier enabled regardless of the
    user's "Allow online MAC vendor lookups" setting, so every stored MAC whose
    OUI missed locally went to api.macvendors.com on the first launch after an
    upgrade, even with the setting off."""

    def _capture(self, monkeypatch):
        seen: list = []

        def _fake(mac, **kw):
            seen.append(kw.get("allow_online", True))
            return ""

        monkeypatch.setattr("modules.device_reenrichment.lookup_vendor", _fake)
        return seen

    def test_no_online_lookup_unless_the_caller_allows_it(self, store, monkeypatch):
        from modules.device_reenrichment import reenrich_known_devices

        seen = self._capture(monkeypatch)
        store.upsert_known_device("aa:bb:cc:00:01:09", ip="10.0.0.9")
        reenrich_known_devices(store)
        assert seen == [False]

    def test_online_lookup_when_the_caller_allows_it(self, store, monkeypatch):
        from modules.device_reenrichment import reenrich_known_devices

        seen = self._capture(monkeypatch)
        store.upsert_known_device("aa:bb:cc:00:01:09", ip="10.0.0.9")
        reenrich_known_devices(store, allow_online=True)
        assert seen == [True]

    def test_app_main_passes_the_users_setting(self):
        """RULE-DBG5: the call site must forward the setting, not rely on a default."""
        import ast
        from pathlib import Path

        src = Path(__file__).resolve().parent.parent / "app.py"
        tree = ast.parse(src.read_text(encoding="utf-8"))
        calls = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
            and n.func.id == "reenrich_known_devices"
        ]
        assert calls and all(
            any(k.arg == "allow_online" for k in c.keywords) for c in calls
        ), "app.py must pass allow_online=<the user's setting> to reenrich_known_devices()"


# ── RULE-ID2: repair of passive-written "Router / Gateway" labels ────────────
#
# Before the SSDP fix, a device SEARCHING for an InternetGatewayDevice was
# labelled "Router / Gateway" at 0.85. The parser fix stops new writes, but the
# stored label survives: arbitrate_stable() holds an incumbent a scan brings no
# evidence against, and 0.85 outranks the 0.40 vendor claim that would correct
# it. The label also promoted the row to inferred_role "infrastructure", which a
# scan never clears. Measured on the reference install: 5 rows (a Samsung TV, a
# tablet, two Intel PCs, a randomized-MAC phone).

_GW = "Router / Gateway"
_OLD_SEEN = 1_700_000_000


def _wrongly_labelled(store, mac, *, source="passive", role="infrastructure",
                      ip="10.0.0.74"):
    store.upsert_known_device(mac, ip=ip, device_type=_GW, confidence=0.85,
                              ts=_OLD_SEEN)
    store.record_device_change_event(mac, "class_changed",
                                     "Computer / Workstation", _GW, source)
    store.update_device_stability(mac, scan_count=40, ip_stability=1.0,
                                  inferred_role=role)


class TestPassiveGatewayRepair:
    def test_a_passive_gateway_label_on_a_non_gateway_is_reverted(self, store):
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:01"
        _wrongly_labelled(store, mac)

        result = repair_passive_gateway_labels(store)

        row = store.get_known_devices()[mac]
        assert row.device_type == "Unknown Device"
        assert row.confidence == 0.0
        assert row.inferred_role is None, "the label's 'infrastructure' role must go too"
        assert row.last_seen == _OLD_SEEN, "a repair is not an observation"
        trail = {(e["old_value"], e["new_value"], e["source"])
                 for e in store.get_device_change_events(mac)}
        assert (_GW, "Unknown Device", "repair") in trail, "the repair must be auditable"
        assert result.repaired == [mac]

    def test_the_real_gateway_keeps_its_label(self, store):
        """The Deco at .1 sends a genuine NOTIFY InternetGatewayDevice."""
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:02"
        _wrongly_labelled(store, mac, role="gateway", ip="10.0.0.1")

        result = repair_passive_gateway_labels(store)

        row = store.get_known_devices()[mac]
        assert (row.device_type, row.inferred_role) == (_GW, "gateway")
        assert result.repaired == []

    def test_a_user_override_is_never_touched(self, store):
        """A pinned classification is the user's answer, not a guess to repair."""
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:03"
        _wrongly_labelled(store, mac)
        store.set_classification_override(mac, _GW)

        result = repair_passive_gateway_labels(store)

        assert store.get_known_devices()[mac].device_type == _GW
        assert result.repaired == []

    def test_a_label_another_source_wrote_is_left_alone(self, store):
        """Only the passive writer had the M-SEARCH bug. A label the mesh API or
        the registry wrote is that source's evidence, not this bug's residue."""
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:04"
        _wrongly_labelled(store, mac, source="registry")

        result = repair_passive_gateway_labels(store)

        assert store.get_known_devices()[mac].device_type == _GW
        assert result.repaired == []

    def test_it_runs_once_so_a_later_genuine_announcement_survives(self, store):
        """After the fix, a passive "Router / Gateway" comes from a real NOTIFY.
        A repair that re-ran on every startup would erase that true label."""
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:05"
        _wrongly_labelled(store, mac)
        assert repair_passive_gateway_labels(store).repaired == [mac]

        # A second router on the LAN announces itself after the upgrade.
        store.upsert_known_device(mac, device_type=_GW, confidence=0.85)
        store.record_device_change_event(mac, "class_changed",
                                         "Unknown Device", _GW, "passive")

        again = repair_passive_gateway_labels(store)

        assert not again.ran
        assert store.get_known_devices()[mac].device_type == _GW

    def test_the_randomized_mac_flag_survives_the_repair(self, store):
        """The tablet on the reference install: a phone or tablet is exactly the
        kind of device this bug mislabelled, and most use a randomized MAC."""
        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:06"
        _wrongly_labelled(store, mac)
        store.upsert_known_device(mac, device_type=_GW, confidence=0.85,
                                  ts=_OLD_SEEN, mac_randomized=True)

        assert repair_passive_gateway_labels(store).repaired == [mac]

        assert store.get_known_devices()[mac].mac_randomized is True

    @pytest.mark.parametrize("failing", ["upsert_known_device", "clear_inferred_role"])
    def test_a_row_that_failed_is_retried_at_the_next_startup(
        self, store, monkeypatch, failing
    ):
        """One locked write must not leave the wrong label, or half a repair,
        in place for good: the run-once marker waits until every row succeeded."""
        import sqlite3

        from modules.device_reenrichment import repair_passive_gateway_labels

        mac = "aa:bb:cc:00:02:07"
        _wrongly_labelled(store, mac)

        def _locked(*_a, **_kw):
            raise sqlite3.OperationalError("database is locked")

        with monkeypatch.context() as m:
            m.setattr(store, failing, _locked)
            assert repair_passive_gateway_labels(store).repaired == []

        assert repair_passive_gateway_labels(store).repaired == [mac]
        row = store.get_known_devices()[mac]
        assert (row.device_type, row.inferred_role) == ("Unknown Device", None)
        assert not repair_passive_gateway_labels(store).ran, "a clean run sets the marker"

    def test_app_main_calls_the_repair(self):
        """Same trap as TestStartupWiring: debug_launch never runs main(), so
        only this test can see a repair that nothing calls."""
        import ast
        from pathlib import Path

        src = Path(__file__).resolve().parent.parent / "app.py"
        tree = ast.parse(src.read_text(encoding="utf-8"))
        assert any(
            isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "repair_passive_gateway_labels"
            for node in ast.walk(tree)
        ), "app.py never calls repair_passive_gateway_labels(), so no install is healed"
