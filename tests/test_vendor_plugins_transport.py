"""Transport tests for the 6 PyPI-library-backed hardware plugins (Plan Phase 3).

Unlike deco_plugin.py/zte_plugin.py (the author's own hardware, already covered
by tests/test_bundled_plugins_behavior.py), these 6 plugins wrap third-party
libraries: asusrouter, routeros-api, pyunifi, pynetgear, openwrt-luci-rpc,
fritzconnection. A stand-in replaces the library's class, and each plugin is
exec'd in a fresh namespace exactly like PluginPollingWorker._run_once() does.

A stand-in may only have what the real class has
(``test_a_stand_in_has_nothing_that_the_library_does_not``). They were written
after the plugins and had the same calls that no library ever had, so these
tests were green while four of the six could not work with their library. What
the plugins do with the real libraries is in test_router_integrations_golden.py.

While building this coverage, all 6 plugins turned out to have the same defect
already fixed in Plan Phase 2 for deco/zte and the AI-prompt templates:
get_status()/get_clients() did not catch their own exceptions at all --
_fmt_err() existed only in the unused standalone --netsentinel shim. Phase 3
fixed all 6 (wrapped get_status()/get_clients() in try/except, hardened
_fmt_err() with the type/status-code-first check). These tests prove that fix:
happy path, AUTH: classification, NET: classification, DEPS: classification.
"""
from __future__ import annotations

import importlib
import importlib.util
import inspect
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PLUGINS_DIR = ROOT / "plugins"


# ── Shared helpers (same pattern as test_bundled_plugins_behavior.py) ─────────

def _exec_plugin(name: str, *, instance_ip: str = "", instance_id: str = ""):
    path = PLUGINS_DIR / name
    spec = importlib.util.spec_from_file_location(f"_vtest_{path.stem}", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if instance_ip:
        mod._NETSENTINEL_INSTANCE_IP = instance_ip
    if instance_id:
        mod._NETSENTINEL_INSTANCE_ID = instance_id
    return mod


def _install_fake_keyring(monkeypatch, store: dict) -> None:
    fake = types.ModuleType("keyring")
    fake.get_password = lambda service, key: store.get((service, key))
    fake.set_password = lambda service, key, value: store.__setitem__((service, key), value)
    monkeypatch.setitem(sys.modules, "keyring", fake)


def _hide_module(monkeypatch, name: str) -> None:
    """Force `import name` to raise ImportError regardless of what's installed.

    Setting sys.modules[name] = None is the documented Python mechanism for
    this (PEP 328 / importlib docs) -- more portable than relying on the dev
    machine not having the real package installed (fritzconnection IS
    installed here).
    """
    monkeypatch.setitem(sys.modules, name, None)


_HOST = "10.0.0.5"


# ── asus_plugin.py (asusrouter, async) ─────────────────────────────────────────

class _FakeAsusRouter:
    _raise: Exception | None = None

    def __init__(self, hostname, username, password, use_ssl):
        self.hostname = hostname

    async def async_connect(self):
        if self._raise:
            raise self._raise
        return True

    async def async_fetch_data(self, source, force):
        return {source: {c.mac: c for c in self._clients}}

    async def async_close(self):
        pass


def _asus_client(band=None, frequency="5g", **more):
    from asusrouter.modules.clients import ARClient, ARClientConnection, ARClientLink
    from asusrouter.modules.common.connection import ARConnectionType
    from asusrouter.modules.wifi import ARWiFiFrequency
    from asusrouter.tools.identifiers import IpAddress, MacAddress
    return ARClient(**{"mac": MacAddress("aa:bb:cc:dd:ee:01"), "name": "laptop", "online": True, **more},
                    connection=ARClientConnection(
                        type=ARConnectionType.WIRELESS, ip=IpAddress("192.168.50.50"),
                        links=[ARClientLink(frequency=ARWiFiFrequency(frequency), band=band)]))


def _install_fake_asusrouter(monkeypatch, *, raise_exc=None, clients=None):
    monkeypatch.setattr("asusrouter.AsusRouter", type("FakeAsusRouter", (_FakeAsusRouter,), {
        "_raise": raise_exc, "_clients": [_asus_client()] if clients is None else clients}))


def test_asus_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_asusrouter(monkeypatch)
    mod = _exec_plugin("asus_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    assert status["connected_clients"] == 1
    clients = mod.get_clients()
    assert clients[0]["ip"] == "192.168.50.50"
    assert clients[0]["band"] == "5G"


def test_asus_names_every_band_of_the_library(monkeypatch):
    """A router with four radios has two for 5 GHz or 6 GHz. A band that the library gets later fails here."""
    from asusrouter.modules.wifi import ARWiFiBand
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    names = {}
    for band in ARWiFiBand:
        _install_fake_asusrouter(monkeypatch, clients=[_asus_client(band=band)])
        names[band.name] = _exec_plugin("asus_plugin.py", instance_ip=_HOST).get_clients()[0]["band"]
    assert names == {"UNKNOWN": "", "BAND_2G1": "2.4G", "BAND_2G2": "2.4G", "BAND_5G1": "5G", "BAND_5G2": "5G-2",
                     "BAND_6G1": "6G", "BAND_6G2": "6G-2"}


def test_asus_names_the_frequency_when_the_radio_is_not_known(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_asusrouter(monkeypatch, clients=[_asus_client(frequency="6g")])
    assert _exec_plugin("asus_plugin.py", instance_ip=_HOST).get_clients()[0]["band"] == "6G"


def test_asus_leaves_out_a_device_that_is_offline(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_asusrouter(monkeypatch, clients=[_asus_client(online=False)])
    mod = _exec_plugin("asus_plugin.py", instance_ip=_HOST)
    assert mod.get_status()["connected_clients"] == 0 and mod.get_clients() == []


def test_asus_auth_failure_classified(monkeypatch):
    from asusrouter.error import AsusRouterAccessError
    from asusrouter.modules.common.access import ARAccessError
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_asusrouter(monkeypatch, raise_exc=AsusRouterAccessError("Access error", error=ARAccessError.CREDENTIALS))
    mod = _exec_plugin("asus_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")
    assert mod.get_clients() == []


def test_asus_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_asusrouter(monkeypatch, raise_exc=ConnectionError("refused"))
    mod = _exec_plugin("asus_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_asus_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "asusrouter")
    mod = _exec_plugin("asus_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── mikrotik_plugin.py (routeros_api) ──────────────────────────────────────────

class _FakeMikrotikResource:
    _raise: Exception | None = None

    def __init__(self, path):
        self.path = path

    def get(self):
        if self._raise:
            raise self._raise
        if self.path == "/ip/address":
            return [{"address": "203.0.113.5/32"}]
        if self.path == "/ip/dhcp-server/lease":
            return [{"status": "bound", "mac-address": "AA:BB:CC:DD:EE:02",
                      "address": "192.168.88.50", "host-name": "phone"}]
        if self.path == "/ip/arp":
            return []
        return []


class _FakeMikrotikApi:
    _raise: Exception | None = None

    def get_resource(self, path):
        return type("R", (_FakeMikrotikResource,), {"_raise": self._raise})(path)


class _FakeMikrotikPool:
    _raise: Exception | None = None

    def __init__(self, host, username, password, port, plaintext_login):
        pass

    def get_api(self):
        return type("FakeApi", (_FakeMikrotikApi,), {"_raise": self._raise})()

    def disconnect(self):
        pass


def _install_fake_routeros_api(monkeypatch, *, raise_exc=None):
    monkeypatch.setattr("routeros_api.RouterOsApiPool", type("FakePool", (_FakeMikrotikPool,), {"_raise": raise_exc}))


def test_mikrotik_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_routeros_api(monkeypatch)
    mod = _exec_plugin("mikrotik_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    assert status["wan_ip"] == "203.0.113.5"
    assert status["connected_clients"] == 1
    clients = mod.get_clients()
    assert clients[0]["mac"] == "AA:BB:CC:DD:EE:02"


def test_mikrotik_auth_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_routeros_api(monkeypatch, raise_exc=Exception("login failed: wrong password"))
    mod = _exec_plugin("mikrotik_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")


def test_mikrotik_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_routeros_api(monkeypatch, raise_exc=TimeoutError("timed out"))
    mod = _exec_plugin("mikrotik_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_mikrotik_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "routeros_api")
    mod = _exec_plugin("mikrotik_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── fritzbox_plugin.py (fritzconnection) ──────────────────────────────────────

class _FakeFritzConnection:
    _raise: Exception | None = None

    def __init__(self, address, password, timeout):
        if self._raise:
            raise self._raise


class _FakeFritzStatus:
    external_ip = "203.0.113.9"
    connection_uptime = 54321
    is_connected = True

    def __init__(self, fc):
        pass


class _FakeFritzHosts:
    def __init__(self, fc):
        pass

    def get_active_hosts(self):
        return [{"ip": "192.168.178.50", "mac": "AA:BB:CC:DD:EE:03",
                 "name": "tablet", "interface_type": "802.11"}]


def _install_fake_fritzconnection(monkeypatch, *, raise_exc=None):
    monkeypatch.setattr("fritzconnection.FritzConnection",
                        type("FakeFritzConnection", (_FakeFritzConnection,), {"_raise": raise_exc}))
    monkeypatch.setattr("fritzconnection.lib.fritzstatus.FritzStatus", _FakeFritzStatus)
    monkeypatch.setattr("fritzconnection.lib.fritzhosts.FritzHosts", _FakeFritzHosts)


def test_fritzbox_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_fritzconnection(monkeypatch)
    mod = _exec_plugin("fritzbox_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    assert status["wan_ip"] == "203.0.113.9"
    clients = mod.get_clients()
    assert clients[0]["mac"] == "AA:BB:CC:DD:EE:03"


def test_fritzbox_auth_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_fritzconnection(monkeypatch, raise_exc=Exception("401 Unauthorized: wrong password"))
    mod = _exec_plugin("fritzbox_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")


def test_fritzbox_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_fritzconnection(monkeypatch, raise_exc=ConnectionRefusedError("refused"))
    mod = _exec_plugin("fritzbox_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_fritzbox_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "fritzconnection")
    mod = _exec_plugin("fritzbox_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── unifi_plugin.py (pyunifi.controller.Controller) ────────────────────────────

class _FakeUnifiController:
    _raise: Exception | None = None

    def __init__(self, host, username, password, version, ssl_verify):
        if self._raise:
            raise self._raise

    def get_sites(self):
        return [{"desc": "Default"}]

    def get_clients(self):
        return [{"ip": "192.168.1.50", "mac": "AA:BB:CC:DD:EE:04",
                  "hostname": "tv", "radio": "na", "ap_mac": "unit-1"}]


def _install_fake_pyunifi(monkeypatch, *, raise_exc=None):
    monkeypatch.setattr("pyunifi.controller.Controller",
                        type("FakeController", (_FakeUnifiController,), {"_raise": raise_exc}))


def test_unifi_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pyunifi(monkeypatch)
    mod = _exec_plugin("unifi_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    assert status["connected_clients"] == 1
    clients = mod.get_clients()
    assert clients[0]["band"] == "5G"


def test_unifi_auth_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pyunifi(monkeypatch, raise_exc=Exception("api.err.Invalid — wrong credential"))
    mod = _exec_plugin("unifi_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")


def test_unifi_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pyunifi(monkeypatch, raise_exc=ConnectionError("connection refused"))
    mod = _exec_plugin("unifi_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_unifi_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "pyunifi")
    mod = _exec_plugin("unifi_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── netgear_plugin.py (pynetgear.Netgear) ──────────────────────────────────────

class _FakeNetgear:
    _raise: Exception | None = None

    def __init__(self, password, host, port, ssl):
        pass

    def login(self):
        if self._raise:
            raise self._raise
        return True

    def get_info(self):
        return {"Firmwareversion": "1.2.3", "ModelName": "RAX200"}

    def get_wan_ip_con_info(self):
        return {"NewExternalIPAddress": "203.0.113.20"}

    def get_attached_devices_2(self):
        from pynetgear import Device
        return [Device("console", "192.168.1.60", "AA:BB:CC:DD:EE:05", "5GHz", *[None] * 7)]


def _install_fake_pynetgear(monkeypatch, *, raise_exc=None):
    monkeypatch.setattr("pynetgear.Netgear", type("FakeNetgear", (_FakeNetgear,), {"_raise": raise_exc}))
    monkeypatch.setattr("socket.create_connection", lambda address, timeout: types.SimpleNamespace(close=lambda: None))


def test_netgear_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pynetgear(monkeypatch)
    mod = _exec_plugin("netgear_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    assert status["wan_ip"] == "203.0.113.20"
    clients = mod.get_clients()
    assert clients[0]["band"] == "5G"


def test_netgear_auth_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pynetgear(monkeypatch, raise_exc=Exception("401 Forbidden: bad password"))
    mod = _exec_plugin("netgear_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")


def test_netgear_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_pynetgear(monkeypatch, raise_exc=ConnectionError("unreachable"))
    mod = _exec_plugin("netgear_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_netgear_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "pynetgear")
    mod = _exec_plugin("netgear_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── openwrt_plugin.py (openwrt_luci_rpc.OpenWrtRpc) ────────────────────────────

class _FakeOpenWrtRpc:
    _raise: Exception | None = None

    def __init__(self, host_url, username, password):
        if self._raise:
            raise self._raise

    def get_all_connected_devices(self, only_reachable):
        return [types.SimpleNamespace(mac="AA:BB:CC:DD:EE:06", ip="192.168.1.70", hostname=None)]


def _install_fake_openwrt_luci_rpc(monkeypatch, *, raise_exc=None):
    monkeypatch.setattr("openwrt_luci_rpc.OpenWrtRpc",
                        type("FakeOpenWrtRpc", (_FakeOpenWrtRpc,), {"_raise": raise_exc}))


def test_openwrt_happy_path(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_openwrt_luci_rpc(monkeypatch)
    mod = _exec_plugin("openwrt_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert not status["extra"].get("error")
    # The uptime and the "Wired" that stood here came from get_status() and get_wireless_devices(),
    # which the library does not have: it lists the devices, and does not say how each is connected.
    assert status["connected_clients"] == 1
    clients = mod.get_clients()
    assert clients == [{"ip": "192.168.1.70", "mac": "AA:BB:CC:DD:EE:06", "hostname": "", "band": ""}]


def test_openwrt_auth_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_openwrt_luci_rpc(monkeypatch, raise_exc=Exception("login failed"))
    mod = _exec_plugin("openwrt_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("AUTH:")


def test_openwrt_net_failure_classified(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _install_fake_openwrt_luci_rpc(monkeypatch, raise_exc=TimeoutError("timed out"))
    mod = _exec_plugin("openwrt_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("NET:")


def test_openwrt_missing_library_classified_deps(monkeypatch):
    _install_fake_keyring(monkeypatch, {("NetSentinel/hardware", _HOST): "pw"})
    _hide_module(monkeypatch, "openwrt_luci_rpc")
    mod = _exec_plugin("openwrt_plugin.py", instance_ip=_HOST)
    status = mod.get_status()
    assert status["extra"]["error"].startswith("DEPS:")


# ── The stand-ins themselves ──────────────────────────────────────────────────

_STANDS_FOR = {
    _FakeAsusRouter: "asusrouter.AsusRouter",
    _FakeMikrotikPool: "routeros_api.RouterOsApiPool",
    _FakeMikrotikApi: "routeros_api.api.RouterOsApi",
    _FakeMikrotikResource: "routeros_api.resource.RouterOsResource",
    _FakeFritzConnection: "fritzconnection.FritzConnection",
    _FakeFritzStatus: "fritzconnection.lib.fritzstatus.FritzStatus",
    _FakeFritzHosts: "fritzconnection.lib.fritzhosts.FritzHosts",
    _FakeUnifiController: "pyunifi.controller.Controller",
    _FakeNetgear: "pynetgear.Netgear",
    _FakeOpenWrtRpc: "openwrt_luci_rpc.OpenWrtRpc",
}


@pytest.mark.parametrize("fake", _STANDS_FOR, ids=lambda fake: fake.__name__)
def test_a_stand_in_has_nothing_that_the_library_does_not(fake):
    module, _, name = _STANDS_FOR[fake].rpartition(".")
    real = getattr(importlib.import_module(module), name)
    for attribute, value in vars(fake).items():
        if attribute.startswith("_") and attribute != "__init__":
            continue
        assert hasattr(real, attribute), f"{_STANDS_FOR[fake]} has no {attribute}"
        if inspect.isfunction(value):
            takes = inspect.signature(getattr(real, attribute)).parameters
            named = [p for p in inspect.signature(value).parameters if p != "self"]
            missing = [] if any(p.kind is p.VAR_KEYWORD for p in takes.values()) else [p for p in named if p not in takes]
            assert not missing, f"{_STANDS_FOR[fake]}.{attribute} does not take {missing}"
