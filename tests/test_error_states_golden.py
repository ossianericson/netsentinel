"""What a non-technical user reads when something fails (trust work, session B2).

Two rules: a scan that failed is never green, "complete" or "0 found", and the text says
what happened and what to do, not what Python raised.
"""
from __future__ import annotations

import socket
import ssl
import subprocess
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("PyQt6")

import modules.wifi_scanner as wifi  # noqa: E402

RAW = ("[Errno", "[WinError", "Traceback", "Exception", "urlopen error")


def _plain(text: str) -> bool:
    return bool(text) and not any(r in text for r in RAW)


# ── One question for every result handler ─────────────────────────────────────

@pytest.mark.parametrize("fields, state", [
    ({}, ""),
    ({"error": ""}, ""),
    ({"error": "The host refused."}, "error"),
    ({"error": "x", "not_testable": True, "not_testable_reason": "No answer."}, "not_testable"),
    ({"not_testable": True, "not_testable_reason": ""}, "not_testable"),
    ({"list_error": "The router did not give its list."}, "not_testable"),
])
def test_scan_failure(fields, state):
    from ui.tabs_helpers import scan_failure
    got, why = scan_failure(NS(**fields))
    assert got == state and bool(why) == bool(state)


class _Host:
    """The handlers with every widget a recorder: only state and texts are looked at."""

    def __init__(self):
        self.states, self.texts = [], {}

    def __getattr__(self, name):
        if name.startswith("__") or name in ("_pending_security_tools", "_mesh_units", "_m1_result"):
            raise AttributeError(name)
        texts = self.texts

        class _W:
            def setText(self, t, n=name):
                texts[n] = t

            def rowCount(self):
                return 0

            def __call__(self, *a, **k):
                return None

            def __getattr__(self, _):
                return lambda *a, **k: None
        return _W()

    def _nav_set_scan_state(self, label, state, ts=None, verdict=None, error=None):
        self.states.append((str(label), state))


def _run(mixin_name, handler, *args):
    if mixin_name == "enrichment":
        from ui.scan_enrichment import ScanEnrichmentMixin as M
    else:
        from ui.scan_wiring import ScanResultMixin as M
    host = _Host()
    with patch("ui.styles.themed_ss"):
        getattr(M, handler)(host, *args)
    return host


def test_wifi_scan_that_could_not_run_is_not_zero_networks():
    host = _run("enrichment", "_on_m4_result", wifi.WifiScanResult(error="Turn on location access."))
    assert host.states == [("WiFi Networks", "not_testable")]
    assert "Turn on location access." in host.texts["_m4_status"] and "✓" not in host.texts["_m4_status"]


def test_failed_login_test_is_not_complete():
    from modules.credentialed_scan import CredScanResult
    host = _run("enrichment", "_on_cred_result", CredScanResult(host="nas", error="Permission denied"))
    assert host.states == [("Login Test", "error")]
    assert "did not finish" in host.texts["_cred_status"]


def test_failed_windows_shares_scan_is_not_complete():
    from modules.smb_enumerator import SMBEnumResult
    host = _run("enrichment", "_on_smb_result", SMBEnumResult(host="nas", error="It refused."))
    assert host.states == [("Windows Shares (SMB)", "error")]
    assert "did not finish" in host.texts["_smb_status"]


def test_cve_database_out_of_reach_is_not_no_cves():
    from modules.cve_lookup import CVELookupResult
    res = CVELookupResult(keyword="OpenSSH 8.9", error="x", not_testable=True, not_testable_reason="NVD is down")
    assert _run("wiring", "_on_cve_result", "OpenSSH 8.9", res).states == [("CVE Lookup", "not_testable")]


@pytest.mark.parametrize("fields, state", [({"error": "No."}, "error"), ({"list_error": "No."}, "not_testable")])
def test_failed_exposure_check_is_not_safe(fields, state):
    from modules.internet_exposure import ExposureResult
    host = _run("wiring", "_on_exposure_result", ExposureResult(**fields))
    assert host.states == [("Exposed to Internet", state)]
    assert "could not be finished" in host.texts["_exposure_status"]


def _with_tiles(mixin_name, handler, *args):
    """The handler, and what it told the tiles on Monitor Status."""
    host, page = _Host(), MagicMock()
    host._monitor_overview_page = page
    if mixin_name == "enrichment":
        from ui.scan_enrichment import ScanEnrichmentMixin as M
    else:
        from ui.scan_wiring import ScanResultMixin as M
    with patch("ui.styles.themed_ss"):
        getattr(M, handler)(host, *args)
    return host, page


def _port_scan(**fields):
    from modules.port_scanner import PortScanResult
    return "wiring", "_on_port_scan_result", PortScanResult(host="nas", **fields)


def _storm(level):
    from modules.storm_analyser import StormResult
    return "enrichment", "_on_m3_result", StormResult(storm_level=level)


def _cve(**fields):
    from modules.cve_lookup import CVELookupResult
    return "wiring", "_on_cve_result", "OpenSSH 8.9", CVELookupResult(keyword="OpenSSH 8.9", **fields)


@pytest.mark.parametrize("call, tile", [
    (lambda: _port_scan(error="nas could not be looked up."), "set_open_port_count"),
    (lambda: _port_scan(not_testable=True, not_testable_reason="No answer."), "set_open_port_count"),
    (lambda: _storm("UNKNOWN"), "set_storm_status"),
    (lambda: _cve(error="x", not_testable=True, not_testable_reason="NVD is down"), "set_cve_count"),
])
def test_a_check_that_could_not_run_is_no_all_clear_on_monitor_status(call, tile):
    """The tiles said "No open ports", "All clear" and "No matches" in green."""
    getattr(_with_tiles(*call())[1], tile).assert_not_called()


@pytest.mark.parametrize("call, tile, value", [
    (_port_scan, "set_open_port_count", 0), (lambda: _storm("CLEAN"), "set_storm_status", "CLEAN"),
    (_cve, "set_cve_count", 0),
])
def test_a_check_that_ran_does_reach_monitor_status(call, tile, value):
    getattr(_with_tiles(*call())[1], tile).assert_called_once_with(value)


def test_port_scanner_says_why_a_device_was_not_scanned():
    """A mistyped name left the status line empty."""
    host, _page = _with_tiles(*_port_scan(error="nas could not be looked up."))
    assert host.texts["_ps_status"] == "⚠  nas could not be looked up."


# ── WiFi: why there are no networks ───────────────────────────────────────────

def _netsh_error(output):
    return subprocess.CalledProcessError(1, ["netsh"], output=output)


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(wifi.platform, "system", lambda: "Windows")
    monkeypatch.setattr(wifi.subprocess, "CREATE_NO_WINDOW", 0, raising=False)


def test_windows_location_access_is_named_in_any_language(windows, monkeypatch):
    swedish = ("Nätverksgränssnittskommandon behöver platsbehörighet för att komma åt WLAN-information.\n"
               "ms-settings:privacy-location\n")
    monkeypatch.setattr(wifi.subprocess, "check_output", lambda *a, **k: (_ for _ in ()).throw(_netsh_error(swedish)))
    r = wifi.scan()
    assert "Privacy & security > Location" in r.error and r.networks == []


def test_windows_without_wifi_is_called_normal(windows, monkeypatch):
    monkeypatch.setattr(wifi.subprocess, "check_output", lambda *a, **k: (_ for _ in ()).throw(_netsh_error("Tjänsten körs inte")))
    assert "network cable this is normal" in wifi.scan().error


@pytest.mark.parametrize("answer", [
    FileNotFoundError("airport"),
    "WARNING: The airport command line tool is deprecated and will be removed in a future release.\n",
])
def test_new_macos_does_not_blame_the_wifi(monkeypatch, answer):
    monkeypatch.setattr(wifi.platform, "system", lambda: "Darwin")

    def fake(*a, **k):
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(wifi.subprocess, "check_output", fake)
    assert "macOS 14.4" in wifi.scan().error and "Your WiFi is fine" in wifi.scan().error


def test_linux_without_networkmanager_says_so(monkeypatch):
    monkeypatch.setattr(wifi.platform, "system", lambda: "Linux")
    monkeypatch.setattr(wifi.subprocess, "check_output", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("nmcli")))
    assert "NetworkManager" in wifi.scan().error


# ── Network Info: signal and network name of the adapter ──────────────────────

NETSH_SV = """
Det finns 1 gränssnitt på datorn:

    Namn                   : Wi-Fi
    Beskrivning            : Intel(R) Wi-Fi 6 AX201 160MHz
    GUID                   : 8d1e2f00-0000-0000-0000-000000000000
    Fysisk adress          : a4:b1:c1:00:00:07
    Tillstånd              : ansluten
    SSID                   : Hemma 5G
    BSSID                  : 98:25:4a:00:00:01
    Kanal                  : 36
    Mottagningshastighet (Mbit/s) : 1201
    Signal                 : 87%

    Status för värdbaserat nätverk  : Inte tillgänglig
"""


def test_wifi_columns_from_a_swedish_windows(windows, monkeypatch):
    monkeypatch.setattr(wifi.subprocess, "check_output", lambda *a, **k: NETSH_SV)
    adapters = [{"name": "Wi-Fi", "type": "Wi-Fi", "mac": "a4:b1:c1:00:00:07", "connected": True, "signal_pct": -1},
                {"name": "Ethernet", "type": "Ethernet", "mac": "a4:b1:c1:00:00:08", "connected": True, "signal_pct": -1}]
    wifi.add_wifi_links(adapters)
    assert (adapters[0]["ssid"], adapters[0]["signal_pct"]) == ("Hemma 5G", 87)
    assert "ssid" not in adapters[1] and adapters[1]["signal_pct"] == -1


def test_network_info_shows_the_wifi_columns(windows, monkeypatch):
    """The helper worked, the page never got it: the worker filled another list than it sent."""
    pytest.importorskip("PyQt6")
    import modules.utils as utils
    from workers.scan_worker import NetworkInfoWorker
    monkeypatch.setattr(wifi.subprocess, "check_output", lambda *a, **k: NETSH_SV)
    monkeypatch.setattr(utils, "get_network_info", lambda: {"gateway": "192.168.68.1"})
    monkeypatch.setattr(utils, "get_dhcp_info", dict)
    monkeypatch.setattr(utils, "get_interface_details", lambda: [
        {"name": "Wi-Fi", "type": "Wi-Fi", "mac": "a4:b1:c1:00:00:07", "connected": True, "signal_pct": -1}])
    got = []
    worker = NetworkInfoWorker()
    worker.result.connect(got.append)
    worker.run()
    assert [(a["ssid"], a["signal_pct"]) for a in got[0]["adapters"]] == [("Hemma 5G", 87)]


def test_wifi_columns_on_linux(monkeypatch):
    monkeypatch.setattr(wifi.platform, "system", lambda: "Linux")
    monkeypatch.setattr(wifi.subprocess, "check_output",
                        lambda *a, **k: " :wlan0:40:Granne\n*:wlan0:72:Hem\\:ma\n")
    adapters = [{"name": "wlan0", "type": "Wi-Fi", "connected": True, "signal_pct": -1}]
    wifi.add_wifi_links(adapters)
    assert (adapters[0]["ssid"], adapters[0]["signal_pct"]) == ("Hem:ma", 72)


# ── Words, not exceptions ─────────────────────────────────────────────────────

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_real_refused_connection_reads_as_a_sentence():
    from modules.tls_checker import check_cert
    from modules.utils_net import tcp_probe
    port = _free_port()
    # Windows tries a closed port three times, so "refused" takes it just over 2 seconds.
    ok, _rtt, why = tcp_probe("127.0.0.1", port, timeout=5)
    assert not ok and _plain(why) and "refused" in why
    info = check_cert("127.0.0.1", port, timeout=5)
    assert info.not_testable and _plain(info.verdict)


def test_a_tls_error_is_explained():
    from modules.tls_checker import check_cert
    with patch("socket.create_connection", side_effect=ssl.SSLError("[SSL: WRONG_VERSION_NUMBER] wrong version number")):
        info = check_cert("192.168.1.1", 443)
    assert "WRONG_VERSION" not in info.verdict and "no encrypted connection" in info.verdict


def test_an_invalid_address_is_called_invalid():
    from modules.utils_net import tcp_probe
    assert tcp_probe("ö" * 70 + ".se", 80)[2] == "This address or port is not valid."


def test_a_broker_that_is_off_is_explained():
    from modules.mqtt_publisher import MqttPublisher
    pytest.importorskip("paho.mqtt.client")
    said = []
    p = MqttPublisher()
    port = _free_port()
    p.configure(host="127.0.0.1", port=port, on_status=lambda ok, msg: said.append((ok, msg)))
    p._connect_bg()
    assert said[-1][0] is False and _plain(said[-1][1]) and f"127.0.0.1:{port}" in said[-1][1]


def test_the_mqtt_library_ships_with_the_app():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    assert "\npaho-mqtt" in (root / "requirements.txt").read_text(encoding="utf-8")
    assert '"paho.mqtt.client"' in (root / "NetSentinel.spec").read_text(encoding="utf-8")


# ── Start pressed with nothing typed ──────────────────────────────────────────

def _shown(widget) -> str:
    from PyQt6.QtWidgets import QLabel
    return " ".join(lbl.text() for lbl in widget.findChildren(QLabel) if not lbl.isHidden())


@pytest.mark.parametrize("build, start, field", [
    ("_build_recon_syn_tab", "_start_syn_scan", "_syn_host"),
    ("_build_recon_udp_tab", "_start_udp_scan", "_udp_host")])
def test_a_port_scan_without_an_address_says_what_to_type(build, start, field, qt_app):
    """Nothing happened, not a word: the page looked broken."""
    from PyQt6.QtWidgets import QWidget
    from ui.tabs_recon import _ReconTabsMixin

    class _Page(_ReconTabsMixin, QWidget):
        _syn_worker = _udp_worker = None
    host = _Page()
    page = getattr(host, build)()
    getattr(host, start)()
    assert "Type the IP address or the name of one device first" in _shown(page)
    assert "every device in your network" not in _shown(page), "it scans the one address that was typed"
    page.deleteLater()
    host.deleteLater()


@pytest.mark.parametrize("typed, says", [
    ("", "Type one here, for example 203.0.113.5"),
    ("example.com", "example.com is not an IP address"),    # was "not in local blocklist", as if safe
])
def test_threat_intel_says_what_it_needs(typed, says, qt_app, monkeypatch):
    from ui.pages.threat_intel_page import ThreatIntelPage
    page = ThreatIntelPage()
    page._lookup_field.setText(typed)
    page._lookup_btn.click()
    assert says in page._lookup_result.text() and "blocklist" not in page._lookup_result.text()
    page._lookup_field.setText("203.0.113.7")
    page._lookup_btn.click()
    assert "203.0.113.7: not in local blocklist" in page._lookup_result.text()
    page.deleteLater()


def test_the_map_says_why_an_address_gets_no_dot(qt_app, monkeypatch):
    from PyQt6.QtWidgets import QPushButton
    from ui.pages.geo_map_page import GeoMapPage
    page = GeoMapPage()
    asked = []
    monkeypatch.setattr(page, "_queue_lookup", lambda ips, *_a: asked.append(ips))
    monkeypatch.setattr("modules.threat_intel.load_from_cache", lambda *_a, **_k: [])
    add = next(b for b in page.findChildren(QPushButton) if b.text().endswith("Add"))
    note = page._add_note
    assert note.isHidden()
    add.click()
    assert "Type a public IP address first" in note.text() and not note.isHidden()
    page._manual_edit.setText("192.168.1.20")
    add.click()
    assert "Not on the map: 192.168.1.20" in note.text() and asked == []
    assert page._manual_edit.text() == "192.168.1.20", "stays, to be corrected"
    page._manual_edit.setText("8.8.8.8, 1.1.1.1")
    add.click()
    assert asked == [["8.8.8.8", "1.1.1.1"]] and page._manual_edit.text() == ""
    page._on_threat_intel_clicked()
    assert "No threat list on this PC yet" in note.text()
    page.deleteLater()
