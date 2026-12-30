"""Golden cases for the second Monitor group (trust work, phase A3): known input, known answer.

Syslog Viewer, SNMP Trap Receiver, App Traffic, IPv6 Devices, Trend Forecasts, Active
Connections and Home's "since you were away" line. Each case reproduces a wrong answer v2.8.0 gave.
"""
from __future__ import annotations

import datetime
import importlib.util
import socket
import time
from types import SimpleNamespace

import pytest

from modules import app_traffic_classifier as atc
from modules import process_monitor, snmp_trap_receiver as trap_mod, utils_platform
from modules.metric_store_schema import RttPoint
from modules.syslog_receiver import _parse_bsd_timestamp, parse_syslog_message
from modules.trend_analyser import analyse_host_rtt
from tests._frames import facts


def _syslog(text):
    return parse_syslog_message(text.encode("utf-8"), "192.168.1.1", 514)


# ── Syslog ────────────────────────────────────────────────────────────────────

NOON_UTC = int(datetime.datetime(2026, 12, 21, 12, 0, tzinfo=datetime.timezone.utc).timestamp())


@pytest.mark.parametrize("stamp", [
    "2026-12-21T12:00:00Z", "2026-12-21T13:00:00+01:00",
    "2026-12-21T07:00:00.123456-05:00", "2026-12-21T12:00:00.5Z",
])
def test_syslog_time_zone_is_honoured(stamp, monkeypatch):
    if hasattr(time, "tzset"):
        monkeypatch.setenv("TZ", "Europe/Oslo")
        time.tzset()
    try:
        assert _syslog(f"<30>1 {stamp} gw dhcpd 12 - - lease").ts == NOON_UTC
    finally:
        monkeypatch.undo()
        if hasattr(time, "tzset"):
            time.tzset()


def test_syslog_structured_data_with_spaces_is_not_the_message():
    m = _syslog('<165>1 2026-12-21T12:00:00Z sw1 evntslog 7 ID47 '
                '[ex@32473 iut="3" src="My \\"App\\" ]x"][b@1 c="d e"] \ufeffPort 3 down')
    assert (m.hostname, m.app_name, m.message) == ("sw1", "evntslog", "Port 3 down")


def test_syslog_5424_without_a_message_still_parses():
    m = _syslog("<27>1 2026-12-21T12:00:00Z sw1 link 7 ID47 -")
    assert (m.severity_name, m.hostname, m.message, m.raw_error) == ("ERR", "sw1", "", "")


def test_syslog_keeps_a_valid_severity_when_the_rest_is_odd():
    m = _syslog("<11>1 not really 5424")
    assert (m.severity_name, m.facility_name) == ("ERR", "user")
    assert m.message == "1 not really 5424"


def test_syslog_without_hostname_names_the_sender_and_the_app():
    m = _syslog("<30>Dec 21 10:00:00 dnsmasq-dhcp[123]: DHCPACK(br0) 192.168.1.20")
    assert (m.hostname, m.app_name, m.procid) == ("192.168.1.1", "dnsmasq-dhcp", "123")
    assert m.message == "DHCPACK(br0) 192.168.1.20"
    assert _syslog("<4>Dec 21 10:00:00 kernel: eth0: link down").app_name == "kernel"
    assert _syslog("<4>Dec 21 10:00:00 gw kernel: eth0: link down").hostname == "gw"


def test_syslog_multi_line_message_keeps_its_header():
    m = _syslog("<30>Dec 21 10:00:00 gw app[1]: first\nsecond")
    assert (m.hostname, m.app_name, m.message) == ("gw", "app", "first\nsecond")


def test_syslog_rsyslog_iso_header():
    m = _syslog("<30>2026-12-21T13:00:00+01:00 nas smbd[9]: hello")
    assert (m.ts, m.hostname, m.app_name, m.message) == (NOON_UTC, "nas", "smbd", "hello")


def test_syslog_new_year_does_not_jump_a_year():
    def at(*a):
        return int(datetime.datetime(*a).timestamp())
    assert _parse_bsd_timestamp("Dec 31 23:59:50", at(2027, 1, 1, 0, 0, 5)) == at(2026, 12, 31, 23, 59, 50)
    assert _parse_bsd_timestamp("Jan  1 00:00:10", at(2026, 12, 31, 23, 59, 58)) == at(2027, 1, 1, 0, 0, 10)
    assert _parse_bsd_timestamp("Feb 29 10:00:00", at(2028, 2, 29, 10, 0, 1)) == at(2028, 2, 29, 10, 0, 0)


# ── SNMP traps ────────────────────────────────────────────────────────────────

def _tlv(tag, body):
    return bytes([tag, len(body)]) + body


def _v2c(*varbinds):
    vbl = b"".join(_tlv(0x30, _tlv(6, trap_mod._encode_oid(o)) + _tlv(t, v)) for o, t, v in varbinds)
    pdu = _tlv(0xA7, _tlv(2, b"\x01") + _tlv(2, b"\0") + _tlv(2, b"\0") + _tlv(0x30, vbl))
    return trap_mod.decode_trap_packet(_tlv(0x30, _tlv(2, b"\x01") + _tlv(4, b"public") + pdu), "10.0.0.2", 1)


UPTIME, TRAP_OID = "1.3.6.1.2.1.1.3.0", "1.3.6.1.6.3.1.1.4.1.0"


@pytest.mark.parametrize("oid,name", [
    ("1.3.6.1.6.3.1.1.5.1", "coldStart"), ("1.3.6.1.6.3.1.1.5.2", "warmStart"),
    ("1.3.6.1.6.3.1.1.5.3", "linkDown"), ("1.3.6.1.6.3.1.1.5.4", "linkUp"),
    ("1.3.6.1.6.3.1.1.5.5", "authenticationFailure"), ("1.3.6.1.6.3.1.1.5.6", "egpNeighborLoss"),
    ("1.3.6.1.4.1.9.9.43.2.0.1", "enterpriseSpecific"),
])
def test_v2c_trap_is_named(oid, name):
    t = _v2c((UPTIME, 0x43, b"\x01"), (TRAP_OID, 6, trap_mod._encode_oid(oid)))
    assert (t.trap_oid, t.trap_type, t.raw_error) == (oid, name, "")


def test_trap_oid_is_found_by_name_not_by_position():
    t = _v2c((TRAP_OID, 6, trap_mod._encode_oid("1.3.6.1.6.3.1.1.5.3")), ("1.3.6.1.2.1.2.2.1.1.4", 2, b"\x04"))
    assert (t.trap_oid, t.trap_type) == ("1.3.6.1.6.3.1.1.5.3", "linkDown")


def test_binary_octets_are_hex_and_text_stays_text():
    assert trap_mod._decode_value(4, bytes.fromhex("aabbccddeeff")) == "aa:bb:cc:dd:ee:ff"
    assert trap_mod._decode_value(4, bytes.fromhex("001122334455")) == "00:11:22:33:44:55"
    assert trap_mod._decode_value(4, "Gäst-wifi".encode()) == "Gäst-wifi"
    assert trap_mod._decode_value(4, b"eth0\0") == "eth0"


def test_joint_iso_oid_decodes():
    assert trap_mod._decode_oid(bytes([0x88, 0x37, 0x03])) == "2.999.3"       # X.690 8.19.5
    assert trap_mod._decode_oid(trap_mod._encode_oid("2.100.3")) == "2.100.3"


# ── App Traffic ───────────────────────────────────────────────────────────────

DEV, NAS, ROUTER = "aa:aa:aa:aa:aa:01", "aa:aa:aa:aa:aa:02", "aa:aa:aa:aa:aa:ff"
LAN, LAN2, NETFLIX, REMOTE = "192.168.1.20", "192.168.1.30", "23.246.0.5", "9.9.9.9"


def _Pkt(src_mac, dst_mac, src, dst, proto, sport, dport, v6=False, size=1000):
    """A packet of that many bytes on the wire."""
    from scapy.all import IP, IPv6, TCP, UDP, Ether
    p = (Ether(src=src_mac, dst=dst_mac) / (IPv6 if v6 else IP)(src=src, dst=dst)
         / (TCP if proto == "tcp" else UDP)(sport=sport, dport=dport))
    return p / bytes(size - len(p))


def _flows(*pkts):
    sniffer = atc.AppTrafficSniffer()
    for fact in facts("flows", *pkts):
        sniffer._handle(fact)
    return sniffer._flows


needs_scapy = pytest.mark.skipif(importlib.util.find_spec("scapy") is None, reason="scapy not installed")


@needs_scapy
def test_a_download_belongs_to_the_device_and_its_app():
    flows = _flows(_Pkt(DEV, ROUTER, LAN, NETFLIX, "tcp", 51000, 443, size=100),
                   _Pkt(ROUTER, DEV, NETFLIX, LAN, "tcp", 443, 51000, size=9000))
    assert flows == {DEV: {("Web", "HTTPS", "Netflix"): 9100}}


@needs_scapy
def test_a_reply_to_a_port_that_looks_like_an_app_is_still_the_reply():
    assert _flows(_Pkt(ROUTER, DEV, REMOTE, LAN, "tcp", 443, 32400)) == {DEV: {("Web", "HTTPS", None): 1000}}


@needs_scapy
def test_quic_and_dhcp_are_named():
    flows = _flows(_Pkt(ROUTER, DEV, REMOTE, LAN, "udp", 443, 60000),
                   _Pkt(NAS, "ff:ff:ff:ff:ff:ff", "0.0.0.0", "255.255.255.255", "udp", 68, 67))
    assert flows == {DEV: {("Web", "HTTPS (QUIC)", None): 1000}, NAS: {("System", "DHCP", None): 1000}}


@needs_scapy
def test_ipv6_is_counted():
    flows = _flows(_Pkt(ROUTER, DEV, "2606:4700::1", "2001:db8::20", "tcp", 443, 51000, v6=True))
    assert flows == {DEV: {("Web", "HTTPS", None): 1000}}


@needs_scapy
def test_lan_file_copy_is_booked_on_the_client_both_ways():
    flows = _flows(_Pkt(DEV, NAS, LAN, LAN2, "tcp", 50000, 445), _Pkt(NAS, DEV, LAN2, LAN, "tcp", 445, 50000))
    assert flows == {DEV: {("File Share", "SMB", None): 2000}}


@needs_scapy
def test_unknown_ports_and_announcements():
    flows = _flows(_Pkt(ROUTER, DEV, REMOTE, LAN, "udp", 55555, 40000),
                   _Pkt(DEV, ROUTER, LAN, REMOTE, "udp", 40000, 55555),
                   _Pkt(NAS, "01:00:5e:00:00:fb", LAN2, "224.0.0.251", "udp", 5353, 5353))
    assert flows == {DEV: {("Other", "Port 40000", None): 2000}, NAS: {("Discovery", "mDNS", None): 1000}}


def test_capture_filter_includes_ipv6(monkeypatch):
    from nethelper.adapter import FILTERS
    seen = []
    monkeypatch.setattr(atc, "Capture", lambda what, _handle: seen.append(what) or SimpleNamespace(start=lambda: None))
    assert atc.AppTrafficSniffer().start()
    assert FILTERS[seen[0]] == "ip or ip6"


# ── IPv6 Devices ──────────────────────────────────────────────────────────────

NETSH = """
Interface 12: Ethernet

Internet Address                              Physical Address   Type
--------------------------------------------  -----------------  -----------
fe80::1                                       aa-bb-cc-00-00-01  Stale (Router)
fe80::2                                       aa-bb-cc-00-00-02  Reachable
fe80::9                                       00-00-00-00-00-00  Unreachable
ff02::1                                       33-33-00-00-00-01  Permanent
ff02::fb                                      33-33-00-00-00-fb  Permanent
"""
IP_NEIGH = """fe80::1 dev eth0 lladdr aa:bb:cc:00:00:01 router REACHABLE
fe80::2 dev eth0 lladdr aa:bb:cc:00:00:02 STALE
fe80::9 dev eth0  FAILED
ff02::fb dev eth0 lladdr 33:33:00:00:00:fb NOARP
"""
NDP = """Neighbor                                Linklayer Address  Netif Expire    St Flgs Prbs
fe80::1%en0                             aa:bb:cc:0:0:1     en0 23h59m58s S  R
fe80::2%en0                             aa:bb:cc:0:0:2     en0 5s        R
fe80::9%en0                             (incomplete)       en0 expired   N
fe80::aa%en0                            aa:bb:cc:0:0:aa    en0 permanent R
"""


@pytest.mark.parametrize("system,output,states", [
    ("Windows", NETSH, ("Stale (Router)", "Reachable")),
    ("Linux", IP_NEIGH, ("REACHABLE (Router)", "STALE")),
    ("Darwin", NDP, ("STALE (Router)", "REACHABLE")),
])
def test_ipv6_devices_are_devices_with_their_state(system, output, states, monkeypatch, closed_kernel):
    monkeypatch.setattr(utils_platform.platform, "system", lambda: system)
    monkeypatch.setattr(utils_platform.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(utils_platform.subprocess, "check_output", lambda *a, **k: output)
    assert utils_platform.get_ipv6_devices() == [
        {"ip6": "fe80::1", "mac": "aa:bb:cc:00:00:01", "state": states[0]},
        {"ip6": "fe80::2", "mac": "aa:bb:cc:00:00:02", "state": states[1]},
    ]


def test_ipv6_devices_on_a_linux_without_the_ip_command(monkeypatch):
    """A snap may not start it. The page then said that there is no device with IPv6."""
    from nethelper import netlink

    def refuse(cmd, **_k):
        raise PermissionError(13, "Permission denied", cmd[0])
    pinged = []
    monkeypatch.setattr(utils_platform.platform, "system", lambda: "Linux")
    monkeypatch.setattr(utils_platform.subprocess, "check_output", refuse)
    monkeypatch.setattr(utils_platform.ping, "run", lambda words, **_k: pinged.append(words[-1]))
    monkeypatch.setattr(netlink, "neighbours6", lambda: [
        netlink.Neighbour6("fe80::1", "aa:bb:cc:00:00:01", "REACHABLE", True),
        netlink.Neighbour6("fe80::2", "aa:bb:cc:00:00:02", "STALE", False),
        netlink.Neighbour6("ff02::fb", "33:33:00:00:00:fb", "PERMANENT", False)])
    monkeypatch.setattr(netlink, "links", lambda: {2: netlink.Link("eth0", "02:00:00:00:00:10", True, True)})
    monkeypatch.setattr(netlink, "addresses", lambda family: [
        netlink.Address(2, "2001:db8::10", 64), netlink.Address(2, "fe80::10", 64)])
    assert utils_platform.get_ipv6_devices() == [
        {"ip6": "fe80::1", "mac": "aa:bb:cc:00:00:01", "state": "REACHABLE (Router)"},
        {"ip6": "fe80::2", "mac": "aa:bb:cc:00:00:02", "state": "STALE"}]
    assert len(utils_platform.ping_sweep_ipv6()) == 2
    assert len(pinged) == 256 and {"ff02::1%eth0", "fe80::1%eth0"} <= set(pinged)


# ── Trend Forecasts ───────────────────────────────────────────────────────────

def _trend(rtts, metric, step_s=60):
    now = time.time()
    n = len(rtts)
    pts = [RttPoint(ts=int(now - (n - 1 - i) * step_s), host="h", rtt_ms=v, loss_pct=0.0, jitter_ms=-1.0)
           for i, v in enumerate(rtts)]
    store = SimpleNamespace(query_rtt_history=lambda host, hours=24.0: pts)
    return next((r for r in analyse_host_rtt(store, "h") if r.metric == metric), None)


def test_trend_shows_real_packet_loss():
    r = _trend([-1.0 if i % 10 == 5 else 8.0 for i in range(600)], "loss_pct")
    assert r.current_value == pytest.approx(10.0, abs=0.5)
    assert r.severity == "CRITICAL"                       # over the 5 % threshold


def test_a_sleeping_phone_is_not_packet_loss():
    r = _trend([8.0] * 200 + [-1.0] * 300 + [8.0] * 100, "loss_pct")
    assert (r.current_value, r.severity) == (0.0, "CLEAN")


def test_one_slow_ping_is_not_critical():
    r = _trend([8.0] * 300 + [450.0], "rtt_ms")
    assert r.severity != "CRITICAL"
    assert r.current_value == 8.0


def test_a_lasting_rise_is_critical():
    assert _trend([8.0] * 300 + [450.0] * 5, "rtt_ms").severity == "CRITICAL"


def test_a_value_over_the_threshold_has_no_eta():
    """It showed when the falling value would drop below, as "ETA 8.6 d" next to CRITICAL."""
    r = _trend([300 - i * 0.1 for i in range(1000)], "rtt_ms")
    assert (r.severity, r.eta_hours) == ("CRITICAL", None)


def test_a_few_samples_are_not_a_forecast():
    r = _trend([10.0, 20.0, 30.0], "rtt_ms")              # "reaches 100 ms in ~7 min, high confidence"
    assert r.severity == "INFO"
    assert "low confidence" in r.summary


def test_ten_minutes_do_not_predict_tomorrow():
    r = _trend([10 + i * 0.05 for i in range(20)], "rtt_ms")     # 20 min of data, ETA ~30 h
    assert r.eta_hours > 24
    assert r.severity == "INFO"
    assert "low confidence" in r.summary


def test_a_steady_climb_still_warns():
    r = _trend([10 + i * 0.05 for i in range(1200)], "rtt_ms")   # 20 h of data, 100 ms in ~10 h
    assert (r.severity, r.direction) == ("WARNING", "RISING")


# ── "Since you were away" ─────────────────────────────────────────────────────

def _away(by_host, gateway="192.168.1.1"):
    from ui.tabs_logger import _LoggerTabMixin
    now = int(time.time())
    store = SimpleNamespace(
        query_all_rtt_hosts=lambda hours: list(by_host),
        query_rtt_history=lambda host, hours: [
            RttPoint(now + i * 60, host, v, 0.0, -1.0) for i, v in enumerate(by_host[host])],
    )
    host = SimpleNamespace(_store=store, _net_info={"gateway": gateway})
    return _LoggerTabMixin._build_logger_summary(host, 8.0)


def test_away_line_reports_failed_checks():
    line = _away({"192.168.1.1": [5.0] * 20 + [-1.0] * 6 + [5.0] * 10})
    assert "6 of 36" in line and "router" in line


def test_away_line_is_not_about_a_sleeping_phone():
    line = _away({"192.168.1.44": [-1.0] * 30, "192.168.1.1": [5.0] * 30})
    assert "no issues" in line


@pytest.mark.parametrize("before, now, told", [(0.3, 0.6, False), (1.0, 3.0, False), (4.0, 12.0, True), (40.0, 48.0, False)])
def test_away_line_does_not_call_half_a_millisecond_slow(before, now, told):
    """Linux tells tenths of a millisecond: "RTT higher than usual (1 ms vs 0 ms baseline)", in red."""
    line = _away({"192.168.1.1": [before] * 10 + [now] * 10})
    assert ("higher than usual" in line) is told


# ── Active Connections ────────────────────────────────────────────────────────

def _snapshot(monkeypatch, conns, **kw):
    if not process_monitor.is_available():
        pytest.skip("psutil not installed")
    monkeypatch.setattr(process_monitor.psutil, "process_iter", lambda attrs: [])
    monkeypatch.setattr(process_monitor.psutil, "net_connections", lambda kind: conns)
    return process_monitor.snapshot(**kw)


def _sock(kind, local, remote=None, status="NONE"):
    def addr(a):
        return SimpleNamespace(ip=a[0], port=a[1]) if a else None
    return SimpleNamespace(pid=1, type=kind, laddr=addr(local), raddr=addr(remote), status=status)


def test_ipv6_addresses_are_readable_with_their_port(monkeypatch):
    [c] = _snapshot(monkeypatch, [_sock(socket.SOCK_STREAM, ("fe80::5", 50000), ("2606:4700::1", 443), "ESTABLISHED")])
    assert (c.local_addr, c.remote_addr, c.remote_ip) == ("[fe80::5]:50000", "[2606:4700::1]:443", "2606:4700::1")


def test_a_connected_udp_socket_is_a_connection(monkeypatch):
    conns = [_sock(socket.SOCK_DGRAM, ("0.0.0.0", 5353)),
             _sock(socket.SOCK_DGRAM, ("192.168.1.20", 50000), ("9.9.9.9", 443))]
    assert [c.remote_ip for c in _snapshot(monkeypatch, conns)] == ["9.9.9.9"]


def test_country_comes_from_the_database_on_this_pc(monkeypatch):
    from modules import geo_locator
    db = SimpleNamespace(is_available=True, lookup=lambda ip: SimpleNamespace(
        country="SE", country_name="Sweden", city="Solna"))
    monkeypatch.setattr(geo_locator, "get_locator", lambda: db)
    [c] = _snapshot(monkeypatch, [_sock(socket.SOCK_STREAM, ("10.0.0.2", 5), ("9.9.9.9", 443), "ESTABLISHED")])
    assert (c.flag, c.country) == ("SE", "Sweden")


def test_choosing_udp_lists_udp_sockets(monkeypatch):
    from PyQt6.QtCore import Qt
    from ui.pages.connections_page import ConnectionsPage
    from workers import process_worker

    asked = []

    class _Worker(process_worker.ConnectionSnapshotWorker):
        def __init__(self, include_listen=False, parent=None):
            super().__init__(include_listen=include_listen, parent=parent)
            asked.append(include_listen)

        def start(self):
            pass

    class _Page(ConnectionsPage):          # a subclass: see test_connections_page.py
        def _load_blocked_rules(self):
            pass  # the real one asks the firewall in a thread that can outlive the page

    monkeypatch.setattr(process_worker, "ConnectionSnapshotWorker", _Worker)
    page = _Page()
    try:
        page._refresh()
        page._proto_filter.setCurrentText("UDP")
        assert (asked[0], asked[-1]) == (False, True)

        def conn(proto, status):
            return process_monitor.Connection(1, "a.exe", "", proto, "0.0.0.0:53", "", "", 0, status)
        page._on_snapshot([conn("UDP", "NONE"), conn("TCP", "LISTEN")])
        assert page._tbl.rowCount() == 1
        assert page._tbl.item(0, 6).text() == "—"
        assert len(page._connections) == 1            # the totals leave the TCP listener out
        assert page._tbl.item(0, 0).data(Qt.ItemDataRole.UserRole) == 0
    finally:
        page.deleteLater()


def test_a_device_gone_quiet_leaves_the_traffic_totals():
    from ui.pages.app_traffic_page import AppTrafficPage

    def snap(mac, size):
        flow = atc.AppFlowEntry(mac=mac, category="Web", app="HTTPS", bytes_total=size)
        return atc.AppTrafficSnapshot(hosts=[atc.AppHostSnapshot(mac=mac, label=mac, flows=[flow], total_bytes=size)])
    page = AppTrafficPage()
    try:
        tops = []
        page.top_host_changed.connect(lambda d: tops.append((d["bytes_total"], d["share_pct"])))
        page._on_snapshot(snap(DEV, 9_000_000))
        page._on_snapshot(snap(NAS, 1000))
        assert tops[-1] == (1000, 100.0)
        assert "1 host(s) active" in page._status_lbl.text()
        assert page._host_combo.count() == 3          # still there to pick: All, DEV, NAS
    finally:
        page.deleteLater()


@needs_scapy
def test_real_packets_ipv4_and_ipv6():
    from scapy.all import IP, IPv6, TCP, UDP, Ether
    eth = Ether(src=ROUTER, dst=DEV)
    v4 = eth / IP(src=REMOTE, dst=LAN) / TCP(sport=443, dport=51000)
    v6 = eth / IPv6(src="2606:4700::1", dst="2a00:1::2") / UDP(sport=443, dport=51000)
    flows = _flows(bytes(v4), bytes(v6))
    assert set(flows) == {DEV}
    assert set(flows[DEV]) == {("Web", "HTTPS", None), ("Web", "HTTPS (QUIC)", None)}
