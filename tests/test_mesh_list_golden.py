"""The mesh points the router reports reach everything that asks for them (2.9.4, point 12).

`_mesh_units` was read in six places and filled by a method that nothing called, so the app never
knew a mesh point: Host Down stayed silent about one, and the WiFi page called the user's own
access points a co-channel conflict. Every list here comes from the real Deco client and the real
integration, for a five-point home as the router reports it (`tests/test_mesh_node_online.py`).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QTableWidget
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.alert_suppressor import network_equipment_ids
from modules.deco_client import MeshClient
from tests.test_mesh_node_online import _ALL_UP, _ONE_DOWN, _client_returning
from tests.test_noise_golden import D, U, _engine, _play
from ui.scan_enrichment import ScanEnrichmentMixin
from ui.scan_wiring import ScanResultMixin

GW, KITCHEN = "192.168.68.1", "192.168.71.251"
KITCHEN_MAC = "60:83:e7:88:b2:33"
NET = {"gateway": GW, "gateway_mac": "3C-64-CF-E0-27-02"}
PHONE = MeshClient(name="annas-iphone", mac="3c:22:fb:aa:bb:02", ip="192.168.68.20",
                   unit_mac=KITCHEN_MAC, unit_name="Kitchen", band="5G")


def _deco_answer(nodes, clients=(PHONE,), inst="deco-1", **extra) -> dict:
    """What PluginPollingWorker emits for the bundled Deco integration."""
    path = Path(__file__).resolve().parent.parent / "plugins" / "deco_plugin.py"
    spec = importlib.util.spec_from_file_location("_deco_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    units = _client_returning(nodes).get_mesh_units()
    mod._fetch_all = lambda: (units, list(clients))
    return {"info": {"name": "TP-Link Deco XE75", "type": mod.HARDWARE_TYPE, "ip": GW},
            "status": mod.get_status(), "clients": mod.get_clients(),
            "_instance_id": inst, "_path": "deco_plugin.py", **extra}


class _Window(ScanResultMixin, ScanEnrichmentMixin):
    def _update_m4_deco_chips(self):
        pass  # WiFi page chips, not under test

    def _refresh_hardware_badge(self):
        pass  # lives on _MonitorStateMixin, not under test


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.network_infrastructure.hw_state.update_router", lambda *a, **k: None)
    monkeypatch.setattr("ui.scan_enrichment.record_mesh_snapshot", lambda *a, **k: None)
    w = _Window()
    w._m1_result, w._m1_table, w._m1_group_by_node = {}, QTableWidget(0, 8), False
    w._m1_status, w._store, w._alert_engine = MagicMock(), None, None
    w._mesh_enrichment, w._plugin_enrichments, w._plugin_nodes = {}, {}, {}
    w._net_info, w._last_mesh_log_ts = NET, 0.0
    w._home_page, w._surface_alert_in_app = MagicMock(), MagicMock()
    w._save_mesh_enrichment_cache = lambda: None
    yield w
    w._m1_table.deleteLater()


def _ids(w) -> set:
    """What app.py hands to the alert engine as the user's own equipment."""
    return network_equipment_ids(NET, getattr(w, "_mesh_units", None))


def test_every_reported_mesh_point_is_known_equipment(window):
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP))
    assert {n["device_ip"] for n in _ALL_UP} <= _ids(window)
    assert {n["mac"].lower().replace("-", ":") for n in _ALL_UP} <= _ids(window)
    assert [u.name for u in window._mesh_units] == [n["nickname"] for n in _ALL_UP]


def test_the_made_up_single_node_is_no_equipment(window):
    """A router that lists clients but no points gets one placeholder node for the map."""
    window._on_hardware_plugin_result({
        "info": {"name": "ASUS RT-AX88U", "type": "router", "ip": "192.168.50.1"},
        "status": {"extra": {}}, "_instance_id": "asus-1", "_path": "asus_plugin.py",
        "clients": [{"mac": PHONE.mac, "ip": PHONE.ip, "hostname": PHONE.name}]})
    assert window._plugin_nodes["asus-1"][0]["name"] == "ASUS RT-AX88U"
    assert window._mesh_units == []
    assert _ids(window) == network_equipment_ids(NET, None)


def test_two_integrations_add_up_and_each_replaces_only_its_own(window):
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP[:2], inst="upstairs"))
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP[2:], inst="downstairs"))
    assert len(window._mesh_units) == 5
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP[:1], inst="upstairs"))
    assert [u.name for u in window._mesh_units] == [_ALL_UP[0]["nickname"]] + [
        n["nickname"] for n in _ALL_UP[2:]]


def test_what_the_last_run_saw_is_known_from_the_first_second(window):
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP, _from_last_run=True, _ts=1_700_000_000.0))
    assert KITCHEN in _ids(window)


def test_an_answer_that_failed_forgets_no_mesh_point(window):
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP))
    failed = _deco_answer(_ALL_UP)
    failed["status"], failed["clients"] = {"extra": {"error": "NET: no answer on 192.168.68.1"}}, []
    window._on_hardware_plugin_result(failed)
    assert KITCHEN in _ids(window)


def test_an_unplugged_mesh_point_is_one_alert_and_one_recovery(window):
    """The Deco goes on listing an unplugged point, but without its address."""
    engine = window._alert_engine = _engine()
    engine.set_watch_scope(lambda host: False, lambda: _ids(window))
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP))
    up, down = {KITCHEN: U, GW: U}, {KITCHEN: D, GW: U}

    told = _play(engine, [up, down, down])
    assert [(a.rule_type, a.host) for _i, a in told] == [("HOST_DOWN", KITCHEN)]
    for _ in range(4):
        window._on_hardware_plugin_result(_deco_answer(_ONE_DOWN))
    window._surface_alert_in_app.assert_not_called()      # Host Down has told it already
    assert KITCHEN in _ids(window)
    back = _play(engine, [down, up, up], start=3)
    assert [(a.rule_type, a.is_resolution) for _i, a in back] == [("HOST_DOWN", True)]


def _rendered(window) -> dict:
    calls = []
    window._network_map_page = NS(render=lambda *a, **kw: calls.append(kw))
    window._m1_refresh_topology({"devices": []})
    return calls[-1]


def test_the_map_keeps_each_device_at_its_mesh_point(window):
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP))
    _units, clients = window._effective_mesh_render_params()
    assert clients[PHONE.mac].unit_name == "Kitchen"
    after_a_scan = _rendered(window)
    assert len(after_a_scan["mesh_units"]) == 5
    assert after_a_scan["mesh_enrichment"][PHONE.mac].unit_name == "Kitchen"


def test_the_points_carry_the_mac_form_that_the_wifi_page_compares(window):
    """It takes `mac[:8]` of each to know the user's own access points from a neighbour's."""
    window._on_hardware_plugin_result(_deco_answer(_ALL_UP))
    assert {u.mac[:8] for u in window._mesh_units} == {"60:83:e7", "3c:64:cf"}
