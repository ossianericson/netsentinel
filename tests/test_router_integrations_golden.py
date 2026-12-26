"""The router integrations, each with its real library, against a simulated router.

Six of them could not work: the installed app did not contain their libraries, and with the library in
place four of the six called functions that it does not have (``get_attached_devices_v2``,
``get_status``, ``FritzStatus.uptime``, ``AsusRouter(host=…)``). tests/test_vendor_plugins_transport.py
did not see that, because its stand-ins for the libraries had been written after the plugins. Synology
needs no library, but asked its router for ``SYNO.Core.Network.NSMDevice``, which does not exist, so
its list of devices was always empty.

The plugin runs as the app runs it: ``PluginPollingWorker``, one address per device, the password
from the keyring. The routers are in tests/_simulated_routers.py.
"""
from __future__ import annotations

import socket
import time
from pathlib import Path

import keyring
import pytest

from tests import _simulated_routers as sim
from workers.plugin_polling_worker import PluginPollingWorker

PLUGINS = Path(__file__).parent.parent / "plugins"
WRONG = "Mypass-4711"


@pytest.fixture(autouse=True)
def _no_certificate_bundle_from_outside(monkeypatch):
    """requests prefers these to ``verify=False``; a build machine can have them set."""
    for name in ("REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        monkeypatch.delenv(name, raising=False)


def _other_port(monkeypatch, router) -> str:
    """Send the real library to the simulated router's port; returns the address to give the app."""
    if isinstance(router, sim.FritzBox):
        monkeypatch.setattr("fritzconnection.core.fritzconnection.FRITZ_TCP_PORT", router.port)
    elif isinstance(router, sim.Netgear):
        monkeypatch.setattr("pynetgear.const.DEFAULT_PORT", router.port)
        monkeypatch.setattr("pynetgear.const.ALL_PORTS", [(router.port, False)])
        monkeypatch.setattr("pynetgear.router.sleep", lambda _seconds: None)
    elif isinstance(router, sim.AsusWrt):
        monkeypatch.setattr("asusrouter.connection.DEFAULT_PORT_HTTP", router.port)
    elif isinstance(router, sim.MikroTik):
        from routeros_api import api_socket
        real = api_socket.get_socket
        monkeypatch.setattr(api_socket, "get_socket", lambda host, port, **kw: real(host, router.port, **kw))
    elif isinstance(router, sim.Synology):
        real_connect = socket.create_connection
        monkeypatch.setattr(socket, "create_connection", lambda where, *rest, **kw: real_connect(
            (where[0], router.port if where[1] == router.answers_on else 1), *rest, **kw))
    else:
        return f"127.0.0.1:{router.port}"
    return "127.0.0.1"


def _poll(plugin: str, address: str, password: str = sim.PASSWORD, user: str = "") -> dict:
    keyring.set_password("NetSentinel/plugin", "one", password)
    worker = PluginPollingWorker(str(PLUGINS / plugin), "router", instance_id="one", instance_ip=address,
                                 instance_user=user)
    results, errors = [], []
    worker.result.connect(results.append)
    worker.error.connect(errors.append)
    try:
        worker._run_once()
    finally:
        keyring.delete_password("NetSentinel/plugin", "one")
        worker.deleteLater()
    assert not errors
    return results[0]


@pytest.fixture
def start(monkeypatch, tmp_path):
    started = []

    def _start(make, **settings):
        with_https = make in (sim.UniFi, sim.Synology) and settings.get("answers_on") != 8000
        router = make(sim.own_certificate(tmp_path)) if with_https else make()
        router.answers_on = 8001
        for name, value in settings.items():
            setattr(router, name, value)
        started.append(router)
        return router, _other_port(monkeypatch, router)
    yield _start
    for router in started:
        router.close()


def _people_at_home(result: dict) -> dict:
    """{name: (address, MAC, band)} of the clients, whatever case the router writes a MAC in."""
    return {c["hostname"]: (c["ip"], c["mac"].upper(), c["band"]) for c in result["clients"]}


def _at_home(wired: str = "Wired", phone: str = "5G", laptop: str = "2.4G") -> dict:
    return {name: (ip, mac, band)
            for (ip, mac, name), band in ((sim.NAS, wired), (sim.PHONE, phone), (sim.LAPTOP, laptop))}


ROUTERS = {
    "asus_plugin.py": sim.AsusWrt,
    "fritzbox_plugin.py": sim.FritzBox,
    "mikrotik_plugin.py": sim.MikroTik,
    "netgear_plugin.py": sim.Netgear,
    "openwrt_plugin.py": sim.OpenWrt,
    "synology_plugin.py": sim.Synology,
    "unifi_plugin.py": sim.UniFi,
}


@pytest.mark.parametrize("plugin, make", ROUTERS.items(), ids=lambda v: getattr(v, "__name__", "") or v[:-10])
def test_the_right_password_shows_who_is_at_home(start, plugin, make):
    _router, address = start(make)
    result = _poll(plugin, address)
    assert not result["status"]["extra"].get("error")
    assert len(result["clients"]) == 3
    assert result["status"].get("connected_clients") in (None, 3)
    macs = {c["mac"].upper() for c in result["clients"]}
    assert macs == {sim.NAS[1], sim.PHONE[1], sim.LAPTOP[1]}


@pytest.mark.parametrize("plugin, make", ROUTERS.items(), ids=lambda v: getattr(v, "__name__", "") or v[:-10])
def test_a_wrong_password_is_called_a_wrong_password(start, plugin, make):
    """… is not shown (MikroTik's library puts the whole sign-in into its error text, and the app keeps
    the last error in its settings), and is tried once per check: a router counts wrong passwords."""
    router, address = start(make)
    result = _poll(plugin, address, password=WRONG)
    error = result["status"]["extra"]["error"]
    assert error.startswith("AUTH: the router refused ")
    assert WRONG not in str(result)
    assert result["clients"] == []
    assert router.refused == 1


@pytest.mark.parametrize("plugin, make", ROUTERS.items(), ids=lambda v: getattr(v, "__name__", "") or v[:-10])
def test_a_wrong_password_is_not_tried_again_for_an_hour(start, plugin, make):
    """It was tried every 2 to 4 minutes for as long as the app ran. Routers answer that with longer and
    longer waiting times, for the owner too."""
    _router, address = start(make)
    assert _poll(plugin, address, password=WRONG)["status"]["extra"]["try_again_after"] >= 3600


@pytest.mark.parametrize("answer, words", [
    ({"error_status": "7", "remaining_lock_time": "280"}, "locked its sign-in for 5 minutes"),
    ({"error_status": "9"}, "someone else is signed in"),
    ({"error_status": "10"}, "Sign in once on its own page"),
    ({"error_status": "11"}, "locked"),
])
def test_asus_says_why_it_lets_nobody_in(start, answer, words):
    """All of these read as a wrong password. Entering it again is what makes them worse."""
    _router, address = start(sim.AsusWrt, other_answer=answer)
    extra = _poll("asus_plugin.py", address)["status"]["extra"]
    assert extra["error"].startswith("ERR:") and words in extra["error"]
    assert answer["error_status"] == "9" or extra["try_again_after"] > 280


@pytest.mark.parametrize("plugin", ["asus_plugin.py", "mikrotik_plugin.py", "openwrt_plugin.py",
                                    "synology_plugin.py", "unifi_plugin.py"])
def test_an_owner_whose_name_is_not_admin_gets_in(start, plugin):
    """UniFi and ASUS let the owner choose the name at the first start. The app only ever tried
    "admin"; another name meant editing the plugin file."""
    router, address = start(ROUTERS[plugin])
    router.user = "anna"
    assert "the router refused user " in _poll(plugin, address)["status"]["extra"]["error"]
    result = _poll(plugin, address, user="anna")
    assert not result["status"]["extra"].get("error") and len(result["clients"]) == 3


@pytest.mark.parametrize("plugin, make", ROUTERS.items(), ids=lambda v: getattr(v, "__name__", "") or v[:-10])
def test_a_router_that_is_off_is_not_a_wrong_password(start, plugin, make):
    router, address = start(make)
    router.close()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", router.port), timeout=2)
    result = _poll(plugin, address)
    assert result["status"]["extra"]["error"].startswith(f"NET: no answer from {address}")
    assert result["clients"] == []


@pytest.mark.parametrize("what", ["no network", "unknown name"])
@pytest.mark.parametrize("plugin", [*ROUTERS, "ha_plugin.py"])
def test_no_connection_is_called_so_in_every_language_of_windows(monkeypatch, plugin, what):
    """Windows says it in its own language, and in part only the English words were looked for. "Unexpected
    answer", ten times, and the checks end."""
    real_connect = socket.socket.connect

    def no_way(sock, where):
        if where[0] == "127.0.0.1":
            return real_connect(sock, where)        # Windows' event loop is connected to itself
        raise OSError(10065, "Der Host war bei einem Socketvorgang nicht erreichbar")

    async def no_way_either(*_, **__):
        no_way(None, address)

    def nobody(*_, **__):
        raise socket.gaierror(11001, "Der angegebene Host ist unbekannt")
    address = "router.example" if what == "unknown name" else "192.168.178.1"
    monkeypatch.setattr(socket.socket, "connect", no_way)
    monkeypatch.setattr("aiohappyeyeballs.start_connection", no_way_either)     # ASUS, on Windows
    if what == "unknown name":
        monkeypatch.setattr(socket, "getaddrinfo", nobody)
    assert _poll(plugin, address)["status"]["extra"]["error"].startswith("NET:")


def test_fritzbox_names_address_uptime_and_connection(start):
    _router, address = start(sim.FritzBox)
    result = _poll("fritzbox_plugin.py", address)
    assert result["status"]["wan_ip"] == sim.WAN_IP
    assert result["status"]["uptime_sec"] == 93784
    assert result["status"]["extra"]["is_connected"] is True
    assert _people_at_home(result) == _at_home(phone="Wi-Fi", laptop="Wi-Fi")


def test_fritzbox_that_lets_no_apps_in_says_where_to_allow_it(start):
    router, address = start(sim.FritzBox)
    router.apps_allowed = False
    error = _poll("fritzbox_plugin.py", address)["status"]["extra"]["error"]
    assert error.startswith("ERR:") and "Allow access for applications" in error


def test_netgear_names_address_model_and_bands(start):
    _router, address = start(sim.Netgear)
    result = _poll("netgear_plugin.py", address)
    assert result["status"]["wan_ip"] == sim.WAN_IP
    assert result["status"]["extra"] == {"firmware": "V1.0.5.126", "model": "RAX80"}
    assert _people_at_home(result) == _at_home()


def test_an_older_netgear_without_the_detailed_list_still_lists_its_devices(start):
    router, address = start(sim.Netgear)
    router.detailed_list = False
    assert _people_at_home(_poll("netgear_plugin.py", address)) == _at_home(phone="Wi-Fi", laptop="Wi-Fi")


def test_mikrotik_never_calls_its_own_lan_address_the_internet_address(start):
    """The LAN is 10.0.0.1 here; the plugin only knew the factory setting 192.168.88.1."""
    _router, address = start(sim.MikroTik)
    result = _poll("mikrotik_plugin.py", address)
    assert result["status"]["wan_ip"] == sim.WAN_IP
    assert _people_at_home(result) == _at_home("", "", "")


def test_mikrotik_closes_its_session(start):
    """A router accepts a limited number of them, and there is a poll every minute."""
    router, address = start(sim.MikroTik)
    _poll("mikrotik_plugin.py", address)
    deadline = time.monotonic() + 5
    while router.open_sessions and time.monotonic() < deadline:
        time.sleep(0.02)
    assert router.open_sessions == 0


def test_unifi_tells_wired_from_wireless(start):
    _router, address = start(sim.UniFi)
    result = _poll("unifi_plugin.py", address)
    assert result["status"]["extra"]["sites"] == ["Home"]
    assert _people_at_home(result) == _at_home()


def test_unifi_with_a_ubiquiti_account_says_which_account_to_use(start):
    """Most owners sign in with one, and its phone code is mandatory. That read as a wrong password."""
    _router, address = start(sim.UniFi, second_code=True)
    error = _poll("unifi_plugin.py", address)["status"]["extra"]["error"]
    assert error.startswith("ERR:") and "local access" in error


@pytest.mark.parametrize("plugin", [p for p in ROUTERS if p != "mikrotik_plugin.py"])
def test_a_router_that_is_still_starting_has_not_refused_the_password(start, plugin):
    """Its web server answers 503 for a minute. The addresses hold "auth" and "login"."""
    _router, address = start(ROUTERS[plugin], starting=True)
    result = _poll(plugin, address)
    assert not result["status"]["extra"]["error"].startswith("AUTH:"), result["status"]["extra"]["error"]
    assert result["clients"] == []


def test_unifi_that_stops_answering_does_not_hold_the_check_for_good(start, monkeypatch, tmp_path):
    """The library sets no time limit, so the check never ended and the page kept its last state."""
    router, address = start(sim.UniFi)
    router.silent = True
    text = (PLUGINS / "unifi_plugin.py").read_text(encoding="utf-8")
    assert "timeout=15" in text
    (tmp_path / "unifi_plugin.py").write_text(text.replace("timeout=15", "timeout=1"), encoding="utf-8")
    monkeypatch.setattr("tests.test_router_integrations_golden.PLUGINS", tmp_path)
    error = _poll("unifi_plugin.py", address)["status"]["extra"]["error"]
    assert error.startswith("NET:")


def test_synology_names_address_and_bands_and_signs_out_again(start):
    """The switched-off printer is in the router's list too."""
    router, address = start(sim.Synology)
    result = _poll("synology_plugin.py", address)
    assert result["status"]["wan_ip"] == sim.WAN_IP
    assert _people_at_home(result) == _at_home()
    assert router.open_sessions == 0


def test_synology_without_https_or_with_an_older_system_still_lists_its_devices(start):
    _router, address = start(sim.Synology, answers_on=8000, knows_connection=False)
    result = _poll("synology_plugin.py", address)
    assert not result["status"]["extra"].get("error")
    assert result["status"]["wan_ip"] is None
    assert _people_at_home(result) == _at_home()


def test_synology_with_two_step_verification_is_not_a_wrong_password(start):
    _router, address = start(sim.Synology, second_code=True)
    error = _poll("synology_plugin.py", address)["status"]["extra"]["error"]
    assert error.startswith("ERR:") and "2-step verification" in error


def test_openwrt_lists_the_home_network_and_not_the_provider(start):
    """The neighbour table also holds devices that are gone and the provider's own router."""
    _router, address = start(sim.OpenWrt)
    result = _poll("openwrt_plugin.py", address)
    assert {c["ip"] for c in result["clients"]} == {sim.NAS[0], sim.PHONE[0], sim.LAPTOP[0]}
    assert {c["mac"]: c["hostname"] for c in result["clients"]}[sim.NAS[1]] == sim.NAS[2]


def test_openwrt_without_the_package_says_what_to_install_on_the_router(start):
    """A new OpenWrt answers 404 to everything here. The address holds "auth", so this read as a
    wrong password."""
    router, address = start(sim.OpenWrt)
    router.installed = False
    error = _poll("openwrt_plugin.py", address)["status"]["extra"]["error"]
    assert error.startswith("ERR:") and "luci-mod-rpc" in error
    assert "404" not in error


def test_asus_names_bands_and_signs_out_again(start):
    """ASUS lets one person in at a time: an app that stays signed in locks the owner out."""
    router, address = start(sim.AsusWrt)
    result = _poll("asus_plugin.py", address)
    assert _people_at_home(result) == _at_home()
    assert router.open_sessions == 0
