"""Tests for SecurityOverviewPage — full-aggregation Security Audit dashboard."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List
from unittest.mock import MagicMock

import pytest

try:
    from PyQt6.QtWidgets import QApplication, QTableWidgetItem
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.alert_types import SECURITY_RELEVANT_RULE_TYPES


# ── Stub data-classes (mirror modules/port_scanner.py + modules/syn_scanner.py) ─

@dataclass
class _PortResult:
    port: int
    name: str
    open: bool = True
    risk: str = "LOW"
    banner: str = ""
    service_version: str = ""


@dataclass
class _PortScanResult:
    host: str
    ip: str = "192.168.1.1"
    open_ports: List[_PortResult] = field(default_factory=list)
    plain_verdict: str = "Scan complete"
    error: str = ""


@dataclass
class _SYNPortResult:
    port: int
    state: str = "open"
    proto: str = "tcp"
    service: str = ""


@dataclass
class _SYNScanResult:
    host: str
    ip: str = "192.168.1.2"
    open_ports: List[_SYNPortResult] = field(default_factory=list)
    plain_verdict: str = "SYN scan complete"
    error: str = ""


@dataclass
class _CredResult:
    risk_flags: List[str] = field(default_factory=list)
    plain_verdict: str = "Login test complete"
    os_type: str = ""
    serial_number: str = ""
    failed_logins: int = 0
    active_sessions: List = field(default_factory=list)
    software: List = field(default_factory=list)
    services: List = field(default_factory=list)
    users: List = field(default_factory=list)
    patch_info: object = field(default_factory=lambda: MagicMock(
        os_version="", kernel="", last_update="", pending_updates=0
    ))


# ── Fixtures ────────────────────────────────────────────────────────────────────

@pytest.fixture
def page(monkeypatch):
    """SecurityOverviewPage with mocked threat intel and no store."""
    from PyQt6.QtCore import QSettings
    _qs = QSettings("NetSentinel", "NetSentinel")
    # RULE-WIN6: reset EVERY persisted key the page reads at construction —
    # all 5 posture toggles, not just the original 3, or real machine state
    # (e.g. arp_watch enabled by the developer) leaks into the checkboxes.
    _reset_keys = (
        "security/port_scan_done",
        "security/cred_scan_done",
        "security/port_findings",
        "security/cred_findings",
        "posture/port_sweep_enabled",
        "posture/cve_recheck_enabled",
        "posture/exposure_check_enabled",
        "posture/arp_watch_enabled",
        "posture/dhcp_watch_enabled",
    )
    _saved = {k: _qs.value(k) for k in _reset_keys if _qs.contains(k)}
    for _k in _reset_keys:
        _qs.remove(_k)
    monkeypatch.setattr(
        "ui.pages.security_overview_page._THREAT_OK", False
    )
    from ui.pages.security_overview_page import SecurityOverviewPage
    w = SecurityOverviewPage(store=None, parent=None)
    yield w
    try:
        w._refresh_timer.stop()
        w.deleteLater()
    except RuntimeError:
        pass  # non-fatal — widget may already be closed
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
    # Restore the developer's real QSettings values wiped by the reset above
    for _k in _reset_keys:
        _qs.remove(_k)
    for _k, _v in _saved.items():
        _qs.setValue(_k, _v)


@pytest.fixture
def page_with_store(monkeypatch):
    """SecurityOverviewPage with a mock MetricStore."""
    from PyQt6.QtCore import QSettings
    for key in ("port_scan_done", "cred_scan_done", "port_findings", "cred_findings"):
        QSettings("NetSentinel", "NetSentinel").remove(f"security/{key}")   # of an earlier file
    monkeypatch.setattr(
        "ui.pages.security_overview_page._THREAT_OK", False
    )
    mock_store = MagicMock()
    mock_store.list_cve_lifecycles.return_value = []
    mock_store.query_cert_status.return_value = []
    mock_store.get_unacked_alerts.return_value = []

    from ui.pages.security_overview_page import SecurityOverviewPage
    w = SecurityOverviewPage(store=mock_store, parent=None)
    yield w, mock_store
    try:
        w._refresh_timer.stop()
        w.deleteLater()
    except RuntimeError:
        pass  # non-fatal — widget may already be closed
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


# ── Import tests ────────────────────────────────────────────────────────────────

def test_import():
    from ui.pages import security_overview_page  # noqa: F401


def test_page_instantiates(page):
    assert page is not None


# ── KPI tile defaults ────────────────────────────────────────────────────────────

def test_scan_kpi_tiles_show_dash_with_no_data(page):
    assert page._tile_ports._val_lbl.text() == "—"
    assert page._tile_cves._val_lbl.text()  == "—"
    assert page._tile_tls._val_lbl.text()   == "—"
    assert page._tile_cred._val_lbl.text()  == "—"


def test_threat_kpi_tiles_present(page):
    assert hasattr(page, "_tile_total")
    assert hasattr(page, "_tile_ips")
    assert hasattr(page, "_tile_domains")
    assert hasattr(page, "_tile_updated")


# ── on_port_scan_result ─────────────────────────────────────────────────────────

def test_port_scan_result_high_risk_updates_tile(page):
    result = _PortScanResult(
        host="192.168.1.5",
        open_ports=[
            _PortResult(port=3389, name="RDP", risk="HIGH"),
            _PortResult(port=80,   name="HTTP", risk="LOW"),
        ],
    )
    page.on_port_scan_result(result)
    assert page._tile_ports._val_lbl.text() == "1"  # only HIGH-risk


def test_port_scan_result_no_high_risk_shows_zero(page):
    result = _PortScanResult(
        host="192.168.1.5",
        open_ports=[_PortResult(port=80, name="HTTP", risk="LOW")],
    )
    page.on_port_scan_result(result)
    assert page._tile_ports._val_lbl.text() == "0"


def test_port_scan_result_replaces_per_host(page):
    r1 = _PortScanResult(
        host="h1",
        open_ports=[_PortResult(port=3389, name="RDP", risk="HIGH")],
    )
    page.on_port_scan_result(r1)
    assert len(page._port_findings) == 1

    r2 = _PortScanResult(host="h1", open_ports=[])  # re-scan, nothing found
    page.on_port_scan_result(r2)
    assert len(page._port_findings) == 0


def test_port_scan_result_accumulates_across_hosts(page):
    r1 = _PortScanResult(
        host="h1",
        open_ports=[_PortResult(port=445, name="SMB", risk="HIGH")],
    )
    r2 = _PortScanResult(
        host="h2",
        open_ports=[_PortResult(port=23, name="Telnet", risk="HIGH")],
    )
    page.on_port_scan_result(r1)
    page.on_port_scan_result(r2)
    assert len(page._port_findings) == 2
    assert page._tile_ports._val_lbl.text() == "2"


def test_syn_scan_result_uses_port_number_fallback(page, monkeypatch):
    """SYNPortResult has no .risk attr — page falls back to HIGH_RISK_PORTS lookup."""
    monkeypatch.setattr(
        "modules.port_scanner.HIGH_RISK_PORTS", {3389, 445}
    )
    result = _SYNScanResult(
        host="h1",
        open_ports=[
            _SYNPortResult(port=3389, service="ms-wbt-server"),  # in HIGH_RISK_PORTS
            _SYNPortResult(port=80,   service="http"),            # not high-risk
        ],
    )
    page.on_port_scan_result(result)
    assert len(page._port_findings) == 1
    assert page._port_findings[0]["port"] == 3389


# ── on_cred_result ──────────────────────────────────────────────────────────────

def test_cred_result_with_flags_updates_tile(page):
    res = _CredResult(risk_flags=["Default SSH credentials accepted"])
    page.on_cred_result(res)
    assert page._tile_cred._val_lbl.text() == "1"


def test_cred_result_no_flags_shows_zero(page):
    res = _CredResult(risk_flags=[])
    page.on_cred_result(res)
    assert page._tile_cred._val_lbl.text() == "0"


def test_cred_scan_done_flag_set(page):
    assert not page._cred_scan_done
    page.on_cred_result(_CredResult())
    assert page._cred_scan_done


# ── MetricStore integration ─────────────────────────────────────────────────────

def test_cve_tile_shows_dash_when_no_store(page):
    assert page._tile_cves._val_lbl.text() == "—"


def test_cve_tile_shows_count_with_store(page_with_store):
    page, store = page_with_store
    store.list_cve_lifecycles.return_value = [
        {"cve_id": "CVE-2024-0001", "host": "192.168.1.1",
         "severity": "Critical", "cvss_score": 9.8, "state": "Open"},
        {"cve_id": "CVE-2024-0002", "host": "192.168.1.2",
         "severity": "High", "cvss_score": 7.5, "state": "Open"},
    ]
    page._load_metricstore_data()
    page._update_scan_kpis()
    assert page._tile_cves._val_lbl.text() == "2"  # 2 distinct hosts


def test_tls_tile_shows_zero_when_store_returns_empty(page_with_store):
    page, store = page_with_store
    store.query_cert_status.return_value = []
    page._load_metricstore_data()
    page._update_scan_kpis()
    assert page._tile_tls._val_lbl.text() == "0"


def test_tls_tile_counts_expired_certs(page_with_store):
    page, store = page_with_store
    cert = MagicMock()
    cert.is_expired     = True
    cert.is_self_signed = False
    cert.days_remaining = None
    cert.host           = "example.com"
    cert.port           = 443
    store.query_cert_status.return_value = [cert]
    page._load_metricstore_data()
    page._update_scan_kpis()
    assert page._tile_tls._val_lbl.text() == "1"


def test_tls_tile_counts_expiring_soon_cert(page_with_store):
    page, store = page_with_store
    cert = MagicMock()
    cert.is_expired     = False
    cert.is_self_signed = False
    cert.days_remaining = 14   # < 30 days
    cert.host           = "example.com"
    cert.port           = 443
    store.query_cert_status.return_value = [cert]
    page._load_metricstore_data()
    page._update_scan_kpis()
    assert page._tile_tls._val_lbl.text() == "1"


# ── Security findings table ─────────────────────────────────────────────────────

def test_scan_table_empty_on_startup(page):
    assert page._scan_table.rowCount() == 0
    assert page._scan_table.isHidden()       # table hidden when no data
    assert not page._scan_empty.isHidden()   # empty label not hidden when no data


def test_copy_scan_status_md_puts_markdown_on_clipboard(page):
    """RULE-T7: Copy-as-Markdown button copies a rendered table to the clipboard."""
    import time as _time
    page.update_scan_registry({
        "Port Scan (TCP)": {"state": "fresh", "ts": _time.time(),
                            "verdict": "2 open ports", "error": None},
    })
    page._copy_scan_status_md()
    clip = QApplication.clipboard()
    text = clip.text()
    assert text.startswith("## ")
    assert "| Port Scan (TCP) |" in text
    assert "2 open ports" in text
    assert page._copy_md_status.text() == "Copied to clipboard"


def test_scan_table_shows_port_finding(page):
    result = _PortScanResult(
        host="192.168.1.5",
        open_ports=[_PortResult(port=3389, name="RDP", risk="HIGH")],
    )
    page.on_port_scan_result(result)
    assert page._scan_table.rowCount() == 1
    assert page._scan_table.item(0, 0).text() == "Port"
    assert "3389" in page._scan_table.item(0, 3).text()


def test_scan_table_shows_cve_finding(page_with_store):
    page, store = page_with_store
    store.list_cve_lifecycles.return_value = [
        {"cve_id": "CVE-2024-9999", "host": "192.168.1.3",
         "severity": "Critical", "cvss_score": 9.8, "state": "Open"},
    ]
    page._load_metricstore_data()
    page._update_scan_table()
    assert page._scan_table.rowCount() == 1
    assert page._scan_table.item(0, 0).text() == "CVE"
    assert "CVE-2024-9999" in page._scan_table.item(0, 3).text()


def test_scan_table_shows_tls_finding(page_with_store):
    page, store = page_with_store
    cert = MagicMock()
    cert.is_expired     = True
    cert.is_self_signed = False
    cert.days_remaining = None
    cert.host           = "secure.example.com"
    cert.port           = 443
    store.query_cert_status.return_value = [cert]
    page._load_metricstore_data()
    page._update_scan_table()
    assert page._scan_table.rowCount() == 1
    assert page._scan_table.item(0, 0).text() == "TLS"
    assert "expired" in page._scan_table.item(0, 3).text().lower()


# ── F-41: grade ring ─────────────────────────────────────────────────────────────

def test_grade_card_exists(page):
    assert page._grade_ring is not None
    assert page._grade_verdict_lbl.text() == "No grade yet. Run a port scan to get one."


def test_grade_stays_idle_with_no_scans_run(page):
    page._update_security_grade()
    assert page._grade_ring._grade == "–"
    assert page._grade_verdict_lbl.text() == "No grade yet. Run a port scan to get one."


def test_grade_is_a_with_zero_findings_after_scan(page):
    page._port_scan_done = True
    page._port_findings = []
    page._update_security_grade()
    assert page._grade_ring._grade == "A"
    assert "No findings" in page._grade_verdict_lbl.text()


def test_grade_drops_with_high_risk_ports(page):
    page._port_scan_done = True
    page._port_findings = [{"host": "1.2.3.4", "port": 3389, "service": "RDP"}] * 3
    page._update_security_grade()
    # 3 findings * 10 = 30 (capped at 30) deducted -> score 70 -> grade C
    assert page._grade_ring._grade == "C"
    assert "3 finding(s)" in page._grade_verdict_lbl.text()


def test_grade_updates_automatically_after_port_scan_result(page):
    """F-41: the grade must update as part of the existing scan pipeline, not
    require a separate manual trigger."""
    result = _PortScanResult(
        host="192.168.1.5",
        open_ports=[_PortResult(port=3389, name="RDP", risk="HIGH")],
    )
    page.on_port_scan_result(result)
    assert page._grade_ring._grade != "–"


# ── F-42: click-to-navigate on findings tables ──────────────────────────────────

def test_click_port_row_navigates_to_port_scan(page):
    result = _PortScanResult(
        host="192.168.1.5",
        open_ports=[_PortResult(port=3389, name="RDP", risk="HIGH")],
    )
    page.on_port_scan_result(result)
    navigated = []
    page.navigate_to.connect(navigated.append)
    page._scan_table.cellClicked.emit(0, 3)
    assert navigated == ["Port Scan (TCP)"]


def test_click_cve_row_navigates_to_cve_lookup(page_with_store):
    page, store = page_with_store
    store.list_cve_lifecycles.return_value = [
        {"cve_id": "CVE-2024-9999", "host": "192.168.1.3",
         "severity": "Critical", "cvss_score": 9.8, "state": "Open"},
    ]
    page._load_metricstore_data()
    page._update_scan_table()
    navigated = []
    page.navigate_to.connect(navigated.append)
    page._scan_table.cellClicked.emit(0, 0)
    assert navigated == ["CVE Lookup"]


def test_click_tls_row_navigates_to_tls_exposure(page_with_store):
    page, store = page_with_store
    cert = MagicMock()
    cert.is_expired, cert.is_self_signed, cert.days_remaining = True, False, None
    cert.host, cert.port = "secure.example.com", 443
    store.query_cert_status.return_value = [cert]
    page._load_metricstore_data()
    page._update_scan_table()
    navigated = []
    page.navigate_to.connect(navigated.append)
    page._scan_table.cellClicked.emit(0, 2)
    assert navigated == ["TLS & Exposure"]


def test_click_threat_intel_row_navigates_to_threat_intel(page):
    page._findings_table.setRowCount(1)
    for col in range(5):
        page._findings_table.setItem(0, col, QTableWidgetItem("x"))
    navigated = []
    page.navigate_to.connect(navigated.append)
    page._findings_table.cellClicked.emit(0, 1)
    assert navigated == ["Threat Intel"]


# ── notify_scan_complete ────────────────────────────────────────────────────────

def test_notify_scan_complete_refreshes_scan_kpis(page):
    """notify_scan_complete pulls fresh MetricStore data without raising."""
    page.notify_scan_complete()


# ── on_scan_result ──────────────────────────────────────────────────────────────

def test_on_scan_result_stores_device_count(page):
    """Device count is stored for later use."""
    page.on_scan_result({"devices": [MagicMock(), MagicMock(), MagicMock()]})
    assert page._m1_device_count == 3


# ── UI structure ────────────────────────────────────────────────────────────────

def test_findings_tabs_has_two_tabs(page):
    assert page._findings_tabs.count() == 2
    assert page._findings_tabs.tabText(0) == "Security Findings"
    assert page._findings_tabs.tabText(1) == "Threat Intel"


def test_signals_exist(page):
    from PyQt6.QtCore import pyqtSignal  # noqa: F401 (verify no AttributeError)
    assert hasattr(page, "navigate_to")
    assert hasattr(page, "scan_requested")


# ── update_scan_registry ────────────────────────────────────────────────────────

def test_update_scan_registry_populates_table(page):
    import time
    from ui.pages.security_overview_page import _AUDIT_SCAN_LABELS
    registry = {
        "Port Scan (TCP)": {"state": "fresh", "ts": time.time() - 60,
                            "verdict": "2 open ports", "error": None},
        "CVE Lookup":      {"state": "never", "ts": 0,
                            "verdict": None, "error": None},
    }
    page.update_scan_registry(registry)
    assert page._scan_status_table is not None
    assert page._scan_status_table.rowCount() == len(_AUDIT_SCAN_LABELS)


def test_update_scan_registry_fresh_then_stale(page):
    import time
    from ui.pages.security_overview_page import _AUDIT_SCAN_LABELS
    page.update_scan_registry({
        "Port Scan (TCP)": {"state": "fresh", "ts": time.time() - 10,
                            "verdict": "OK", "error": None},
    })
    page.update_scan_registry({
        "Port Scan (TCP)": {"state": "stale", "ts": time.time() - 7201,
                            "verdict": "OK", "error": None},
    })
    # Table should still have all rows — no crash on multiple updates
    assert page._scan_status_table.rowCount() == len(_AUDIT_SCAN_LABELS)


# ── L3: not_testable scan state (Sprint 5a) ─────────────────────────────────────

def test_state_labels_and_colors_include_not_testable():
    from ui.pages.security_overview_page import _STATE_LABELS, _STATE_COLORS
    assert _STATE_LABELS["not_testable"] == "Could not test"
    assert _STATE_COLORS["not_testable"] == "VIOLET"


def test_scan_status_table_shows_could_not_test_pill(page):
    import time
    page.update_scan_registry({
        "Port Scan (TCP)": {
            "state": "not_testable", "ts": time.time(),
            "verdict": None,
            "error": "All 1000 probed port(s) were filtered.",
        },
    })
    pill = page._scan_status_table.cellWidget(0, 1)
    assert pill.text() == "Could not test"


def test_grade_excludes_not_testable_port_scan_from_score(page):
    """A blocked Port Scan must not count as '0 findings = clean' — its dims
    entry is excluded from the score math entirely (per L3 design)."""
    page._port_scan_done = True
    page._port_findings = [{"host": "1.2.3.4", "port": 3389, "service": "RDP"}] * 3
    page._cred_scan_done = True
    page._cred_flags = []
    page._scan_registry_data = {
        "Port Scan (TCP)": {"state": "not_testable", "ts": 0, "verdict": None, "error": "blocked"},
    }
    page._update_security_grade()
    # Only the cred dim (0 findings) counts -> score 100 -> grade A, not the
    # C that the 3 (excluded) port findings would otherwise have produced.
    assert page._grade_ring._grade == "A"


def test_grade_verdict_gets_coverage_caveat_when_check_not_testable(page):
    page._cred_scan_done = True
    page._cred_flags = []
    page._scan_registry_data = {
        "Port Scan (TCP)": {"state": "not_testable", "ts": 0, "verdict": None, "error": "blocked"},
    }
    page._update_security_grade()
    # S6: _AUDIT_SCAN_LABELS grew from 9 to 16 entries when the 7 pages that
    # were wired-but-cardless (CVE Tracker, DHCP Rogue Monitor, Device Risk
    # Score, Windows Shares (SMB), Recon Plugins, Private Endpoint Check,
    # Cloud Metadata Probe) were reconciled onto the Scan Status card.
    assert "1 of 16 checks could not run in this environment" in page._grade_verdict_lbl.text()


def test_grade_verdict_has_no_caveat_when_nothing_not_testable(page):
    page._port_scan_done = True
    page._port_findings = []
    page._scan_registry_data = {
        "Port Scan (TCP)": {"state": "fresh", "ts": 0, "verdict": "clean", "error": None},
    }
    page._update_security_grade()
    assert "could not run" not in page._grade_verdict_lbl.text()


# ── S7: grade dimensions must not count on store-presence alone ────────────────

def test_cve_dimension_not_counted_when_cve_lookup_never_ran(page_with_store):
    """The exact live-DB shape confirmed in Phase 2: a profile that has only
    ever run Port Scan (TCP) must not have cve_lifecycle rows silently
    counted as a checked-clean dimension -- CVE Lookup's own Scan Status row
    reads 'Never run' on the same page."""
    page, store = page_with_store
    store.list_cve_lifecycles.return_value = [
        {"cve_id": "CVE-2024-0001", "host": "192.168.1.1",
         "severity": "Critical", "cvss_score": 9.8, "state": "Open"},
    ]
    page._load_metricstore_data()
    page._port_scan_done = True
    page._port_findings = []
    page._scan_registry_data = {
        "Port Scan (TCP)": {"state": "fresh", "ts": 0, "verdict": "clean", "error": None},
    }
    page._update_security_grade()
    # Only the port dimension (0 findings) counts -> score 100 -> grade A,
    # not the C the 1 (wrongly-counted) CVE finding would otherwise produce.
    assert page._grade_ring._grade == "A"


def test_cve_dimension_counted_once_cve_lookup_has_run(page_with_store):
    page, store = page_with_store
    store.list_cve_lifecycles.return_value = [
        {"cve_id": "CVE-2024-0001", "host": "192.168.1.1",
         "severity": "Critical", "cvss_score": 9.8, "state": "Open"},
        {"cve_id": "CVE-2024-0002", "host": "192.168.1.2",
         "severity": "High", "cvss_score": 7.5, "state": "Open"},
    ]
    page._load_metricstore_data()
    page._scan_registry_data = {
        "CVE Lookup": {"state": "fresh", "ts": 0, "verdict": "2 CVEs found", "error": None},
    }
    page._update_security_grade()
    # 2 distinct hosts * 10 = 20 deducted -> score 80 -> grade B
    assert page._grade_ring._grade == "B"


def test_tls_dimension_not_counted_when_tls_exposure_never_ran(page_with_store):
    page, store = page_with_store
    cert = MagicMock()
    cert.is_expired     = True
    cert.is_self_signed = False
    cert.days_remaining = None
    cert.host           = "example.com"
    cert.port           = 443
    store.query_cert_status.return_value = [cert]
    page._load_metricstore_data()
    page._port_scan_done = True
    page._port_findings = []
    page._scan_registry_data = {
        "Port Scan (TCP)": {"state": "fresh", "ts": 0, "verdict": "clean", "error": None},
    }
    page._update_security_grade()
    assert page._grade_ring._grade == "A"


# ── per-tool finding counts ─────────────────────────────────────────────────────

def test_port_scan_result_updates_findings(page):
    result = _PortScanResult(
        host="192.168.1.1",
        open_ports=[_PortResult(port=3389, name="RDP", risk="HIGH")],
    )
    page.on_port_scan_result(result)
    assert len(page._port_findings) == 1


def test_cred_result_updates_flags(page):
    res = _CredResult(risk_flags=["Weak password"])
    page.on_cred_result(res)
    assert page._cred_scan_done  # confirms the handler ran without error


# ── V6 Sprint 3: Scheduled Posture Scans card ────────────────────────────────

def test_posture_toggles_default_off(page):
    assert page._posture_checks["port_sweep"].isChecked() is False
    assert page._posture_checks["cve_recheck"].isChecked() is False
    assert page._posture_checks["exposure_check"].isChecked() is False
    assert page._posture_checks["arp_watch"].isChecked() is False
    assert page._posture_checks["dhcp_watch"].isChecked() is False


def test_toggling_arp_watch_checkbox_persists_and_emits(page):
    from PyQt6.QtCore import QSettings
    received = []
    page.posture_scheduling_changed.connect(lambda key, enabled: received.append((key, enabled)))

    page._posture_checks["arp_watch"].setChecked(True)

    assert received == [("arp_watch", True)]
    qs = QSettings("NetSentinel", "NetSentinel")
    assert qs.value("posture/arp_watch_enabled", False, type=bool) is True
    qs.remove("posture/arp_watch_enabled")


def test_toggling_posture_checkbox_persists_and_emits(page):
    from PyQt6.QtCore import QSettings
    received = []
    page.posture_scheduling_changed.connect(lambda key, enabled: received.append((key, enabled)))

    page._posture_checks["port_sweep"].setChecked(True)

    assert received == [("port_sweep", True)]
    qs = QSettings("NetSentinel", "NetSentinel")
    assert qs.value("posture/port_sweep_enabled", False, type=bool) is True


# ── Unresolved Security Alerts card ──────────────────────────────────────────

def test_unacked_alerts_table_empty_with_no_store(page):
    assert page._unacked_alerts_table.rowCount() == 0
    assert page._unacked_alerts_table.isHidden()
    assert not page._unacked_alerts_empty_lbl.isHidden()


def test_unacked_alerts_table_populates_from_store(page_with_store):
    page, store = page_with_store
    store.get_unacked_alerts.return_value = [
        {"id": 1, "rule_name": "Rogue DHCP Server", "host": "192.168.1.50",
         "severity": "CRITICAL", "ts": 1000, "rule_type": "ROGUE_DHCP"},
    ]
    page._load_unacked_alerts()
    page._rebuild_unacked_alerts_table()
    assert page._unacked_alerts_table.rowCount() == 1
    assert page._unacked_alerts_table.item(0, 0).text() == "Rogue DHCP Server"
    assert page._unacked_alerts_table.item(0, 1).text() == "192.168.1.50"
    store.get_unacked_alerts.assert_called_with(rule_types=SECURITY_RELEVANT_RULE_TYPES)


def test_ack_button_calls_acknowledge_alert_and_removes_row(page_with_store):
    """RULE-T7: clicking Acknowledge must round-trip to MetricStore.acknowledge_alert,
    remove the row locally, and emit alert_acknowledged so app.py can refresh the badge."""
    page, store = page_with_store
    store.get_unacked_alerts.return_value = [
        {"id": 42, "rule_name": "New Open Port", "host": "192.168.1.5",
         "severity": "HIGH", "ts": 1000, "rule_type": "NEW_OPEN_PORT"},
    ]
    page._load_unacked_alerts()
    page._rebuild_unacked_alerts_table()
    assert page._unacked_alerts_table.rowCount() == 1

    received = []
    page.alert_acknowledged.connect(lambda: received.append(True))

    btn = page._unacked_alerts_table.cellWidget(0, 4)
    btn.click()

    store.acknowledge_alert.assert_called_once_with(42)
    assert page._unacked_alerts_table.rowCount() == 0
    assert received == [True]


def test_posture_toggle_restores_from_qsettings(monkeypatch):
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication
    qs = QSettings("NetSentinel", "NetSentinel")
    qs.setValue("posture/cve_recheck_enabled", True)
    monkeypatch.setattr("ui.pages.security_overview_page._THREAT_OK", False)

    from ui.pages.security_overview_page import SecurityOverviewPage
    w = SecurityOverviewPage(store=None, parent=None)
    try:
        assert w._posture_checks["cve_recheck"].isChecked() is True
    finally:
        w._refresh_timer.stop()
        w.deleteLater()
        qs.remove("posture/cve_recheck_enabled")
        app = QApplication.instance()
        if app:
            for _ in range(3):
                app.processEvents()


def test_scan_status_shows_every_scan_name_in_full(page):
    """First-run plan, Phase 4: "Exposed to ...", "Full Device ..." were cut in the Scan column."""
    from PyQt6.QtWidgets import QApplication
    from ui.pages.security_overview_page import _AUDIT_SCAN_LABELS
    from ui.styles import MAIN_STYLE, get_app_qss, _suspend_repaints
    app = QApplication.instance()
    with _suspend_repaints():       # the cell padding lives in the app's stylesheet
        app.setStyleSheet(MAIN_STYLE + get_app_qss())
    try:
        _check_scan_names_fit(page, _AUDIT_SCAN_LABELS)
    finally:
        with _suspend_repaints():
            app.setStyleSheet("")


def _check_scan_names_fit(page, _AUDIT_SCAN_LABELS):
    from PyQt6.QtTest import QTest
    page.resize(1077, 800)
    page.update_scan_registry({label: {"state": "fresh", "ts": 1.0, "verdict": "Clean"}
                               for label in _AUDIT_SCAN_LABELS})
    page.show()
    QTest.qWait(50)
    t = page._scan_status_table
    fm = t.fontMetrics()
    widest = max(fm.horizontalAdvance(t.item(r, 0).text()) for r in range(t.rowCount()))
    # What a cell spends besides its text, from the style: the QSS padding, the delegate's
    # text margin on each side and the grid line (a "+ 12" guess was short on Windows).
    from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem
    idx = t.model().index(0, 0)
    opt = QStyleOptionViewItem()
    # The table's own delegate was created in C++, and PyQt refuses a protected call on it
    # outside Windows. A delegate created here is the same QStyledItemDelegate.
    assert type(t.itemDelegate()) is QStyledItemDelegate
    delegate = QStyledItemDelegate(t)
    delegate.initStyleOption(opt, idx)
    delegate.deleteLater()
    opt.rect = t.visualRect(idx)
    text_rect = t.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, t)
    margin = t.style().pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, t) + 1
    overhead = opt.rect.width() - text_rect.width() + 2 * margin + 1
    assert t.columnWidth(0) >= widest + overhead, (t.columnWidth(0), widest, overhead)
    page.close()
