"""Buttons that can be trusted (refinement plan, session 4).

Measured in v2.9.1: 343 of 413 buttons looked the same switched off as on, Stop was on in seven
tools that did not run, five pages had two start buttons for one thing, and Speed Test's own was
off the screen of a laptop. Each promise is measured on every page of the real window
(tests/_button_states_child.py, RULE-TP4-DASH); the tests below say how it is kept.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QObject, pyqtSignal  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

_CHILD = Path(__file__).with_name("_button_states_child.py")
_NAMES = re.findall(r"^def (test_\w+)", _CHILD.read_text(encoding="utf-8"), re.M)


@pytest.mark.slow
@pytest.mark.parametrize("name", _NAMES)
def test_in_the_real_window(name):
    proc = subprocess.run(
        [sys.executable, str(_CHILD), name], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=290,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout[-6000:] + proc.stderr[-4000:]


# ── The look of a button that cannot be used ──────────────────────────────────

@pytest.fixture(params=["Midnight Pro", "Arctic Clean"])
def theme(request, qt_app):
    from ui import styles as _s
    was, sheet = _s.get_active_theme_name(), qt_app.styleSheet()
    _s.apply_theme(request.param)
    qt_app.setStyleSheet(_s.MAIN_STYLE)
    yield _s
    _s.apply_theme(was)
    qt_app.setStyleSheet(sheet)


def _pictures(button) -> list:
    button.resize(120, 28)
    shots = []
    for on in (True, False):
        button.setEnabled(on)
        shots.append(button.grab().toImage())
    return shots


@pytest.mark.parametrize("sheet", [
    "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none; }}",
    "QPushButton {{ background-color:{BG_CARD}; color:{ACCENT}; border:1px solid {ACCENT}; }}",
    "QPushButton {{ background:transparent; color:{ACCENT}; border:none; }}",
    "QPushButton {{ background:transparent; color:{TEXT_MUTED}; border:none; }}",       # quiet already
    "QPushButton {{ background:{RED}; color:{WHITE}; }}QPushButton:hover {{ background:{RED_HOVER}; }}",
    "color:{ACCENT}; background:{BG_CARD}; border:1px solid {ACCENT};",                 # no selector
    "QPushButton {{ color:{NAV_BAR_FG}; }}QPushButton:disabled {{ color:{NAV_BAR_OFF}; }}",      # the dark bars
    "",                                                                               # the app's own look
])
def test_a_button_looks_different_when_it_is_off(theme, sheet):
    button = QPushButton("Run")
    if sheet:
        theme.themed_ss(button, sheet)
    on, off = _pictures(button)
    assert on != off
    button.deleteLater()


def test_the_refresh_button_too(theme):
    button = QPushButton("Refresh")
    button.setObjectName("btnNetRefresh")
    on, off = _pictures(button)
    assert on != off
    assert button.sizeHint().height() <= 34, "it was 52 px high, twice its neighbours"
    button.deleteLater()


def test_a_main_button_loses_its_colour_and_a_quiet_one_gets_none(theme):
    filled = theme.qss_button(f"QPushButton {{ background:{theme.ACCENT}; color:{theme.WHITE}; }}")
    quiet = theme.qss_button(f"QPushButton#a, QPushButton#b {{ background:{theme.BG_CARD}; color:{theme.ACCENT}; }}")
    assert f"background:{theme.BTN_DISABLED_BORDER}" in filled.split(":disabled")[1]
    assert "background" not in quiet.split(":disabled")[-1]
    assert "QPushButton#a:disabled, QPushButton#b:disabled" in quiet


def test_a_sheet_with_its_own_rule_and_one_without_any_are_left_alone(theme):
    own = "QPushButton { color:red; } QPushButton:disabled { color:blue; }"
    assert theme.qss_button(own) == own and theme.qss_button("") == ""


# ── Start and Stop say what is true ───────────────────────────────────────────

class _Worker(QObject):
    """Stands in for every worker: it runs from start() until stop() or end()."""
    finished = pyqtSignal()
    made: list = []

    def __init__(self, *_a, **_k):
        super().__init__()
        self.running = False
        _Worker.made.append(self)

    def __getattr__(self, name):            # result, status, error, snapshot, ...
        if name.startswith("__"):
            raise AttributeError(name)
        return MagicMock()

    def isRunning(self):
        return self.running

    def start(self):
        self.running = True

    def end(self):
        self.running = False
        self.finished.emit()

    def stop(self):
        self.end()

    def wait(self, *_a):
        return True


def _host():
    from ui.tabs_analysis import _AnalysisTabsMixin
    from ui.tabs_monitors import _MonitorTabsMixin
    from ui.tabs_recon import _ReconTabsMixin

    class _Host(_MonitorTabsMixin, _ReconTabsMixin, _AnalysisTabsMixin, QWidget):
        _iot_progress, _iot_ready = pyqtSignal(int, str), pyqtSignal(int, object)
        _iot_failed = pyqtSignal(int, object)
        _arp_worker = _bw_worker = _sched_worker = _syn_worker = _udp_worker = None
        _cred_worker = _discovery_worker = _smb_worker = _alert_engine = _store = None
        _net_info: dict = {}
        _net_env = NS(kind="home")
        _offenders_path = ""

    host = _Host()
    host._m1_result = {"devices": [NS(ip="192.168.1.20", mac="00:11:32:00:00:20", hostname="nas", vendor="")]}
    for name in ("_nav_set_scan_state", "_save_monitor_state", "_push_monitor_pills", "_nav_rail_go_to",
                 "_record_recent_action", "_on_syn_result", "_on_udp_result", "_on_cred_result",
                 "_on_discovery_result", "_on_smb_result"):
        setattr(host, name, MagicMock())
    return host


# page, its tab builder, the worker it starts, how it is started, Stop, the field that needs an address
_TOOLS = [
    ("Bandwidth Usage", "_build_bandwidth_tab", "BandwidthWorker", "_start_bandwidth_monitor", "Stop", ""),
    ("Scheduled Scans", "_build_scheduler_tab", "SchedulerWorker", "_start_scheduler", "Stop", ""),
    ("ARP Spoof Watch", "_build_arp_monitor_tab", "ARPMonitorWorker", "_start_arp_monitor", "", ""),
    ("Port Scan (TCP)", "_build_recon_syn_tab", "SYNScanWorker", "_start_syn_scan", "Stop", "_syn_host"),
    ("Port Scan (UDP)", "_build_recon_udp_tab", "UDPScanWorker", "_start_udp_scan", "", "_udp_host"),
    ("Login Test", "_build_recon_cred_tab", "CredentialedScanWorker", "_start_cred_scan", "Stop", "_cred_host"),
    ("Full Device Discovery", "_build_recon_discovery_tab", "CombinedDiscoveryWorker", "_start_discovery", "Stop", ""),
    ("Windows Shares (SMB)", "_build_recon_smb_tab", "SMBEnumWorker", "_start_smb_enum", "Stop", "_smb_host"),
]


def _starts_and_stops(page: QWidget) -> tuple[list, list]:
    words = {b: b.text().lstrip("▶■⏹ ") for b in page.findChildren(QPushButton)}
    stops = [b for b, w in words.items() if w.startswith("Stop")]
    starts = [b for b, w in words.items() if w.split(" ")[0] in ("Start", "SYN", "UDP", "Run", "Enumerate")]
    return starts, stops


@pytest.mark.parametrize("name, build, worker, start, stop, field", _TOOLS, ids=[t[0] for t in _TOOLS])
@pytest.mark.parametrize("ends", ["by itself", "with Stop"])
def test_start_and_stop_follow_what_runs(name, build, worker, start, stop, field, ends, monkeypatch, qt_app):
    monkeypatch.setattr(f"workers.scan_worker.{worker}", _Worker)
    host = _host()
    page = getattr(host, build)()
    if field:
        getattr(host, field).setText("192.168.1.20")
    starts, stops = _starts_and_stops(page)
    assert starts and bool(stops) == bool(stop), name

    def shown() -> tuple:
        return {b.isEnabled() for b in starts}, {b.isEnabled() for b in stops}
    assert shown() == ({True}, {False} if stop else set()), "at rest there is nothing to stop"
    getattr(host, start)()
    running = _Worker.made[-1]
    assert running.running and shown() == ({False}, {True} if stop else set())
    if stop:
        assert not stops[0].isHidden(), "Stop is there while it runs, start panel or not"
    if stop and ends == "with Stop":
        stops[0].click()
    else:
        running.end()
    for _ in range(3):
        QApplication.processEvents()
    assert not running.running and shown() == ({True}, {False} if stop else set())
    page.deleteLater()
    host.deleteLater()


def test_iot_behaviour_follows_its_two_runs(monkeypatch, qt_app):
    import threading
    import modules.iot_baseline     # noqa: F401 — loads scapy, which needs the real Thread
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)
    host = _host()
    page = host._build_iot_baseline_tab()
    buttons = {b.text().lstrip("⏹ ").split(" ")[0]: b for b in page.findChildren(QPushButton)}
    learn, monitor, stop = buttons["Learn"], buttons["Start"], buttons["Stop"]
    assert (learn.isEnabled(), monitor.isEnabled(), stop.isEnabled()) == (True, True, False)

    host._run_iot_learn()
    assert (learn.isEnabled(), stop.isEnabled()) == (False, False), "learning takes a minute and has no Stop"
    host._iot_failed.emit(host._iot_learn_run, RuntimeError("no Npcap"))
    assert learn.isEnabled()

    host._run_iot_monitor()
    assert (monitor.isEnabled(), stop.isEnabled()) == (False, True)
    stop.click()
    assert (monitor.isEnabled(), stop.isEnabled()) == (True, False)
    host._run_iot_monitor()
    host._iot_ready.emit(host._iot_monitor_run, {})         # nothing was learned yet
    assert (monitor.isEnabled(), stop.isEnabled()) == (True, False)
    page.deleteLater()
    host.deleteLater()


# ── One start button for one thing ────────────────────────────────────────────

def test_the_start_panel_has_the_only_start_button(qt_app):
    from ui.tabs_helpers import RunButtons, _empty_state_widget
    page, stack = QWidget(), QStackedWidget()
    stack.addWidget(_empty_state_widget("◆", "Nothing yet", "", "Start", lambda: None))
    stack.addWidget(QLabel("figures"))
    start, stop = QPushButton("Start"), QPushButton("Stop")
    lay = QVBoxLayout(page)
    for w in (start, stop, stack):
        lay.addWidget(w)
    buttons = RunButtons(start, stop, stack)
    panel = stack.widget(0).findChild(QPushButton)

    def shown() -> tuple:
        return not start.isHidden(), not stop.isHidden(), panel.isEnabled()
    assert shown() == (False, False, True)
    worker = _Worker()
    buttons.follow(worker)
    assert shown() == (False, True, False), "it runs, but has no figures yet"
    stack.setCurrentIndex(1)
    assert shown()[:2] == (True, True) and not start.isEnabled() and stop.isEnabled()
    worker.end()
    assert start.isEnabled() and not stop.isEnabled() and shown()[:2] == (True, True)
    stack.setCurrentIndex(0)
    buttons.set_possible(False)
    assert shown() == (False, False, False), "this PC cannot run it at all"
    page.deleteLater()


def test_app_traffic_starts_from_its_panel_and_stops_from_the_top(monkeypatch, qt_app):
    monkeypatch.setattr("workers.app_traffic_worker.AppTrafficWorker", _Worker)
    from ui.pages.app_traffic_page import AppTrafficPage
    page = AppTrafficPage()
    panel, top = page._panel_btn, page._toggle_btn
    assert top.isHidden() and panel.isEnabled()
    panel.click()
    assert page._running and not top.isHidden() and "Stop" in top.text()
    assert not panel.isEnabled(), "a second press stopped what the first had started"
    top.click()
    assert not page._running and top.isHidden() and panel.isEnabled()
    page.deleteLater()


def test_dhcp_leases_has_one_button_and_it_is_off_while_it_scans(monkeypatch, qt_app):
    from modules.dhcp_lease_scanner import DhcpLease
    monkeypatch.setattr("ui.pages.dhcp_lease_page.DhcpLeaseWorker", _Worker)
    from ui.pages.dhcp_lease_page import DhcpLeasePage
    page = DhcpLeasePage()
    panel = page._content_stack.widget(0).findChild(QPushButton)
    assert page._refresh_btn.isHidden() and panel.isEnabled()
    panel.click()
    assert not panel.isEnabled() and "Scanning" in page._status_lbl.text()
    page._on_result([DhcpLease(ip="192.168.1.20", mac="00:11:32:00:00:20", hostname="nas")])
    assert not page._refresh_btn.isHidden() and page._refresh_btn.isEnabled()
    page.deleteLater()


def test_config_snapshots_has_one_button_and_it_is_off_while_it_runs(monkeypatch, qt_app):
    monkeypatch.setattr("ui.pages.baseline_page._SnapshotWorker", _Worker)
    from ui.pages.baseline_page import BaselinePage
    page = BaselinePage()
    page._refresh_table()           # as with the app's store, which holds none yet
    panel, own = page._panel_btn, page._btn_take
    assert own.isHidden() and page._btn_delete.isHidden() and panel.isEnabled()
    panel.click()
    assert not panel.isEnabled() and panel.text() == "Scanning…"
    page._on_scan_error("no network")
    assert panel.isEnabled() and panel.text() == "Take First Snapshot"
    page._snapshots = [NS(id=1, ts=0, label="", devices=[])]
    page._refresh_table()
    assert not own.isHidden() and not page._btn_delete.isHidden() and page._empty_lbl.isHidden()
    page.deleteLater()


# ── Start panels ──────────────────────────────────────────────────────────────

def test_the_button_of_a_start_panel_comes_before_its_explanation(qt_app):
    """At the end of the card it was below the edge of a small laptop's window."""
    from ui.widgets.empty_state_card import EmptyStateCard
    card = EmptyStateCard("◆", "Nothing yet", "What it shows. " * 8, "Why it matters. " * 8, "Start")
    card.resize(600, 200)
    card.show()
    QApplication.processEvents()
    button = card.findChild(QPushButton)
    first = next(lbl for lbl in card.findChildren(QLabel) if lbl.text() == "What this page shows")
    assert button.mapTo(card, button.rect().bottomLeft()).y() < first.mapTo(card, first.rect().topLeft()).y()
    assert button.visibleRegion().boundingRect().height() == button.height(), "whole, in 200 px"
    card.close()
    card.deleteLater()


def test_the_small_start_panel_has_the_same_order(qt_app):
    from ui.tabs_helpers import _empty_state_widget
    panel = _empty_state_widget("◆", "Nothing yet", "What it shows. " * 8, "Start", lambda: None)
    panel.resize(600, 260)
    panel.show()
    QApplication.processEvents()
    title, text = panel.findChildren(QLabel)[1:]
    button = panel.findChild(QPushButton)
    assert title.y() < button.y() < text.y()
    panel.close()
    panel.deleteLater()


@pytest.mark.parametrize("page_class, module", [
    ("SyslogPage", "ui.pages.syslog_page"), ("SnmpTrapPage", "ui.pages.snmp_trap_page")])
def test_a_page_that_fills_by_itself_has_no_button_that_does_nothing(page_class, module, qt_app):
    import importlib
    from ui.widgets.empty_state_card import EmptyStateCard
    page = getattr(importlib.import_module(module), page_class)()
    card = page.findChild(EmptyStateCard)
    assert card.findChildren(QPushButton) == []
    assert any("by themselves" in lbl.text() for lbl in card.findChildren(QLabel))
    page.deleteLater()
