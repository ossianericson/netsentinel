"""Golden cases for Security Audit I (trust work, phase A6): known input, known answer.

Port scans, OS Detection, TLS & Exposure and the Login Test. Each case reproduces a wrong
answer v2.8.0 gave.
"""
from __future__ import annotations

import datetime as dt
import socket
import ssl
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography import x509
from cryptography.x509.oid import NameOID

from modules import credentialed_scan as cs
from modules import credentialed_scan_helpers as csh
from modules import os_fingerprint as osf
from modules import port_scanner, syn_scanner
from modules.tls_checker import CertInfo, check_cert, is_local_self_signed, read_certificate
from tests._frames import RST_ACK, SYN_ACK, network_says
from tests.test_tls_checker import make_der

UTC = dt.timezone.utc


# ── TCP and UDP port states ───────────────────────────────────────────────────

def _syn(replies: dict, ports=(22, 80, 443)):
    """replies: {port: TCP flags or "icmp"}; ports without one stay silent."""
    said = {"SA": SYN_ACK, "RA": RST_ACK, "R": 0x04, "icmp": (3, 13)}
    with patch.object(syn_scanner, "ask", network_says({port: said[r] for port, r in replies.items()})), \
            patch.object(syn_scanner, "_grab_banners"):
        return syn_scanner.syn_scan("192.168.1.9", ports=list(ports), timeout=0.1)


def test_a_closed_tcp_port_is_not_open():
    """A closed port answers RST+ACK. ``flags & 0x12`` matched its ACK bit, so every closed
    port was reported open."""
    r = _syn({22: "SA", 80: "RA", 443: "R"})
    assert [p.port for p in r.open_ports] == [22]
    assert (r.closed, r.filtered) == (2, 0)


def test_a_port_a_firewall_refuses_is_filtered_and_counted():
    r = _syn({22: "RA", 80: "icmp"})
    assert (r.open_ports, r.closed, r.filtered) == ([], 1, 2)
    assert not r.not_testable


@pytest.mark.parametrize("flags,state", [(0x12, "open"), (0x52, "open"), (0x14, "closed"),
                                         (0x04, "closed"), (0x10, "filtered")])
def test_tcp_state(flags, state):
    assert syn_scanner.tcp_state(flags) == state


def test_udp_refused_by_a_firewall_is_not_closed():
    with patch.object(syn_scanner, "ask", network_says({53: (3, 3), 123: (3, 13)})):
        r = syn_scanner.udp_scan("192.168.1.9", ports=[53, 123, 161], timeout=0.1)
    assert (r.closed, r.filtered, [p.port for p in r.open_ports]) == (1, 1, [161])


def _connect_scan(monkeypatch, answers: dict):
    def connect(address, timeout=None):
        raise answers.get(address[1], TimeoutError())
    monkeypatch.setattr(port_scanner.socket, "create_connection", connect)
    return port_scanner.scan("192.168.1.9", ports=[22, 80])


def test_a_device_that_does_not_answer_is_not_no_open_ports(monkeypatch):
    r = _connect_scan(monkeypatch, {})
    assert r.not_testable and r.plain_verdict.startswith("⚠ Could not test")


def test_a_device_that_refuses_really_has_no_open_ports(monkeypatch):
    r = _connect_scan(monkeypatch, {22: ConnectionRefusedError(), 80: ConnectionRefusedError()})
    assert not r.not_testable and r.closed == 2
    assert r.plain_verdict.startswith("No open ports found")


@pytest.mark.parametrize("port,greeting,version", [
    (22, b"SSH-2.0-dropbear_2020.81\r\n", "dropbear 2020.81"),            # was "OpenSSH dropbear…"
    (22, b"SSH-2.0-OpenSSH_8.9p1 Ubuntu-3\r\n", "OpenSSH 8.9p1"),
    (25, b"220 mail.x.com ESMTP Postfix (Ubuntu)\r\n", "Postfix"),        # was the whole line
    (21, b"220 vsftpd 3.0.5\r\n", "vsftpd 3.0.5"),
])
def test_service_version(port, greeting, version):
    sock = SimpleNamespace(settimeout=lambda _t: None, recv=lambda _n: greeting)
    assert port_scanner.probe_service(sock, port, "x", 0.5)[1] == version


# ── Security Overview and Network Doc keep what a scan did not cover ──────────

@pytest.fixture
def overview():
    pytest.importorskip("PyQt6")
    from ui.pages.security_overview_page import SecurityOverviewPage
    page = SecurityOverviewPage(store=None)
    yield page
    page.deleteLater()


def _tcp_result(*ports, **kw):
    rows = [syn_scanner.SYNPortResult(p, "open", "tcp", "x") for p in ports]
    return syn_scanner.SYNScanResult(host="192.168.1.9", open_ports=rows, **kw)


def test_a_udp_scan_does_not_clear_the_tcp_findings(overview):
    overview.on_port_scan_result(_tcp_result(23, ports=[23]))
    overview.on_port_scan_result(syn_scanner.SYNScanResult(host="192.168.1.9", scan_type="udp"))
    overview.on_port_scan_result(_tcp_result(not_testable=True))
    assert [f["port"] for f in overview._port_findings] == [23]
    overview.on_port_scan_result(_tcp_result(ports=[23]))
    assert overview._port_findings == []


def test_network_doc_forgets_a_port_that_closed_and_keeps_one_not_rescanned():
    pytest.importorskip("PyQt6")
    from ui.scan_wiring import ScanResultMixin
    host = SimpleNamespace(_port_data_cache={}, _port_scanned_hosts=set(),
                           _port_scan_not_testable_hosts=set())
    def remember(result):
        ScanResultMixin._remember_open_ports(
            host, result, [{"port": str(p.port), "state": "open"} for p in result.open_ports])
        return [r["port"] for r in host._port_data_cache.get("192.168.1.9", [])]
    assert remember(_tcp_result(22, 8123, ports=[22, 80, 8123])) == ["22", "8123"]
    assert remember(_tcp_result(80, ports=[22, 80])) == ["80", "8123"]
    assert remember(_tcp_result(not_testable=True)) == ["80", "8123"]


# ── OS Detection ──────────────────────────────────────────────────────────────

def _os(monkeypatch, ttl, window=0, opts=(), banner=""):
    monkeypatch.setattr(osf, "_ping_ttl", lambda ip: ttl)
    monkeypatch.setattr(osf, "_grab_banner", lambda ip: banner)
    monkeypatch.setattr(osf, "_tcp_stack_fingerprint", lambda ip, ports=None: (
        {"window": window, "options_order": list(opts), "ttl_ip": ttl} if window else {}))
    g = osf.fingerprint_host("192.168.1.9")
    return g.os_family, g.confidence


def test_a_mac_or_iphone_is_not_linux_with_high_confidence(monkeypatch):
    family, confidence = _os(monkeypatch, 64, 65535, ["MSS", "NOP", "WScale", "Timestamp"])
    assert "macOS" in family and confidence == "Medium"


def test_a_modern_windows_is_not_windows_xp(monkeypatch):
    assert _os(monkeypatch, 128, 8192) == ("Windows", "Medium")


def test_ttl_alone_is_low_confidence(monkeypatch):
    assert _os(monkeypatch, 64) == ("Linux / macOS / Android", "Low")
    assert _os(monkeypatch, 255) == ("Network or embedded device", "Low")   # not "Cisco, High"
    assert _os(monkeypatch, 47)[0] == "Linux / macOS / Android"             # not "macOS (older)"


def test_a_banner_is_high_confidence_unless_the_stack_contradicts_it(monkeypatch):
    ubuntu = "SSH-2.0-OpenSSH_8.9p1 Ubuntu-3"
    assert _os(monkeypatch, 64, 65160, banner=ubuntu) == ("Linux", "High")
    assert _os(monkeypatch, 128, 65535, banner=ubuntu) == ("Linux", "Medium")


def test_os_detection_skips_a_closed_port():
    """The closed port 80 answered RST+ACK, was taken as the fingerprint, and 443 never tried."""
    said = network_says(lambda port: [SYN_ACK, 65160, 64, True, []] if port == 443 else RST_ACK)
    with patch.object(osf, "ask", said):
        assert osf._tcp_stack_fingerprint("192.168.1.9")["window"] == 65160


def test_os_detection_reads_the_first_open_port_and_asks_no_more_than_it_needs():
    """Ports that a scan found open come first. The probe carries the options whose order tells systems apart."""
    asked: list = []
    options = ["MSS", "SAckOK", "Timestamp", "NOP", "WScale"]
    said = network_says({8443: [SYN_ACK, 65160, 63, True, options], 22: [SYN_ACK, 8192, 128, False, []]}, asked)
    with patch.object(osf, "ask", said):
        found = osf._tcp_stack_fingerprint("192.168.1.9", ports=[8443, 9000])
    assert found == {"window": 65160, "options_order": options, "df_bit": True, "ttl_ip": 63, "probe_port": 8443}
    assert [args["ports"] for _op, args in asked] == ["80,443,8443,9000"] and asked[0][1]["os_probe"] is True
    asked.clear()
    with patch.object(osf, "ask", network_says({}, asked)):
        assert osf._tcp_stack_fingerprint("192.168.1.9", ports=[8443, 9000]) == {}
    assert len(asked) == 2
    asked.clear()
    with patch.object(osf, "ask", network_says({}, asked, wrong=PermissionError("no right"))):
        assert osf._tcp_stack_fingerprint("192.168.1.9") == {} and len(asked) == 1


# ── TLS & Exposure ────────────────────────────────────────────────────────────

@pytest.fixture
def tls_server(tmp_path):
    """A TLS server on this PC with a self-signed certificate, valid for 10 more days."""
    now = dt.datetime.now(UTC)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "router.lan")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=10, hours=1)).sign(key, hashes.SHA256()))
    pem = tmp_path / "s.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(pem)
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        try:
            conn, _ = listener.accept()
            ctx.wrap_socket(conn, server_side=True).close()
        except OSError:
            pass  # the fixture closed the listener

    threading.Thread(target=serve, daemon=True).start()
    yield listener.getsockname()[1]
    listener.close()


def test_a_real_certificate_is_read(tls_server):
    """Without verification Python's parsed certificate is always empty: every host ended as
    "presented no certificate to inspect"."""
    info = check_cert("127.0.0.1", tls_server)
    assert (info.error, info.not_testable) == ("", False)
    assert (info.subject, info.days_remaining, info.is_self_signed) == ("router.lan", 10, True)


def _read(der, now):
    info = CertInfo(host="x.com", port=443)
    read_certificate(info, der, now)
    return info


def test_expiry_is_counted_in_utc_to_the_minute():
    end = dt.datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
    der = make_der(end=end, start=end - dt.timedelta(days=90))
    stockholm = dt.timezone(dt.timedelta(hours=1))
    before = _read(der, dt.datetime(2026, 12, 22, 12, 59, tzinfo=stockholm))     # 11:59 UTC
    after = _read(der, dt.datetime(2026, 12, 22, 13, 1, tzinfo=stockholm))       # 12:01 UTC
    assert (before.is_expired, before.days_remaining) == (False, 0)
    assert after.is_expired
    assert before.not_after == "2026-12-22 12:00 UTC"


def test_a_certificate_that_is_not_valid_yet_says_so():
    now = dt.datetime.now(UTC)
    assert "not valid until" in _read(make_der(start=now + dt.timedelta(days=2)), now).verdict


def test_two_names_without_a_common_name_are_not_self_signed():
    info = _read(make_der("Acme", "Big CA", org_only=True), dt.datetime.now(UTC))
    assert (info.subject, info.issuer, info.is_self_signed) == ("Acme", "Big CA", False)


@pytest.mark.parametrize("host,local", [("192.168.1.1", True), ("nas.local", True), ("printer", True),
                                        ("8.8.8.8", False), ("example.com", False)])
def test_own_device_with_its_factory_certificate_is_no_finding(host, local):
    assert is_local_self_signed(host, True) is local
    assert not is_local_self_signed(host, False)


def test_no_alert_to_renew_a_routers_factory_certificate():
    from modules.alert_engine import AlertEngine
    from modules.alert_types import AlertRule
    engine = AlertEngine(rules=[AlertRule(rule_type="CERT_EXPIRED", name="x")])
    row = {"port": 443, "is_expired": True, "days_remaining": -5, "error": ""}
    assert engine.evaluate_cert_checks([{**row, "host": "192.168.1.1", "is_self_signed": True}]) == []
    assert len(engine.evaluate_cert_checks([{**row, "host": "shop.example.com",
                                             "is_self_signed": False}])) == 1


# ── Login Test ────────────────────────────────────────────────────────────────

@pytest.fixture
def ssh(monkeypatch):
    """The system ssh, scripted: ``ssh.answer`` maps a command to (exit code, stdout, stderr)."""
    state = SimpleNamespace(calls=[], answer=lambda cmd: (0, "", ""), tools={"ssh", "sshpass"})

    def run(argv, **_k):
        state.calls.append(argv)
        code, out, err = state.answer(argv[-1])
        return subprocess.CompletedProcess(argv, code, out, err)

    monkeypatch.setattr(cs, "PARAMIKO_AVAILABLE", False)
    monkeypatch.setattr("shutil.which", lambda name: name if name in state.tools else None)
    monkeypatch.setattr(csh.subprocess, "run", run)
    return state


def _login(**kw):
    return cs.credentialed_ssh_scan("192.168.1.9", username="ossian", **(kw or {"password": "wrong"}))


def test_a_wrong_password_is_tried_once_and_reported(ssh):
    """It was tried once per command, 17 times (enough to lock the account), and then read
    as a finished scan with 0 packages."""
    ssh.answer = lambda _c: (5, "", "")
    r = _login()
    assert len(ssh.calls) == 1
    assert r.error == "The device rejected this user name and password"


def test_a_rejected_key_is_an_error_too(ssh):
    ssh.answer = lambda _c: (255, "", "ossian@192.168.1.9: Permission denied (publickey).\n")
    r = _login(key_path="/k")
    assert len(ssh.calls) == 1 and "Permission denied" in r.error
    assert "IdentitiesOnly=yes" in ssh.calls[0]      # only the key that was entered


def test_a_device_that_is_off_is_not_tested(ssh):
    ssh.answer = lambda _c: (255, "", "ssh: connect to host 192.168.1.9 port 22: Connection timed out")
    r = _login()
    assert r.not_testable and not r.error and len(ssh.calls) == 1


def test_the_password_goes_through_the_environment_and_only_then(ssh, monkeypatch):
    """Every user of the PC can read a program's arguments."""
    seen: list = []
    run = csh.subprocess.run
    monkeypatch.setattr(csh.subprocess, "run", lambda argv, **k: seen.append((argv, k.get("env"))) or run(argv, **k))
    _login(password="s3cret-pw")
    argv, env = seen[0]
    assert argv[:2] == ["sshpass", "-e"] and env["SSHPASS"] == "s3cret-pw"
    assert "BatchMode=no" in argv and not any("s3cret-pw" in part for part in argv)
    seen.clear()
    _login(key_path="/k")
    argv, env = seen[0]
    assert argv[0] == "ssh" and "BatchMode=yes" in argv and not (env or {}).get("SSHPASS")


def test_a_password_without_a_tool_to_send_it_says_so(ssh):
    ssh.tools = {"ssh"}
    assert "Use a private key file" in _login().error
    assert ssh.calls == []


def test_paramiko_offers_only_the_key_that_was_entered(monkeypatch):
    seen: dict = {}

    class Client:
        def set_missing_host_key_policy(self, _p): pass
        def connect(self, **kw): seen.update(kw)
        def close(self): pass

    fake = SimpleNamespace(SSHClient=Client, WarningPolicy=object, ssh_exception=SimpleNamespace(
        NoValidConnectionsError=OSError))
    monkeypatch.setattr(csh, "paramiko", fake, raising=False)
    csh._run_ssh_paramiko("h", 22, "u", None, "/k", [], 1.0, None, threading.Event())
    assert seen["look_for_keys"] is False and seen["allow_agent"] is False


def test_windows_and_macos_are_recognised(ssh):
    def windows(cmd):
        if cmd == "cmd /c ver":
            return 0, "\r\nMicrosoft Windows [Version 10.0.26100.1]\r\n", ""
        return (1, "", "'uname' känns inte igen som ett internt kommando") if "uname" in cmd else (0, "", "")
    ssh.answer = windows
    assert _login().os_type == "windows"
    ssh.answer = lambda cmd: (0, "Darwin\n" if cmd == "uname -s" else "", "")
    assert _login().os_type == "macos"          # the parser called it linux


def _linux(**by_word):
    out = {}
    for word, text in by_word.items():
        key = next(c for c in csh._LINUX_CMDS if word.replace("_", "-") in c)
        out[key] = text
    return csh._parse_linux({c: out.get(c, "") for c in csh._LINUX_CMDS})


def test_linux_version_and_kernel():
    """The version was never found (the search stopped at uname), and the kernel was the host name."""
    r = _linux(uname="Linux nas 6.8.0-45-generic #45 SMP x86_64 GNU/Linux\n",
               os_release='NAME="Ubuntu"\nPRETTY_NAME="Ubuntu 24.04.1 LTS"\n')
    assert (r.patch_info.kernel, r.patch_info.os_version) == ("6.8.0-45-generic", "Ubuntu 24.04.1 LTS")


def test_commented_sudo_rule_is_no_risk():
    r = _linux(NOPASSWD="/etc/sudoers:# %wheel\tALL=(ALL)\tNOPASSWD: ALL\n"
                        "/etc/sudoers.d/ada:ada ALL=(ALL) NOPASSWD:ALL\n")
    assert r.sudo_nopasswd_entries == ["/etc/sudoers.d/ada:ada ALL=(ALL) NOPASSWD:ALL"]


def test_ipv6_listeners_count_once():
    r = _linux(tlnup="tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:x\n"
                     "tcp LISTEN 0 128 [::]:22 [::]:* users:x\ntcp LISTEN 0 128 [::]:8080 [::]:* users:x\n")
    assert [p.port for p in r.listening_ports] == [22, 8080]


def test_a_second_root_account_can_be_seen_and_early_dates_match():
    """uid 0 was filtered out before the check for it, and "Dec 02" never matches "Dec  2"."""
    assert any("$3==0" in c for c in csh._LINUX_CMDS)
    assert all("%b %e" in c for c in csh._LINUX_CMDS if "Failed password" in c)


def test_failed_windows_logins_are_not_pending_updates():
    out = {c: "" for c in csh._WINDOWS_CMDS}
    for c in out:
        if "Microsoft.Update.Session" in c:
            out[c] = "3"
        elif "4625" in c:
            out[c] = "41"
    r = csh._parse_windows(out)
    assert (r.patch_info.pending_updates, r.failed_logins) == (3, 41)
