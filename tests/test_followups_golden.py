"""Golden tests for the open follow-ups of the trust week (Phase C)."""
import sys
from types import SimpleNamespace

import pytest


# ── C1: time this PC spends off its network is nobody's downtime ─────────────

@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(tmp_path / "t.db")
    yield s
    s.close()


def _monitor(store, monkeypatch, pings, lan, **kwargs):
    """`pings`: one answer per cycle for both devices. `lan`: one answer per check."""
    from modules import availability_monitor as am
    state = SimpleNamespace(cycle=0)
    monkeypatch.setattr(am, "_ping", lambda host: pings[state.cycle])
    checks = iter(lan)
    monitor = am.AvailabilityMonitor(
        store, [am.TargetConfig("192.168.1.9"), am.TargetConfig("192.168.1.10")],
        lan_check=lambda hosts: next(checks), **kwargs)

    def run():
        result = monitor.run_cycle()
        state.cycle += 1
        return result
    return run


def test_time_off_the_network_does_not_lower_uptime(store, monkeypatch):
    run = _monitor(store, monkeypatch, [5.0, -1.0, -1.0, 5.0], [True, False, False, True])
    results = [run() for _ in range(4)]
    assert [r.off_network for r in results] == [False, True, True, False]
    assert store.query_uptime_pct("192.168.1.9") == 100.0
    assert len(store.query_device_state_history("192.168.1.9")) == 2
    assert store.query_device_events() == []            # no "went offline", no "recovered"
    assert len(store.query_rtt_history("192.168.1.9", hours=1)) == 2   # no invented packet loss


def test_a_cycle_that_began_without_wifi_is_not_stored(store, monkeypatch):
    """Resume from sleep: the pings fail first, the Wi-Fi is back before the last one."""
    run = _monitor(store, monkeypatch, [-1.0], [False, True])
    assert run().off_network is True
    assert store.query_uptime_pct("192.168.1.9") is None


def test_a_real_outage_on_the_own_network_still_counts(store, monkeypatch):
    run = _monitor(store, monkeypatch, [5.0, -1.0], [True, True, True])
    run()
    assert run().off_network is False
    assert store.query_uptime_pct("192.168.1.9") == 50.0
    assert {e.event_type for e in store.query_device_events()} == {"DOWN"}


def test_a_network_check_that_fails_never_hides_an_outage(store, monkeypatch):
    from modules import availability_monitor as am
    monkeypatch.setattr(am, "_ping", lambda host: -1.0)

    def broken(hosts):
        raise OSError("adapters unreadable")
    am.AvailabilityMonitor(store, [am.TargetConfig("192.168.1.9")], lan_check=broken).run_cycle()
    assert store.query_uptime_pct("192.168.1.9") == 0.0


def test_the_running_app_uses_the_check():
    from modules.utils_net import on_same_network_as
    from workers.availability_worker import AvailabilityWorker
    assert AvailabilityWorker(store=None, targets=[object()])._monitor._lan_check is on_same_network_as


def test_a_miss_before_leaving_does_not_add_up_with_one_after_coming_back():
    from modules.alert_engine import AlertEngine
    engine = AlertEngine()
    engine.set_outage_confirmation(2)
    host = "192.168.1.9"

    def cycle(ts, state=None):
        engine.evaluate_cycle({"ts": ts, "states": {host: state} if state else {},
                               "rtts": {}, "off_network": state is None})
        return engine._confirmed_state.get(host)
    assert cycle(1000, "UP") == "UP"
    assert cycle(1060, "DOWN") == "UP"
    cycle(1120)
    assert cycle(1180, "DOWN") == "UP"
    assert cycle(1240, "DOWN") == "DOWN"


# ── C1: scaling guard ────────────────────────────────────────────────────────

def test_missing_from_device_list_scales_linearly():
    import time
    from modules.combined_discovery import DiscoveredDevice, missing_from_device_list
    # Windows reports 100 ns for process_time, but it moves in steps of 15.6 ms: 0 for both sizes.
    clock = time.perf_counter if sys.platform == "win32" else time.process_time

    def build(n):
        found = [DiscoveredDevice(ip=f"10.{i >> 8}.{i & 255}.1", mac=f"aa:bb:cc:00:{i >> 8:02x}:{i & 255:02x}")
                 for i in range(n)]
        return found, {d.mac for d in found[::2]}, {d.ip for d in found[::3]}

    sizes = {300: build(300), 3000: build(3000)}
    best = dict.fromkeys(sizes, float("inf"))
    for _ in range(40):            # in turns, so a slow or fast moment hits both; the best run counts
        for n, args in sizes.items():
            t0 = clock()
            missing_from_device_list(*args)
            best[n] = min(best[n], clock() - t0)
    ratio = best[3000] / best[300]
    assert ratio < 30, f"{ratio:.1f}x for 10x the devices"     # a scan per device would be 100x


# ── C2: which CVEs cover a version (NVD match criteria) ──────────────────────

def _m(criteria, vulnerable=True, **bounds):
    return {"criteria": criteria, "vulnerable": vulnerable, **bounds}


def _conf(*matches):
    return [{"nodes": [{"operator": "OR", "negate": False, "cpeMatch": list(matches)}]}]


_SSH = "cpe:2.3:a:openbsd:openssh:"
# As NVD publishes them: CVE-2023-38408 (fixed in 9.3p2) and CVE-2023-28531 (8.9 up to 9.3).
_CVE_38408 = _conf(_m(_SSH + "*:*:*:*:*:*:*:*", versionEndExcluding="9.3"),
                   _m(_SSH + "9.3:-:*:*:*:*:*:*"), _m(_SSH + "9.3:p1:*:*:*:*:*:*"))
_CVE_28531 = _conf(_m(_SSH + "*:*:*:*:*:*:*:*", versionStartIncluding="8.9", versionEndExcluding="9.3"))


def _nvd_item(cve_id, conf=None, score=5.0, published="2023-07-20", **extra):
    return {"cve": {"id": cve_id, "configurations": conf or [], "published": published + "T00:00:00",
                    "descriptions": [{"lang": "en", "value": cve_id}],
                    "metrics": {"cvssMetricV31": [{"type": "Primary", "cvssData": {
                        "baseScore": score, "baseSeverity": "HIGH"}}]}, **extra}}


@pytest.fixture
def nvd(monkeypatch):
    """A stand-in for the NVD server: {(parameter, value): entries}, and the requests made."""
    from modules import cve_lookup
    server = SimpleNamespace(answers={}, asked=[])

    def page(params):
        [(name, value)] = [(k, v) for k, v in params.items() if k in ("virtualMatchString", "keywordSearch")]
        server.asked.append((name, value, params["startIndex"]))
        entries = server.answers.get((name, value), [])
        start = params["startIndex"]
        return {"totalResults": len(entries), "vulnerabilities": entries[start:start + server.page]}
    server.page = 2000
    monkeypatch.setattr(cve_lookup, "_nvd_page", page)
    monkeypatch.setattr(cve_lookup, "_cache", {})
    return server


_SSH_ALL = ("virtualMatchString", _SSH + "*:*:*:*:*:*:*:*")


def test_lookup_finds_a_cve_that_only_gives_a_range_and_lists_the_worst(nvd):
    from modules.cve_lookup import lookup
    nvd.answers[_SSH_ALL] = [
        _nvd_item("CVE-2023-28531", _CVE_28531, 9.8), _nvd_item("CVE-2023-38408", _CVE_38408, 9.9),
        _nvd_item("CVE-1999-0001", _conf(_m(_SSH + "1.2:*:*:*:*:*:*:*")), 10.0),
        _nvd_item("CVE-2024-0001", _CVE_28531, 10.0, vulnStatus="Rejected"),
    ]
    result = lookup("SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10", max_results=1)
    assert [c.cve_id for c in result.cves] == ["CVE-2023-38408"] and result.total == 2
    # Another version of the same product needs no new request.
    assert lookup("OpenSSH 9.3p2").cves == [] and len(nvd.asked) == 1


def test_lookup_reads_every_page(nvd):
    from modules.cve_lookup import lookup
    nvd.page = 2
    nvd.answers[_SSH_ALL] = [_nvd_item(f"CVE-2023-{i:04}", _CVE_28531) for i in range(5)]
    assert lookup("OpenSSH 8.9p1", max_results=None).total == 5
    assert [start for _n, _v, start in nvd.asked] == [0, 2, 4]


def test_a_name_nvd_does_not_know_falls_back_to_the_keyword(nvd):
    """No CVE in a product's whole history means a wrong name, not a clean product."""
    from modules.cve_lookup import lookup
    nvd.answers[("keywordSearch", "lighttpd 1.4.59")] = [_nvd_item("CVE-2022-22707")]
    assert [c.cve_id for c in lookup("lighttpd/1.4.59").cves] == ["CVE-2022-22707"]


def test_a_service_without_a_version_gets_no_list_of_every_cve_it_ever_had(nvd):
    from modules.cve_lookup import lookup
    result = lookup("Postfix")
    assert result.cves == [] and "no version" in result.error and nvd.asked == []


def test_a_rating_only_in_cvss_4_is_read():
    from modules.cve_lookup import _cvss
    v4 = {"cvssMetricV40": [{"type": "Secondary", "cvssData": {"baseScore": 5.7, "baseSeverity": "MEDIUM"}}]}
    assert _cvss(v4) == (5.7, "MEDIUM")


# ── C2: the nightly CVE re-check ─────────────────────────────────────────────

def _track(store, service="OpenSSH 8.9p1", host="192.168.1.10"):
    store.upsert_cve_lifecycle(cve_id="CVE-2023-28531", service=service, host=host, cvss_score=9.8,
                               severity="CRITICAL", description="d")


def test_recheck_reports_new_cves_not_the_products_history(nvd, store):
    import time
    from modules.cve_recheck import run_cve_recheck
    _track(store)
    _track(store, host="192.168.1.11")
    nvd.answers[_SSH_ALL] = [_nvd_item("CVE-2023-28531", _CVE_28531), _nvd_item("CVE-2023-38408", _CVE_38408)]
    assert run_cve_recheck(store).new_cves == []             # old, simply not on the list
    nvd.answers[_SSH_ALL].append(
        _nvd_item("CVE-2026-0001", _CVE_28531, 1.0, published=time.strftime("%Y-%m-%d")))
    new = run_cve_recheck(store).new_cves                    # and asked again, not from the cache
    assert [(h, c.cve_id) for h, _s, c in new] == [("192.168.1.10", "CVE-2026-0001"),
                                                    ("192.168.1.11", "CVE-2026-0001")]
    assert len(nvd.asked) == 2                               # one request per run for both devices


def test_recheck_without_nvd_is_a_failed_check_not_nothing_new(store, monkeypatch):
    from urllib.error import URLError
    from modules import cve_lookup
    from modules.cve_recheck import run_cve_recheck

    def down(params):
        raise URLError("timed out")
    monkeypatch.setattr(cve_lookup, "_nvd_page", down)
    monkeypatch.setattr(cve_lookup, "_cache", {})
    _track(store)
    with pytest.raises(ConnectionError, match="could not be reached"):
        run_cve_recheck(store)


# ── C2: CVE Tracker import ───────────────────────────────────────────────────

@pytest.fixture
def cve_page(store):
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ui.pages.cve_page import CvePage
    page = CvePage(store=store)
    page._import_host, page._import_results = "nas", []
    yield page
    page.deleteLater()
    app.processEvents()


def test_an_import_that_reached_nobody_does_not_say_imported(cve_page, store):
    from modules.cve_lookup import CVELookupResult, CVEResult
    cve_page._on_import_result("nginx/1.18.0", CVELookupResult(
        "nginx 1.18.0", error="NVD is down", not_testable=True, not_testable_reason="NVD is down"))
    cve_page._on_import_finished()
    assert cve_page._status_lbl.text() == "⚠  Nothing was looked up. NVD is down"
    cve_page._on_import_result("OpenSSH 8.9p1", CVELookupResult(
        "OpenSSH 8.9", cves=[CVEResult("CVE-2023-28531", "d", 9.8, "CRITICAL", "2023-03-17")]))
    cve_page._on_import_finished()
    assert "1 possible CVE" in cve_page._status_lbl.text() and "1 of 2" in cve_page._status_lbl.text()
    assert [r["host"] for r in store.list_cve_lifecycles()] == ["nas"]


# ── C2: small items ──────────────────────────────────────────────────────────

def test_nmap_xml_states_the_ports_that_were_scanned():
    import xml.etree.ElementTree as ET
    from modules.port_scanner import PortScanResult
    from modules.report_exporter import generate_nmap_xml
    scan = PortScanResult(host="nas", ip="192.168.1.5", ports=[443, 21, 22, 23, 80])
    info = ET.fromstring(generate_nmap_xml({"devices": []}, scan)).find("scaninfo")
    assert (info.get("numservices"), info.get("services")) == ("5", "21-23,80,443")
    assert ET.fromstring(generate_nmap_xml({"devices": []})).find("scaninfo") is None


def _snmp(pdu_tag, version=1):
    def tlv(tag, body):
        return bytes([tag, len(body)]) + body
    trap_oid = tlv(0x30, tlv(6, bytes([43, 6, 1, 6, 3, 1, 1, 4, 1, 0])) + tlv(6, bytes([43, 6, 1, 6, 3, 1, 1, 5, 3])))
    pdu = tlv(pdu_tag, tlv(2, b"\x4d") + tlv(2, b"\0") + tlv(2, b"\0") + tlv(0x30, trap_oid))
    return tlv(0x30, tlv(2, bytes([version])) + tlv(4, b"public") + pdu)


def test_an_snmp_inform_is_acknowledged_and_a_trap_is_not():
    import socket
    from modules.snmp_trap_receiver import SnmpTrapReceiver
    receiver = SnmpTrapReceiver(port=0, bind_address="127.0.0.1")
    receiver.open()
    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sender.settimeout(1.0)
    try:
        sender.sendto(_snmp(0xA6), ("127.0.0.1", receiver.listen_port))
        assert receiver.receive_one().trap_type == "linkDown"
        assert sender.recvfrom(4096)[0] == _snmp(0xA2)      # same request id, community, variables
        for quiet in (_snmp(0xA7), _snmp(0xA6, version=0), b"\x30\x03\x02\x01\x01"):
            sender.sendto(quiet, ("127.0.0.1", receiver.listen_port))
            receiver.receive_one()
        with pytest.raises(TimeoutError):
            sender.recvfrom(4096)
    finally:
        sender.close()
        receiver.close()


@pytest.mark.parametrize("ports, letter", [(0, "A"), (1, "B"), (3, "C"), (6, "D"), (10, "D")])
def test_ten_open_telnet_ports_are_worse_than_three(ports, letter, store):
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ui.pages.security_overview_page import SecurityOverviewPage
    page = SecurityOverviewPage(store=store)
    graded = []
    page._grade_ring.set_grade = lambda g, s: graded.append(g)
    page._port_scan_done, page._cred_scan_done = True, False
    page._port_findings = [object()] * ports
    page._update_security_grade()
    page.deleteLater()
    app.processEvents()
    assert graded[-1] == letter


def test_active_connections_never_sends_an_address_away():
    from pathlib import Path
    from modules import process_monitor
    assert "urllib" not in Path(process_monitor.__file__).read_text(encoding="utf-8")
