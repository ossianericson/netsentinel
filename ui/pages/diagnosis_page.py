"""
One-click 'What's Wrong?' diagnosis page.

Three internal states managed via a QStackedWidget:
  0 — idle:    single 'Run Diagnosis' button
  1 — running: progress bar + step label + Cancel button
  2 — done:    verdict card + up to 5 finding cards + Run Again button
"""

from __future__ import annotations

import json as _json
import sys
import time as _t
from typing import Optional

import datetime as _dt

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea,
    QStackedWidget, QVBoxLayout, QWidget,
)

from modules.metric_store import MetricStore
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import export_failed, show_worker_error
from ui.npcap_banner import on_linux
from ui.styles import (
    alpha,
)
from ui.widgets.device_detail_pane import _wire_close_icon
from ui.widgets.jargon_tooltip import JargonTooltip
from ui.widgets.review_card import ReviewCard
from ui.dialog_utils import run_dialog


_DURATION_HINTS = {
    "default":  "Takes about 30 seconds.",
    "noconn":   "Takes about 30 seconds, and up to a minute when nothing answers.",
    "dropping": ("Takes about 3 minutes — it watches your connection for 2 minutes to catch "
                 "drops as they happen. You can stop the watch early."),
    "slow":     ("Takes about 2 minutes — it watches your connection for 1 minute, because a "
                 "slow connection is often one that keeps stalling. You can stop the watch early."),
}
# "Something else…" runs the same diagnosis as "slow" (see _start), watch included.
_DURATION_HINTS["other"] = _DURATION_HINTS["slow"]
_WATCH_SYMPTOMS = frozenset({"dropping", "slow", "other"})


def _configured_modem_host() -> Optional[str]:
    """Address of a modem configured in the Hardware Hub, if any.

    Lets the connection watch tell "router dropping" from "modem/ISP dropping"
    even when the modem is not at a well-known address. Best-effort: the watch
    falls back to probing common modem addresses when this returns None.
    """
    try:
        from pathlib import Path as _Path
        from ui.widgets.hub_helpers import _load_instances
        for inst in _load_instances():
            hay = f"{inst.get('name', '')} {_Path(inst.get('path', '')).stem}".lower()
            ip = (inst.get("ip") or "").strip()
            if ip and ("modem" in hay or "zte" in hay):
                return ip
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).debug("modem lookup failed", exc_info=True)
    return None

# Maps finding category names to the primary glossary term to show inline
_CATEGORY_TERM: dict[str, str] = {
    "DNS Resolution Failure":                    "DNS",
    "DNS Leak Detected":                         "DNS",
    "High Jitter — Unstable Latency":            "Jitter",
    "Rogue Network Bridge":                      "STP",
    "Broadcast Storm":                           "Broadcast Storm",
    "Chronic Connectivity Loss":                 "Packet Loss",
}

_SEV_COLOR_NAME = {
    "CRITICAL": "RED",
    "HIGH":     "RED",
    "MEDIUM":   "AMBER",
    "LOW":      "GREEN",
    "INFO":     "ACCENT",
}


def _sev_color(sev: str) -> str:
    return getattr(_s, _SEV_COLOR_NAME.get(sev, "ACCENT"))


# CorrelatedFinding severity → the canonical UI label (RULE-A3: Info, Warning,
# High, Critical). The raw words — and MEDIUM/LOW, which are no UI label at all —
# are never shown to the user.
_SEV_LABEL = {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Warning",
              "LOW": "Info", "INFO": "Info"}


def _sev_label(sev: str) -> str:
    return _SEV_LABEL.get((sev or "").upper(), "Info")

# Maps CorrelatedFinding.category → (button label, navigate_to target)
_CTA_MAP: dict[str, tuple[str, str]] = {
    "DNS Resolution Failure":                    ("Run DNS lookup →",          "DNS & Stability"),
    "DNS Leak Detected":                         ("Check DNS & Stability →",   "DNS & Stability"),
    "Chronic Connectivity Loss":                 ("Check Availability →",      "DNS & Stability"),
    "High Jitter — Unstable Latency":            ("Check Live Bandwidth →",    "Bandwidth Usage"),
    "Very Low Download Speed":                   ("Run Speed Test →",          "Speed Test"),
    "External ISP Issue":                        ("Open DNS & Stability →",    "DNS & Stability"),
    "Local Network / Router Unreachable":        ("Check Live Bandwidth →",    "Bandwidth Usage"),
    "Broadcast Storm":                           ("Open Broadcast Storm →",    "Broadcast Storm"),
    "Degraded IoT Device — Excessive Broadcasting": ("Open IoT Behaviour →",  "IoT Behaviour"),
    "Rogue Network Bridge":                      ("Open Rogue Bridge (STP) →", "Rogue Bridge (STP)"),
}

_REMEDIATION: dict[str, list[str]] = {
    "DNS Resolution Failure": [
        "1. Restart your router: it usually answers the name lookups of every device.",
        "2. If that does not help, run the DNS Benchmark (DNS & Stability) to find the resolver that answers fastest on your network, then set it as the DNS server on your router's settings page. This fixes every device on your network at once.",
        "3. If no DNS server answers at all, test once without a VPN or security program, then contact your ISP.",
        "4. After the fix, go to DNS & Stability in NetSentinel and run a fresh test to confirm.",
    ],
    "DNS Leak Detected": [
        "1. Check your VPN settings — leaks often occur when split tunnelling is enabled.",
        "2. Use the DNS servers your VPN provides, or a resolver that supports DNS-over-HTTPS (DoH).",
        "3. Verify with dnsleaktest.com after each change.",
    ],
    "Chronic Connectivity Loss": [
        "1. NetSentinel checks your connection every minute. Availability History shows every drop.",
        "2. Check all cable connections between your device, switch, and router.",
        "3. Look for interference on 2.4 GHz Wi-Fi — switch to 5 GHz if possible.",
        "4. If only one device is affected, try a different cable or switch to wired Ethernet.",
    ],
    "High Jitter — Unstable Latency": [
        "1. Run a speed test — high jitter often signals congestion on the WAN link.",
        "2. On Wi-Fi, move closer to the AP or switch bands (5 GHz for lower latency).",
        "3. Check QoS settings on your router and prioritise interactive traffic.",
        "4. If on a shared connection, identify bandwidth-hungry devices in Bandwidth Usage.",
    ],
    "Very Low Download Speed": [
        "1. Run the Speed Test page to confirm the result.",
        "2. Compare against your plan speed — if far below, restart the modem.",
        "3. Check for other heavy users or devices (torrents, backups) in Bandwidth Usage.",
        "4. If the problem persists, contact your ISP with test results.",
    ],
    "External ISP Issue": [
        "1. Power-cycle your modem (unplug, wait 30 s, replug).",
        "2. Test from a different device to confirm it's not device-specific.",
        "3. Check your ISP's status page for outages in your area.",
        "4. If your modem has a status page, look for red indicators on the WAN port.",
    ],
    "Local Network / Router Unreachable": [
        "1. Check the physical connection between your device and the router.",
        "2. Disconnect from Wi-Fi and reconnect, or unplug and replug the Ethernet cable.",
        "3. Reboot the router.",
        "4. If the router admin page is also unreachable, factory-reset it.",
    ],
    "Broadcast Storm": [
        "1. Open the Broadcast Storm page to see which devices are flooding.",
        "2. Disconnect suspect devices one at a time until the storm stops.",
        "3. Check for bridging loops — a switch or access point may be creating a cycle.",
        "4. Enable Spanning Tree Protocol (STP) on your managed switches.",
    ],
    "Degraded IoT Device — Excessive Broadcasting": [
        "1. Identify the MAC in IoT Behaviour and power-cycle that device.",
        "2. If it continues flooding after a reboot, isolate it on a VLAN.",
        "3. Check for firmware updates for the device.",
    ],
    "Rogue Network Bridge": [
        "1. Open Rogue Bridge (STP) to see which device sent BPDUs.",
        "2. Disconnect it if it is not a managed switch.",
        "3. Enable BPDU Guard on switch ports that connect end devices.",
    ],
}

_IDLE    = 0
_RUNNING = 1
_DONE    = 2


# NOTE: a `_svc_result_to_diag()` translation layer (plus `_SvcFinding`,
# `_SynthDiagResult` and two failure-layer lookup tables) lived here until
# v2.2.6. It rendered a ServiceDiagnosticResult inline as a synthetic finding
# on this page -- a design superseded before release by the navigate-away one
# that actually shipped: the `service_unreachable` symptom emits
# `service_diag_requested`, and `tabs.py::_on_service_page_diagnose()` opens
# the dedicated Service Diagnostics page instead. The cluster had no caller
# outside tests/test_sprint5_integration.py, whose header advertised it as an
# *integration* test while nothing integrated it (RULE-DBG5's shape at feature
# scale). Its two exclusive categories ("Service Outage", "External Routing
# Issue") went with it from _CTA_MAP/_REMEDIATION -- nothing else emits them.
# Removed rather than wired: wiring it would be a new feature.


def _save_diag_history(result, settling: bool = False) -> None:
    findings = getattr(result, "findings", [])
    entry = {
        "ts":       _t.time(),
        "settling": settling,     # taken inside a settle window (modules/settle_window.py)
        "severity": getattr(result, "global_severity", "INFO"),
        "summary":  getattr(result, "plain_summary",   "") or "",
        "findings": [
            {
                "severity":    getattr(f, "severity",    "INFO"),
                "headline":    getattr(f, "headline",    ""),
                "remediation": getattr(f, "remediation", ""),
                "category":    getattr(f, "category",    ""),
            }
            for f in findings[:5]
        ],
    }
    s = QSettings("NetSentinel", "NetSentinel")
    try:
        history = _json.loads(s.value("diagnosis/history", "[]"))
    except Exception:
        history = []
    history.insert(0, entry)
    s.setValue("diagnosis/history", _json.dumps(history[:5]))


#: How long a What's Wrong? result keeps raising the header status badge
#: (monitor_state._update_overall_verdict). A newer run replaces it sooner.
DIAG_BADGE_MAX_AGE_S = 3600.0


def latest_diagnosis(max_age_s: float = DIAG_BADGE_MAX_AGE_S,
                     now: Optional[float] = None) -> Optional[dict]:
    """The newest saved What's Wrong? result while it still counts, else None.

    None when nothing is saved, the newest run is older than ``max_age_s``, or it
    was taken inside a settle window — greyed out on the page, so it must not
    raise the header badge either. Only the newest run is considered: a clean
    run replaces an older bad one.
    """
    try:
        history = _json.loads(QSettings("NetSentinel", "NetSentinel").value("diagnosis/history", "[]"))
        entry = history[0] if isinstance(history, list) and history else None
        if not isinstance(entry, dict) or entry.get("settling"):
            return None
        age = (now if now is not None else _t.time()) - float(entry.get("ts") or 0)
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).debug("diagnosis history unreadable", exc_info=True)
        return None
    return entry if age <= max_age_s else None


class DiagnosisPage(QWidget):

    navigate_to          = pyqtSignal(str)  # emits "Dashboard" when back link is clicked
    diagnosis_saved      = pyqtSignal()     # emitted after each completed run
    # RULE-UX5 contract (app.py → _start_full_scan). Run Diagnosis must NOT emit it:
    # a full scan flushes the DNS/ARP caches and sweeps the subnet mid-watch.
    scan_requested       = pyqtSignal()
    service_diag_requested = pyqtSignal(str)  # emitted for service_unreachable; arg = service_id

    def __init__(self, store: Optional[MetricStore] = None, parent=None):
        super().__init__(parent)
        self._store           = store
        self._worker          = None
        self._isp_worker      = None
        self._gateway_ip      = None
        self._gateway_mac     = None
        self._symptom         = ""   # set by symptom tile before _start()
        self._prev_finding_headlines: set[str] = set()
        self._prev_symptom = ""
        self._last_findings: list = []
        self._last_result = None
        self._maint_manager = None       # MaintenanceWindowManager — settle windows live there
        self._run_started_ts: Optional[float] = None
        self._setup_ui()

    # ── Public API (called by TroubleshootPage) ───────────────────────────────

    def preset_symptom(self, key: str) -> None:
        """Pre-select a symptom tile. Navigates to idle state and hides previous results."""
        btn = self._symptom_btns.get(key)
        if btn:
            btn.setChecked(True)
            self._symptom = key
            self._service_pick_row.setVisible(key == "service_unreachable")
            self._other_desc_row.setVisible(key == "other")
            self._update_duration_hint()
        if self._stack.currentIndex() != _IDLE:
            self._reset()

    def _update_duration_hint(self) -> None:
        self._duration_hint.setText(_DURATION_HINTS.get(self._symptom, _DURATION_HINTS["default"]))
        for name in ("_load_check", "_watch_hint"):
            w = getattr(self, name, None)
            if w is not None:
                w.setVisible(self._symptom in _WATCH_SYMPTOMS)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_settle_button()   # a settle window may have ended while away

    def last_watch_evidence(self):
        """(result, run start ts) of the last run that included a connection watch, else None.

        The ISP Accountability Report includes it as evidence (tabs_analysis_isp).
        """
        res = self._last_result
        if res is None or not (getattr(res, "watch_timeline", "") or ""):
            return None
        return res, self._run_started_ts

    def set_maintenance_manager(self, manager) -> None:
        """The app's MaintenanceWindowManager; "I just changed a setting" adds to it."""
        self._maint_manager = manager
        self._update_settle_button()

    # ── Settle window ("I just changed a setting") ───────────────────────────

    def _active_settle(self, start_ts: float, end_ts: Optional[float] = None):
        if self._maint_manager is None:
            return None
        from modules.settle_window import settle_window_for
        return settle_window_for(self._maint_manager.get_windows(), start_ts, end_ts)

    def _mark_setting_changed(self) -> None:
        if self._maint_manager is None:
            return
        from modules.settle_window import make_settle_window
        from ui.pages import maintenance_page
        self._maint_manager.add_window(make_settle_window())
        try:
            maintenance_page.persist_windows(self._maint_manager)
        except Exception:
            import logging as _settle_logging
            _settle_logging.getLogger(__name__).debug("settle window not saved", exc_info=True)
        self._update_settle_button()

    def _update_settle_button(self) -> None:
        btn = getattr(self, "_settle_btn", None)
        if btn is None:
            return
        btn.setVisible(self._maint_manager is not None)
        w = self._active_settle(_t.time())
        if w is None:
            btn.setText("I just changed a setting")
        else:
            until = _dt.datetime.fromtimestamp(w.end_ts).strftime("%H:%M")
            btn.setText(f"Settling after a change until {until} — click to restart")

    def _apply_settle_state(self) -> None:
        now = _t.time()
        w = self._active_settle(self._run_started_ts or now, now)
        from PyQt6.QtWidgets import QGraphicsOpacityEffect
        for target in (self._verdict_card, self._watch_card,
                       self._hero_card_container, self._findings_scroll):
            if w is None:
                target.setGraphicsEffect(None)
            else:
                eff = QGraphicsOpacityEffect(target)
                eff.setOpacity(0.45)
                target.setGraphicsEffect(eff)
        if w is None:
            self._settle_banner.hide()
            return
        until = _dt.datetime.fromtimestamp(w.end_ts).strftime("%H:%M")
        self._settle_banner.setText(
            f"Settling after a change until {until} — this run overlaps it, so the results are "
            f"greyed out: right after a change they mostly measure the change. Run again after "
            f"{until} for a result you can trust.")
        self._settle_banner.show()

    def _results_dimmed(self) -> bool:
        return self._verdict_card.graphicsEffect() is not None

    def set_network_info(
        self,
        gateway_ip: Optional[str],
        gateway_mac: Optional[str],
    ) -> None:
        self._gateway_ip  = gateway_ip
        self._gateway_mac = gateway_mac

    # ── ISP vs Router quick test (S3-4) ──────────────────────────────────────

    def _launch_isp_test(self) -> None:
        if self._isp_worker and self._isp_worker.isRunning():
            return
        self._isp_btn.setText("Testing… please wait")
        self._isp_btn.setEnabled(False)
        self._isp_result_card.hide()

        from workers.isp_vs_router_worker import IspVsRouterWorker
        self._isp_worker = IspVsRouterWorker(
            gateway_ip=self._gateway_ip,
            parent=self,
        )
        self._isp_worker.result_ready.connect(self._on_isp_result)
        self._isp_worker.error.connect(self._on_isp_error)
        self._isp_worker.start()

    def _on_isp_result(self, result) -> None:
        self._isp_btn.setText("Quick test: Is this my ISP or my router?")
        self._isp_btn.setEnabled(True)
        _CATEGORY_COLORS = {
            "local":    _s.RED,
            "isp":      _s.AMBER,
            "external": _s.AMBER,
            "all_ok":   _s.GREEN,
            "unknown":  _s.TEXT_SECONDARY,
        }
        color = _CATEGORY_COLORS.get(result.category, _s.TEXT_SECONDARY)
        self._isp_result_card.setStyleSheet(
            f"QFrame#ispResultCard {{ background:{_s.BG_CARD}; border:1px solid {color};"
            f" border-left:3px solid {color}; border-radius:4px; }}"
        )
        self._isp_verdict_lbl.setText(result.verdict)
        self._isp_verdict_lbl.setStyleSheet(
            f"font-size:12px; font-weight:bold; color:{color}; border:none; background:transparent;"
        )
        self._isp_detail_lbl.setText(result.plain_answer)
        self._isp_result_card.show()

    def _on_isp_error(self, msg: str) -> None:
        self._isp_btn.setText("Quick test: Is this my ISP or my router?")
        self._isp_btn.setEnabled(True)
        self._isp_verdict_lbl.setText("Test failed")
        show_worker_error(self._isp_detail_lbl, msg, WE.ISP_QUICK_TEST)
        self._isp_result_card.show()

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        _s.themed_ss(self, "QWidget {{ background:{BG_DARK}; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # Back link
        back_btn = QPushButton("← Dashboard")
        back_btn.setFlat(True)
        _s.themed_ss(back_btn, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:0; text-align:left; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        back_btn.clicked.connect(lambda: self.navigate_to.emit("Dashboard"))
        root.addWidget(back_btn)

        from ui.widgets.page_header import PageHeaderBar
        _hdr = PageHeaderBar("What's Wrong?", subtitle="Diagnose your network problem in plain English — pick a symptom to begin.")
        _hdr.show_first_visit_banner(
            "whats_wrong",
            "Pick the option that best matches what you're seeing, then NetSentinel runs a "
            "short sequence of checks and gives you a plain-English verdict with a "
            "prioritised list of fixes.",
        )
        root.addWidget(_hdr)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_idle())    # 0
        self._stack.addWidget(self._build_running()) # 1
        self._stack.addWidget(self._build_done())    # 2
        root.addWidget(self._stack, 1)

    def _build_idle(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(w)
        lay.setSpacing(16)
        lay.addStretch()        # not setAlignment(): it gives a text that wraps too little height

        prompt = QLabel("What's happening?")
        prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(prompt, "font-size:15px; font-weight:bold; color:{TEXT_PRIMARY}; background:transparent;")
        lay.addWidget(prompt)

        _SYMPTOMS = [                # two lines, so that all five fit side by side in half a screen
            ("My internet\nis slow",          "slow"),
            ("My connection\nkeeps dropping", "dropping"),
            ("I can't connect\nat all",       "noconn"),
            ("A service is\nunreachable",     "service_unreachable"),
            ("Something\nelse…",              "other"),
        ]

        tiles_row = QHBoxLayout()
        tiles_row.setSpacing(12)
        self._symptom_group = QButtonGroup(w)
        self._symptom_group.setExclusive(True)

        _tile_base = (
            "QPushButton {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:2px solid {BORDER}; border-radius:8px;"
            " font-size:12px; padding:0 8px; }}"
            "QPushButton:hover {{ border-color:{ACCENT}; color:{ACCENT}; }}"
            "QPushButton:checked {{ border-color:{ACCENT}; background:{ACCENT};"
            " color:{WHITE}; }}"
        )

        self._symptom_btns: dict = {}
        for label, key in _SYMPTOMS:
            btn = QPushButton(label)
            btn.setAccessibleName(label.replace("\n", " "))
            btn.setCheckable(True)
            btn.setFixedHeight(72)
            _s.themed_ss(btn, _tile_base)
            btn.setProperty("symptom_key", key)
            self._symptom_group.addButton(btn)
            self._symptom_btns[key] = btn
            tiles_row.addWidget(btn)

        # Default selection
        self._symptom_btns["slow"].setChecked(True)
        self._symptom = "slow"

        def _on_symptom_clicked(btn):
            self._symptom = btn.property("symptom_key")
            self._service_pick_row.setVisible(self._symptom == "service_unreachable")
            self._other_desc_row.setVisible(self._symptom == "other")
            self._update_duration_hint()

        self._symptom_group.buttonClicked.connect(_on_symptom_clicked)

        lay.addLayout(tiles_row)

        # Service picker — shown only when "service_unreachable" tile is selected
        self._service_pick_row = QWidget()
        self._service_pick_row.setStyleSheet("background:transparent;")
        sp_lay = QHBoxLayout(self._service_pick_row)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        sp_lay.setSpacing(8)
        sp_label = QLabel("Service:")
        _s.themed_ss(sp_label, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        self._symptom_service_combo = QComboBox()
        self._symptom_service_combo.setMinimumWidth(200)
        from modules.service_diagnostics import SERVICE_CATALOG
        _streaming = sorted(
            (e for e in SERVICE_CATALOG.values() if e.category == "streaming"),
            key=lambda e: e.name,
        )
        _gaming = sorted(
            (e for e in SERVICE_CATALOG.values() if e.category == "gaming"),
            key=lambda e: e.name,
        )
        for _e in _streaming:
            self._symptom_service_combo.addItem(f"{_e.name}  (Streaming)", _e.id)
        for _e in _gaming:
            self._symptom_service_combo.addItem(f"{_e.name}  (Gaming)", _e.id)
        sp_lay.addWidget(sp_label)
        sp_lay.addWidget(self._symptom_service_combo)
        sp_lay.addStretch()
        lay.addWidget(self._service_pick_row)
        self._service_pick_row.setVisible(False)

        # Free-text description — shown only when "Something else…" tile is selected
        self._other_desc_row = QWidget()
        self._other_desc_row.setStyleSheet("background:transparent;")
        _od_lay = QHBoxLayout(self._other_desc_row)
        _od_lay.setContentsMargins(0, 0, 0, 0)
        _od_lay.setSpacing(8)
        _od_label = QLabel("Describe the issue:")
        _s.themed_ss(_od_label, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        self._other_desc_edit = QLineEdit()
        self._other_desc_edit.setPlaceholderText("e.g. my printer can't be found, one device is much slower than others…")
        self._other_desc_edit.setFixedHeight(28)
        _s.themed_ss(self._other_desc_edit, "QLineEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
            " border-radius:4px; padding:0 6px; font-size:11px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        _od_lay.addWidget(_od_label)
        _od_lay.addWidget(self._other_desc_edit, 1)
        lay.addWidget(self._other_desc_row)
        self._other_desc_row.setVisible(False)

        run_btn = self._run_btn = QPushButton("Run Diagnosis")
        run_btn.setFixedWidth(180)
        run_btn.setFixedHeight(44)
        _s.themed_ss(run_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " font-size:13px; font-weight:bold; border-radius:6px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        run_btn.clicked.connect(self._start)
        lay.addWidget(run_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self._duration_hint = QLabel(_DURATION_HINTS[self._symptom])
        self._duration_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._duration_hint.setWordWrap(True)
        _s.themed_ss(self._duration_hint, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        lay.addWidget(self._duration_hint)

        # Names the live view up front — the connection watch is the part users
        # remember, but nothing said it would be shown live until it started.
        self._watch_hint = QLabel(
            "You watch it live: every 2 seconds each step from this PC to the internet — "
            "router, modem, internet, name lookups (DNS) and opening connections — is "
            "tested, so you can see which one breaks as it happens.")
        self._watch_hint.setWordWrap(True)
        self._watch_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(self._watch_hint, "font-size:11px; color:{ACCENT}; background:transparent;")
        # Full column width, like the hints above. An alignment= or a maximum width
        # would size this wrapped label narrower than the height it is given, and
        # clip the text (RULE-UI2).
        lay.addWidget(self._watch_hint)
        self._watch_hint.setVisible(self._symptom in _WATCH_SYMPTOMS)

        # Optional load test — only for the symptoms that run the connection watch.
        from modules.load_burst import LOAD_SECONDS, MAX_BYTES
        self._load_check = QCheckBox(
            f"Also test under load — downloads for {int(LOAD_SECONDS)} s during the watch "
            f"(up to {MAX_BYTES // 1_000_000} MB of data)")
        self._load_check.setToolTip(_s.safe_tooltip(
            "Connections that only fail when the line is busy are common on 4G/5G. The watch "
            "compares the checks taken during the download with the rest. Leave it off on a "
            "metered connection."))
        lay.addWidget(self._load_check, alignment=Qt.AlignmentFlag.AlignCenter)
        self._load_check.setVisible(self._symptom in _WATCH_SYMPTOMS)

        # Settle window — a Maintenance Window that greys out the next 15 minutes.
        self._settle_btn = QPushButton("I just changed a setting")
        self._settle_btn.setToolTip(_s.safe_tooltip(
            "After changing a router, modem or DNS setting the network needs 10–15 minutes to "
            "settle. This pauses alerts for 15 minutes (it appears under Maintenance Windows) "
            "and greys out What's Wrong? results taken meanwhile."))
        _s.themed_ss(self._settle_btn, "QPushButton {{ background:transparent; color:{TEXT_SECONDARY};"
            " border:1px solid {BORDER}; font-size:11px; border-radius:4px; padding:4px 12px; }}"
            "QPushButton:hover {{ color:{ACCENT}; border-color:{ACCENT}; }}"
            "QPushButton:pressed {{ color:{ACCENT_DARK}; }}")
        self._settle_btn.clicked.connect(self._mark_setting_changed)
        lay.addWidget(self._settle_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self._settle_btn.hide()

        # ISP vs Router quick test (S3-4)
        sep_line = QFrame()
        sep_line.setFrameShape(QFrame.Shape.HLine)
        _s.themed_ss(sep_line, "color:{BORDER}; background:{BORDER}; border:none; max-height:1px;")
        lay.addWidget(sep_line)

        self._isp_btn = QPushButton("Quick test: Is this my ISP or my router?")
        self._isp_btn.setFixedHeight(32)
        _s.themed_ss(self._isp_btn, "QPushButton {{ background:transparent; color:{ACCENT}; border:1px solid {ACCENT};"
            " font-size:11px; border-radius:4px; padding:0 12px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT_DARK}; }}")
        self._isp_btn.clicked.connect(self._launch_isp_test)
        lay.addWidget(self._isp_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        # ISP test result card — hidden until a test completes
        self._isp_result_card = QFrame()
        self._isp_result_card.setObjectName("ispResultCard")
        _s.themed_ss(self._isp_result_card, "QFrame#ispResultCard {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:4px; }}")
        _irc_lay = QVBoxLayout(self._isp_result_card)
        _irc_lay.setContentsMargins(12, 8, 12, 8)
        _irc_lay.setSpacing(4)
        self._isp_verdict_lbl = QLabel("–")
        self._isp_verdict_lbl.setWordWrap(True)
        _s.themed_ss(self._isp_verdict_lbl, "font-size:12px; font-weight:bold; color:{TEXT_PRIMARY}; border:none; background:transparent;")
        self._isp_detail_lbl = QLabel("")
        self._isp_detail_lbl.setWordWrap(True)
        _s.themed_ss(self._isp_detail_lbl, "font-size:11px; color:{TEXT_SECONDARY}; border:none; background:transparent;")
        _irc_lay.addWidget(self._isp_verdict_lbl)
        _irc_lay.addWidget(self._isp_detail_lbl)
        self._isp_result_card.hide()
        lay.addWidget(self._isp_result_card)
        lay.addStretch()

        scroll = QScrollArea()          # a window too low for all of it: scroll, never overlap
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(w)
        return scroll

    def _build_running(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        lay = QVBoxLayout(w)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(14)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setFixedWidth(420)
        self._progress_bar.setFixedHeight(10)
        self._progress_bar.setTextVisible(False)
        _s.themed_ss(self._progress_bar, "QProgressBar {{ background:{PROGRESS_TRACK}; border-radius:5px; border:none; }}"
            "QProgressBar::chunk {{ background:{ACCENT}; border-radius:5px; }}")

        self._step_lbl = QLabel("Starting…")
        self._step_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(self._step_lbl, "font-size:13px; color:{TEXT_SECONDARY}; background:transparent;")

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setFixedWidth(100)
        _s.themed_ss(self._cancel_btn, "QPushButton {{ background:{BG_CARD}; color:{TEXT_SECONDARY};"
            " border:1px solid {BORDER}; padding:4px 14px; font-size:11px;"
            " border-radius:4px; }}"
            "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._cancel_btn.clicked.connect(self._cancel)

        # Live layer ladder — shown only while the connection watch runs
        # ("My connection keeps dropping"), so the user sees which layer breaks.
        from ui.widgets.connection_ladder import ConnectionLadder
        self._ladder = ConnectionLadder()
        self._watch_done_btn = QPushButton("Stop watching — show results")
        _s.themed_ss(self._watch_done_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE};"
            " border:none; padding:5px 16px; font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ color:{WHITE}; }}"
            "QPushButton:pressed {{ color:{WHITE}; }}"
            "QPushButton:disabled {{ background:{BG_HOVER}; color:{TEXT_SECONDARY}; }}")
        self._watch_done_btn.clicked.connect(self._finish_watch_early)

        lay.addWidget(self._progress_bar, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._step_lbl)
        lay.addWidget(self._ladder, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._watch_done_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._cancel_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self._ladder.hide()
        self._watch_done_btn.hide()
        return w

    # ── Connection watch (live ladder) ───────────────────────────────────────

    def _on_watch_round(self, update) -> None:
        self._ladder.update_round(update)
        self._watch_result_ladder.update_round(update)
        self._watch_rounds += 1
        self._watch_last = update
        if update.setup is not None:
            self._watch_setups.append(update.setup)
        if self._ladder.isHidden():
            self._ladder.show()
            self._watch_done_btn.setEnabled(True)
            self._watch_done_btn.setText("Stop watching — show results")
            self._watch_done_btn.show()

    def _forget_watch(self) -> None:
        self._watch_rounds = 0
        self._watch_last = None
        self._watch_setups = []
        self._watch_result_ladder.reset()
        self._watch_card.hide()

    def _show_watch_card(self) -> None:
        u = self._watch_last
        if u is None:
            self._watch_card.hide()
            return
        secs = int(round(u.elapsed_s))
        dur = f"{secs // 60} min {secs % 60} s" if secs >= 60 and secs % 60 else (
            f"{secs // 60} min" if secs >= 60 else f"{secs} s")
        drops = (f"{u.drops} drop{'s' if u.drops != 1 else ''}" if u.drops else "No drops")
        parts = [f"{drops} in {dur} ({self._watch_rounds} checks)"]
        if u.lost_syn_pct is not None:
            parts.append(f"lost-SYN {u.lost_syn_pct:.0f}%")
        from modules.connection_timing import classify
        failed = sum(1 for t in self._watch_setups if t.failed_stage)
        slow = sum(1 for t in self._watch_setups if not t.failed_stage and classify(t))
        if self._watch_setups:
            parts.append(f"{len(self._watch_setups)} connections timed step by step, " + (", ".join(
                f"{n} {word}" for n, word in ((failed, "failed"), (slow, "slow")) if n) or "0 slow"))
        tail = (" — every layer answered every time."
                if not (u.drops or u.lost_syn_pct or failed or slow)
                else " — see the findings below for what it means.")
        self._watch_summary.setText(" · ".join(parts) + tail)
        self._watch_card.show()

    def _show_watch_modem(self, lines: list) -> None:
        if not lines or self._watch_card.isHidden():
            self._watch_modem.hide()
            return
        shown = lines[:5]
        more = f"\n…and {len(lines) - 5} more in the exported report" if len(lines) > 5 else ""
        self._watch_modem.setText("Modem at the drops:\n" + "\n".join(shown) + more)
        self._watch_modem.show()

    def _finish_watch_early(self) -> None:
        if self._worker is not None:
            self._worker.finish_watch_early()
        self._watch_done_btn.setEnabled(False)
        self._watch_done_btn.setText("Finishing…")

    def _build_done(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background:transparent;")
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        # Amber logger warning — shown when logger has never been started
        self._logger_warn = QFrame()
        self._logger_warn.setObjectName("loggerWarn")
        _s.themed_ss(self._logger_warn, lambda: (
            f"QFrame#loggerWarn {{ background:{alpha(_s.AMBER, 0x18)}; border:1px solid {alpha(_s.AMBER, 0x66)};"
            f" border-radius:3px; }}"
        ))
        _lw_lay = QHBoxLayout(self._logger_warn)
        _lw_lay.setContentsMargins(10, 6, 10, 6)
        _lw_lay.setSpacing(8)
        _lw_icon = QLabel("⚠")
        _s.themed_ss(_lw_icon, "font-size:13px; color:{AMBER}; background:transparent; border:none;")
        _lw_text = QLabel(
            "Network Logger has no data yet — some findings may be incomplete. "
            "Start the logger and let it run for a few hours for the best results."
        )
        _lw_text.setWordWrap(True)
        _s.themed_ss(_lw_text, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent; border:none;")
        _lw_dismiss = QPushButton()
        _lw_dismiss.setFixedSize(18, 18)
        _wire_close_icon(_lw_dismiss)
        _s.themed_ss(_lw_dismiss, "QPushButton {{ background:transparent; border:none; padding:0; }}"
            "QPushButton:hover {{ background:transparent; }}"
            "QPushButton:pressed {{ background:transparent; }}")
        _lw_dismiss.clicked.connect(lambda: self._logger_warn.setVisible(False))
        _lw_lay.addWidget(_lw_icon)
        _lw_lay.addWidget(_lw_text, 1)
        _lw_lay.addWidget(_lw_dismiss)
        outer.addWidget(self._logger_warn)
        # Show only if logger has never been started
        from PyQt6.QtCore import QSettings as _QS2
        _logger_started = _QS2("NetSentinel", "NetSentinel").value(
            "logger_started_once", False, type=bool)
        self._logger_warn.setVisible(not _logger_started)

        # Symptom context label — shows which symptom the user reported (S3-3)
        self._symptom_ctx_lbl = QLabel("")
        _s.themed_ss(self._symptom_ctx_lbl, "font-size:10px; color:{TEXT_MUTED}; background:transparent; border:none; padding:0 2px;")
        self._symptom_ctx_lbl.hide()
        outer.addWidget(self._symptom_ctx_lbl)

        # Verdict card
        self._settle_banner = QLabel("")
        self._settle_banner.setWordWrap(True)
        _s.themed_ss(self._settle_banner, "font-size:11px; color:{TEXT_PRIMARY}; background:{AMBER_BG};"
            " border:1px solid {AMBER}; border-radius:4px; padding:6px 10px;")
        outer.addWidget(self._settle_banner)
        self._settle_banner.hide()

        self._verdict_card = QFrame()
        self._verdict_card.setObjectName("verdictCard")
        _s.themed_ss(self._verdict_card, "QFrame#verdictCard {{ background:{BG_CARD};"
            " border-left:4px solid {ACCENT}; border-top:1px solid {BORDER};"
            " border-right:1px solid {BORDER}; border-bottom:1px solid {BORDER}; }}")
        vc_lay = QVBoxLayout(self._verdict_card)
        vc_lay.setContentsMargins(14, 10, 14, 10)
        vc_lay.setSpacing(4)

        self._verdict_title = QLabel("Diagnosis Result")
        _s.themed_ss(self._verdict_title, "font-size:13px; font-weight:bold; color:{TEXT_PRIMARY};"
            " border:none; background:transparent;")
        self._verdict_text = QLabel("–")
        self._verdict_text.setWordWrap(True)
        _s.themed_ss(self._verdict_text, "font-size:12px; color:{TEXT_PRIMARY}; border:none; background:transparent;")
        vc_lay.addWidget(self._verdict_title)
        vc_lay.addWidget(self._verdict_text)
        outer.addWidget(self._verdict_card)

        # Connection watch card — the final ladder stays on screen as evidence,
        # including when nothing dropped ("60 checks, no drops").
        from ui.widgets.connection_ladder import ConnectionLadder
        self._watch_card = QFrame()
        self._watch_card.setObjectName("watchCard")
        _s.themed_ss(self._watch_card, "QFrame#watchCard {{ background:{BG_CARD}; border:1px solid {BORDER}; }}")
        wc_lay = QVBoxLayout(self._watch_card)
        wc_lay.setContentsMargins(14, 10, 14, 12)
        wc_lay.setSpacing(6)
        wc_title = QLabel("Connection watch")
        _s.themed_ss(wc_title, "font-size:12px; font-weight:bold; color:{TEXT_PRIMARY}; background:transparent; border:none;")
        self._watch_summary = QLabel("")
        self._watch_summary.setWordWrap(True)
        _s.themed_ss(self._watch_summary, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        # keep_all: the result keeps the WHOLE watch (a 2-minute watch is 60 rounds;
        # the live view's last-30 window dropped the first minute's drops).
        self._watch_result_ladder = ConnectionLadder(keep_all=True)
        # Nearest modem reading at each drop (modem_context) — hidden without readings.
        self._watch_modem = QLabel("")
        self._watch_modem.setWordWrap(True)
        _s.themed_ss(self._watch_modem, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent; border:none;")
        wc_lay.addWidget(wc_title)
        wc_lay.addWidget(self._watch_summary)
        wc_lay.addWidget(self._watch_result_ladder)
        wc_lay.addWidget(self._watch_modem)
        self._watch_modem.hide()
        outer.addWidget(self._watch_card)
        self._watch_card.hide()
        self._watch_rounds = 0
        self._watch_last = None
        self._watch_setups: list = []

        # Diff badge — shown on re-runs when new findings appeared
        self._diff_lbl = QLabel("")
        _s.themed_ss(self._diff_lbl, "font-size:10px; color:{AMBER}; background:transparent;"
            " border:none; padding:0 2px;")
        self._diff_lbl.hide()
        outer.addWidget(self._diff_lbl)

        # Quiet inline "Share this result" strip (Feature 3a) — surfaced on every
        # completed run so the shareable assets are one click away at the moment
        # the user has a result worth sharing. No modal, no confetti.
        self._share_card = QFrame()
        self._share_card.setObjectName("shareCard")
        _s.themed_ss(self._share_card, "QFrame#shareCard {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:4px; }}")
        _sc_lay = QHBoxLayout(self._share_card)
        _sc_lay.setContentsMargins(12, 6, 12, 6)
        _sc_lay.setSpacing(8)
        _share_lbl = QLabel("Share this result")
        _s.themed_ss(_share_lbl, "font-size:11px; font-weight:bold; color:{TEXT_SECONDARY};"
            " background:transparent; border:none;")
        _sc_lay.addWidget(_share_lbl)
        _sc_lay.addStretch()
        _share_btn_qss = (
            "QPushButton {{ background:transparent; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:3px 10px; font-size:10px;"
            " border-radius:4px; }}"
            "QPushButton:hover {{ background:{ACCENT}; color:{WHITE}; }}"
            "QPushButton:pressed {{ background:{ACCENT_DARK}; color:{WHITE}; }}"
        )
        self._share_img_btn = QPushButton("Copy as image")
        _s.themed_ss(self._share_img_btn, _share_btn_qss)
        self._share_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._share_img_btn.clicked.connect(self._copy_share_image)
        _sc_lay.addWidget(self._share_img_btn)
        self._share_md_btn = QPushButton("Copy as Markdown")
        _s.themed_ss(self._share_md_btn, _share_btn_qss)
        self._share_md_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._share_md_btn.clicked.connect(self._copy_share_markdown)
        _sc_lay.addWidget(self._share_md_btn)
        self._share_card.hide()
        outer.addWidget(self._share_card)

        # "Do this first" hero finding card (top priority, always visible)
        self._hero_card_container = QWidget()
        self._hero_card_container.setStyleSheet("background:transparent;")
        self._hero_card_layout = QVBoxLayout(self._hero_card_container)
        self._hero_card_layout.setContentsMargins(0, 0, 0, 0)
        self._hero_card_layout.setSpacing(0)
        outer.addWidget(self._hero_card_container)

        # "Other findings" toggle + remaining cards
        self._other_toggle = QPushButton("▶  Other findings (0)")
        self._other_toggle.setFlat(True)
        _s.themed_ss(self._other_toggle, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:4px 0; text-align:left; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        self._other_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._other_toggle.clicked.connect(self._toggle_other_findings)
        self._other_expanded = False
        outer.addWidget(self._other_toggle)

        # Findings list in a scroll area
        self._findings_scroll = QScrollArea()
        self._findings_scroll.setWidgetResizable(True)
        self._findings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._findings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _s.themed_ss(self._findings_scroll, "QScrollArea {{ background:{BG_DARK}; border:none; }}")

        self._findings_container = QWidget()
        _s.themed_ss(self._findings_container, "background:{BG_DARK};")
        self._findings_layout = QVBoxLayout(self._findings_container)
        self._findings_layout.setContentsMargins(0, 0, 0, 0)
        self._findings_layout.setSpacing(6)
        self._findings_layout.addStretch()

        self._findings_scroll.setWidget(self._findings_container)
        outer.addWidget(self._findings_scroll, 1)

        # "All clear" CTA — shown only when no findings
        self._grade_cta = QPushButton("Get a Network Grade score →")
        self._grade_cta.setFlat(True)
        _s.themed_ss(self._grade_cta, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
            " border:none; padding:2px 0; text-align:left; }}"
            "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        self._grade_cta.setCursor(Qt.CursorShape.PointingHandCursor)
        self._grade_cta.clicked.connect(lambda: self.navigate_to.emit("Network Grade"))
        self._grade_cta.hide()
        outer.addWidget(self._grade_cta)

        self._review_card = ReviewCard()
        outer.addWidget(self._review_card)

        # Run Again + Copy report buttons
        btn_row = QHBoxLayout()
        self._again_btn = QPushButton("Run Again")
        self._again_btn.setFixedWidth(120)
        _btn_qss = (
            "QPushButton {{ background:{BG_CARD}; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:4px 14px; font-size:11px;"
            " border-radius:4px; }}"
            "QPushButton:hover {{ background:{ACCENT}; color:{WHITE}; }}"
        )
        _s.themed_ss(self._again_btn, _btn_qss)
        self._again_btn.clicked.connect(self._reset)
        btn_row.addWidget(self._again_btn)

        self._copy_btn = QPushButton("Copy report")
        self._copy_btn.setFixedWidth(120)
        _s.themed_ss(self._copy_btn, _btn_qss)
        self._copy_btn.clicked.connect(self._copy_report)
        btn_row.addWidget(self._copy_btn)

        self._history_btn = QPushButton("History")
        self._history_btn.setFixedWidth(80)
        _s.themed_ss(self._history_btn, _btn_qss)
        self._history_btn.clicked.connect(self._show_history_dialog)
        btn_row.addWidget(self._history_btn)

        self._export_btn = QPushButton("Export…")
        self._export_btn.setFixedWidth(80)
        _s.themed_ss(self._export_btn, _btn_qss)
        self._export_btn.clicked.connect(self._export_report)
        btn_row.addWidget(self._export_btn)

        self._forum_btn = QPushButton("Copy for Reddit/Discord")
        self._forum_btn.setFixedWidth(170)
        _s.themed_ss(self._forum_btn, _btn_qss)
        self._forum_btn.clicked.connect(self._copy_forum_markdown)
        btn_row.addWidget(self._forum_btn)

        btn_row.addStretch()
        outer.addLayout(btn_row)
        # The findings list is the only stretchy item and is hidden while "Other
        # findings" is collapsed; without this spacer Qt spread the spare height
        # into the cards above (tall empty "You reported", verdict and Share cards).
        outer.addStretch()

        return w

    def _toggle_other_findings(self) -> None:
        self._other_expanded = not self._other_expanded
        self._findings_scroll.setVisible(self._other_expanded)
        n = self._findings_layout.count() - 1  # subtract stretch
        arrow = "▼" if self._other_expanded else "▶"
        self._other_toggle.setText(f"{arrow}  Other findings ({n})")

    # ── Finding card ──────────────────────────────────────────────────────────

    def _make_finding_card(self, finding, *, hero: bool = False) -> QFrame:
        sev      = getattr(finding, "severity",    "INFO")
        headline = getattr(finding, "headline",    "")
        remedy   = getattr(finding, "remediation", "")
        category = getattr(finding, "category",    "")
        color    = _sev_color(sev)

        card = QFrame()
        card.setObjectName("findingCard")
        border_w = "4px" if hero else "3px"
        card.setStyleSheet(
            f"QFrame#findingCard {{ background:{_s.BG_CARD};"
            f" border-left:{border_w} solid {color}; border-top:1px solid {_s.BORDER};"
            f" border-right:1px solid {_s.BORDER}; border-bottom:1px solid {_s.BORDER}; }}"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14 if hero else 12, 12 if hero else 8, 14 if hero else 12, 12 if hero else 8)
        lay.setSpacing(6 if hero else 4)

        if hero:
            do_this = QLabel("Do this first:")
            do_this.setStyleSheet(
                f"font-size:10px; font-weight:bold; color:{color}; text-transform:uppercase;"
                f" letter-spacing:1px; border:none; background:transparent;"
            )
            lay.addWidget(do_this)

        hdr = QHBoxLayout()
        badge = QLabel(_sev_label(sev))
        badge.setFixedWidth(68)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"font-size:9px; font-weight:bold; color:{color};"
            f" border:1px solid {color}; border-radius:3px; padding:1px 0;"
            f" background:transparent;"
        )
        hl = QLabel(headline)
        hl.setWordWrap(True)
        hl_size = "14px" if hero else "12px"
        hl.setStyleSheet(
            f"font-size:{hl_size}; font-weight:bold; color:{_s.TEXT_PRIMARY};"
            f" border:none; background:transparent;"
        )
        hdr.addWidget(badge)
        hdr.addWidget(hl, 1)
        # Show a jargon tooltip chip for the primary technical term in this finding
        _term = _CATEGORY_TERM.get(category)
        if _term:
            _jt = JargonTooltip(_term)
            _s.themed_ss(_jt, "font-size:9px; color:{ACCENT}; text-decoration:underline dotted;"
                " background:transparent; padding:0 2px;")
            hdr.addWidget(_jt)
        lay.addLayout(hdr)

        if remedy:
            rem = QLabel(remedy)
            rem.setWordWrap(True)
            rem_size = "12px" if hero else "11px"
            rem.setStyleSheet(
                f"font-size:{rem_size}; color:{_s.TEXT_SECONDARY}; border:none; background:transparent;"
            )
            lay.addWidget(rem)

        # EXPLAIN-3: collapsible "▶ What to do" remediation expander
        steps = _REMEDIATION.get(category) or _REMEDIATION.get(headline)
        if steps:
            expander_btn = QPushButton("▶  What to do")
            expander_btn.setFlat(True)
            expander_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            expander_btn.setStyleSheet(
                f"QPushButton {{ color:{_s.ACCENT}; font-size:11px; background:transparent;"
                f" border:none; padding:2px 0; text-align:left; }}"
                f"QPushButton:hover {{ color:{color}; }}"
                f"QPushButton:pressed {{ background:{_s.BG_HOVER}; color:{_s.ACCENT}; }}"
            )
            steps_widget = QFrame()
            _s.themed_ss(steps_widget, "QFrame {{ background:{BG_HOVER}; border-left:2px solid {BORDER};"
                " border-top:none; border-right:none; border-bottom:none;"
                " margin-left:4px; }}")
            steps_widget.setVisible(False)
            sw_lay = QVBoxLayout(steps_widget)
            sw_lay.setContentsMargins(10, 6, 6, 6)
            sw_lay.setSpacing(3)
            for step in steps:
                sl = QLabel(step)
                sl.setWordWrap(True)
                _s.themed_ss(sl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
                sw_lay.addWidget(sl)

            def _toggle_steps(checked: bool, btn=expander_btn, sw=steps_widget) -> None:
                sw.setVisible(checked)
                btn.setText(("▼" if checked else "▶") + "  What to do")

            expander_btn.setCheckable(True)
            expander_btn.toggled.connect(_toggle_steps)
            lay.addWidget(expander_btn)
            lay.addWidget(steps_widget)

        if category in _CTA_MAP:
            cta_label, cta_target = _CTA_MAP[category]
            cta_btn = QPushButton(cta_label.replace("&", "&&"))
            cta_btn.setFlat(True)
            cta_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            _s.themed_ss(cta_btn, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
                " border:none; padding:2px 0; text-align:left; }}"
                "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
                "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
            cta_btn.clicked.connect(
                lambda _=False, t=cta_target: self.navigate_to.emit(t)
            )
            lay.addWidget(cta_btn)

        # "Verify this fix" — shows verify_step text + re-check button
        verify_step = getattr(finding, "verify_step", "")
        if verify_step:
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.HLine)
            _s.themed_ss(sep, "color:{BORDER}; background:{BORDER}; border:none; max-height:1px;")
            lay.addWidget(sep)

            after_lbl = QLabel(f"After fixing: {verify_step}")
            after_lbl.setWordWrap(True)
            _s.themed_ss(after_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
            lay.addWidget(after_lbl)

            verify_row = QHBoxLayout()
            verify_row.setSpacing(8)

            verify_btn = QPushButton("▶  Verify this fix")
            verify_btn.setFlat(True)
            verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            _s.themed_ss(verify_btn, "QPushButton {{ color:{ACCENT}; font-size:11px; background:transparent;"
                " border:none; padding:2px 0; text-align:left; }}"
                "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
                "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")

            verify_status = QLabel("")
            _s.themed_ss(verify_status, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")

            verify_row.addWidget(verify_btn)
            verify_row.addWidget(verify_status)
            verify_row.addStretch()

            center = QHBoxLayout()
            center.addLayout(verify_row)
            lay.addLayout(center)

            verify_btn.clicked.connect(
                lambda _=False, cat=category, btn=verify_btn, lbl=verify_status:
                    self._run_verify(cat, btn, lbl)
            )

        return card

    # ── Verify loop ───────────────────────────────────────────────────────────

    def _run_verify(self, category: str, btn: QPushButton, status_lbl: QLabel) -> None:
        """Run a focused re-check for one finding category and update the inline status."""
        btn.setEnabled(False)
        btn.setText("Checking…")
        status_lbl.setText("")

        from workers.base_worker import keep_until_finished
        from workers.diagnosis_worker import DiagnosisWorker
        worker = DiagnosisWorker(
            gateway_ip=self._gateway_ip,
            gateway_mac=self._gateway_mac,
            focused_on=category,
            store=self._store,
            modem_host=_configured_modem_host(),
        )

        def _on_done(result, _cat=category, _btn=btn, _lbl=status_lbl):
            # Sent from run(): the thread still runs, so the worker is not deleted here.
            _btn.setText("▶  Verify this fix")
            _btn.setEnabled(True)
            if result is None:
                # The worker emits None on error or cancel. Read as "no findings"
                # that showed a green "Fixed!" for a re-check that never ran (RULE-SURF1).
                _lbl.setText("⚠ Couldn't check — try again")
                _s.themed_ss(_lbl, "font-size:10px; color:{AMBER}; background:transparent; border:none;")
                return
            findings = getattr(result, "findings", [])
            still_present = any(getattr(f, "category", "") == _cat for f in findings)
            if still_present:
                _lbl.setText("Still present — try next step")
                _s.themed_ss(_lbl, "font-size:10px; color:{AMBER}; background:transparent; border:none;")
            else:
                _lbl.setText("✓ Fixed!")
                _s.themed_ss(_lbl, "font-size:10px; color:{GREEN}; background:transparent; border:none;")

        worker.finished.connect(_on_done)
        keep_until_finished(worker)
        worker.start()

    # ── State machine ─────────────────────────────────────────────────────────

    def _start(self) -> None:
        if self._symptom == "service_unreachable":
            idx = self._symptom_service_combo.currentIndex()
            service_id = self._symptom_service_combo.itemData(idx) if idx >= 0 else "netflix"
            self.service_diag_requested.emit(service_id)
            return
        # "Something else…" runs a full general diagnosis
        effective_symptom = "slow" if self._symptom == "other" else self._symptom
        self._run_started_ts = _t.time()
        self._stack.setCurrentIndex(_RUNNING)
        self._progress_bar.setValue(0)
        self._step_lbl.setText("Starting…")
        from workers.diagnosis_worker import DiagnosisWorker
        self._worker = DiagnosisWorker(
            gateway_ip=self._gateway_ip,
            gateway_mac=self._gateway_mac,
            symptom=effective_symptom,
            store=self._store,
            parent=self,
            modem_host=(_configured_modem_host()
                        if effective_symptom in ("dropping", "slow") else None),
            load_test=(self._load_check.isChecked()
                       and effective_symptom in ("dropping", "slow")),
        )
        self._ladder.reset()
        self._ladder.hide()
        self._watch_done_btn.hide()
        self._forget_watch()
        self._worker.progress.connect(self._on_progress)
        self._worker.watch_round.connect(self._on_watch_round)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _cancel(self) -> None:
        if self._worker:
            self._worker.stop()
        self._reset()

    def _reset(self) -> None:
        from workers.base_worker import let_go
        let_go(self._worker)
        self._worker = None
        self._share_card.hide()
        self._review_card.hide()
        self._ladder.reset()
        self._ladder.hide()
        self._watch_done_btn.hide()
        self._forget_watch()
        self._update_settle_button()
        self._stack.setCurrentIndex(_IDLE)

    def _copy_report(self) -> None:
        """FLOW-3: copy plain-text diagnosis report to clipboard."""
        date_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        verdict = self._verdict_title.text()
        summary = self._verdict_text.text()
        lines = [
            f"NetSentinel Diagnosis Report — {date_str}",
            f"Verdict: {verdict}",
            f"Summary: {summary}",
        ]
        if self._last_findings:
            lines.append("")
            lines.append("Findings:")
            for f in self._last_findings:
                h = getattr(f, "headline", "")
                if h:
                    lines.append(f"  • {h}")
            lines.append("")
            lines.append("Recommended actions:")
            for f in self._last_findings:
                r = getattr(f, "remediation", "")
                if r:
                    lines.append(f"  • {r}")
        QApplication.clipboard().setText("\n".join(lines))
        self._copy_btn.setText("Copied ✓")
        from PyQt6.QtCore import QTimer
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(lambda: self._copy_btn.setText("Copy report"))
        _t.start(2000)

    def _copy_forum_markdown(self) -> None:
        """Copy a sanitized, forum-ready Markdown post to the clipboard."""
        from modules.forum_export import build_diagnosis_markdown
        if self._last_result is None:
            return
        md = build_diagnosis_markdown(self._last_result, symptom=self._symptom)
        QApplication.clipboard().setText(md)
        self._forum_btn.setText("Copied ✓")
        from PyQt6.QtCore import QTimer
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(lambda: self._forum_btn.setText("Copy for Reddit/Discord"))
        _t.start(2000)

    def _copy_share_markdown(self) -> None:
        """Inline share card: copy sanitized forum Markdown to the clipboard."""
        from modules.forum_export import build_diagnosis_markdown
        if self._last_result is None:
            return
        md = build_diagnosis_markdown(self._last_result, symptom=self._symptom)
        QApplication.clipboard().setText(md)
        self._share_md_btn.setText("Copied ✓")
        _t2 = QTimer(self)
        _t2.setSingleShot(True)
        _t2.timeout.connect(lambda: self._share_md_btn.setText("Copy as Markdown"))
        _t2.start(2000)

    def _copy_share_image(self) -> None:
        """Inline share card: render the diagnosis health card and copy it to
        the clipboard as an image (sanitized findings, real last grade)."""
        if self._last_result is None:
            return
        from modules.diagnostic_card import build_card_data_from_diagnosis
        from ui.widgets.diagnostic_card_widget import render_card_widget
        card_data = build_card_data_from_diagnosis(self._last_result, self._store)
        widget = render_card_widget(card_data)
        widget.show()          # must be visible for grab() to paint correctly
        widget.hide()
        QApplication.clipboard().setPixmap(widget.grab())
        widget.deleteLater()
        self._share_img_btn.setText("Copied ✓")
        _t3 = QTimer(self)
        _t3.setSingleShot(True)
        _t3.timeout.connect(lambda: self._share_img_btn.setText("Copy as image"))
        _t3.start(2000)

    def _export_report(self) -> None:
        from PyQt6.QtWidgets import QFileDialog
        from ui.widgets.toast import ToastManager
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Diagnosis Report", "diagnosis_report.txt", "Text files (*.txt)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return
        date_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        verdict = self._verdict_title.text()
        summary = self._verdict_text.text()
        lines = [
            f"NetSentinel Diagnosis Report — {date_str}",
            f"Verdict: {verdict}",
            f"Summary: {summary}",
        ]
        if self._last_findings:
            lines.append("")
            lines.append("Findings:")
            for f in self._last_findings:
                h = getattr(f, "headline", "")
                if h:
                    lines.append(f"  [{getattr(f, 'severity', '')}] {h}")
            lines.append("")
            lines.append("Recommended actions:")
            for f in self._last_findings:
                r = getattr(f, "remediation", "")
                if r:
                    lines.append(f"  • {r}")
        timeline = getattr(self._last_result, "watch_timeline", "") or ""
        if timeline:
            lines.append("")
            lines.extend(timeline.splitlines())
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines))
        except Exception as exc:
            export_failed(exc, WE.EXPORT_DIAGNOSIS_REPORT, retry=self._export_report)
        else:
            import os
            ToastManager.show(f"✓ Saved to {os.path.basename(path)}", "success")

    def _on_progress(self, pct: int, msg: str) -> None:
        self._progress_bar.setValue(pct)
        self._step_lbl.setText(msg)
        if pct > 50:
            self._watch_done_btn.hide()   # watch step is over; later steps cannot be cut short

    def _on_finished(self, result) -> None:
        if result is None:
            self._reset()
            return
        self._show_result(result)

    def _nothing_wrong_text(self, result, summary: str) -> str:
        """Nothing was found: what was measured, what could not be, and what to do next. It was
        one fixed line, "No broadcast storms · No network loops", also in runs that never
        listened for either."""
        lines = [summary]
        checked, not_checked = getattr(result, "checked", []), getattr(result, "not_checked", [])
        if self._symptom == "noconn" and any("internet answers" in c for c in checked):
            lines = ["This device is online. If only one app or website fails, choose "
                     "\"A service is unreachable\" instead.", *lines]
        if checked:
            lines.append("Checked: " + "  ·  ".join(checked) + ".")
        if not_checked:
            lines.append(f"Not checked: {' and '.join(not_checked)}. That needs " + on_linux(
                "the right to listen to the network. Broadcast Storm says how to allow it.",
                "administrator rights" + (" and Npcap." if sys.platform == "win32" else ".")))
        return "\n".join(lines)

    def _show_result(self, result) -> None:
        sev      = getattr(result, "global_severity", "INFO")
        summary  = getattr(result, "plain_summary",   "") or "No issues detected."
        findings = getattr(result, "findings",        [])
        self._last_findings = list(findings)
        self._last_result = result
        self._show_watch_card()
        self._show_watch_modem(getattr(result, "watch_modem", None) or [])
        self._apply_settle_state()
        _save_diag_history(result, settling=self._results_dimmed())
        self.diagnosis_saved.emit()

        # Symptom context (S3-3) — remind the user what they reported
        _SYMPTOM_LABELS = {
            "slow":     "You reported: My internet is slow",
            "dropping": "You reported: My connection keeps dropping",
            "noconn":   "You reported: I can't connect at all",
            "other":    "You reported: Something else",
        }
        ctx = _SYMPTOM_LABELS.get(self._symptom, "")
        if ctx:
            self._symptom_ctx_lbl.setText(ctx)
            self._symptom_ctx_lbl.show()
        else:
            self._symptom_ctx_lbl.hide()

        prev_headlines = self._prev_finding_headlines.copy()

        # Clear hero card
        while self._hero_card_layout.count():
            item = self._hero_card_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        # Clear other findings (preserve trailing stretch)
        while self._findings_layout.count() > 1:
            item = self._findings_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        if not findings:
            _s.themed_ss(self._verdict_card, "QFrame#verdictCard {{ background:{BG_CARD};"
                " border-left:4px solid {GREEN}; border-top:1px solid {BORDER};"
                " border-right:1px solid {BORDER}; border-bottom:1px solid {BORDER}; }}")
            self._verdict_title.setText("Your network looks healthy")
            _s.themed_ss(self._verdict_title, "font-size:13px; font-weight:bold; color:{GREEN};"
                " border:none; background:transparent;")
            self._verdict_text.setText(self._nothing_wrong_text(result, summary))
            self._hero_card_container.hide()
            self._other_toggle.hide()
            self._findings_scroll.hide()
            self._grade_cta.show()
        else:
            color = _sev_color(sev)
            self._verdict_card.setStyleSheet(
                f"QFrame#verdictCard {{ background:{_s.BG_CARD};"
                f" border-left:4px solid {color}; border-top:1px solid {_s.BORDER};"
                f" border-right:1px solid {_s.BORDER}; border-bottom:1px solid {_s.BORDER}; }}"
            )
            self._verdict_title.setText(f"Diagnosis — {_sev_label(sev)}")
            self._verdict_title.setStyleSheet(
                f"font-size:13px; font-weight:bold; color:{color};"
                f" border:none; background:transparent;"
            )
            self._verdict_text.setText(summary)
            self._grade_cta.hide()

            # Hero card — "Do this first": top finding, larger label
            hero_finding = findings[0]
            hero = self._make_finding_card(hero_finding, hero=True)
            self._hero_card_layout.addWidget(hero)
            self._hero_card_container.show()

            # Remaining findings in the collapsible section
            rest = findings[1:5]
            if rest:
                for finding in rest:
                    card = self._make_finding_card(finding)
                    self._findings_layout.insertWidget(
                        self._findings_layout.count() - 1, card
                    )
                self._other_expanded = False
                self._findings_scroll.hide()
                self._other_toggle.setText(f"▶  Other findings ({len(rest)})")
                self._other_toggle.show()
            else:
                self._other_toggle.hide()
                self._findings_scroll.hide()

        # Update headline tracking and show diff badge on re-runs. Another symptom runs other
        # checks: what they do not look at is not "resolved".
        current_headlines = {getattr(f, "headline", "") for f in findings if getattr(f, "headline", "")}
        same_checks = self._prev_symptom == self._symptom
        self._prev_symptom = self._symptom
        if prev_headlines and same_checks:
            new_count = len(current_headlines - prev_headlines)
            gone_count = len(prev_headlines - current_headlines)
            parts = []
            if new_count:
                parts.append(f"▲ {new_count} new finding{'s' if new_count != 1 else ''}")
            if gone_count:
                parts.append(f"▼ {gone_count} resolved")
            if parts:
                self._diff_lbl.setText("  ·  ".join(parts) + " since last run")
                self._diff_lbl.show()
            else:
                self._diff_lbl.setText("No change since last run")
                _s.themed_ss(self._diff_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent;"
                    " border:none; padding:0 2px;")
                self._diff_lbl.show()
        else:
            self._diff_lbl.hide()
        self._prev_finding_headlines = current_headlines

        self._share_card.show()
        self._review_card.offer(self._symptom, [getattr(f, "category", "") for f in findings])
        self._stack.setCurrentIndex(_DONE)

    def _show_history_dialog(self) -> None:
        dlg = _DiagHistoryDialog(self)
        run_dialog(dlg)


class _DiagHistoryDialog(QDialog):
    """Shows the last 5 diagnosis results stored in QSettings."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Diagnosis History")
        self.setMinimumWidth(480)
        _s.themed_ss(self, "QDialog {{ background:{BG_DARK}; }} QLabel {{ background:transparent; border:none; }}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 12)
        lay.setSpacing(10)

        try:
            s = QSettings("NetSentinel", "NetSentinel")
            history = _json.loads(s.value("diagnosis/history", "[]"))
        except Exception:
            history = []

        if not history:
            lbl = QLabel("No diagnosis runs recorded yet.")
            _s.themed_ss(lbl, "color:{TEXT_MUTED}; font-size:12px;")
            lay.addWidget(lbl)
        else:
            for entry in history:
                sev = entry.get("severity", "INFO")
                color = _sev_color(sev)
                ts = entry.get("ts", 0)
                dt_str = _dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "–"
                findings = entry.get("findings", [])
                summary = entry.get("summary", "")

                card = QFrame()
                card.setStyleSheet(
                    f"QFrame {{ background:{_s.BG_CARD}; border-left:3px solid {color};"
                    f" border-top:1px solid {_s.BORDER}; border-right:1px solid {_s.BORDER};"
                    f" border-bottom:1px solid {_s.BORDER}; border-radius:3px; }}"
                )
                c_lay = QVBoxLayout(card)
                c_lay.setContentsMargins(12, 8, 12, 8)
                c_lay.setSpacing(4)

                hdr_row = QHBoxLayout()
                sev_lbl = QLabel(_sev_label(sev))
                sev_lbl.setStyleSheet(
                    f"color:{color}; font-weight:bold; font-size:11px;"
                    f" border:1px solid {color}; border-radius:3px; padding:1px 6px;"
                )
                if entry.get("settling"):
                    dt_str += "  ·  while settling after a change"
                time_lbl = QLabel(dt_str)
                _s.themed_ss(time_lbl, "color:{TEXT_MUTED}; font-size:11px;")
                n_lbl = QLabel(f"{len(findings)} finding{'s' if len(findings) != 1 else ''}")
                _s.themed_ss(n_lbl, "color:{TEXT_SECONDARY}; font-size:11px;")
                hdr_row.addWidget(sev_lbl)
                hdr_row.addWidget(time_lbl)
                hdr_row.addStretch()
                hdr_row.addWidget(n_lbl)
                c_lay.addLayout(hdr_row)

                if summary:
                    sum_lbl = QLabel(summary)
                    sum_lbl.setWordWrap(True)
                    _s.themed_ss(sum_lbl, "color:{TEXT_PRIMARY}; font-size:11px;")
                    c_lay.addWidget(sum_lbl)

                for f in findings[:3]:
                    hl = f.get("headline", "")
                    if hl:
                        f_lbl = QLabel(f"  • {hl}")
                        _s.themed_ss(f_lbl, "color:{TEXT_SECONDARY}; font-size:10px;")
                        c_lay.addWidget(f_lbl)

                lay.addWidget(card)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        _s.themed_ss(bb, "QPushButton {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER};"
            " border-radius:4px; padding:4px 16px; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        lay.addWidget(bb)
