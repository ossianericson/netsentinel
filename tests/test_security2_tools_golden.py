"""Golden tests for Security II (audit A7): known input, known right answer.

All but four guards (what must stay as it was) fail on v2.8.0. Packets are built and re-read by scapy the way a capture
delivers them, and servers are real sockets on 127.0.0.1: the largest of these bugs were
invisible to the mocks that covered the code before.
"""
from __future__ import annotations

import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

ROUTER = "a0:b1:c2:d3:e4:10"
SWITCH = "00:11:22:33:44:55"
NODE = "f0:72:ea:51:d3:b8"


# ── Spanning Tree ─────────────────────────────────────────────────────────────

def _bpdu(root: str, src: str = ""):
    """An STP frame as the capture hands it over: bytes, dissected by scapy."""
    scapy = pytest.importorskip("scapy.all")
    src = src or root
    frame = (scapy.Dot3(dst="01:80:c2:00:00:00", src=src)
             / scapy.LLC(dsap=0x42, ssap=0x42, ctrl=3)
             / scapy.STP(rootid=32768, rootmac=root, bridgeid=32768, bridgemac=src))
    return scapy.Ether(bytes(frame))


def _stp(frames, gateway=ROUTER):
    from modules.stp_detector import STPSniffer
    seen: list = []
    sniffer = STPSniffer(gateway, seen.append, lambda _m: None)
    for frame in frames:
        sniffer._handle_packet(frame)
    return sniffer, seen


def test_a_real_bpdu_is_seen_at_all():
    """BPDUs are 802.3 frames; the detector asked scapy for Ethernet II and dropped them all."""
    sniffer, seen = _stp([_bpdu(ROUTER)])
    assert sniffer.frame_count == 1
    assert seen[0].root_mac == ROUTER and not seen[0].is_rogue


def test_a_managed_switch_as_root_is_not_rogue():
    _sniffer, seen = _stp([_bpdu(SWITCH)] * 5)
    assert len(seen) == 1, "the same frame every 2 seconds is one row"
    assert not seen[0].is_rogue
    assert "not your router" in seen[0].verdict and "normal" in seen[0].verdict


def test_router_bridge_address_next_to_its_lan_address_is_the_router():
    _sniffer, seen = _stp([_bpdu("a2:b1:c2:d3:e4:12")] * 3)
    assert "your router is the Root Bridge" in seen[0].verdict


def test_two_roots_at_once_is_rogue():
    _sniffer, seen = _stp([_bpdu(ROUTER), _bpdu(NODE)] * 3)
    rogue = [b for b in seen if b.is_rogue]
    assert [b.root_mac for b in rogue] == [NODE]
    assert "your router" in rogue[0].verdict and "Unplug" in rogue[0].verdict


def test_a_switch_that_starts_up_is_no_conflict():
    """It calls itself root in its first frame, until it hears the real one."""
    _sniffer, seen = _stp([_bpdu(NODE)] + [_bpdu(ROUTER, NODE)] * 4)
    assert not any(b.is_rogue for b in seen)


class _DeadSniffer:
    """scapy when the driver or the permission is missing: start() is silent."""
    def __init__(self, *_a, **_k):
        self.exception = None

    def start(self):
        self.exception = PermissionError("no capture rights")

    def stop(self):
        raise self.exception


@pytest.fixture
def no_capture(monkeypatch):
    from modules import arp_monitor as arp
    from modules import dhcp_detector as dhcp
    from modules import storm_analyser as storm
    from modules import stp_detector as stp
    for module in (arp, dhcp, storm, stp):
        monkeypatch.setattr(module, "SCAPY_AVAILABLE", True)
        monkeypatch.setattr(module, "AsyncSniffer", _DeadSniffer, raising=False)
    monkeypatch.setattr(dhcp, "sendp", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(dhcp, "_build_discover", lambda _mac: b"")
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    return SimpleNamespace(arp=arp, dhcp=dhcp, storm=storm, stp=stp)


def test_a_capture_that_never_ran_is_not_a_clean_result(no_capture):
    errors: list = []
    stp = no_capture.stp.scan(None, lambda _b: None, errors.append, duration=2)
    storm = no_capture.storm.scan(duration=2, on_error=errors.append)
    arp = no_capture.arp.scan(duration=2, on_error=errors.append)
    dhcp = no_capture.dhcp.scan(duration=2, on_error=errors.append)
    assert len(errors) == 4 and all("no capture rights" in e for e in errors)
    assert stp["error"] and storm.storm_level == "UNKNOWN" and arp.error and dhcp.error
    for verdict in (stp["plain_verdict"], storm.plain_verdict, arp.plain_verdict, dhcp.plain_verdict):
        assert "could not run" in verdict


def test_background_watches_report_the_failure(no_capture):
    from modules.arp_watch import run_arp_watch_cycle
    from modules.dhcp_watch import run_dhcp_watch_cycle
    with pytest.raises(RuntimeError):
        run_arp_watch_cycle(duration=1)
    with pytest.raises(RuntimeError):
        run_dhcp_watch_cycle(known_dhcp_server="192.168.1.1", duration=1)


def test_failed_captures_are_no_passed_checks_in_the_grade():
    from modules.network_benchmark import grade
    result = grade(risk_assessments=[SimpleNamespace(severity="INFO", insufficient_data=False)],
                   m2_result={"error": "capture failed", "bpdus": []},
                   m3_result=SimpleNamespace(storm_level="UNKNOWN", bcast_per_sec=0.0))
    names = {d.name for d in getattr(result, "dimensions", [])}
    assert not names & {"Spanning Tree (STP) Health", "Broadcast Storm Level"}
    assert result.overall_grade == "N/A"


# ── Broadcast storm ───────────────────────────────────────────────────────────

def _storm(monkeypatch, frames, own=(), rogue=None):
    from modules import storm_analyser as m
    clock = [0.0]

    class _Feed:
        exception = None

        def __init__(self, prn, **_k):
            self.prn = prn

        def start(self):
            for frame in frames:
                self.prn(frame)

        def stop(self):
            pass

    monkeypatch.setattr(m, "SCAPY_AVAILABLE", True)
    monkeypatch.setattr(m, "AsyncSniffer", _Feed, raising=False)
    monkeypatch.setattr(m, "_own_macs", lambda: set(own))
    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(m.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    return m.scan(duration=10, known_rogue_macs=rogue)


def _bcast(src: str) -> bytes:
    return b"\xff" * 6 + bytes.fromhex(src.replace(":", "")) + b"\x08\x06" + bytes(46)


def test_quiet_network_is_not_sabotage(monkeypatch):
    """Somebody is always in the top five, and "high risk" can be the brand alone."""
    result = _storm(monkeypatch, [_bcast(NODE)] * 30, rogue=[NODE])
    assert result.storm_level == "CLEAN"
    assert result.rogue_matches == []
    assert "sabotage" not in result.plain_verdict.lower()


def test_this_pcs_own_scan_is_not_a_storm(monkeypatch):
    result = _storm(monkeypatch, [_bcast(SWITCH)] * 2000 + [_bcast(NODE)] * 50, own=[SWITCH])
    assert result.storm_level == "WARNING"
    assert "this PC itself" in result.plain_verdict


def test_a_real_storm_is_still_a_storm(monkeypatch):
    result = _storm(monkeypatch, [_bcast(NODE)] * 2000, own=[SWITCH], rogue=[NODE])
    assert result.storm_level == "STORM"
    assert result.rogue_matches == [NODE]


# ── ARP ───────────────────────────────────────────────────────────────────────

def test_arp_baseline_reads_the_linux_table(monkeypatch):
    from modules import arp_monitor as m
    from modules import utils_net as net
    monkeypatch.setattr(net.platform, "system", lambda: "Linux")
    monkeypatch.setattr(net.subprocess, "check_output", lambda *_a, **_k: (
        "Address      HWtype  HWaddress           Flags Mask  Iface\n"
        f"192.168.1.1  ether   {ROUTER}   C                 eth0\n"))
    assert m._build_baseline() == {"192.168.1.1": ROUTER}


def _clone(ip_a: str, ip_b: str):
    from modules.arp_monitor import SpoofEvent
    return SpoofEvent(event_type="MAC_CLONE", attacker_mac=NODE, attacker_ip=ip_a,
                      victim_ip=ip_b, original_mac=NODE)


def _history(owners: dict):
    """TriageContext from {ip: {macs}}; NODE is a known device."""
    from modules.arp_identity_triage import DeviceFacts, TriageContext
    return TriageContext(
        device_facts=lambda mac: DeviceFacts(known=True, name="Printer") if mac == NODE else None,
        ip_mac_count=lambda ip: len(owners.get(ip, ())),
        ips_of=lambda mac: frozenset(ip for ip, macs in owners.items() if mac in macs))


@pytest.mark.parametrize("ips, owners, severity", [
    (("192.168.1.50", "169.254.9.9"), {}, "INFO"),                                     # starting up
    (("192.168.1.50", "192.168.1.40"), {"192.168.1.40": {NODE}}, "INFO"),              # new lease
    (("192.168.1.50", "192.168.1.40"), {"192.168.1.50": {SWITCH}}, "WARNING"),         # somebody else's
    (("192.168.1.50", "192.168.1.40"), {"192.168.1.40": {NODE, SWITCH}}, "WARNING"),
])
def test_one_device_with_two_addresses(ips, owners, severity):
    from modules.arp_identity_triage import assess
    assert assess(_clone(*ips), _history(owners)).severity == severity


# ── Rogue DHCP ────────────────────────────────────────────────────────────────

def _offer(server: str, gateway: str, source: str = "", dns=("192.168.1.1",)):
    scapy = pytest.importorskip("scapy.all")
    return scapy.Ether(bytes(
        scapy.Ether(src=ROUTER) / scapy.IP(src=source or server, dst="255.255.255.255")
        / scapy.UDP(sport=67, dport=68) / scapy.BOOTP(op=2, yiaddr="192.168.1.77")
        / scapy.DHCP(options=[("message-type", "offer"), ("server_id", server), ("router", gateway),
                              ("name_server", *dns), ("lease_time", 3600), "end"])))


def _dhcp(offers, server="192.168.1.1", gateway="192.168.1.1"):
    from modules.dhcp_detector import DHCPDetector
    seen: list = []
    detector = DHCPDetector(seen.append, lambda _m: None, known_server_ip=server, known_gateway=gateway)
    for offer in offers:
        detector._handle(offer)
    return seen


def test_another_server_with_another_gateway_is_rogue_once():
    seen = _dhcp([_offer("192.168.1.1", "192.168.1.1")] + [_offer("192.168.1.66", "192.168.1.66")] * 3)
    assert [(o.server_ip, o.is_rogue) for o in seen] == [("192.168.1.1", False), ("192.168.1.66", True)]


def test_a_second_server_with_the_same_gateway_is_mentioned_not_rogue():
    seen = _dhcp([_offer("192.168.1.2", "192.168.1.1")])
    assert not seen[0].is_rogue and seen[0].is_extra
    assert "on purpose" in seen[0].verdict


def test_offer_through_a_relay_belongs_to_the_server_it_names():
    seen = _dhcp([_offer("10.0.0.5", "192.168.1.1", source="192.168.1.254")], server="10.0.0.5")
    assert seen[0].server_ip == "10.0.0.5" and not seen[0].is_rogue and not seen[0].is_extra


def test_all_dns_servers_of_an_offer_are_kept():
    seen = _dhcp([_offer("192.168.1.1", "192.168.1.1", dns=("192.168.1.2", "9.9.9.9"))])
    assert seen[0].dns_servers == ["192.168.1.2", "9.9.9.9"]


def test_the_background_watch_knows_which_server_is_expected(monkeypatch):
    """It passed none, so no offer could ever be rogue and the alert could never fire."""
    from modules import dhcp_watch as watch
    from modules.dhcp_detector import DHCPScanResult
    asked = {}
    monkeypatch.setattr("modules.utils_net.get_network_info", lambda: {"gateway": "192.168.1.1"})
    monkeypatch.setattr("modules.utils_net.get_dhcp_info",
                        lambda: {"dhcp_enabled": True, "dhcp_server": "192.168.1.2"})
    monkeypatch.setattr(watch.dhcp_detector, "scan", lambda **k: asked.update(k) or DHCPScanResult())
    watch.run_dhcp_watch_cycle()
    assert (asked["known_dhcp_server"], asked["known_gateway"]) == ("192.168.1.2", "192.168.1.1")


# ── Exposed to Internet ───────────────────────────────────────────────────────

class _Router(BaseHTTPRequestHandler):
    """A UPnP router. ``server.igd`` = {service, external, entries, broken}."""

    def log_message(self, *_a):
        pass

    def _send(self, code: int, body: str):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        igd = self.server.igd
        self._send(200, '<root xmlns="urn:schemas-upnp-org:device-1-0"><device><serviceList><service>'
                        f'<serviceType>{igd["service"]}</serviceType><controlURL>/ctl</controlURL>'
                        '</service></serviceList></device></root>')

    def do_POST(self):
        igd = self.server.igd
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if igd["service"] not in self.headers["SOAPAction"] or igd.get("broken"):
            return self._send(500, "<errorCode>401</errorCode>")
        if "GetExternalIPAddress" in body:
            return self._send(200, f"<r><NewExternalIPAddress>{igd['external']}</NewExternalIPAddress></r>")
        index = int(body.split("<NewPortMappingIndex>")[1].split("<")[0])
        if index >= len(igd["entries"]):
            return self._send(500, "<errorCode>713</errorCode>")
        ext, ip, internal, proto = igd["entries"][index]
        return self._send(200, f"<r><NewExternalPort>{ext}</NewExternalPort><NewInternalClient>{ip}"
                               f"</NewInternalClient><NewInternalPort>{internal}</NewInternalPort>"
                               f"<NewProtocol>{proto}</NewProtocol><NewEnabled>1</NewEnabled></r>")


IP1 = "urn:schemas-upnp-org:service:WANIPConnection:1"
PPP = "urn:schemas-upnp-org:service:WANPPPConnection:1"


@pytest.fixture
def exposure(monkeypatch):
    from modules import internet_exposure as m
    server = HTTPServer(("127.0.0.1", 0), _Router)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(m, "_get_wan_ip", lambda: ("84.20.1.2", False))
    monkeypatch.setattr(m, "_ssdp_discover", lambda timeout=3.0: [f"{base}/a.xml", f"{base}/b.xml"])

    def run(**igd):
        server.igd = {"service": IP1, "external": "84.20.1.2", "entries": [], **igd}
        return m.check_exposure()
    yield run
    server.shutdown()
    server.server_close()


def test_pppoe_router_mappings_are_read(exposure):
    """The list was asked for as WANIPConnection whatever the router had."""
    result = exposure(service=PPP, entries=[(8443, "192.168.1.20", 443, "TCP")])
    assert result.exposed == {"192.168.1.20": [8443]}


def test_one_router_under_two_names_is_counted_once(exposure):
    result = exposure(entries=[(3389, "192.168.1.20", 3389, "TCP")])
    assert result.total_exposed_ports == 1


def test_ssh_behind_another_outside_port_is_high_risk(exposure):
    assert exposure(entries=[(2222, "192.168.1.20", 22, "TCP")]).risk == "HIGH"
    assert exposure(entries=[(40000, "192.168.1.20", 40000, "UDP")]).risk == "MEDIUM"


@pytest.mark.parametrize("router_ip, shared", [
    ("100.72.3.4", True), ("192.168.0.12", True), ("84.20.1.2", False)])
def test_cgnat_is_read_from_the_router(exposure, router_ip, shared):
    """The public-IP service sees the provider's address, so it could never show CGNAT."""
    result = exposure(external=router_ip, entries=[(22, "192.168.1.20", 22, "TCP")])
    assert result.cgnat is shared
    assert result.risk == ("LOW" if shared else "HIGH")


def test_a_list_that_could_not_be_read_is_not_an_empty_list(exposure):
    result = exposure(broken=True)
    assert result.not_testable and "Could not test" in result.plain_verdict


def test_no_upnp_does_not_promise_that_nothing_is_forwarded(monkeypatch):
    from modules import internet_exposure as m
    monkeypatch.setattr(m, "_get_wan_ip", lambda: ("84.20.1.2", False))
    monkeypatch.setattr(m, "_ssdp_discover", lambda timeout=3.0: [])
    verdict = m.check_exposure().plain_verdict
    assert "by hand" in verdict and "No LAN services" not in verdict


def _weekly(monkeypatch, *results):
    """Run the weekly check once per result on one store and return the reports."""
    from modules import exposure_watch as watch
    rows: list = []

    class _Store:
        def list_snapshots(self, *_a, **_k):
            return list(reversed(rows))

        def store_snapshot(self, ts=0, label="", data_json="", **_k):
            rows.append({"id": len(rows) + 1, "ts": ts, "label": label, "data_json": data_json})
            return len(rows)
    store = _Store()
    reports = []
    for result in results:
        monkeypatch.setattr(watch.internet_exposure, "check_exposure", lambda r=result: r)
        reports.append(watch.run_weekly_exposure_check(store))
    return reports


def test_first_port_ever_opened_on_a_device_is_reported(monkeypatch):
    from modules.internet_exposure import ExposureResult
    reports = _weekly(monkeypatch, ExposureResult(wan_ip="84.20.1.2"),
                      ExposureResult(wan_ip="84.20.1.2", exposed={"192.168.1.20": [3389]}))
    assert reports[1].new_exposed == [("192.168.1.20", 3389)]


def test_a_week_without_internet_makes_no_port_new(monkeypatch):
    from modules.internet_exposure import ExposureResult
    opened = ExposureResult(wan_ip="84.20.1.2", exposed={"192.168.1.20": [3389]})
    reports = _weekly(monkeypatch, opened, ExposureResult(not_testable=True), opened)
    assert reports[2].new_exposed == []


# ── Windows Shares (SMB) ──────────────────────────────────────────────────────

@pytest.fixture
def smb_host(monkeypatch):
    """A host that, like Windows and Samba, answers only a complete SMB2 message."""
    from modules import smb_enumerator as m
    server = socket.create_server(("127.0.0.1", 0))
    asked: list = []

    def serve():
        conn, _ = server.accept()
        with conn:
            conn.settimeout(1.0)
            try:
                size = struct.unpack(">I", conn.recv(4))[0]
                message = b""
                while len(message) < size:
                    message += conn.recv(size - len(message))
            except OSError:
                return
            asked.append(message)
            reply = bytearray(64 + 64)
            reply[:4] = b"\xfeSMB"
            struct.pack_into("<HHH", reply, 64, 65, 1, 0x0302)
            conn.sendall(struct.pack(">I", len(reply)) + bytes(reply))
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(m, "_SMB_PORT", server.getsockname()[1])
    monkeypatch.setattr(m, "_netbios_name_query", lambda *_a, **_k: m.NetBIOSInfo())
    monkeypatch.setattr(m.platform, "system", lambda: "Linux")
    yield asked
    server.close()


def test_smb_version_is_read_and_is_no_anonymous_login(smb_host):
    """The request claimed 40 bytes more than it sent, so every host waited for the rest;
    and an answer would have been reported as "Anonymous SMB session allowed"."""
    from modules.smb_enumerator import enumerate_smb
    result = enumerate_smb("127.0.0.1")
    assert len(smb_host) == 1
    assert result.os_version == "SMB 3.0.2"
    assert not result.not_testable
    assert not result.anonymous_login and result.risk_flags == []


# ── Cloud Metadata ────────────────────────────────────────────────────────────

def _imds(monkeypatch, get, put=None):
    from modules import cloud_metadata as m
    monkeypatch.setattr(m, "_http_get", lambda url, headers=None, timeout=1.0: get(url, headers or {}))
    monkeypatch.setattr(m, "_http_put", lambda *_a, **_k: put)
    return m


TOKEN = "AQAEAKxyz0123456789abcdefghijklmnopqrstuvwxyzABCDEFGH=="


def test_imdsv2_optional_is_not_enforced(monkeypatch):
    m = _imds(monkeypatch, lambda url, h: "i-0abc" if "instance-id" in url else None, TOKEN)
    result = m.check_local_imds()
    assert result.imdsv2_enforced is False and result.risk_level == "HIGH"


def test_imdsv2_required_is_enforced(monkeypatch):
    m = _imds(monkeypatch, lambda url, h: "i-0abc" if h and "instance-id" in url else None, TOKEN)
    result = m.check_local_imds()
    assert result.imdsv2_enforced is True and result.risk_level == "INFO"


def test_a_login_page_on_the_metadata_address_is_no_cloud(monkeypatch):
    page = "<html><body>Please sign in to the guest network</body></html>"
    m = _imds(monkeypatch, lambda url, h: page, page)
    assert m.check_local_imds().provider is None


def test_metadata_answer_names_one_device_not_all(monkeypatch):
    m = _imds(monkeypatch, lambda url, h: None)
    monkeypatch.setattr(m, "_tcp_connect", lambda *_a, **_k: True)
    monkeypatch.setattr(m, "get_arp_snapshot", lambda: {"169.254.169.254": NODE})
    devices = [SimpleNamespace(ip="192.168.1.1", mac=ROUTER, hostname=""),
               SimpleNamespace(ip="192.168.1.9", mac=NODE.upper(), hostname="")]
    assert [r.exposed for r in m.check_network_imds_exposure(devices)] == [False, True]


def test_a_cloud_vms_own_metadata_blames_no_device(monkeypatch):
    m = _imds(monkeypatch, lambda url, h: "i-0abc", None)
    monkeypatch.setattr(m, "_tcp_connect", lambda *_a, **_k: True)
    devices = [SimpleNamespace(ip="10.0.0.1", mac=ROUTER, hostname="")]
    assert not m.check_network_imds_exposure(devices)[0].exposed


# ── Private Endpoint Check ────────────────────────────────────────────────────

def _endpoint(monkeypatch, host, ips, open_ips=None, verify_code=None, port=443):
    import ssl

    from modules import private_endpoint_checker as m
    monkeypatch.setattr(m, "_get_system_dns_server", lambda: "")
    monkeypatch.setattr(m, "_resolve", lambda _h: (ips, 1.0))
    monkeypatch.setattr(m, "_tcp_probe", lambda ip, _p, timeout=4.0: (ip in (open_ips or ips), 1.0))
    monkeypatch.setattr(m.socket, "create_connection", lambda *_a, **_k: SimpleNamespace(close=lambda: None))

    def refuse(self, *_a, **_k):
        err = ssl.SSLCertVerificationError(1, "certificate verify failed")
        err.verify_code, err.verify_message = verify_code, "x"
        raise err
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", refuse)
    return m.check_endpoint(m.EndpointSpec(host, port))


@pytest.mark.parametrize("code, word, status", [
    (10, "EXPIRED", "FAIL"), (62, "another name", "FAIL"), (20, "own certificates", "WARN"),
    (18, "self-signed", "WARN")])
def test_certificate_problems_in_plain_words(monkeypatch, code, word, status):
    result = _endpoint(monkeypatch, "db.corp.local", ["10.0.0.5"], verify_code=code)
    assert word in result.plain_verdict and "verify failed" not in result.plain_verdict
    assert result.status == status


def test_verdict_names_the_problem_before_the_platform_hint(monkeypatch):
    result = _endpoint(monkeypatch, "app.azurewebsites.net", ["20.50.1.1"], port=80)
    assert "DNS LEAK" in result.plain_verdict


def test_second_address_counts_when_the_first_is_unreachable(monkeypatch):
    result = _endpoint(monkeypatch, "db.corp.local", ["fd00::5", "10.0.0.5"], open_ips=["10.0.0.5"], port=22)
    assert result.tcp_open and result.status == "PASS"


# ── Device Risk Score ─────────────────────────────────────────────────────────

def test_every_high_risk_port_is_scored():
    """Port Scan warned about Docker, Redis and databases; the score knew none of them."""
    from modules.port_scanner import HIGH_RISK_PORTS
    from modules.risk_scorer import _PORT_SCORES, _port_remediation
    from modules.syn_scanner import HIGH_RISK_PORTS as syn_list
    assert syn_list is HIGH_RISK_PORTS
    assert HIGH_RISK_PORTS <= set(_PORT_SCORES)
    assert all("Review whether" not in _port_remediation(p) for p in HIGH_RISK_PORTS)


def test_scanned_ports_reach_the_score():
    from modules.risk_scorer import score_devices
    result = score_devices([{"ip": "192.168.1.9"}], scanned_ports={"192.168.1.9": [23, 80]})[0]
    assert [f.title for f in result.findings] == ["Port 23 open (Telnet)"]


def test_primary_finding_is_the_largest_one():
    from modules.risk_scorer import score_device
    result = score_device("192.168.1.9", open_ports=[21, 23, 7547, 8888])
    assert "7547" in result.findings[0].title and "CWMP" in result.top_remediation


def test_unknown_vendor_is_no_finding():
    from modules.risk_scorer import score_devices
    [result] = score_devices([{"ip": "192.168.1.9", "vendor": "Acme", "risk_level": "UNKNOWN"}])
    assert result.total_score == 0 and result.findings == []


# ── Pages ─────────────────────────────────────────────────────────────────────

def test_risk_page_scores_what_the_port_scan_found():
    """Device discovery never fills open_ports, so no open port ever counted."""
    from unittest.mock import MagicMock

    from ui.scan_wiring import ScanResultMixin
    from ui.tabs_helpers import _table
    from ui.tabs_recon import _ReconTabsMixin

    host = type("_Host", (_ReconTabsMixin,), {})()
    host._m1_result = {"devices": [{"ip": "192.168.1.9"}, {"ip": "192.168.1.10"}]}
    host._port_data_cache, host._port_scanned_hosts = {}, set()
    host._port_scan_not_testable_hosts = {"192.168.1.9"}
    host._risk_status = host._risk_stack = host._nav_set_scan_state = MagicMock()
    host._recon_risk_table = _table(["IP", "Type", "Score", "Severity", "Primary", "Fix"])
    ScanResultMixin._remember_open_ports(
        host, SimpleNamespace(host="192.168.1.9", ports=[23]),
        [{"port": "23", "protocol": "tcp", "state": "open"}])
    host._run_risk_scorer()
    cell = host._recon_risk_table.item
    assert (cell(0, 0).text(), cell(0, 2).text()) == ("192.168.1.9", "25")
    assert "not been scanned" in cell(1, 4).text()


_SAVED = ("security/port_scan_done", "security/cred_scan_done",
          "security/port_findings", "security/cred_findings")


@pytest.fixture
def overview(monkeypatch):
    """Factory for Security Overview pages that share one set of saved settings."""
    from PyQt6.QtCore import QSettings
    qs = QSettings("NetSentinel", "NetSentinel")
    saved = {k: qs.value(k) for k in _SAVED if qs.contains(k)}
    for key in _SAVED:
        qs.remove(key)
    monkeypatch.setattr("ui.pages.security_overview_page._THREAT_OK", False)
    from ui.pages.security_overview_page import SecurityOverviewPage
    pages: list = []

    def make():
        pages.append(SecurityOverviewPage(store=None))
        return pages[-1]
    yield make
    for page in pages:
        page._refresh_timer.stop()
        page.deleteLater()
    for key in _SAVED:
        qs.remove(key)
        if key in saved:
            qs.setValue(key, saved[key])


def _scan(host: str, *ports: int):
    return SimpleNamespace(host=host, scan_type="tcp", error="", not_testable=False,
                           open_ports=[SimpleNamespace(port=p, service="x") for p in ports])


def test_findings_survive_a_restart(overview):
    """Only "scan done" was saved: after a restart open Telnet became 0 findings, grade A."""
    overview().on_port_scan_result(_scan("192.168.1.9", 23))
    after = overview()
    assert [f["port"] for f in after._port_findings] == [23]
    assert after._tile_ports._val_lbl.text() == "1"


def test_scan_mark_of_an_older_version_is_no_clean_scan(overview):
    from PyQt6.QtCore import QSettings
    QSettings("NetSentinel", "NetSentinel").setValue("security/port_scan_done", True)
    page = overview()
    assert page._grade_ring._grade == "–" and page._tile_ports._val_lbl.text() == "—"


def test_an_open_finding_rules_out_an_a(overview):
    page = overview()
    page.on_port_scan_result(_scan("192.168.1.9", 23))
    assert page._grade_ring._grade == "B"
    page.on_port_scan_result(_scan("192.168.1.9", 443))
    assert page._grade_ring._grade == "A"


def test_login_findings_are_kept_per_device(overview):
    page = overview()
    page.on_cred_result(SimpleNamespace(host="192.168.1.9", risk_flags=["sudo without password"]))
    page.on_cred_result(SimpleNamespace(host="192.168.1.10", risk_flags=[]))
    assert page._cred_flags == ["sudo without password"]


def test_rogue_bridge_gets_the_rogue_advice(monkeypatch):
    """The cell reads "⚠ YES", which was compared with "YES"."""
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QMenu, QTableWidgetItem

    from ui.tabs_helpers import _table
    import ui.tabs_scan as tabs
    mixin = next(c for c in vars(tabs).values()
                 if isinstance(c, type) and "_m2_context_menu" in vars(c))
    from PyQt6.QtWidgets import QWidget
    host = type("_Host", (mixin, QWidget), {})()
    host._m2_table = _table(list("abcdefgh"))
    host._m2_table.insertRow(0)
    host._m2_table.setItem(0, 0, QTableWidgetItem(NODE))
    host._m2_table.setItem(0, 7, QTableWidgetItem("⚠ YES"))
    monkeypatch.setattr(host._m2_table, "rowAt", lambda _y: 0)
    monkeypatch.setattr(QMenu, "exec", lambda self, *_a: self.actions()[0])
    shown: list = []
    host._show_how_to_fix = lambda mac, text: shown.append(text)
    host._m2_context_menu(QPoint(1, 1))
    assert "A rogue STP Root Bridge was detected" in shown[0]


def test_login_test_offers_no_password_it_cannot_use(monkeypatch):
    from modules import credentialed_scan_helpers as m
    monkeypatch.setattr(m, "PARAMIKO_AVAILABLE", False)
    monkeypatch.setattr(m.shutil, "which", lambda name: "/usr/bin/ssh" if name == "ssh" else None)
    assert not m.password_login_available()
    monkeypatch.setattr(m.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert m.password_login_available()


def test_a_capture_that_never_ran_leaves_no_result_on_the_page():
    """Kept as a result, it counted as a passed check in the verdict and the Network Grade."""
    from unittest.mock import MagicMock

    from ui.scan_enrichment import ScanEnrichmentMixin
    host = MagicMock()
    ScanEnrichmentMixin._on_m2_result(host, {"error": "x", "plain_verdict": "could not run"})
    assert host._m2_result is None
    assert host._m2_status.setText.call_args[0][0].startswith("⚠")
    storm = {"storm_level": "UNKNOWN", "plain_verdict": "could not run"}
    ScanEnrichmentMixin._on_m3_result(host, storm)
    assert host._m3_result is None
    assert "could not run" in host._m3_status.setText.call_args[0][0]


# ── The one line on the page (session 27) ─────────────────────────────────────
# Turning each branch around changed no test: the frames were judged, the line was not read.

def _feed(monkeypatch, module, frames):
    """The capture hands over `frames`; seconds pass at once."""
    class _Feed:
        exception = None

        def __init__(self, prn=None, **_k):
            self.prn = prn

        def start(self):
            for frame in frames:
                self.prn(frame)

        def stop(self):
            pass

    monkeypatch.setattr(module, "SCAPY_AVAILABLE", True)
    monkeypatch.setattr(module, "AsyncSniffer", _Feed, raising=False)
    monkeypatch.setattr("time.sleep", lambda _s: None)


@pytest.mark.parametrize("offers, starts, contains", [
    ([("192.168.1.1", "192.168.1.1")], "✅ Single DHCP server 192.168.1.1", "Gateway: 192.168.1.1"),
    ([("192.168.1.1", "192.168.1.1"), ("192.168.1.66", "192.168.1.66")],
     "🔴 CRITICAL: 1 rogue DHCP server(s)", "192.168.1.66"),
    ([("192.168.1.1", "192.168.1.1"), ("192.168.1.2", "192.168.1.1")], "🟡 SECOND DHCP SERVER: 192.168.1.2", "on purpose"),
    ([("192.168.1.2", "192.168.1.1")], "🟡 SECOND DHCP SERVER: 192.168.1.2", "on purpose"),
    ([], "No DHCP server answered", "run the check again"),
])
def test_the_dhcp_line_says_what_was_found(monkeypatch, offers, starts, contains):
    from modules import dhcp_detector as m
    _feed(monkeypatch, m, [_offer(server, gateway) for server, gateway in offers])
    monkeypatch.setattr(m, "sendp", lambda *_a, **_k: None, raising=False)
    result = m.scan(known_dhcp_server="192.168.1.1", known_gateway="192.168.1.1", duration=1)
    assert result.plain_verdict.startswith(starts) and contains in result.plain_verdict
    assert result.error == ""


@pytest.mark.parametrize("roots, gateway, rogue, line", [
    ([ROUTER] * 3, ROUTER, 0, "one Root Bridge — no conflict. It is your router."),
    ([SWITCH] * 3, ROUTER, 0, f"It is {SWITCH}, not your router: normal"),
    ([SWITCH] * 3, "", 0, f"no conflict. It is {SWITCH}."),
    ([ROUTER, NODE] * 2, ROUTER, 1, f"TWO ROOT BRIDGES: {NODE}"),
    ([], ROUTER, 0, "No STP/BPDU frames detected"),
])
def test_the_stp_line_says_what_was_found(monkeypatch, roots, gateway, rogue, line):
    from modules import stp_detector as m
    _feed(monkeypatch, m, [_bpdu(root) for root in roots])
    result = m.scan(gateway, lambda _b: None, lambda _e: None, duration=1)
    assert line in result["plain_verdict"]
    assert (result["rogue_count"], result["total_bpdus"]) == (rogue, len(roots))


@pytest.mark.parametrize("kind, expected, absent", [
    ("GATEWAY_HIJACK", "GATEWAY HIJACK: ", "ARP SPOOF"),
    ("IP_TAKEOVER", "ARP SPOOF: ", "GATEWAY HIJACK"),
    ("DUAL_CLAIM", "first.", "ARP SPOOF"),
])
def test_the_arp_text_belongs_to_its_kind_of_attack(kind, expected, absent):
    from modules.arp_identity_triage import _name_the_right_one
    owner = {ROUTER: "192.168.1.1"}
    event = SimpleNamespace(event_type=kind, attacker_mac=ROUTER, original_mac=NODE,
                            victim_ip="192.168.1.1", verdict="old text")
    ctx = SimpleNamespace(current_ip=lambda mac: owner.get(mac, ""), device_facts=lambda mac: None,
                          vendor_of=lambda mac: "")
    _name_the_right_one(event, ctx)
    assert event.attacker_mac == NODE and event.original_mac == ROUTER
    assert expected in event.verdict and absent not in event.verdict


@pytest.mark.parametrize("sides, expected", [
    ((True, None), True), ((None, True), True), ((False, None), False), ((None, None), False),
    ((False, False), False), ((True, False), True),
])
def test_or_needs_one_side_that_is_known_and_true(sides, expected):
    """No data is neither true nor false, so it must not make an OR come true."""
    from modules import trigger_expression as t
    from types import SimpleNamespace as NS
    store = NS(query_rtt_history=lambda host, hours=1.0: [] if host == "none" else [
        NS(ts=1, rtt_ms=200.0 if host == "slow" else 5.0)])
    host = {True: "slow", False: "fast", None: "none"}
    text = " OR ".join(f'rtt["{host[s]}"] > 100' for s in sides)
    assert t.evaluate(t.TriggerRule(id="1", name="x", expression=text), store)[0] is expected


@pytest.mark.parametrize("other, same", [
    ("a2:b1:c2:d3:e4:12", True), ("a0:b1:c2:d3:e4:99", True),    # its bridge address
    (NODE, False), ("f0:b1:c2:d3:e4:12", False), ("a0:b1:c2:d3:e5:12", False), ("a0:b1", False), ("", False),
])
def test_only_the_routers_own_addresses_count_as_the_router(other, same):
    from modules.stp_detector import _same_device_mac
    assert _same_device_mac("a0:b1:c2:d3:e4:11", other) is same


def test_loss_without_a_period_looks_at_the_last_hour():
    from modules import trigger_expression as t
    asked: list = []
    store = SimpleNamespace(query_rtt_history=lambda host, hours=1.0: asked.append(hours) or [])
    for text, hours in (('loss%["a"] > 5', 1.0), ('avg(loss%["a"], 24h) > 5', 24.0)):
        asked.clear()
        t.evaluate(t.TriggerRule(id="1", name="x", expression=text), store)
        assert set(asked) == {hours}
