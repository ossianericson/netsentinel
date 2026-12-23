"""Golden cases for the Discover pages (trust work, phase A1): known input, known answer.

WiFi Networks, WiFi Heatmap, DHCP Leases, DNS Zone Map, Network Info, Home Automation.
Each case reproduces a wrong answer v2.8.0 gave.
"""
from __future__ import annotations

import datetime
import socket
import struct
import sys
import types

import pytest

# ── WiFi Networks ─────────────────────────────────────────────────────────────

_NMCLI = (
    "*:AA\\:BB\\:CC\\:00\\:00\\:01:Home\\: 5G:36:5180 MHz:80:WPA2\n"
    " :AA\\:BB\\:CC\\:00\\:00\\:02::36:5180 MHz:78:WPA2\n"
    " :10\\:20\\:30\\:40\\:50\\:60:Neighbour:36:5180 MHz:70:WPA2 WPA3\n"
    " :10\\:20\\:30\\:40\\:50\\:61:SixGig:37:6135 MHz:70:WPA3\n"
)


def _scan(monkeypatch, system: str, outputs):
    import modules.wifi_scanner as ws
    monkeypatch.setattr(ws.platform, "system", lambda: system)
    monkeypatch.setattr(ws.subprocess, "check_output", lambda cmd, **k: outputs(cmd))
    return ws.scan()


def test_nmcli_rows_are_read_with_escapes_connection_and_band(monkeypatch):
    result = _scan(monkeypatch, "Linux", lambda cmd: _NMCLI)
    rows = [(n.ssid, n.bssid, n.channel, n.band, n.signal_dbm) for n in result.networks]
    assert rows[0] == ("Home: 5G", "aa:bb:cc:00:00:01", 36, "5GHz", -60)
    assert rows[3] == ("SixGig", "10:20:30:40:50:61", 37, "6GHz", -65)
    assert [n.is_hidden for n in result.networks] == [n.ssid in ("", "--") for n in result.networks]
    assert any(n.is_hidden for n in result.networks) and not all(n.is_hidden for n in result.networks)
    assert (result.my_ssid, result.my_channel) == ("Home: 5G", 36)
    # Only the neighbour conflicts: not my hidden backhaul, not another band
    assert [n.ssid for n in result.networks if n.co_channel_conflict] == ["Neighbour"]


_AIRPORT = (
    "                            SSID BSSID             RSSI CHANNEL HT CC SECURITY (auth/unicast/group)\n"
    "                       My Net 5G a0:b1:c2:00:00:01 -52  36,+1   Y  SE WPA(PSK/TKIP/TKIP) WPA2(PSK/AES/TKIP)\n"
    "                                 a0:b1:c2:00:00:02 -61  6       Y  -- WPA2(PSK/AES/AES)\n"
)


def test_airport_columns(monkeypatch):
    def out(cmd):
        return "     channel: 36,1\n       BSSID: a0:b1:c2:0:0:1\n        SSID: My Net 5G\n" if "-I" in cmd else _AIRPORT
    result = _scan(monkeypatch, "Darwin", out)
    assert [(n.ssid, n.bssid, n.signal_dbm, n.channel) for n in result.networks] == [
        ("My Net 5G", "a0:b1:c2:00:00:01", -52, 36), ("", "a0:b1:c2:00:00:02", -61, 6)]
    assert [n.is_hidden for n in result.networks] == [False, True]
    assert (result.my_ssid, result.my_channel) == ("My Net 5G", 36)


def _netsh(*nets):
    return "\n".join(
        f"SSID {i} : {ssid}\n    Authentication          : WPA2-Personal\n"
        f"    BSSID 1                 : {bssid}\n         Signal             : {pct}%\n"
        f"         Band               : {band}\n         Channel            : {ch}\n"
        for i, (ssid, bssid, pct, band, ch) in enumerate(nets, 1))


def _iface(ssid, ch):
    return f"    SSID                   : {ssid}\n    AP BSSID               : aa:bb:cc:00:00:01\n    Channel                : {ch}\n"


def _win(monkeypatch, iface, *nets):
    monkeypatch.setattr("modules.wifi_scanner.subprocess.CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr("modules.wifi_scanner._get_connected_clients", lambda: [])
    return _scan(monkeypatch, "Windows", lambda cmd: iface if "interfaces" in cmd else _netsh(*nets))


def test_6ghz_is_named_and_does_not_conflict_with_the_same_number_on_2_4(monkeypatch):
    r = _win(monkeypatch, _iface("Home", 5), ("Home", "aa:bb:cc:00:00:01", 90, "2.4 GHz", 5),
             ("Other6", "10:20:30:40:50:60", 90, "6 GHz", 5), ("Other2", "10:20:30:40:50:61", 90, "2,4 GHz", 5))
    assert [n.band for n in r.networks] == ["2.4GHz", "6GHz", "2.4GHz"]
    assert [n.ssid for n in r.networks if n.co_channel_conflict] == ["Other2"]


def test_a_numeric_ssid_is_not_read_as_the_channel(monkeypatch):
    r = _win(monkeypatch, _iface("42", 11), ("42", "aa:bb:cc:00:00:01", 90, "2.4 GHz", 11))
    assert r.my_channel == 11


def test_a_neighbour_with_the_same_isp_router_brand_still_conflicts(monkeypatch):
    r = _win(monkeypatch, _iface("Home", 6), ("Home", "aa:bb:cc:00:00:01", 90, "2.4 GHz", 6),
             ("Neighbour", "aa:bb:cc:77:88:99", 80, "2.4 GHz", 6),
             ("Home-Guest", "ae:bb:cc:00:00:02", 90, "2.4 GHz", 6),
             ("", "a8:bb:cc:00:55:01", 90, "2.4 GHz", 6))   # mesh backhaul, derived address
    assert [n.ssid for n in r.networks if n.co_channel_conflict] == ["Neighbour"]


@pytest.mark.parametrize("ssid,flagged", [
    ("Ernest", False), ("Honest Cafe", False), ("The Nest", False), ("NEST-04AB", True), ("GoogleSetup1234.k", True)])
def test_only_setup_ssids_are_suspicious(monkeypatch, ssid, flagged):
    r = _win(monkeypatch, _iface("Home", 1), (ssid, "10:20:30:40:50:60", 60, "2.4 GHz", 6))
    assert bool(r.rogue_count) is flagged
    assert "issues" not in r.plain_verdict and (ssid in r.plain_verdict) is flagged


def test_hidden_networks_alone_are_not_an_issue(monkeypatch):
    r = _win(monkeypatch, _iface("Home", 1), ("Home", "aa:bb:cc:00:00:01", 90, "2.4 GHz", 1),
             ("", "10:20:30:40:50:60", 40, "2.4 GHz", 6))
    assert "issues" not in r.plain_verdict and "1 hidden network(s)" in r.plain_verdict


def test_interference_is_not_called_clean_when_it_was_not_checked(monkeypatch):
    r = _win(monkeypatch, "", ("Other", "10:20:30:40:50:60", 80, "2.4 GHz", 6))
    assert "not checked" in r.plain_verdict and "clean" not in r.plain_verdict


# ── WiFi Heatmap ──────────────────────────────────────────────────────────────

def _reading(own_dbm, *neighbours):
    from modules.wifi_heatmap import HeatmapReading
    r = {f"10:20:30:40:50:{i:02x}": v for i, v in enumerate(neighbours)}
    if own_dbm is not None:
        r["aa:bb:cc:00:00:01"] = own_dbm
    return HeatmapReading(0.5, 0.5, r, own=["aa:bb:cc:00:00:01"] if own_dbm is not None else [])


def test_neighbours_do_not_change_the_coverage_of_a_spot():
    from modules.wifi_heatmap import coverage_dbm, own_bssids
    beside_router, dead_zone = _reading(-40, -85, -88, -90), _reading(None, -50)
    own = own_bssids([beside_router, dead_zone])
    assert coverage_dbm(beside_router, own) == -40       # was the mean, -76 "Weak"
    assert coverage_dbm(dead_zone, own) == -90           # a neighbour is not coverage


def test_an_own_network_survives_save_and_load(tmp_path):
    from modules.wifi_heatmap import HeatmapSurvey, load_survey, save_survey
    net = types.SimpleNamespace(ssid="Home", bssid="AA:BB:CC:00:00:01", signal_dbm=-44)
    survey = HeatmapSurvey("s", "")
    survey.add_reading(0.1, 0.2, types.SimpleNamespace(networks=[net], my_ssid="Home"))
    loaded = load_survey(save_survey(survey, tmp_path / "s.json"))
    assert loaded.readings[0].own == ["aa:bb:cc:00:00:01"]


# ── DHCP Leases ───────────────────────────────────────────────────────────────

def test_windows_rows_do_not_borrow_this_pcs_lease(monkeypatch):
    from modules import dhcp_lease_scanner as d
    monkeypatch.setattr(d, "_read_dhcp_lease_from_registry", lambda: ("192.168.1.50", "192.168.1.1", 2_000_000_000))
    monkeypatch.setattr(d, "_local_ip_macs", lambda: {"192.168.1.50": "aa:bb:cc:00:00:50"}, raising=False)
    monkeypatch.setattr(d, "get_arp_snapshot", lambda: {"192.168.1.1": "aa:bb:cc:00:00:01"})
    rows = {l.ip: (l.expires, l.server) for l in d._windows_arp_leases()}
    assert rows == {"192.168.1.50": (2_000_000_000, "192.168.1.1"), "192.168.1.1": (d.EXPIRES_UNKNOWN, "")}
    assert "1 with an active lease, 1 whose lease is known only to the router" in d.verdict(d._windows_arp_leases())


def test_dhclient_expiry_is_utc_and_the_last_block_wins(tmp_path):
    from modules.dhcp_lease_scanner import EXPIRES_UNKNOWN, _parse_dhclient
    block = 'lease {{\n  fixed-address {ip};\n  option dhcp-server-identifier 10.0.0.1;\n  expire {exp};\n}}\n'
    f = tmp_path / "dhclient.leases"
    f.write_text(block.format(ip="10.0.0.5", exp="1 2026/12/21 10:00:00")
                 + block.format(ip="10.0.0.5", exp="2 2026/12/22 10:00:00")
                 + block.format(ip="10.0.0.6", exp="never")
                 + block.format(ip="10.0.0.7", exp="epoch 1800000000")
                 + block.format(ip="10.0.0.8", exp="soon"))
    want = int(datetime.datetime(2026, 12, 22, 10, tzinfo=datetime.timezone.utc).timestamp())
    assert {l.ip: l.expires for l in _parse_dhclient(f)} == {
        "10.0.0.5": want, "10.0.0.6": 0, "10.0.0.7": 1_800_000_000, "10.0.0.8": EXPIRES_UNKNOWN}


def test_nmcli_keeps_two_adapters_apart(monkeypatch):
    from modules import dhcp_lease_scanner as d
    out = ("DHCP4.OPTION[1]:                        expiry = 1800000000\n"
           "DHCP4.OPTION[2]:                        ip_address = 10.0.0.5\n\n"
           "DHCP4.OPTION[1]:                        dhcp_server_identifier = 172.16.0.1\n"
           "DHCP4.OPTION[2]:                        ip_address = 172.16.0.9\n")
    monkeypatch.setattr(d.subprocess, "check_output", lambda *a, **k: out)
    assert [(l.ip, l.server, l.expires) for l in d._nmcli_leases()] == [
        ("10.0.0.5", "", 1_800_000_000), ("172.16.0.9", "172.16.0.1", d.EXPIRES_UNKNOWN)]


def test_unknown_expiry_is_not_shown_as_permanent():
    from ui.pages.dhcp_lease_page import _expires_label
    assert (_expires_label(-1), _expires_label(0)) == ("Not known", "Permanent")


# ── DNS Zone Map (mDNS) ───────────────────────────────────────────────────────

def _rr(name, rtype, rdata):
    return name + struct.pack(">HHIH", rtype, 1, 120, len(rdata)) + rdata


class _Lan:
    """A one-device LAN: parses each query as a real responder must, and answers it."""

    def __init__(self):
        from modules.dns_zone_scanner import _encode_qname
        self.http = _encode_qname("_http._tcp.local")
        self.instance = b"\x0cKitchen v1.2" + self.http
        host = _encode_qname("cam.local")
        root = _encode_qname("_services._dns-sd._udp.local")
        self.zone = {
            (root, 12): _rr(root, 12, self.http),
            (self.http, 12): _rr(self.http, 12, self.instance),
            (self.instance, 255): _rr(self.instance, 33, struct.pack(">HHH", 0, 0, 8080) + host)
            + _rr(host, 1, socket.inet_aton("192.168.1.77")),
        }
        self.inbox: list[bytes] = []

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def setsockopt(self, *a): pass
    def settimeout(self, t): pass

    def sendto(self, query, addr):
        qd, *rest = struct.unpack_from(">HHHH", query, 4)
        assert (qd, rest) == (1, [0, 0, 0]), "malformed header"
        name, qtype = query[12:-4], struct.unpack(">H", query[-4:-2])[0]
        body = self.zone.get((name, qtype))
        if body:
            count = 2 if qtype == 255 else 1
            self.inbox.append(struct.pack(">HHHHHH", 0, 0x8400, 0, count, 0, 0) + body)

    def recvfrom(self, n):
        if not self.inbox:
            raise socket.timeout
        return self.inbox.pop(0), ("192.168.1.99", 5353)


def test_mdns_finds_a_service_whose_name_has_a_dot(monkeypatch):
    from modules import dns_zone_scanner as z
    lan = _Lan()
    monkeypatch.setattr(z.socket, "socket", lambda *a, **k: lan)
    found = [(s.instance, s.host, s.ip, s.port) for s in z.mdns_enumerate(timeout=1.0)]
    assert found == [("Kitchen v1.2._http._tcp.local", "cam.local", "192.168.1.77", 8080)]


# ── Network Info ──────────────────────────────────────────────────────────────

def _fake_windows_registry(monkeypatch, adapters, live_ip):
    """winreg with one Interfaces subkey per dict in `adapters`."""
    from modules import utils_net as un

    class _Key:
        def __init__(self, values): self.values = values
        def __enter__(self): return self
        def __exit__(self, *a): return False

    root = _Key({})

    def open_key(parent, name):
        if name.endswith("Interfaces"):
            return root
        return _Key(adapters[int(name)]) if name.isdigit() else _Key({})

    def enum_key(_k, i):
        if i >= len(adapters):
            raise OSError
        return str(i)

    def query(key, name):
        if name not in key.values:
            raise OSError
        return key.values[name], 1

    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=0, OpenKey=open_key, EnumKey=enum_key, QueryValueEx=query))
    addr = types.SimpleNamespace(family=socket.AF_INET, address=live_ip, netmask="255.255.255.0")
    stale = types.SimpleNamespace(family=socket.AF_INET, address="169.254.7.7", netmask="255.255.0.0")
    import psutil
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {"Ethernet": [stale], "Wi-Fi": [addr]})
    monkeypatch.setattr(psutil, "net_if_stats", lambda: {
        "Ethernet": types.SimpleNamespace(isup=False, speed=0),
        "Wi-Fi": types.SimpleNamespace(isup=True, speed=866)})
    monkeypatch.setattr(un.platform, "system", lambda: "Windows")
    monkeypatch.setattr(un, "_primary_ipv4", lambda: live_ip, raising=False)
    return un


_OLD_DOCK = {"EnableDHCP": 1, "DhcpIPAddress": "10.9.9.9", "DhcpDefaultGateway": ["10.9.9.1"],
             "DhcpNameServer": "10.9.9.1", "DhcpServer": "10.9.9.1",
             "LeaseObtainedTime": 1_600_000_000, "LeaseTerminatesTime": 1_600_086_400}
_WIFI = {"EnableDHCP": 1, "DhcpIPAddress": "192.168.1.50", "DhcpDefaultGateway": ["192.168.1.1"],
         "NameServer": "1.1.1.1", "DhcpNameServer": "192.168.1.1", "DhcpServer": "192.168.1.1",
         "LeaseObtainedTime": 1_800_000_000, "LeaseTerminatesTime": 1_800_043_200}


def test_gateway_and_dns_come_from_the_adapter_in_use(monkeypatch):
    un = _fake_windows_registry(monkeypatch, [_OLD_DOCK, _WIFI], "192.168.1.50")
    info = un.get_network_info()
    assert info["gateway"] == "192.168.1.1"
    assert info["dns_servers"] == ["1.1.1.1"]      # a manual server replaces the DHCP one
    assert [e["ip"] for e in info["local_ips"]] == ["192.168.1.50"]


def test_dhcp_lease_is_the_connected_adapters(monkeypatch):
    un = _fake_windows_registry(monkeypatch, [{"EnableDHCP": 1}, _OLD_DOCK, _WIFI], "192.168.1.50")
    dhcp = un.get_dhcp_info()
    assert (dhcp["dhcp_enabled"], dhcp["dhcp_server"], dhcp["lease_duration_h"]) == (True, "192.168.1.1", 12.0)


def test_a_static_address_is_reported_as_static(monkeypatch):
    static = {"EnableDHCP": 0, "IPAddress": ["192.168.1.50"]}
    un = _fake_windows_registry(monkeypatch, [_OLD_DOCK, static], "192.168.1.50")
    assert un.get_dhcp_info()["dhcp_enabled"] is False


def test_an_unplugged_adapter_is_not_connected(monkeypatch):
    un = _fake_windows_registry(monkeypatch, [_WIFI], "192.168.1.50")
    monkeypatch.setattr("psutil.AF_LINK", -1, raising=False)
    assert {a["name"]: a["connected"] for a in un.get_interface_details()} == {"Ethernet": False, "Wi-Fi": True}


# ── Home Automation ───────────────────────────────────────────────────────────

def _ha_scan(monkeypatch, open_ports, pages=None, mac="aa:bb:cc:00:00:01"):
    from modules import ha_detector as h
    monkeypatch.setattr(h, "_tcp_open", lambda ip, port, timeout=0: port in open_ports)
    monkeypatch.setattr(h, "_http_probe", lambda ip, port, path, timeout=0: (pages or {}).get((port, path)))
    return [(m.ha_type, m.confidence) for m in h.scan([{"ip": "192.168.1.9", "mac": mac}])]


@pytest.mark.parametrize("mac", ["f0:a7:31:00:00:01", "3c:7d:0a:00:00:01", "4c:49:e3:00:00:01", "84:0d:8e:00:00:01"])
def test_a_shared_or_foreign_prefix_names_no_device(monkeypatch, mac):
    """TP-Link, Apple, Xiaomi, Espressif: were eero, HomePod, Ring and Shelly ("high")."""
    assert _ha_scan(monkeypatch, set(), mac=mac) == []


def test_a_samsung_tv_is_not_a_synology_router(monkeypatch):
    tv = {(8001, "/api/v2/"): '{"device":{"name":"[TV] Samsung"}}'}
    assert _ha_scan(monkeypatch, {8001}, tv) == [("samsung_tv", "high")]
    assert _ha_scan(monkeypatch, {8001}) == [("synology", "low")]


def test_shelly_is_found_by_its_own_reply_only(monkeypatch):
    gen1 = {(80, "/shelly"): '{"type":"SHSW-1","mac":"AABBCC","auth":false,"fw":"2023"}'}
    assert _ha_scan(monkeypatch, {80}, gen1) == [("shelly", "high")]
    assert _ha_scan(monkeypatch, {80}, {(80, "/shelly"): "<html>404</html>"}) == []


@pytest.fixture
def ha_page(tmp_path):
    from PyQt6.QtWidgets import QApplication
    from modules.metric_store import MetricStore
    from ui.pages.home_automation_page import HomeAutomationPage
    app = QApplication.instance() or QApplication([])
    store = MetricStore(tmp_path / "t.db")
    page = HomeAutomationPage(store=store)
    yield page
    page.deleteLater()
    app.processEvents()
    store.close()


def _match(ha_type, label, confidence="high", mac="aa:bb:cc:00:00:01"):
    from modules.ha_detector import HaMatch
    return HaMatch(ip="192.168.1.9", mac=mac, ha_type=ha_type, confidence=confidence, detail=None, label=label)


def test_a_scan_does_not_rename_on_a_hint_or_a_second_service(ha_page):
    store = ha_page._store
    store.upsert_known_device("aa:bb:cc:00:00:01", ip="192.168.1.9", device_type="Server", ts=1000)
    ha_page._on_ha_scan_done([_match("sonos", "Sonos Speaker", "low")])
    assert store.get_known_devices()["aa:bb:cc:00:00:01"].device_type == "Server"
    ha_page._on_ha_scan_done([_match("home_assistant", "Home Assistant"), _match("mqtt_broker", "MQTT Broker")])
    kd = store.get_known_devices()["aa:bb:cc:00:00:01"]
    assert (kd.device_type, kd.last_seen) == ("Home Assistant", 1000)   # it sent no reply


def test_a_second_scan_still_covers_every_known_device(ha_page, monkeypatch):
    store = ha_page._store
    store.upsert_known_device("aa:bb:cc:00:00:01", ip="192.168.1.9", ts=1000)
    store.upsert_known_device("aa:bb:cc:00:00:02", ip="192.168.1.10", ts=1000)
    ha_page._on_ha_scan_done([_match("home_assistant", "Home Assistant")])
    asked = []

    class _Worker:
        def __init__(self, hosts, parent=None):
            asked.extend(h["ip"] for h in hosts)
            self.status = self.results_ready = self.error = types.SimpleNamespace(connect=lambda f: None)
        def start(self): pass
        def isRunning(self): return False

    monkeypatch.setattr("workers.ha_worker.HaScanWorker", _Worker)
    ha_page._run_ha_scan()
    assert sorted(asked) == ["192.168.1.10", "192.168.1.9"]
