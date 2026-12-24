"""
monitor_state.py — _MonitorStateMixin and related helpers.

Extracted from ui/dashboard.py (Sprint 19).
Covers: verdict/badge/pill display, KPI tiles, pulse bar, section badges,
overall verdict, and the RiskBadge / VerdictPanel widget classes.
"""
from __future__ import annotations

import logging
import re
import time

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.alert_types import SECURITY_RELEVANT_RULE_TYPES, needs_attention
from modules.health_score import network_verdict

from ui import styles as _s
from ui.nav.labels import NavLabel as L
from ui.styles import (
    RISK_BG,
    RISK_COLORS,
    STATUS_ICON_CRIT,
    STATUS_ICON_OK,
    STATUS_ICON_WARN,
)
from ui.widgets.device_detail_pane import _wire_close_icon

_log = logging.getLogger(__name__)

# What's Wrong? severity → the internal risk level it raises the header badge to.
# LOW/INFO are absent on purpose: a minor or clean diagnosis raises nothing.
_WHATS_WRONG_LEVEL = {"CRITICAL": "HIGH", "HIGH": "HIGH", "MEDIUM": "MEDIUM"}
_LEVEL_RANK = {"CLEAN": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3}

# ── Module-level colour helpers ───────────────────────────────────────────────

def _color_for_level(level: str) -> str:
    return RISK_COLORS.get(level.upper(), _s.TEXT_SECONDARY)


def _bar_colour(state: str) -> str:
    """The verdict's colour on the header, which is dark in both themes."""
    return {"green": _s.NAV_BAR_GREEN, "amber": _s.AMBER,
            "red": _s.NAV_BAR_RED}.get(state, _s.NAV_BAR_FG)


def _icon_for_level(level: str) -> str:
    """Return a shape icon for the risk level so colour is not the sole indicator."""
    lvl = level.upper()
    if lvl in ("CLEAN", "LOW"):
        return STATUS_ICON_OK
    if lvl in ("WARNING", "MEDIUM"):
        return STATUS_ICON_WARN
    if lvl in ("HIGH", "STORM"):
        return STATUS_ICON_CRIT
    return "○"


def _bg_for_level(level: str) -> str:
    return RISK_BG.get(level.upper(), _s.BG_CARD)


# ── Widget classes ────────────────────────────────────────────────────────────

class RiskBadge(QLabel):
    def __init__(self, level: str, parent=None):
        super().__init__(level.upper(), parent)
        color = _color_for_level(level)
        bg    = _bg_for_level(level)
        self.setStyleSheet(
            f"color:{color}; background:{bg}; border:1px solid {color};"
            "border-radius:3px; padding:1px 8px; font-weight:bold; font-size:10px;"
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)


_VERDICT_COLLAPSED_KEY = "ui/verdict_collapsed"


class VerdictPanel(QFrame):
    """Traffic-light coloured plain-English verdict box — collapsible via the ▼/▶ toggle."""

    close_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("verdictFrame")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── Header row: title + toggle + dismiss ─────────────────────────────
        hdr = QWidget()
        hdr.setStyleSheet("background:transparent;")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(12, 6, 6, 4)
        hdr_lay.setSpacing(4)

        self._title = QLabel("Overall Verdict")
        self._title.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))

        _btn_style = (
            "QPushButton {{ background:transparent; border:none;"
            " color:{TEXT_MUTED}; font-size:11px; }}"
            "QPushButton:hover {{ color:{TEXT_PRIMARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_MUTED}; }}"
        )

        self._toggle_btn = QPushButton("▼")
        self._toggle_btn.setFixedSize(22, 22)
        self._toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_btn.setToolTip(_s.safe_tooltip("Collapse / expand verdict"))
        _s.themed_ss(self._toggle_btn, _btn_style)
        self._toggle_btn.clicked.connect(self._on_toggle)

        self._close_btn = QPushButton()
        self._close_btn.setFixedSize(22, 22)
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setToolTip(_s.safe_tooltip("Dismiss — reappears after next scan"))
        _wire_close_icon(self._close_btn, "TEXT_PRIMARY")
        _s.themed_ss(self._close_btn, "QPushButton {{ background:transparent; border:none; }}"
            "QPushButton:hover {{ background:transparent; }}"
            "QPushButton:pressed {{ background:transparent; }}")
        self._close_btn.clicked.connect(self.close_requested)

        hdr_lay.addWidget(self._title, 1)
        hdr_lay.addWidget(self._toggle_btn)
        hdr_lay.addWidget(self._close_btn)
        outer.addWidget(hdr)

        # ── Body: multi-line verdict text ─────────────────────────────────────
        self._text = QLabel("Run a scan to see results.")
        self._text.setObjectName("verdictText")
        self._text.setWordWrap(True)
        self._text.setFont(QFont("Segoe UI", 11))
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self._text)

        self._set_level("UNKNOWN")

        # Default collapsed — only expand if user explicitly clicked the toggle before
        qs = QSettings("NetSentinel", "NetSentinel")
        if qs.value(_VERDICT_COLLAPSED_KEY, True, type=bool):
            self._text.setVisible(False)
            self._toggle_btn.setText("▶")

    def _on_toggle(self) -> None:
        collapsed = not self._text.isVisible()
        self._text.setVisible(collapsed)
        self._toggle_btn.setText("▼" if collapsed else "▶")
        QSettings("NetSentinel", "NetSentinel").setValue(
            _VERDICT_COLLAPSED_KEY, not collapsed
        )

    def _set_level(self, level: str):
        color = _color_for_level(level)
        bg    = _bg_for_level(level)
        self.setStyleSheet(
            f"QFrame#verdictFrame {{ background:{bg}; border-left:4px solid {color};"
            f"border-radius:0px; border-top:1px solid {_s.BORDER};"
            f"border-right:1px solid {_s.BORDER}; border-bottom:1px solid {_s.BORDER}; }}"
        )
        self._title.setStyleSheet(
            f"color:{color}; font-weight:bold; background:transparent;"
        )
        _s.themed_ss(self._text, "color:{TEXT_PRIMARY}; padding:2px 12px 8px 12px; font-size:11px;")

    def update(self, text: str, level: str = "UNKNOWN"):
        self._set_level(level)
        self._text.setText(text)
        # Respect the user's collapsed preference — never auto-expand


# ── Mixin ─────────────────────────────────────────────────────────────────────

class _MonitorStateMixin:
    """Methods that manage monitoring state indicators: badges, pills, verdict, KPI tiles."""

    # ── Alert badge ───────────────────────────────────────────────────────────

    def _refresh_alert_badge(self) -> None:
        if not hasattr(self, "_store") or self._store is None:
            return
        # Rail mode: dot + tooltip handled by _refresh_section_badges
        self._refresh_section_badges()
        # Also refresh the Home card on this 30s cadence, not just the 10s
        # pulse timer's own trigger points -- keeps rail badge and card from
        # drifting apart between scans.
        self._push_monitor_pills()

    # ── KPI bar (Devices page) ────────────────────────────────────────────────

    def _build_kpi_bar(self) -> QWidget:
        """
        Four KPI tiles: Devices | High risk | Not identified | Device scan.
        Sits at the top of the Devices page. Values are updated by _update_kpi_tiles().
        """
        bar = QWidget()
        bar.setFixedHeight(56)
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 6)
        row.setSpacing(8)

        def _tile(dot_cname: str, label: str, start_val: str, start_cname: str):
            """Return (tile QFrame, dot QLabel, value QLabel).

            dot_cname/start_cname are ui/styles.py token NAMES, not resolved values.
            """
            tile = QFrame()
            tile.setObjectName("card")
            _s.themed_ss(tile, lambda c=dot_cname: (
                f"QFrame#card{{background:{_s.BG_CARD};border:1px solid {_s.BORDER};"
                f"border-left:3px solid {getattr(_s, c)};border-radius:0px;}}"
            ))
            vl = QVBoxLayout(tile)
            vl.setContentsMargins(8, 4, 8, 4)
            vl.setSpacing(1)

            hdr = QHBoxLayout()
            hdr.setSpacing(4)
            dot = QLabel("●")
            _s.themed_ss(dot, lambda c=dot_cname: (
                f"color:{getattr(_s, c)}; font-size:9px; background:transparent; border:none;"
            ))
            lbl_w = QLabel(label)
            _s.themed_ss(lbl_w, "color:{TEXT_SECONDARY}; font-size:9px; background:transparent; border:none;")
            hdr.addWidget(dot)
            hdr.addWidget(lbl_w)
            hdr.addStretch()
            val = QLabel(start_val)
            _s.themed_ss(val, lambda c=start_cname: (
                f"color:{getattr(_s, c)}; font-size:18px; font-weight:bold;"
                "background:transparent; border:none;"
            ))
            vl.addLayout(hdr)
            vl.addWidget(val)
            return tile, dot, val

        # Nothing is green before it was checked.
        t1, _d1, v1 = _tile("ACCENT",     "DEVICES",        "—", "ACCENT")
        t2, d2,  v2 = _tile("TEXT_MUTED", "HIGH RISK",      "—", "TEXT_MUTED")
        t3, _d3, v3 = _tile("TEXT_MUTED", "NOT IDENTIFIED", "—", "TEXT_SECONDARY")
        t4, d4,  v4 = _tile("ACCENT",     "DEVICE SCAN",    "Idle", "ACCENT")

        self._kpi_nodes_val  = v1
        self._kpi_risk_val   = v2;  self._kpi_risk_dot   = d2;  self._kpi_risk_tile   = t2
        self._kpi_unknown_val = v3
        self._kpi_scan_val   = v4;  self._kpi_scan_dot   = d4

        for t in (t1, t2, t3, t4):
            row.addWidget(t)
        return bar

    def _update_kpi_tiles(self, data: dict, extra_count: int = 0) -> None:
        """Refresh KPI tile values from a completed scan result dict.

        extra_count covers mesh/plugin-only devices that are visible in the Devices
        table but deliberately absent from data["devices"] (which stays ARP-truth) —
        without it the DEVICES tile reads 0 beside a table full of rows.
        """
        devices    = data.get("devices", [])
        total      = len(devices) + extra_count
        high_risk  = sum(
            1 for d in devices
            if (d.risk_level if not isinstance(d, dict) else d.get("risk_level", "")) in ("HIGH", "CRITICAL")
        )

        # Nodes tile — always blue
        self._kpi_nodes_val.setText(str(total))
        _s.themed_ss(self._kpi_nodes_val, "color:{ACCENT}; font-size:18px; font-weight:bold;"
            "background:transparent; border:none;")

        # High risk tile — one such device makes the verdict red, so it is red here too
        risk_color = _s.GREEN if high_risk == 0 else _s.RED
        self._kpi_risk_val.setText(str(high_risk))
        self._kpi_risk_val.setStyleSheet(
            f"color:{risk_color}; font-size:18px; font-weight:bold;"
            "background:transparent; border:none;"
        )
        self._kpi_risk_dot.setStyleSheet(
            f"color:{risk_color}; font-size:9px; background:transparent; border:none;"
        )
        self._kpi_risk_tile.setStyleSheet(
            f"QFrame#card{{background:{_s.BG_CARD};border:1px solid {_s.BORDER};"
            f"border-left:3px solid {risk_color};border-radius:0px;}}"
        )

        self._count_unidentified()

        # Scan status tile — green "Complete"
        self._kpi_scan_val.setText("Complete")
        _s.themed_ss(self._kpi_scan_dot, "color:{GREEN}; font-size:9px; background:transparent; border:none;")
        _s.themed_ss(self._kpi_scan_val, "color:{GREEN}; font-size:18px; font-weight:bold;"
            "background:transparent; border:none;")

    def _count_unidentified(self) -> None:
        """Count what the list shows: a type can still come after the scan, or from the user."""
        if not hasattr(self, "_kpi_unknown_val"):
            return
        types = (self._m1_table.item(r, 5) for r in range(self._m1_table.rowCount()))
        self._kpi_unknown_val.setText(
            str(sum(1 for t in types if t is not None and t.text() == "Unknown Device")))

    # ── Verdict area ──────────────────────────────────────────────────────────

    def _build_verdict_area(self) -> QWidget:
        """Compact verdict strip at bottom — thin, doesn't waste screen space."""
        w = QWidget()
        _s.themed_ss(w, "background:{BG_CARD}; border-top:1px solid {BORDER};")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(0)

        self._verdict = VerdictPanel()
        self._verdict.close_requested.connect(w.hide)
        lay.addWidget(self._verdict, 1)
        return w

    # ── KPI-card helpers ──────────────────────────────────────────────────────

    def _stat_label(self, title: str, value: str) -> QFrame:
        """KPI card: coloured left border, label above, large number below."""
        frame = QFrame()
        _s.themed_ss(frame, "background:{BG_CARD}; border:1px solid {BORDER};"
            "border-left:3px solid {ACCENT}; border-radius:3px;")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(10, 6, 10, 6)
        fl.setSpacing(1)
        t = QLabel(title.upper())
        _s.themed_ss(t, "color:{TEXT_SECONDARY}; font-size:9px; font-weight:bold; letter-spacing:0.5px;")
        v = QLabel(value)
        _s.themed_ss(v, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;")
        v.setObjectName(f"stat_{title.replace('/','_').replace(' ','_')}")
        fl.addWidget(t)
        fl.addWidget(v)
        return frame

    def _find_stat_value(self, frame: QFrame):
        for child in frame.findChildren(QLabel):
            if child.objectName().startswith("stat_"):
                return child
        return None

    def _update_stat(self, frame: QFrame, value: str, color: str = None):
        if color is None:
            color = _s.TEXT_PRIMARY
        lbl = self._find_stat_value(frame)
        if lbl:
            lbl.setText(value)
            lbl.setStyleSheet(f"color:{color};font-size:18px;font-weight:bold;border:none;")

    # ── Status bar ────────────────────────────────────────────────────────────

    def _set_status(self, msg: str, detail: str = ""):
        self._status_bar.showMessage(f"  {msg}")
        self._status_bar.setToolTip(_s.safe_tooltip(detail) if detail else "")
        if not hasattr(self, "_progress"):
            return
        count_match = re.search(r"(\d+)\s*/\s*(\d+)", msg)
        if count_match:
            done, total = int(count_match.group(1)), int(count_match.group(2))
            if total > 0:
                self._progress.setRange(0, total)
                self._progress.setValue(done)
                return
        self._progress.setRange(0, 0)  # indeterminate -- no known total right now

    # ── Pulse bar ─────────────────────────────────────────────────────────────

    def _logger_running(self) -> bool:
        """Whether the Network Logger runs. Its source switches (logging/*_enabled) do not
        say: the connection log starts with the app and has none."""
        worker = getattr(self, "_logger_worker", None)
        return bool(worker and worker.isRunning())

    def _refresh_pulse_bar(self) -> None:
        """Update the four permanent status-bar indicators (called every 10 s)."""
        from ui.tabs_helpers import _scan_age_str

        _muted  = f"QLabel {{ padding: 0 8px; font-size: 11px; background: transparent; border: none; color: {_s.NAV_BAR_FG}; }} QLabel:hover {{ color: {_s.WHITE}; }}"
        _green  = f"QLabel {{ padding: 0 8px; font-size: 11px; background: transparent; border: none; color: {_s.NAV_BAR_GREEN}; }} QLabel:hover {{ color: {_s.WHITE}; }}"
        _amber  = f"QLabel {{ padding: 0 8px; font-size: 11px; background: transparent; border: none; color: {_s.AMBER}; }} QLabel:hover {{ color: {_s.WHITE}; }}"
        _red    = f"QLabel {{ padding: 0 8px; font-size: 11px; background: transparent; border: none; color: {_s.NAV_BAR_RED}; }} QLabel:hover {{ color: {_s.WHITE}; }}"

        # Online / Offline — the same answer as the verdict and the banner
        text, look = {
            "up":   (f"{STATUS_ICON_OK}  Online", _green),
            "slow": (f"{STATUS_ICON_WARN}  Slow", _amber),
            "down": (f"{STATUS_ICON_CRIT}  Offline", _red),
        }.get(self._internet.now, ("○  —", _muted))
        self._pulse_online_lbl.setText(text)
        self._pulse_online_lbl.setStyleSheet(look)

        # Device count
        n = getattr(self, "_device_count", 0)
        if n > 0:
            self._pulse_devices_lbl.setText(f"■  {n} device{'s' if n != 1 else ''}")
        else:
            self._pulse_devices_lbl.setText("■  —")
        self._pulse_devices_lbl.setStyleSheet(_muted)

        # Last scan age
        if self._last_scan_time > 0:
            self._pulse_scan_lbl.setText(f"Last scan: {_scan_age_str(self._last_scan_time)}")
            if hasattr(self, "_home_page"):
                self._home_page.set_last_scan(self._last_scan_time)   # same tick, same age
            for page in (getattr(self, "_home_page", None), getattr(self, "_overview_page", None)):
                if page is not None and page.isVisible():
                    page.refresh_scan_status()
        else:
            self._pulse_scan_lbl.setText("Last scan: —")
        self._pulse_scan_lbl.setStyleSheet(_muted)

        # Logger status
        logging_on = self._logger_running()
        if logging_on != getattr(self, "_logger_was_running", False):
            # Home must not go on saying "Monitoring is off." or offer to start it.
            self._logger_was_running = logging_on
            self._push_monitor_pills()
            self._compute_suggestions()
        if logging_on:
            self._pulse_logger_lbl.setText("⏺  Logging")
            self._pulse_logger_lbl.setStyleSheet(_green)
        else:
            self._pulse_logger_lbl.setText("○  Logger off")
            self._pulse_logger_lbl.setStyleSheet(_muted)

        self._show_lan_banner()
        self._refresh_open_problems()

    def _set_last_scan(self, ts: float) -> None:
        """Record when a device scan last finished, on every surface that shows it."""
        self._last_scan_time = ts
        for page in (getattr(self, "_home_page", None), getattr(self, "_overview_page", None)):
            if page is not None:
                page.set_last_scan(ts)

    def _sync_device_count(self) -> None:
        """The app's one device count: the last scan plus mesh/plugin-only devices,
        i.e. the rows on the Devices page. Ping cycles never call this."""
        if not self._m1_result:
            return  # a rescan is running — keep the last count on screen
        self._device_count = (len(self._m1_result.get("devices", []))
                              + len(getattr(self, "_m1_synth_macs", None) or ()))
        for page in (getattr(self, "_home_page", None), getattr(self, "_overview_page", None)):
            if page is not None:
                page.set_device_count(self._device_count)
        self._kpi_nodes_val.setText(str(self._device_count))
        self._refresh_pulse_bar()

    def _refresh_open_problems(self, rebuild_rows: bool = False) -> None:
        """Read the open problems once and give every surface the same answer.

        Status bar, Dashboard pill, Home's "Action needed" card, the header badge, Home's
        health card and the tray all follow from this one list.
        """
        known = getattr(self, "_open_problems", [])
        try:
            problems = [a for a in self._store.get_unacked_alerts() if needs_attention(a)] \
                if self._store else []
        except Exception:
            # An unreadable store must not read as "all clear": keep the last answer.
            _log.debug("open problems unreadable", exc_info=True)
            problems = known
        self._open_problems = problems
        critical = any(a.get("severity") == "CRITICAL" for a in problems)

        color = _s.NAV_BAR_RED if critical else _s.AMBER
        self._pulse_alerts_lbl.setText(f"⚠ {len(problems)}")
        self._pulse_alerts_lbl.setStyleSheet(
            f"QLabel {{ padding: 0 8px; font-size: 11px; background: transparent; border: none;"
            f" color: {color}; }} QLabel:hover {{ color: {_s.WHITE}; }}"
        )
        self._pulse_alerts_lbl.setHidden(not problems)
        if hasattr(self, "_overview_page"):
            self._overview_page.set_open_problems(len(problems), critical)
        if hasattr(self, "_home_page"):
            self._home_page.set_action_needed(len(problems), 0)
            changed = [a.get("id") for a in problems] != [a.get("id") for a in known]
            if changed or rebuild_rows:
                self._home_page.set_pending_alert_rows(problems)
        if hasattr(self, "_verdict_badge"):
            self._update_overall_verdict()

    def _on_verdict_badge_clicked(self) -> None:
        """The header's compact "Overall network status" badge has no detail
        view of its own -- the full VerdictPanel it summarises is built but
        never shown (see dashboard.py's _verdict_area comment). Route to
        whichever scan's page actually raised the current severity
        (_update_overall_verdict() tracks this in _verdict_cause_page); fall
        back to the plain-English diagnosis page when nothing more specific
        is known (e.g. a diagnostics-only escalation, which What's Wrong?
        itself produced)."""
        self._nav_rail_go_to(getattr(self, "_verdict_cause_page", None) or L.WHATS_WRONG)

    def _on_pulse_alerts_clicked(self) -> None:
        """Same two-step sequence _on_overview_navigate uses for "Notifications"
        from Home -- lands on Alert History with the unacked filter checked."""
        self._nav_rail_go_to(L.NOTIFICATIONS)
        if hasattr(self, "_notifications_page"):
            self._notifications_page.switch_to_history_tab(unacked_only=True)

    # ── Section badges ────────────────────────────────────────────────────────

    def _on_alerts_acknowledged(self) -> None:
        """Single wiring point for every acknowledge path.

        Tells the AlertEngine about the acknowledgement so an acked but still
        ongoing condition stops re-firing on its cooldown, then refreshes the
        badge/pills. Re-reads the acks from the store instead of taking ids
        from the caller, so the bulk bar, the alert drawer, the Home card's
        "Acknowledge all" and its per-row ✓ are all covered by one handler.
        """
        engine = getattr(self, "_alert_engine", None)
        store  = getattr(self, "_store", None)
        if engine is not None and store is not None:
            try:
                engine.load_ack_holds(store.get_recent_acks(int(time.time()) - 86400))
            except Exception:
                pass  # non-fatal — the ack still stands, it just won't mute re-fires
        self._push_monitor_pills()

    def _update_monitor_badge(self, _active: bool = False) -> None:
        """Refresh all section badges and Home pills when log source state changes."""
        self._push_monitor_pills()

    def _refresh_section_badges(self, *, arp: bool = None, dhcp: bool = None,
                                storm: bool = None, logger: bool = None) -> None:
        """Update rail section button dots for Monitor, Analysis, and Security Audit."""
        if not hasattr(self, "_nav_rail_buttons"):
            return
        if arp is None:
            arp = bool(hasattr(self, '_arp_worker') and self._arp_worker and self._arp_worker.isRunning())
        if dhcp is None:
            dhcp = bool(hasattr(self, '_dhcp_worker') and self._dhcp_worker and self._dhcp_worker.isRunning())
        if storm is None:
            storm = self._m3_monitoring_active()
        if logger is None:
            logger = self._logger_running()
        # Monitor — left dot: green when any log source is active, muted when idle
        mon_btn = self._nav_rail_buttons.get("Monitor")
        if mon_btn:
            mon_btn.set_badge("")   # top-right badge not used for Monitor
            mon_btn.set_left_dot(_s.GREEN if logger else _s.TEXT_MUTED)
        # Analysis — left dot: green when ARP watch or broadcast storm is running
        ana_btn = self._nav_rail_buttons.get("Analysis")
        if ana_btn:
            ana_btn.set_badge("")   # top-right badge not used for Analysis
            ana_btn.set_left_dot(_s.GREEN if (arp or storm) else _s.TEXT_MUTED)
        # Security Audit — numeric red pill when unacked alerts exist, green dot when DHCP running
        sec_btn = self._nav_rail_buttons.get("Security Audit")
        if sec_btn:
            try:
                alert_count = (
                    len(self._store.get_unacked_alerts(rule_types=SECURITY_RELEVANT_RULE_TYPES))
                    if self._store else 0
                )
            except Exception:
                alert_count = 0
            # Elevation state on the rail itself, so "several of these tools can't
            # run" is visible before the flyout is even opened. The left dot is a
            # separate paint slot from the badge above, so it never collides with
            # the numeric alert pill. Cleared when elevated (see _nav_rail_toggle:
            # the per-item "admin" pills disappear then too).
            _elevated = getattr(self, "_admin", False)
            sec_btn.set_left_dot("" if _elevated else _s.AMBER)
            _admin_note = "" if _elevated else " — not running as Administrator"
            if alert_count > 0:
                sec_btn.set_badge(alert_count)   # numeric red pill
                sec_btn.setToolTip(_s.safe_tooltip(
                    f"Security Audit — {alert_count} unacknowledged alert(s){_admin_note}"))
            elif dhcp:
                sec_btn.set_badge(_s.GREEN)
                sec_btn.setToolTip(_s.safe_tooltip(f"Security Audit{_admin_note}"))
            else:
                sec_btn.set_badge(0)
                sec_btn.setToolTip(_s.safe_tooltip(f"Security Audit{_admin_note}"))

        # POLISH-2: CVE Tracker — count of Open-state CVEs
        cve_btn = self._nav_rail_buttons.get("CVE Tracker")
        if cve_btn and self._store:
            try:
                open_cves = len(self._store.list_cve_lifecycles(state_filter="Open"))
            except Exception:
                open_cves = 0
            cve_btn.set_badge(open_cves if open_cves > 0 else 0)
            if open_cves:
                cve_btn.setToolTip(_s.safe_tooltip(f"CVE Tracker — {open_cves} open CVE{'s' if open_cves != 1 else ''}"))

        # POLISH-2: TLS & Exposure — count of expiring / expired certs
        tls_btn = self._nav_rail_buttons.get("TLS & Exposure")
        if tls_btn and self._store:
            try:
                certs = self._store.query_cert_status(hours=168)
                expired  = sum(1 for c in certs if getattr(c, "is_expired", False))
                expiring = sum(
                    1 for c in certs
                    if not getattr(c, "is_expired", False)
                    and getattr(c, "days_remaining", None) is not None
                    and 0 <= c.days_remaining <= 30
                )
            except Exception:
                expired = expiring = 0
            cert_total = expired + expiring
            if cert_total > 0:
                tls_btn.set_badge(_s.RED if expired > 0 else _s.AMBER)
                tls_btn.setToolTip(_s.safe_tooltip(
                    f"TLS & Exposure — {expired} expired, {expiring} expiring soon"
                    if expired else f"TLS & Exposure — {expiring} cert{'s' if expiring != 1 else ''} expiring soon"
                ))
            else:
                tls_btn.set_badge(0)

        # POLISH-2: Config Snapshots — drift indicator "≠" when auto-snapshot drifted
        base_btn = self._nav_rail_buttons.get("Config Snapshots")
        if base_btn:
            if getattr(self, "_baseline_has_drift", False):
                base_btn.set_badge(_s.AMBER)
                base_btn.setToolTip(_s.safe_tooltip("Config Snapshots — baseline drift detected"))
            else:
                base_btn.set_badge(0)

    # ── Flyout dots ───────────────────────────────────────────────────────────

    def _set_flyout_dot(self, label: str, color: str) -> None:
        """Set or clear a status dot on a flyout item by label."""
        if not hasattr(self, "_flyout_dots"):
            self._flyout_dots: dict[str, str] = {}
        self._flyout_dots[label] = color
        if hasattr(self, "_nav_flyout"):
            self._nav_flyout.apply_dot(label, color)

    # ── Monitor pills ─────────────────────────────────────────────────────────

    #: Freshness-pill name → the scan-registry label whose "error" state marks it failing.
    #: The registry is where S1 routes these monitors' failures (owner decision 2026-09-17:
    #: no separate app-health producers for them).
    _PILL_REGISTRY_LABELS = {
        "ARP": "ARP Spoof Watch",
        "DHCP": "DHCP Rogue Monitor",
        "Storm": "Broadcast Storm",
        "Logger": "Network Logger",
    }

    def _pill_failures(self) -> dict:
        """S4.2 — the pills whose monitor's last run failed, keyed by pill name.

        Empty when nothing is failing, which is the common case; ``set_monitor_pills``
        treats an empty mapping as "paint every ON pill green", so there is no separate
        off state to carry (S10.2 removed the flag that used to supply one).
        """
        registry = getattr(self, "_scan_registry", {}) or {}
        failing = {}
        for name, label in self._PILL_REGISTRY_LABELS.items():
            entry = registry.get(label) or {}
            if entry.get("state") == "error":
                failing[name] = entry.get("error") or ""
        return failing

    def _repaint_pill_failures(self) -> None:
        """Repaint Home's pills after a registry change, without _push_monitor_pills' DB reads."""
        home = getattr(self, "_home_page", None)
        states = getattr(home, "_last_pill_states", None)
        if home is None or states is None:
            return
        home.set_monitor_pills(*states, failing=self._pill_failures())

    def _push_monitor_pills(self) -> None:
        """Push current monitoring states to Home pills, flyout dots, and section badges."""
        arp    = bool(hasattr(self, '_arp_worker')  and self._arp_worker  and self._arp_worker.isRunning())
        dhcp   = bool(hasattr(self, '_dhcp_worker') and self._dhcp_worker and self._dhcp_worker.isRunning())
        storm  = self._m3_monitoring_active()
        logger = self._logger_running()
        if hasattr(self, "_home_page"):
            self._home_page.set_monitor_pills(arp, dhcp, storm, logger, failing=self._pill_failures())
            if self._store is not None:
                self._refresh_open_problems(rebuild_rows=True)
        # Flyout item dots — always reflect current state.
        # Network Logger is NOT set here (F-57): its dot is exclusively owned by
        # the scan registry (_nav_set_scan_state(L.NETWORK_LOGGER, ...), called
        # from ui/tabs_logger.py on real start/stop) so it can show
        # running/fresh/stale/error, not just this binary checkbox-derived on/off.
        #
        # S1.1 extends that transfer to ARP Spoof Watch and DHCP Rogue Monitor
        # for a sharper reason: `arp`/`dhcp` above are just worker.isRunning(),
        # and a ProactiveProbeWorker keeps running after a probe raises. Writing
        # GREEN here therefore repainted a *failing* monitor as healthy and
        # erased the "error" state its error slot had just recorded. Both dots
        # now come from the registry (app.py's watch wiring + ui/tabs_monitors.py).
        # Home pills below still derive from isRunning() — that is F1b, untouched.
        self._set_flyout_dot("Broadcast Storm",    _s.GREEN if storm  else "")
        # AUTO-1/2: Automation dot and tile — green if any rule fired in last 24h
        try:
            from modules.automation_hooks import get_engine as _get_ae
            _ae = _get_ae()
            _auto_ts = _ae.get_last_triggered()
            _auto_rules = _ae.get_rules()
            import time as _t
            _auto_active = _auto_ts > 0 and (_t.time() - _auto_ts) < 86400
            self._set_flyout_dot("Automation Hooks", _s.GREEN if _auto_active else "")
            if hasattr(self, "_monitor_overview_page"):
                self._monitor_overview_page.set_automation_status(
                    len(_auto_rules), _auto_ts
                )
        except Exception:
            pass  # non-fatal
        # HEALTH-1/4: push health + config completeness to Settings page
        if hasattr(self, "_settings_page"):
            try:
                bw_running = bool(
                    getattr(self, "_bw_worker", None)
                    and self._bw_worker.isRunning()
                )
                scan_sched_running = bool(
                    getattr(self, "_sched_worker", None)
                    and self._sched_worker.isRunning()
                )
                # Started in app.py and only registered here (register_external_worker).
                from workers.report_scheduler_worker import ReportSchedulerWorker
                report_sched_running = any(
                    isinstance(w, ReportSchedulerWorker) and w.isRunning()
                    for w in getattr(self, "_external_workers", ())
                )
                db_ok = self._store is not None
                self._settings_page.refresh_health_status({
                    "Scheduler":           ("Running" if scan_sched_running else "Stopped", scan_sched_running),
                    "ARP Monitor":         ("Running" if arp           else "Stopped", arp),
                    "Bandwidth Monitor":   ("Running" if bw_running     else "Stopped", bw_running),
                    "Report Scheduler":    ("Running" if report_sched_running else "Stopped", report_sched_running),
                    "Database":            ("OK"      if db_ok          else "Error",   db_ok),
                    "Logger":              ("Active"  if logger          else "Inactive", logger),
                })
                cve_count = 0
                rule_count = 0
                try:
                    from modules.automation_hooks import get_engine as _gae
                    rule_count = len(_gae().get_rules())
                except Exception:
                    pass  # non-fatal
                try:
                    if self._store:
                        cve_count = len(self._store.list_cve_lifecycles() or [])
                except Exception:
                    pass  # non-fatal
                self._settings_page.refresh_config_completeness(cve_count, rule_count)
            except Exception:
                pass  # non-fatal
        # Section button badges
        self._refresh_section_badges(arp=arp, dhcp=dhcp, storm=storm, logger=logger)
        # Push to Active Monitors page
        if hasattr(self, "_monitor_overview_page"):
            self._monitor_overview_page.set_arp_status(arp, alerted=False)
            self._monitor_overview_page.set_dhcp_status(dhcp)
            if self._store is not None:
                try:
                    self._monitor_overview_page.set_monitor_event_times(
                        arp=self._store.get_last_event_time("ARP"),
                        dhcp=self._store.get_last_event_time("DHCP"),
                        storm=self._store.get_last_event_time("Storm"),
                        iot=self._store.get_last_event_time("IoT"),
                        ports=self._store.get_last_event_time("Port"),
                        cve=self._store.get_last_event_time("CVE"),
                    )
                except Exception:
                    pass  # non-fatal

    def _m3_monitoring_active(self) -> bool:
        """Return True if any scan worker (including storm) is currently running."""
        return any(
            w.isRunning()
            for w in getattr(self, "_workers", [])
            if hasattr(w, "isRunning")
        )

    def _refresh_hardware_badge(self) -> None:
        """Update the Extend section rail button tooltip to show active plugin count."""
        n = len(getattr(self, "_plugin_pages", {}))
        if n == 0:
            return
        btn = self._nav_rail_buttons.get("Extend")
        if btn:
            btn.setToolTip(_s.safe_tooltip(f"Extend — {n} plugin{'s' if n != 1 else ''} active"))

    # ── Overall verdict ───────────────────────────────────────────────────────

    def _on_whats_wrong_saved(self) -> None:
        """A What's Wrong? run was saved: re-evaluate the header badge now, and
        again once that run stops counting (diagnosis_page.DIAG_BADGE_MAX_AGE_S)."""
        from ui.pages.diagnosis_page import DIAG_BADGE_MAX_AGE_S
        self._update_overall_verdict()
        timer = getattr(self, "_whats_wrong_expiry_timer", None)
        if timer is None:
            timer = QTimer(self)            # parented: dies with the window (RULE-WIN5)
            timer.setSingleShot(True)
            timer.timeout.connect(self._update_overall_verdict)
            self._whats_wrong_expiry_timer = timer
        timer.start(int(DIAG_BADGE_MAX_AGE_S * 1000) + 1000)

    def _verdict_headline(self) -> str:
        """The header's word plus the reason, for the surfaces with room for a sentence."""
        from ui.tabs_helpers import risk_to_label
        v = self._network_verdict
        return f"{risk_to_label(v.level)} — {v.detail}"

    def _on_health_snapshot(self, snapshot) -> None:
        """HealthWorker tick: refresh the verdict, then extend Home's 7-day line."""
        self._refresh_open_problems()
        self._home_page.on_health_update(snapshot)

    def _update_overall_verdict(self):
        verdicts = []
        level = "CLEAN"
        # Nav label of whichever scan most recently raised `level` -- lets the
        # header badge (_on_verdict_badge_clicked) route to the specific page
        # with the actual finding, instead of a generic diagnosis entry point.
        cause_page = None

        if self._m1_result:
            v = self._m1_result.get("plain_verdict", "")
            if v:
                verdicts.append(v)
            if self._m1_result.get("high_risk_count", 0) > 0:
                level = "HIGH"
                cause_page = L.DEVICES

        if self._m2_result:
            v = self._m2_result.get("plain_verdict", "")
            if v:
                verdicts.append(v)
            if self._m2_result.get("rogue_count", 0) > 0:
                level = "HIGH"
                cause_page = L.ROGUE_BRIDGE_STP

        if self._m3_result:
            storm_level = (
                self._m3_result.storm_level
                if not isinstance(self._m3_result, dict)
                else self._m3_result.get("storm_level", "CLEAN")
            )
            v = (
                self._m3_result.plain_verdict
                if not isinstance(self._m3_result, dict)
                else self._m3_result.get("plain_verdict", "")
            )
            if v:
                verdicts.append(v)
            if storm_level in ("STORM", "WARNING") and level == "CLEAN":
                level = "MEDIUM" if storm_level == "WARNING" else "HIGH"
                cause_page = L.BROADCAST_STORM

        if self._m4_result:
            v = (
                self._m4_result.plain_verdict
                if not isinstance(self._m4_result, dict)
                else self._m4_result.get("plain_verdict", "")
            )
            if v:
                verdicts.append(v)
            # A nearby device waiting to be set up (rogue_count) says nothing about this
            # network, so WiFi Networks mentions it and the verdict stays as it is.

        if self._m5_result:
            v = (
                self._m5_result.plain_verdict
                if not isinstance(self._m5_result, dict)
                else self._m5_result.get("plain_verdict", "")
            )
            if v:
                verdicts.append(v)
            stp_sigs = (
                self._m5_result.stp_signatures
                if not isinstance(self._m5_result, dict)
                else self._m5_result.get("stp_signatures", [])
            )
            if stp_sigs and level == "CLEAN":
                # The router was gone for 15 to 45 seconds: a switch can do that, and so can
                # a Wi-Fi reconnect. Rogue Bridge (STP) above is the check that proves one.
                level = "MEDIUM"
                cause_page = L.DNS_STABILITY

        if self._diag_result:
            v = getattr(self._diag_result, "plain_verdict", "") or ""
            if v:
                verdicts.append(f"Diagnostics: {v}")
            # Failed ping to gateway → escalate
            gw_ping = next(
                (p for p in getattr(self._diag_result, "ping_results", []) if p.host == "Gateway"),
                None,
            )
            if gw_ping and gw_ping.status == "FAIL" and level == "CLEAN":
                level = "HIGH"
                # No dedicated results page -- What's Wrong? is what produced
                # _diag_result in the first place, so leave cause_page unset
                # and let _on_verdict_badge_clicked() fall back to it.
            # DNS leak
            leak = getattr(self._diag_result, "dns_leak", None)
            if leak and getattr(leak, "leak_detected", False) and level == "CLEAN":
                level = "MEDIUM"

        # What's Wrong? — the newest saved run while it still counts (an hour, or
        # until a newer run replaces it). Without this the header read "All clear"
        # beside a HIGH diagnosis. It only raises: a clean or minor diagnosis must
        # never hide what a scan found.
        from ui.pages.diagnosis_page import latest_diagnosis
        ww = latest_diagnosis()
        ww_level = _WHATS_WRONG_LEVEL.get(str((ww or {}).get("severity", "")).upper())
        if ww_level:
            if ww.get("summary"):
                verdicts.append(f"What's Wrong?: {ww['summary']}")
            if _LEVEL_RANK[ww_level] > _LEVEL_RANK.get(level, 0):
                level = ww_level
                cause_page = L.WHATS_WRONG

        # The one verdict: the worst of the findings above and the open problems. Every
        # screen that says how the network is doing shows this and nothing else.
        verdict = network_verdict(
            level, getattr(self, "_open_problems", []),
            checked=getattr(self, "_last_scan_time", 0) > 0,
            offline=self._internet.trouble,
        )
        if verdict.offline:
            cause_page = L.WHATS_WRONG
        elif verdict.open_problems and _LEVEL_RANK[verdict.level] > _LEVEL_RANK.get(level, 0):
            cause_page = L.NOTIFICATIONS
        level = verdict.level
        self._network_verdict = verdict
        headline = self._verdict_headline()
        if hasattr(self, "_home_page"):
            self._home_page.show_verdict(headline, verdict)
        if getattr(self, "_tray_manager", None) is not None:
            self._tray_manager.set_health(verdict.state, headline)

        self._verdict_cause_page = cause_page
        combined = "\n\n".join(verdicts) if verdicts else "Scan in progress..."
        self._verdict.update(combined, level)
        # Show the compact status badge once real data is available
        from ui.tabs_helpers import risk_to_label as _r2l
        self._verdict_badge.setText(f"{_icon_for_level(level)} {_r2l(level)}")
        self._verdict_badge.setStyleSheet(
            f"color:{_bar_colour(verdict.state)}; font-size:11px; font-weight:bold; padding:0 8px;"
            "background:transparent; border:none;"
        )
        self._verdict_badge.setVisible(True)
