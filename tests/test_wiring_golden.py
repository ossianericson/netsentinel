"""What the workers and pages do with the answers of modules that are tested elsewhere.

Session 27 measured which lines changed since v2.8.0 no test ever ran. The helpers were covered,
but not always the few lines that call them: the WiFi name and signal were filled into a list
nobody showed, and three tiles gave an all-clear after a check that had not run (both in
test_error_states_golden.py). The tests here hold the other lines of that kind.
"""
from __future__ import annotations

import json
import sys
import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("PyQt6")


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ── This PC's own DHCP lease, from the Windows registry ───────────────────────

def _registry(monkeypatch, adapters):
    """winreg with one Interfaces subkey per dict in `adapters`."""
    class Key:
        def __init__(self, values): self.values = values
        def __enter__(self): return self
        def __exit__(self, *_a): return False

    def query(key, name):
        if name not in key.values:
            raise OSError(name)
        return key.values[name], 1
    monkeypatch.setitem(sys.modules, "winreg", NS(
        HKEY_LOCAL_MACHINE=0, QueryInfoKey=lambda _k: (len(adapters), 0, 0),
        OpenKey=lambda _p, name: Key(adapters[int(name)] if name.isdigit() else {}),
        EnumKey=lambda _k, i: str(i), QueryValueEx=query))


_DOCK = {"DhcpIPAddress": "10.9.9.9", "DhcpServer": "10.9.9.1", "LeaseTerminatesTime": 1_900_000_000}
_WIFI = {"DhcpIPAddress": "192.168.1.50", "DhcpServer": "192.168.1.1", "LeaseTerminatesTime": 1_800_043_200}


@pytest.mark.parametrize("live, expected", [
    ({"192.168.1.50": "aa:bb:cc:00:00:50"}, ("192.168.1.50", "192.168.1.1", 1_800_043_200)),
    ({}, ("10.9.9.9", "10.9.9.1", 1_900_000_000)),       # nothing is up: the longest lease
])
def test_the_lease_of_the_adapter_in_use_wins(monkeypatch, live, expected):
    """A dock that is not connected keeps its last lease in the registry, often a longer one."""
    from modules import dhcp_lease_scanner as d
    _registry(monkeypatch, [{}, {"DhcpIPAddress": "0.0.0.0"}, _DOCK, _WIFI])
    monkeypatch.setattr(d.platform, "system", lambda: "Windows")
    monkeypatch.setattr(d, "_local_ip_macs", lambda: live)
    assert d._read_dhcp_lease_from_registry() == expected


def test_only_adapters_that_are_up_count_as_in_use(monkeypatch):
    import socket

    import psutil

    from modules import dhcp_lease_scanner as d
    link = getattr(psutil, "AF_LINK", -1)
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: {
        "Dock": [NS(family=link, address="AA-00-00-00-00-01"), NS(family=socket.AF_INET, address="10.9.9.9")],
        "Wi-Fi": [NS(family=link, address="AA-00-00-00-00-02"), NS(family=socket.AF_INET, address="192.168.1.50")]})
    monkeypatch.setattr(psutil, "net_if_stats", lambda: {"Dock": NS(isup=False), "Wi-Fi": NS(isup=True)})
    assert d._local_ip_macs() == {"192.168.1.50": "aa:00:00:00:00:02"}


# ── Workers ───────────────────────────────────────────────────────────────────

def _run(worker):
    got: list = []
    worker.result.connect(got.append)
    worker.run()
    return got


@pytest.mark.parametrize("error, shown", [("", 1), ("The capture did not start.", 0)])
def test_a_dhcp_check_that_did_not_run_sends_no_result(monkeypatch, error, shown):
    from modules import dhcp_detector as d
    from workers.scan_worker import DHCPDetectorWorker
    asked: dict = {}

    def scan(**kw):
        asked.update(kw)
        return d.DHCPScanResult(error=error)
    monkeypatch.setattr(d, "scan", scan)
    monkeypatch.setattr(d, "expected_network", lambda: ("192.168.1.2", "192.168.1.1"))
    assert len(_run(DHCPDetectorWorker())) == shown
    # Without these two no offer could ever be called rogue.
    assert (asked["known_dhcp_server"], asked["known_gateway"]) == ("192.168.1.2", "192.168.1.1")


@pytest.mark.parametrize("error, shown", [("", 1), ("The capture did not start.", 0)])
def test_an_arp_check_that_did_not_run_sends_no_result(monkeypatch, error, shown):
    from modules import arp_monitor as a
    from workers.scan_worker import ARPMonitorWorker
    monkeypatch.setattr(a, "scan", lambda **_kw: a.ARPScanResult(error=error))
    assert len(_run(ARPMonitorWorker())) == shown


def test_the_login_test_forgets_the_password_when_it_is_done(monkeypatch):
    import modules.credentialed_scan as c
    from workers.scan_worker import CredentialedScanWorker
    monkeypatch.setattr(c, "credentialed_ssh_scan", lambda *_a, **_k: c.CredScanResult(host="nas"))
    worker = CredentialedScanWorker(host="nas", username="u", password="secret")
    assert len(_run(worker)) == 1
    assert worker.password is None and worker.by_password


# ── Pages ─────────────────────────────────────────────────────────────────────

def test_login_findings_survive_a_restart_and_a_failed_login(app):
    from PyQt6.QtCore import QSettings

    from modules.credentialed_scan_helpers import CredScanResult
    from ui.pages.security_overview_page import SecurityOverviewPage
    QSettings("NetSentinel", "NetSentinel").setValue(
        "security/cred_findings", json.dumps({"nas": ["sudo without a password"], "pi": ["30 pending updates"]}))
    page = SecurityOverviewPage()
    assert sorted(page._cred_flags) == ["30 pending updates", "sudo without a password"]
    page.on_cred_result(CredScanResult(host="pi", error="Permission denied"))     # nothing was checked
    assert len(page._cred_flags) == 2
    page.on_cred_result(CredScanResult(host="pi"))                                # checked, and clean now
    assert page._cred_flags == ["sudo without a password"]
    page.deleteLater()


def _wifi(own, neighbour):
    return NS(my_ssid="Home", error="", networks=[
        NS(ssid="Home", bssid="AA:00:00:00:00:01", signal_dbm=own),
        NS(ssid="Next door", bssid="BB:00:00:00:00:02", signal_dbm=neighbour)])


def test_a_heatmap_sample_is_the_users_own_signal(app):
    pytest.importorskip("matplotlib")
    from modules.wifi_heatmap import HeatmapSurvey
    from ui.pages.wifi_heatmap_page import WifiHeatmapPage
    page = WifiHeatmapPage()
    page._survey = HeatmapSurvey(name="Test", floor_plan_path="")

    def sample(result, x):
        page._sampling_mode = True
        page._on_scan_complete(result)
        page._on_canvas_click(NS(inaxes=page._ax, button=1, xdata=x, ydata=x))
    sample(_wifi(-40, -85), .1)
    sample(_wifi(-82, -50), .9)       # a weak spot, next to the neighbour's strong router
    cells = [page._sample_table.item(row, 1).text() for row in range(page._sample_table.rowCount())]
    assert cells == ["-40 dBm", "-82 dBm"]
    sample(NS(networks=[], error="Turn on location access."), .5)
    assert page._sample_table.rowCount() == 2, "nothing was measured, so nothing is recorded"
    assert "No sample was taken. Turn on location access." in page._status_label.text()
    page._sampling_mode = True
    page._on_scan_complete(_wifi(-82, -50))
    assert "identical to your last sample" in page._status_label.text()
    page.deleteLater()


def test_cve_import_says_what_could_not_be_looked_up(app, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog

    import modules.cve_lookup as cve
    import ui.pages.cve_page as cp
    from modules.metric_store import MetricStore
    from workers.scan_worker import CVELookupWorker
    monkeypatch.setattr(cve, "lookup", lambda sv, **_k: cve.CVELookupResult(keyword=sv, cves=[cve.CVEResult(
        cve_id="CVE-2023-38408", description="d", cvss_score=9.8, severity="CRITICAL", published="2023-07-20")])
        if "SSH" in sv else cve.CVELookupResult(
            keyword=sv, error="x", not_testable=True, not_testable_reason="NVD is down."))
    monkeypatch.setattr(CVELookupWorker, "start", CVELookupWorker.run)      # at once, in this thread
    monkeypatch.setattr(cp, "run_dialog", lambda _dlg: QDialog.DialogCode.Accepted)
    store = MetricStore(db_path=tmp_path / "t.db")
    page = cp.CvePage(store=store)
    for services, text in (
            (["OpenSSH 8.9", "nginx 1.2"],
             "Imported 1 possible CVE(s). 1 of 2 services could not be looked up. NVD is down."),
            (["nginx 1.2"], "Nothing was looked up. NVD is down."),
            (["OpenSSH 8.9", "OpenSSH 8.9"], "Imported 1 possible CVE(s) from 1 service(s).")):
        monkeypatch.setattr(cp, "_ImportDialog", lambda parent=None, s=services: NS(services=s, host="nas"))
        page._import_dialog()
        assert text in page._status_lbl.text() and page._btn_import.isEnabled()
    page.deleteLater()
    store.close()


def test_a_question_typed_in_the_command_palette_opens_the_page(app):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from ui.command_palette import CommandPalette
    from ui.nav.synonyms import PAGE_SYNONYMS
    pages = ["Home", "Devices", "Speed Test", "WiFi Networks"]
    palette, opened = CommandPalette([
        {"icon": "◎", "label": p, "kind": "page", "search": f"{p} {PAGE_SYNONYMS.get(p, '')}".lower()}
        for p in pages]), []
    palette.page_requested.connect(opened.append)
    QTest.keyClicks(palette._search, "who is on my wifi?")
    QTest.keyClick(palette._search, Qt.Key.Key_Return)
    assert opened == ["Devices"]
    palette.deleteLater()


def test_a_scan_and_every_alert_reach_the_mqtt_broker(app):
    from ui.pages.mqtt_page import MqttPage
    page, sent = MqttPage(), []
    page._publisher = NS(is_connected=lambda: True, publish_presence=lambda d: sent.append(("presence", d)),
                         publish_alert=lambda *a, **_k: sent.append(("alert", a)))
    page._chk_devices.setChecked(True)
    page._chk_alerts.setChecked(True)
    page.on_devices_present([{"mac": "aa:bb:cc:00:00:01"}])
    page.alert_fired.emit("CRITICAL", "Router is off", "192.168.1.1")
    assert sent == [("presence", [{"mac": "aa:bb:cc:00:00:01"}]),
                    ("alert", ("CRITICAL", "Router is off", "192.168.1.1"))]
    page.deleteLater()


def test_availability_history_draws_a_short_outage_at_its_length(app, tmp_path):
    pytest.importorskip("matplotlib")
    from modules.metric_store import MetricStore
    from ui.pages.history_page import HistoryPage, _HistoryRefreshWorker
    store, now = MetricStore(db_path=tmp_path / "t.db"), int(time.time())
    for host in range(1, 9):                         # eight hosts; the chart has room for six
        for minute in range(0, 180, 2):
            down = host == 3 and 60 <= minute < 70
            ip, ts = f"192.168.1.{host}", now - minute * 60
            store.record_rtt(ip, -1.0 if down else 10.0 * host, 0.0, 1.0, ts)
            store.record_device_state(ip, None, None, "DOWN" if down else "UP", None, ts)
    page = HistoryPage(store=store)
    page._on_history_data(_HistoryRefreshWorker(store, 24, "(all hosts)")._fetch())
    bars = sorted(p.get_width() * 1440 for p in page._avail_card.ax.patches)
    assert bars[0] == pytest.approx(10, abs=.5), "ten minutes offline, drawn as ten minutes"
    assert page._avail_card.ax.get_title().endswith(": the first 6 of 8 devices, choose one under Host")
    page._on_history_data(_HistoryRefreshWorker(store, 24, "192.168.1.8")._fetch())
    assert (page._kpi_min_rtt._val.text(), page._kpi_max_rtt._val.text()) == ("80 ms", "80 ms")
    page.deleteLater()
    store.close()
