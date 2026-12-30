"""
SpeedTestPage — Ookla-style internet speed test.

Layout
──────
  Top:    Page title + subtitle
  Middle: [Server Selection card] | [Live Speed Gauge card]
  Action: Run Speed Test button + status label
  Bottom: Test History table
"""

from __future__ import annotations

import math
import sys
from typing import List, Optional

import matplotlib
matplotlib.use("QtAgg")
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from modules.chart_fonts import install as _install_chart_fonts
_install_chart_fonts()   # non-Latin text drew as empty boxes (DejaVu Sans only)

from PyQt6.QtCore import Qt, QEasingCurve, QSettings, QTimer, QVariantAnimation, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.app_settings import get_plan_speed_mbps, set_plan_speed_mbps
from ui.error_display import record_worker_error, show_worker_error, worker_error_text
from ui.widgets.device_detail_pane import _make_close_icon
from ui.styles import (
    CARD_RADIUS,
    STATUS_ICON_WARN,
)

from ui.pages.ookla_cli_banner import OoklaCliBanner
from modules.speed_drop_detector import (
    DROP_MIN_SAMPLES, SAME_SERVER_MIN_TESTS, evaluate_speed_drop, reference_server,
    same_server_points,
)
from modules.speed_tester_backends import FAILED_PING_MS, is_failed_speed_test
from modules.scan_persistence import record_speed_test

# ── Gauge constants ───────────────────────────────────────────────────────────
_GAUGE_START_DEG = 210     # 7 o'clock — 0 Mbps (left)
_GAUGE_END_DEG   = -30     # 5 o'clock — max Mbps (right)
_GAUGE_SPAN      = 240     # total arc degrees
_GAUGE_MAX_MBPS  = 1000.0
_GAUGE_R_OUTER   = 0.42
_GAUGE_R_INNER   = 0.28
_GAUGE_CENTER    = (0.0, -0.06)

# Log-scale tick marks matching speedtest.net
_GAUGE_TICKS = [1, 5, 10, 50, 100, 250, 500, 1000]
_GAUGE_MAJOR = {0, 10, 100, 1000}   # ticks that get a text label
_GAUGE_FONT = {"fontfamily": "Segoe UI"} if sys.platform == "win32" else {}     # a font that is not there is a warning in the log

# Gauge/series phase colours — read live (via _s) so a theme switch recolours
# them the moment refresh_theme() redraws.
def _color_download() -> str:
    return _s.ACCENT             # brand blue


def _color_upload() -> str:
    return _s.GREEN              # green


# ── S8-4: trend history helpers (pure — no Qt/matplotlib deps) ───────────────

def _rolling_average_download(points: list, window_days: float) -> list:
    """Trailing rolling average of download_mbps, aligned to `points` (ts ascending)."""
    window_s = window_days * 86400.0
    out = []
    for p in points:
        window_vals = [q.download_mbps for q in points if 0 <= p.ts - q.ts <= window_s]
        out.append(sum(window_vals) / len(window_vals) if window_vals else None)
    return out


def _format_hour_12h(hour: int) -> str:
    hour = hour % 24
    if hour == 0:
        return "12am"
    if hour == 12:
        return "12pm"
    return f"{hour % 12}{'am' if hour < 12 else 'pm'}"


def _time_of_day_insight(points: list) -> "str | None":
    """Plain-English sentence on which hours are fastest/slowest, or None.

    ``points`` must be one server's tests. An hour counts from two tests on, and the gap has
    to be 10 % or more: anything less is chance, not a pattern.
    """
    if len(points) < 5:
        return None
    import datetime as _dt
    from collections import defaultdict

    buckets: dict = defaultdict(list)
    for p in points:
        hour = _dt.datetime.fromtimestamp(p.ts).hour
        buckets[hour].append(p.download_mbps)
    if len(buckets) < 3:
        return None

    averages = {h: sum(v) / len(v) for h, v in buckets.items() if len(v) >= 2}
    if len(averages) < 2:
        return None
    best_hour = max(averages, key=averages.get)
    worst_hour = min(averages, key=averages.get)
    if averages[worst_hour] > averages[best_hour] * 0.9:
        return None
    return (
        f"Speeds tend to be fastest around {_format_hour_12h(best_hour)} and "
        f"slowest around {_format_hour_12h(worst_hour)}, based on your test history."
    )


# ── S8-5: comparative speed test context (pure — no Qt/DB deps) ─────────────

def _ordinal(n: int) -> str:
    if 11 <= n % 100 <= 13:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _compute_speed_comparison(
    history_60d: list, now_ts: float, new_download_mbps: float, server_name: str = "",
) -> "str | None":
    """Build "this is your Xth fastest test…" context from 60 days of history.

    `history_60d` must already include the just-recorded test (i.e. queried
    after the record_speed_test() call) so the rank reflects all known tests.

    3d: with `server_name` (the test's server) having SAME_SERVER_MIN_TESTS tests in
    the last 30 days, rank and averages use that server's tests only and say so.
    """
    cutoff_30 = now_ts - 30 * 86400.0
    on = ""
    if server_name:
        _, same = same_server_points(
            [p for p in history_60d if p.ts >= cutoff_30], server_name)
        if same:
            history_60d = [p for p in history_60d if p.server_name == server_name]
            on = f" on {server_name}"
    recent  = [p.download_mbps for p in history_60d if p.ts >= cutoff_30]
    prior   = [p.download_mbps for p in history_60d if p.ts < cutoff_30]
    if not recent:
        return None

    sorted_recent = sorted(recent, reverse=True)
    try:
        rank = sorted_recent.index(new_download_mbps) + 1
    except ValueError:
        rank = 1
    monthly_avg = sum(recent) / len(recent)
    text = (
        f"This is your {_ordinal(rank)} fastest test{on} in the last 30 days. "
        f"Monthly average{on} is {monthly_avg:.0f} Mbps"
    )
    if prior:
        prior_avg = sum(prior) / len(prior)
        if prior_avg > 0:
            delta_pct = (monthly_avg - prior_avg) / prior_avg * 100.0
            if abs(delta_pct) < 1:
                return text + ", about the same as last month."
            direction = "up" if delta_pct > 0 else "down"
            return text + f", {direction} {abs(delta_pct):.0f}% from last month."
    return text + "."


def _hist_point_tooltip(d, dl_v: float, ul_v: float, p) -> str:
    """Hover text for one history-chart point; 3d adds the server it ran on."""
    server = ", ".join(x for x in (p.server_name, p.server_city) if x) or "Unknown server"
    return (f"{d.strftime('%Y-%m-%d %H:%M')}\n↓ {dl_v:.1f} Mbps  ↑ {ul_v:.1f} Mbps\n"
            f"Ping: {p.ping_ms:.0f} ms\nServer: {server}")


def _is_slow_speed_result(download_mbps: float) -> bool:
    """S9-3: threshold for the one-time speed-history contextual prompt.

    Mirrors the GREEN/AMBER/RED threshold already used for the home page
    speed mini-card (>25 Mbps is the "good" cutoff).
    """
    return download_mbps < 25


def _rsrp_color(rsrp) -> str:
    if rsrp is None:
        return _s.TEXT_MUTED
    try:
        v = float(rsrp)
    except (TypeError, ValueError):
        return _s.TEXT_MUTED
    if v >= -80:
        return _s.GREEN
    if v >= -100:
        return _s.AMBER
    return _s.RED


def _sinr_label(v: float) -> str:
    if v < 0:   return "Very Poor"
    if v < 5:   return "Poor"
    if v < 13:  return "Fair"
    if v < 20:  return "Good"
    return "Excellent"


def _sinr_color(v: float) -> str:
    if v < 5:   return _s.RED
    if v < 13:  return _s.AMBER
    return _s.GREEN


def _fmt_sinr(v) -> tuple:
    """Return (display_string, color) for a SINR/SNR value in dB."""
    if v is None:
        return "—", _s.TEXT_MUTED
    try:
        fv = float(v)
        return f"{fv:.1f} dB ({_sinr_label(fv)})", _sinr_color(fv)
    except (TypeError, ValueError):
        return "—", _s.TEXT_MUTED


def _failed_ping_text(ping_ms) -> str:
    """Ping cell for a failed test: "timeout" past the 10 s limit, else the real value."""
    if ping_ms is None or ping_ms > FAILED_PING_MS:
        return "timeout"
    return f"{ping_ms:.0f}"


def _color_idle() -> str:
    return _s.TEXT_MUTED         # muted grey


def _color_track() -> str:
    return _s.PROGRESS_TRACK     # light grey track


def _speed_fraction(mbps: float, max_mbps: float = _GAUGE_MAX_MBPS) -> float:
    """Convert speed to 0-1 fill fraction on a log₁₀ scale."""
    if mbps <= 0 or max_mbps <= 0:
        return 0.0
    return min(math.log10(mbps + 1) / math.log10(max_mbps + 1), 1.0)


# ── Gauge widget ──────────────────────────────────────────────────────────────

class SpeedGaugeWidget(QWidget):
    """
    Matplotlib-powered semicircular speed gauge.
    Call set_value(mbps, phase) to update display.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._value  = 0.0
        self._phase  = "idle"   # "idle" | "download" | "upload"
        self._status = ""

        self._fig    = Figure(figsize=(3.6, 2.6), dpi=96, facecolor=_s.BG_CARD)
        self._ax     = self._fig.add_axes([0, 0, 1, 1])
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _s.themed_ss(self._canvas, "background:{BG_CARD}; border:none;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)

        self._draw()

    # ── Public interface ──────────────────────────────────────────────────────

    def set_value(self, mbps: float, phase: str = "download") -> None:
        self._value  = mbps
        self._phase  = phase
        self._draw()

    def set_status(self, text: str) -> None:
        self._status = text
        self._draw()

    def reset(self) -> None:
        self._value  = 0.0
        self._phase  = "idle"
        self._status = ""
        self._draw()

    # ── Drawing ───────────────────────────────────────────────────────────────

    def _draw(self) -> None:
        ax = self._ax
        ax.cla()
        ax.set_facecolor(_s.BG_CARD)
        ax.set_xlim(-0.62, 0.62)
        ax.set_ylim(-0.40, 0.58)
        ax.set_aspect("equal")
        ax.axis("off")

        cx, cy = _GAUGE_CENTER

        # --- Background track ---
        theta_bg = np.linspace(
            math.radians(_GAUGE_START_DEG),
            math.radians(_GAUGE_END_DEG),
            300,
        )
        xo = cx + _GAUGE_R_OUTER * np.cos(theta_bg)
        yo = cy + _GAUGE_R_OUTER * np.sin(theta_bg)
        xi = cx + _GAUGE_R_INNER * np.cos(theta_bg[::-1])
        yi = cy + _GAUGE_R_INNER * np.sin(theta_bg[::-1])
        ax.fill(
            np.concatenate([xo, xi]),
            np.concatenate([yo, yi]),
            color=_color_track(), zorder=1,
        )

        # --- Fill arc ---
        fraction = _speed_fraction(self._value, _GAUGE_MAX_MBPS)
        if fraction > 0.002:
            fill_end_deg = _GAUGE_START_DEG - fraction * _GAUGE_SPAN
            theta_f = np.linspace(
                math.radians(_GAUGE_START_DEG),
                math.radians(fill_end_deg),
                300,
            )
            xof = cx + _GAUGE_R_OUTER * np.cos(theta_f)
            yof = cy + _GAUGE_R_OUTER * np.sin(theta_f)
            xif = cx + _GAUGE_R_INNER * np.cos(theta_f[::-1])
            yif = cy + _GAUGE_R_INNER * np.sin(theta_f[::-1])
            fill_color = (
                _color_upload() if self._phase == "upload"
                else _color_download() if self._phase == "download"
                else _s.ACCENT
            )
            ax.fill(
                np.concatenate([xof, xif]),
                np.concatenate([yof, yif]),
                color=fill_color, zorder=2,
            )

            # Tip highlight dot at the arc end
            tip_r = (_GAUGE_R_INNER + _GAUGE_R_OUTER) / 2
            tip_x = cx + tip_r * math.cos(math.radians(fill_end_deg))
            tip_y = cy + tip_r * math.sin(math.radians(fill_end_deg))
            ax.plot(
                tip_x, tip_y, "o",
                color=_s.WHITE, markersize=5.5, zorder=4,
            )

        # --- Scale tick marks ---
        for t in _GAUGE_TICKS:
            frac = _speed_fraction(t, _GAUGE_MAX_MBPS)
            deg  = _GAUGE_START_DEG - frac * _GAUGE_SPAN
            rad  = math.radians(deg)
            r_inner_tick = _GAUGE_R_OUTER + 0.025
            r_outer_tick = _GAUGE_R_OUTER + (0.055 if t in _GAUGE_MAJOR else 0.038)
            ax.plot(
                [cx + r_inner_tick * math.cos(rad), cx + r_outer_tick * math.cos(rad)],
                [cy + r_inner_tick * math.sin(rad), cy + r_outer_tick * math.sin(rad)],
                color=_color_idle(), linewidth=0.9, zorder=3,
            )
            if t in _GAUGE_MAJOR:
                r_lbl = _GAUGE_R_OUTER + 0.115
                ax.text(
                    cx + r_lbl * math.cos(rad),
                    cy + r_lbl * math.sin(rad),
                    str(t),
                    ha="center", va="center",
                    fontsize=6.5, color=_s.TEXT_MUTED, **_GAUGE_FONT,
                )

        # --- Centre speed value ---
        val_str = f"{self._value:.1f}" if self._phase != "idle" else "—"
        ax.text(
            cx, cy + 0.04, val_str,
            ha="center", va="center",
            fontsize=26, fontweight="bold",
            color=_s.TEXT_PRIMARY, **_GAUGE_FONT,
        )
        ax.text(
            cx, cy - 0.11, "Mbps",
            ha="center", va="center",
            fontsize=9, color=_s.TEXT_SECONDARY, **_GAUGE_FONT,
        )

        # --- Phase label ---
        if self._phase == "download":
            phase_label = "↓  DOWNLOAD"
            phase_color = _color_download()
        elif self._phase == "upload":
            phase_label = "↑  UPLOAD"
            phase_color = _color_upload()
        else:
            phase_label = self._status or ("Run a test to begin" if self._value == 0.0 else "READY")
            phase_color = _s.TEXT_MUTED

        ax.text(
            cx, cy + 0.20, phase_label,
            ha="center", va="center",
            fontsize=8.5, fontweight="bold",
            color=phase_color, **_GAUGE_FONT,
        )

        self._fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
        self._canvas.draw_idle()

    def refresh_theme(self) -> None:
        """Live theme switch: re-read the figure facecolor and redraw the gauge
        (the canvas background re-applies via the themed_ss registry)."""
        self._fig.set_facecolor(_s.BG_CARD)
        self._draw()


# ── Server list widget ────────────────────────────────────────────────────────

class _ServerList(QListWidget):
    """Styled server selection list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("serverList")
        self.setAlternatingRowColors(True)
        _s.themed_ss(self, "QListWidget#serverList {{"
            "  background:{BG_CARD}; border:1px solid {BORDER};"
            "  font-size:11px; color:{TEXT_PRIMARY}; outline:none;"
            "}}"
            "QListWidget#serverList::item {{"
            "  padding:5px 8px; border-bottom:1px solid {BORDER};"
            "}}"
            "QListWidget#serverList::item:selected {{"
            "  background:{TABLE_SEL}; color:{TEXT_PRIMARY};"
            "}}"
            "QListWidget#serverList::item:hover:!selected {{"
            "  background:{BG_HOVER};"
            "}}")


# ── Card helper ───────────────────────────────────────────────────────────────

def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    """Return (card_frame, body_layout). Title bar with bold heading."""
    frame = QFrame()
    frame.setObjectName("card")
    _s.themed_ss(frame, "QFrame#card {{"
        "  background:{BG_CARD}; border:1px solid {BORDER}; border-radius:{CARD_RADIUS};"
        "}}")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    hdr = QFrame()
    hdr.setFixedHeight(32)
    _s.themed_ss(hdr, "background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER};"
        " border-radius:0px;")
    hdr_lay = QHBoxLayout(hdr)
    hdr_lay.setContentsMargins(12, 0, 10, 0)
    t = QLabel(title.upper())
    _s.themed_ss(t, "color:{TEXT_PRIMARY}; font-weight:bold; font-size:11px;"
        " letter-spacing:0.5px; background:transparent; border:none;")
    hdr_lay.addWidget(t)
    hdr_lay.addStretch()
    outer.addWidget(hdr)

    body = QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)
    outer.addLayout(body, 1)

    return frame, body


# ── Stat tile ─────────────────────────────────────────────────────────────────

def _stat_tile(label: str) -> tuple[QFrame, QLabel, QLabel]:
    """Return (tile, value_label, unit_label)."""
    tile = QFrame()
    _s.themed_ss(tile, "background:{BG_CARD}; border:1px solid {BORDER};"
        " border-left:3px solid {ACCENT}; border-radius:0px;")
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(12, 8, 12, 8)
    lay.setSpacing(2)

    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "color:{TEXT_MUTED}; font-size:9px; font-weight:bold;"
        " letter-spacing:0.5px; border:none; background:transparent;")

    val = QLabel("—")
    _s.themed_ss(val, "color:{TEXT_PRIMARY}; font-size:20px; font-weight:bold;"
        " border:none; background:transparent;")

    unit = QLabel("")
    _s.themed_ss(unit, "color:{TEXT_SECONDARY}; font-size:10px;"
        " border:none; background:transparent;")

    lay.addWidget(lbl)
    lay.addWidget(val)
    lay.addWidget(unit)
    return tile, val, unit


# ── Internet plan (product-surface audit, step 3c) ───────────────────────────

# Asked once: Save or Not now both set it, and the strip never comes back.
PLAN_PROMPT_DONE_KEY = "speed_test/plan_prompt_done"
# Below this share of the plan the Download tile's sub-label turns amber.
PLAN_AMBER_PCT = 60.0


def _plan_sub_label(download_mbps: float, plan_mbps: float) -> tuple[str, bool]:
    """('Mbps · 43 % of your 500 Mbps plan', amber?) — or ('Mbps', False) with no plan."""
    if plan_mbps <= 0 or download_mbps <= 0:
        return "Mbps", False
    pct = download_mbps * 100.0 / plan_mbps
    return f"Mbps · {pct:.0f} % of your {plan_mbps:.0f} Mbps plan", pct < PLAN_AMBER_PCT


# ── Main page ─────────────────────────────────────────────────────────────────

class SpeedTestPage(QWidget):
    """
    Ookla-style internet speed test page.
    """

    #: Emitted when a speed test completes successfully. Carries the SpeedTestResult.
    test_completed = pyqtSignal(object)
    #: Emitted when a speed test fails. RULE-SURF1 — a scheduled test that fails
    #: while this page is hidden must still reach the scan registry, or the dot
    #: keeps showing the last success.
    test_failed = pyqtSignal(str)

    modem_pause_requested  = pyqtSignal()  # pause ZteWorker before capturing signal
    modem_resume_requested = pyqtSignal()  # restart ZteWorker after test finishes
    scan_requested         = pyqtSignal()  # full network scan (RULE-UX5); Run Speed Test never emits it
    speed_drop_detected    = pyqtSignal(dict)  # emitted when download is a severe drop vs typical
    auto_speedtest_changed = pyqtSignal(bool, int)  # (enabled, interval_hours) — Sprint 3

    _AUTO_INTERVAL_HOURS = [1, 3, 6, 12, 24]

    def __init__(self, store=None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._store = store  # MetricStore | None
        self._history_hours = 720.0  # 30-day default (FILTER-13)
        self._servers: List[dict] = []
        _qs = QSettings("NetSentinel", "NetSentinel")
        # Bypasses IP geolocation when set (speed_tester_servers._fetch_servers_by_query).
        self._preferred_location: str = _qs.value("speed_test/preferred_location", "", type=str)
        self._selected_server_id: Optional[str] = _qs.value("speed_test/preferred_server_id", "", type=str) or None
        # 3d: the pin is what the user chose; _selected_server_id is what the next test
        # uses (also an unsaved row-0 pick when nothing is pinned).
        self._pinned_server_id: Optional[str] = self._selected_server_id
        self._pinned_server_name: str = _qs.value("speed_test/preferred_server_name", "", type=str)
        self._pinned_server_city: str = _qs.value("speed_test/preferred_server_city", "", type=str)
        self._pin_missing: bool = False  # pinned server absent from the fetched list
        self._restoring_selection: bool = False  # guards persistence during programmatic selects
        self._fetch_worker  = None
        self._test_worker   = None
        #: The last run ended because no test server could be reached ("could not test").
        #: Read by the scan-registry wiring in ui/tabs.py when test_failed fires.
        self.last_run_not_testable: bool = False
        self._last_fetch_ts: float = 0.0   # epoch; 0 = never
        self._history: List[dict] = []
        self._zte_host:     Optional[str] = None
        self._zte_password: Optional[str] = None
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(80)
        self._anim_timer.timeout.connect(self._anim_tick)
        self._anim_target  = 0.0
        self._anim_current = 0.0
        self._anim_phase   = "download"
        # ANIM-5: count-up animations for download/upload stat tiles
        self._down_count_anim: QVariantAnimation | None = None
        self._up_count_anim:   QVariantAnimation | None = None
        # VIZ-5: history chart hover state
        self._hist_chart_cid:   object = None
        self._hist_chart_annot: object = None
        self._hist_chart_hollow: int = 0  # 3d: points drawn hollow (another server)
        self._hist_chart_pts:   list   = []

        self._setup_ui()
        self._restore_auto_speedtest_settings()
        self._fetch_servers()
        self._load_history_from_db()

    # ── UI construction ───────────────────────────────────────────────────────

    def _build_auto_speedtest_card(self) -> QWidget:
        card, body = _card("Automatic Speed Tests")
        body.setContentsMargins(8, 8, 8, 8)
        body.setSpacing(6)

        row = QHBoxLayout()
        row.setSpacing(10)
        self._chk_auto_speedtest = QCheckBox("Run speed tests automatically in the background")
        _s.themed_ss(self._chk_auto_speedtest, "QCheckBox{{color:{TEXT_PRIMARY};font-size:11px;}}")
        self._chk_auto_speedtest.stateChanged.connect(self._on_auto_speedtest_setting_changed)
        row.addWidget(self._chk_auto_speedtest)
        row.addStretch()
        row.addWidget(QLabel("Every:"))
        self._auto_interval_combo = QComboBox()
        self._auto_interval_combo.addItems(["1 hour", "3 hours", "6 hours", "12 hours", "24 hours"])
        self._auto_interval_combo.setCurrentIndex(2)  # default: 6 hours
        self._auto_interval_combo.setFixedWidth(100)
        self._auto_interval_combo.currentIndexChanged.connect(self._on_auto_speedtest_setting_changed)
        row.addWidget(self._auto_interval_combo)
        body.addLayout(row)

        note = QLabel(
            "Uses bandwidth in the background, even when you're not using the app. "
            "A severe drop vs. your usual speed sends a notification if “Baseline "
            "Speed Drop” is enabled under Notifications."
        )
        note.setWordWrap(True)
        _s.themed_ss(note, "color:{TEXT_SECONDARY}; font-size:10px;")
        body.addWidget(note)

        return card

    def _on_auto_speedtest_setting_changed(self, *_args) -> None:
        if getattr(self, "_restoring_auto_speedtest", False):
            return
        qs = QSettings("NetSentinel", "NetSentinel")
        enabled = self._chk_auto_speedtest.isChecked()
        interval_hours = self._AUTO_INTERVAL_HOURS[self._auto_interval_combo.currentIndex()]
        qs.setValue("speedtest/scheduled_enabled", enabled)
        qs.setValue("speedtest/scheduled_interval_hours", interval_hours)
        self.auto_speedtest_changed.emit(enabled, interval_hours)

    def _restore_auto_speedtest_settings(self) -> None:
        self._restoring_auto_speedtest = True
        try:
            qs = QSettings("NetSentinel", "NetSentinel")
            enabled = qs.value("speedtest/scheduled_enabled", False, type=bool)
            interval_hours = int(qs.value("speedtest/scheduled_interval_hours", 6))
            self._chk_auto_speedtest.setChecked(enabled)
            idx = (
                self._AUTO_INTERVAL_HOURS.index(interval_hours)
                if interval_hours in self._AUTO_INTERVAL_HOURS
                else 2
            )
            self._auto_interval_combo.setCurrentIndex(idx)
        finally:
            self._restoring_auto_speedtest = False

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        from ui.widgets.page_header import PageHeaderBar
        hdr = PageHeaderBar("Speed Test", subtitle="Measures your real internet download and upload speeds.")
        hdr.show_first_visit_banner(
            "speed_test",
            "Run a test at different times of day to spot ISP throttling during peak hours. "
            "Compare results against the plan speed your ISP advertises, not just yesterday's number.",
        )
        root.addWidget(hdr)
        self._page_header_bar = hdr
        hdr.add_chip("Last run: never", key="last_run")

        # ── Run button + status ───────────────────────────────────────────────
        # Under the title and outside the scrolling part: below the gauge, the page's one button
        # was off the screen of every laptop, and so was the reason why a test had failed.
        action_row = QHBoxLayout()
        action_row.setSpacing(10)

        self._btn_run = QPushButton("▶   Run Speed Test")
        self._btn_run.setObjectName("btnScan")
        self._btn_run.setMinimumWidth(180)
        self._btn_run.setFixedHeight(34)
        self._btn_run.clicked.connect(self._run_test)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)  # S1 — the failed-test message is two lines
        _s.themed_ss(self._status_lbl, "color:{TEXT_SECONDARY}; font-size:11px;"
            " background:transparent; border:none;")

        # Engine badge — shows which backend will be used
        self._engine_lbl = QLabel()
        self._engine_lbl.setStyleSheet(
            f"font-size:10px; background:transparent; border:none; padding:0 4px;"
        )
        self._engine_lbl.setToolTip(_s.safe_tooltip(
            "Speed test engine in use.\n"
            "Ookla CLI = highest accuracy (1 Gbps+)\n"
            "speedtest-cli = 8-thread library fallback\n"
            "Pure-Python = built-in 16-stream fallback"
        ))
        self._refresh_engine_badge()

        action_row.addWidget(self._btn_run)
        action_row.addWidget(self._engine_lbl)
        action_row.addWidget(self._status_lbl, 1)
        root.addLayout(action_row)

        # ── Ookla CLI install banner (hidden if CLI already present) ──────────
        self._ookla_banner = OoklaCliBanner(parent=self)
        self._ookla_banner.installed.connect(self._on_ookla_installed)
        root.addWidget(self._ookla_banner)

        # ── Scrollable content — prevents the gauge/results/history rows from
        #    overlapping when the window is resized shorter than their combined
        #    natural height (RULE-UX responsive layout) ──────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")

        content = QWidget()
        content.setObjectName("speedTestContent")
        # RULE-QSS1: objectName-scoped — a bare "background:transparent;" here
        # propagates to every descendant and wipes the Run button's app-QSS style
        content.setStyleSheet("QWidget#speedTestContent { background: transparent; }")
        cbox = QVBoxLayout(content)
        cbox.setContentsMargins(0, 0, 0, 0)
        cbox.setSpacing(8)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # ── Top row: server card + gauge card ─────────────────────────────────
        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        # --- Server selection card ---
        srv_card, srv_body = _card("Server Selection")
        srv_body.setContentsMargins(8, 8, 8, 8)
        srv_body.setSpacing(6)

        # Location override — corrects the candidate list when IP geolocation guesses
        # the wrong country (e.g. Nordic ISP ranges resolving to Finland/Denmark/Spain).
        _link_btn_qss = ("QPushButton {{ background:transparent; color:{ACCENT};"
            " border:none; font-size:11px; padding:2px 8px; }}"
            "QPushButton:hover {{ text-decoration:underline; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        location_row = QHBoxLayout()
        self._location_box = QLineEdit()
        self._location_box.setPlaceholderText("Your city/country e.g. “Stockholm, Sweden” — blank = auto-detect")
        self._location_box.setText(self._preferred_location)
        self._location_box.setClearButtonEnabled(True)
        _s.themed_ss(self._location_box, "QLineEdit {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:3px; padding:4px 8px; font-size:11px;"
            " color:{TEXT_PRIMARY}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._location_box.returnPressed.connect(self._on_location_search)
        self._location_box.textEdited.connect(self._on_location_edited)
        location_row.addWidget(self._location_box, 1)

        btn_location_search = QPushButton("Search")
        _s.themed_ss(btn_location_search, _link_btn_qss)
        btn_location_search.clicked.connect(self._on_location_search)
        location_row.addWidget(btn_location_search)
        srv_body.addLayout(location_row)

        # Search box
        search_row = QHBoxLayout()
        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search servers…")
        self._search_box.setClearButtonEnabled(True)
        _s.themed_ss(self._search_box, "QLineEdit {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:3px; padding:4px 8px; font-size:11px;"
            " color:{TEXT_PRIMARY}; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}")
        self._search_box.textChanged.connect(self._filter_servers)
        search_row.addWidget(self._search_box)
        srv_body.addLayout(search_row)

        # Server list
        self._server_list = _ServerList()
        self._server_list.currentItemChanged.connect(self._on_server_selected)
        srv_body.addWidget(self._server_list, 1)

        # 3d: what tests run against — pinned, pinned-but-missing, or not pinned.
        pin_row = QHBoxLayout()
        pin_row.setSpacing(6)
        self._pin_dot = QLabel()
        self._pin_dot.setAlignment(Qt.AlignmentFlag.AlignTop)
        pin_row.addWidget(self._pin_dot)
        self._pin_lbl = QLabel()
        self._pin_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self._pin_lbl.setWordWrap(True)
        _s.themed_ss(self._pin_lbl, "color:{TEXT_PRIMARY}; font-size:11px; background:transparent; border:none;")
        pin_row.addWidget(self._pin_lbl, 1)
        self._btn_unpin = QPushButton("Unpin")
        _s.themed_ss(self._btn_unpin, _link_btn_qss)
        self._btn_unpin.clicked.connect(self._on_unpin)
        pin_row.addWidget(self._btn_unpin, 0, Qt.AlignmentFlag.AlignTop)
        srv_body.addLayout(pin_row)
        self._refresh_pin_row()

        # "Closest server" label + Refresh
        footer_row = QHBoxLayout()
        self._server_hint = QLabel("Loading servers…")
        _s.themed_ss(self._server_hint, "color:{TEXT_MUTED}; font-size:10px; background:transparent; border:none;")
        footer_row.addWidget(self._server_hint, 1)
        btn_refresh = QPushButton("↻  Refresh")
        _s.themed_ss(btn_refresh, "QPushButton {{ background:transparent; color:{ACCENT};"
            " border:none; font-size:11px; padding:2px 4px; }}"
            "QPushButton:hover {{ text-decoration:underline; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        btn_refresh.clicked.connect(self._fetch_servers)
        footer_row.addWidget(btn_refresh)
        btn_reset_location = QPushButton("↺  Auto-detect")
        _s.themed_ss(btn_reset_location, _link_btn_qss)
        btn_reset_location.setToolTip(_s.safe_tooltip("Clear your saved location/server and go back to automatic detection"))
        btn_reset_location.clicked.connect(self._on_reset_location)
        footer_row.addWidget(btn_reset_location)
        srv_body.addLayout(footer_row)

        top_row.addWidget(srv_card, 4)

        # --- Gauge card ---
        gauge_card, gauge_body = _card("Live Speed")
        gauge_body.setContentsMargins(8, 8, 8, 8)
        gauge_body.setSpacing(6)

        self._gauge = SpeedGaugeWidget()
        self._gauge.setMinimumHeight(140)
        gauge_body.addWidget(self._gauge, 1)

        # Stat tiles row: Ping | Download | Upload
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)

        self._tile_ping,     self._lbl_ping,     self._unit_ping     = _stat_tile("Ping")
        self._tile_down,     self._lbl_down,     self._unit_down     = _stat_tile("Download")
        self._tile_up,       self._lbl_up,       self._unit_up       = _stat_tile("Upload")

        self._unit_ping.setText("ms")
        self._unit_down.setText("Mbps")
        self._unit_up.setText("Mbps")

        for tile in (self._tile_ping, self._tile_down, self._tile_up):
            stats_row.addWidget(tile, 1)

        gauge_body.addLayout(stats_row)

        # Static speed context chip
        _ctx = QLabel(
            "< 10 Mbps — slow for streaming  ·  25–100 Mbps — typical home  ·  100+ Mbps — fast"
        )
        _ctx.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(_ctx, "color:{TEXT_SECONDARY}; font-size:10px; background:{BG_ALT_ROW};"
            " border:1px solid {BORDER}; border-radius:3px; padding:3px 8px;")
        gauge_body.addWidget(_ctx)

        top_row.addWidget(gauge_card, 6)

        cbox.addLayout(top_row)

        # ── 3c: ask once for the plan speed, after a successful test ──────────
        self._build_plan_prompt(cbox)

        # ── S8-5: comparative context — "this is your Xth fastest test…" ──────
        self._comparison_lbl = QLabel("")
        self._comparison_lbl.setWordWrap(True)
        _s.themed_ss(self._comparison_lbl, "color:{TEXT_SECONDARY}; font-size:11px; background:transparent; border:none;")
        self._comparison_lbl.setVisible(False)
        cbox.addWidget(self._comparison_lbl)

        # ── Speed-drop warning banner ──────────────────────────────────────────
        self._drop_banner = QLabel("")
        self._drop_banner.setWordWrap(True)
        self._drop_banner.setVisible(False)
        cbox.addWidget(self._drop_banner)

        # ── History table ─────────────────────────────────────────────────────
        hist_card, hist_body = _card("Test History")

        self._hist_table = QTableWidget(0, 11)
        self._hist_table.setHorizontalHeaderLabels([
            "Date / Time", "Server", "Location", "Ping (ms)",
            "↓ Download", "↑ Upload", "Band", "RSRP",
            "4G PCC SINR", "5G PCC SINR", "Status",
        ])
        self._hist_table.horizontalHeader().setStretchLastSection(True)
        self._hist_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self._hist_table.setAlternatingRowColors(True)
        self._hist_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._hist_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._hist_table.verticalHeader().setVisible(False)
        self._hist_table.setShowGrid(True)
        self._hist_table.verticalHeader().setDefaultSectionSize(24)
        self._hist_table.setColumnWidth(0, 145)
        self._hist_table.setColumnWidth(3, 75)
        self._hist_table.setColumnWidth(4, 105)
        self._hist_table.setColumnWidth(5, 105)
        self._hist_table.setColumnWidth(6, 90)
        self._hist_table.setColumnWidth(7, 90)
        self._hist_table.setColumnWidth(8, 140)
        self._hist_table.setColumnWidth(9, 140)
        self._hist_table.setColumnWidth(10, 80)
        _s.themed_ss(self._hist_table, "QTableWidget {{ border:none; font-size:11px; color:{TEXT_PRIMARY}; }}"
            "QHeaderView::section {{"
            "  background:{TH_BG}; color:{TH_TEXT}; font-size:11px;"
            "  font-weight:bold; padding:4px 5px; border:none;"
            "  border-right:1px solid {TH_BORDER};"
            "}}"
            "QTableWidget::item:selected {{ background:{TABLE_SEL}; color:{TEXT_PRIMARY}; }}"
            "QTableWidget::item:alternate {{ background:{BG_ALT_ROW}; }}"
            "QTableWidget::item {{ border-bottom:1px solid {TABLE_ROW_BORDER}; }}")

        self._hist_table.itemSelectionChanged.connect(self._on_history_row_selected)
        self._hist_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._hist_table.customContextMenuRequested.connect(self._on_hist_context_menu)
        from ui.table_utils import save_column_widths
        self._hist_table.horizontalHeader().sectionResized.connect(
            lambda _l, _o, _n: save_column_widths(self._hist_table, "speed_test")
        )

        # Empty state — shown when no history exists yet
        from ui.widgets.empty_state_card import EmptyStateCard as _ESC
        _hist_empty = _ESC(
            icon="◈",
            title="No speed tests recorded yet",
            what_it_shows=(
                "Download speed, upload speed, ping, and jitter history — "
                "with a trend chart and per-server breakdown."
            ),
            why_it_matters=(
                "Tracking speeds over time reveals ISP throttling patterns "
                "and time-of-day degradation that single tests miss."
            ),
        )       # no button: "Run Speed Test" is at the top of the page
        # Date-range filter (FILTER-13)
        _date_row = QHBoxLayout()
        _date_row.setSpacing(6)
        _date_row.addWidget(QLabel("Show:"))
        self._date_filter_combo = QComboBox()
        self._date_filter_combo.addItems(["Last 7 days", "Last 30 days", "Last 90 days", "All"])
        self._date_filter_combo.setCurrentIndex(1)  # default: Last 30 days
        self._date_filter_combo.setFixedWidth(140)
        _s.themed_ss(self._date_filter_combo, "font-size:11px; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; padding:2px 4px;")
        _date_hours = [168.0, 720.0, 2160.0, 999_999.0]
        self._date_filter_combo.currentIndexChanged.connect(
            lambda i: self.set_global_hours(_date_hours[i])
        )
        _date_row.addWidget(self._date_filter_combo)
        _date_row.addStretch()
        hist_body.addLayout(_date_row)

        # ── History trend chart (VIZ-5) ───────────────────────────────────────
        self._hist_chart_fig = Figure(figsize=(1, 1.4), facecolor=_s.BG_CARD)
        self._hist_chart_canvas = FigureCanvas(self._hist_chart_fig)
        _s.themed_ss(self._hist_chart_canvas, "background:{BG_CARD}; border:none;")
        self._hist_chart_canvas.setFixedHeight(140)
        self._hist_chart_canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        hist_body.addWidget(self._hist_chart_canvas)

        # ── S8-4: time-of-day pattern insight (hidden until there's enough data) ──
        self._time_of_day_lbl = QLabel("")
        self._time_of_day_lbl.setWordWrap(True)
        _s.themed_ss(self._time_of_day_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        self._time_of_day_lbl.setVisible(False)
        hist_body.addWidget(self._time_of_day_lbl)

        self._hist_stack = QStackedWidget()
        self._hist_stack.addWidget(_hist_empty)   # index 0 — empty state
        self._hist_stack.addWidget(self._hist_table)  # index 1 — data
        self._hist_stack.setCurrentIndex(0)
        hist_body.addWidget(self._hist_stack)

        # ── Modem signal snapshot panel (hidden until a test with modem data) ──
        self._signal_panel = self._build_signal_panel()
        self._signal_panel.setVisible(False)
        cbox.addWidget(self._signal_panel)

        # A setting that is made once: below the figures, which it pushed off a small screen.
        cbox.addWidget(self._build_auto_speedtest_card())
        cbox.addWidget(hist_card, 1)

    # ── Modem credentials (set by dashboard when modem connects/disconnects) ──

    def set_modem_credentials(self, host: str, password: str) -> None:
        self._zte_host     = host
        self._zte_password = password

    def clear_modem_credentials(self) -> None:
        self._zte_host     = None
        self._zte_password = None

    # ── Signal snapshot panel ─────────────────────────────────────────────────

    def _build_signal_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("sigPanel")
        _s.themed_ss(panel, "QFrame#sigPanel {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-left:3px solid {ACCENT}; }}")
        root = QVBoxLayout(panel)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        _lbl_style   = "color:{TEXT_SECONDARY}; font-size:11px; border:none; background:transparent;"
        _val_style   = "color:{TEXT_PRIMARY}; font-size:11px; font-weight:bold; border:none; background:transparent;"
        _hdr_style   = "border:none; border-bottom:1px solid {BORDER}; background:{BG_CARD};"

        # ── header strip ─────────────────────────────────────────────────────
        hdr = QFrame()
        _s.themed_ss(hdr, f"QFrame {{{{ {_hdr_style} }}}}")
        hdr_lay = QHBoxLayout(hdr)
        hdr_lay.setContentsMargins(12, 6, 12, 6)
        hdr_lay.setSpacing(8)

        title = QLabel("Modem signal at test time")
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:12px; font-weight:bold; border:none; background:transparent;")
        self._sig_ts = QLabel("")
        _s.themed_ss(self._sig_ts, "color:{TEXT_SECONDARY}; font-size:11px; border:none; background:transparent;")
        self._sig_network_type = QLabel("")
        _s.themed_ss(self._sig_network_type, "color:{ACCENT}; font-size:11px; font-weight:bold; border:none; background:transparent;")
        self._sig_bars = QLabel("")
        _s.themed_ss(self._sig_bars, "color:{GREEN}; font-size:11px; border:none; background:transparent;")

        hdr_lay.addWidget(title)
        hdr_lay.addWidget(self._sig_ts)
        hdr_lay.addStretch()
        hdr_lay.addWidget(self._sig_network_type)
        hdr_lay.addWidget(self._sig_bars)
        root.addWidget(hdr)

        # ── connection strip (operator / cell / IP) ───────────────────────────
        conn = QFrame()
        _s.themed_ss(conn, f"QFrame {{{{ {_hdr_style} }}}}")
        conn_lay = QHBoxLayout(conn)
        conn_lay.setContentsMargins(12, 5, 12, 5)
        conn_lay.setSpacing(0)

        def _conn_pair(label: str, attr: str) -> None:
            lbl = QLabel(f"{label}: ")
            _s.themed_ss(lbl, _lbl_style)
            val = QLabel("—")
            _s.themed_ss(val, _val_style)
            setattr(self, attr, val)
            conn_lay.addWidget(lbl)
            conn_lay.addWidget(val)
            sep = QFrame()
            sep.setFrameShape(QFrame.Shape.VLine)
            _s.themed_ss(sep, "border:none; border-left:1px solid {BORDER}; margin:0 16px;")
            conn_lay.addWidget(sep)

        _conn_pair("Operator", "_sig_operator")
        _conn_pair("Cell ID",  "_sig_cell")
        _conn_pair("Public IP","_sig_ip")
        conn_lay.addStretch()
        root.addWidget(conn)

        # ── two-column signal body ─────────────────────────────────────────────
        body = QFrame()
        _s.themed_ss(body, "QFrame {{ background:{BG_CARD}; border:none; }}")
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)

        def _col_row(label: str, attr: str, parent_lay: QVBoxLayout) -> None:
            h = QHBoxLayout()
            h.setSpacing(6)
            h.setContentsMargins(0, 1, 0, 1)
            lbl_w = QLabel(f"{label}:")
            lbl_w.setFixedWidth(58)
            _s.themed_ss(lbl_w, _lbl_style)
            val_w = QLabel("—")
            _s.themed_ss(val_w, _val_style)
            setattr(self, attr, val_w)
            h.addWidget(lbl_w)
            h.addWidget(val_w, 1)
            parent_lay.addLayout(h)

        def _signal_col(title: str, title_color_name: str, border_right: bool) -> QVBoxLayout:
            col = QFrame()
            _s.themed_ss(col, lambda br=border_right: (
                f"QFrame {{ background:{_s.BG_CARD}; border:none;"
                f" {('border-right:1px solid ' + _s.BORDER + ';') if br else ''} }}"
            ))
            lay = QVBoxLayout(col)
            lay.setContentsMargins(12, 8, 12, 8)
            lay.setSpacing(2)
            t = QLabel(title)
            _s.themed_ss(t, lambda cn=title_color_name: (
                f"color:{getattr(_s, cn)}; font-size:11px; font-weight:bold;"
                f" border:none; border-bottom:1px solid {_s.BORDER}; background:transparent;"
                f" padding-bottom:4px; margin-bottom:2px;"
            ))
            lay.addWidget(t)
            body_lay.addWidget(col, 1)
            return lay

        nr_lay  = _signal_col("5G NR",        "ACCENT", border_right=True)
        lte_lay = _signal_col("LTE Primary",   "AMBER",  border_right=False)

        _col_row("Band",  "_sig_5g_band",  nr_lay)
        _col_row("RSRP",  "_sig_5g_rsrp",  nr_lay)
        _col_row("SINR",  "_sig_5g_sinr",  nr_lay)
        _col_row("RSRQ",  "_sig_5g_rsrq",  nr_lay)
        _col_row("PCI",   "_sig_5g_pci",   nr_lay)
        _col_row("ARFCN", "_sig_5g_arfcn", nr_lay)
        nr_lay.addStretch()

        _col_row("Band",   "_sig_lte_band",   lte_lay)
        _col_row("RSRP",   "_sig_lte_rsrp",   lte_lay)
        _col_row("SNR",    "_sig_lte_snr",    lte_lay)
        _col_row("RSRQ",   "_sig_lte_rsrq",   lte_lay)
        _col_row("PCI",    "_sig_lte_pci",    lte_lay)
        _col_row("EARFCN", "_sig_lte_earfcn", lte_lay)
        lte_lay.addStretch()

        root.addWidget(body)
        return panel

    def _update_signal_panel(self, sig: dict) -> None:
        import datetime as _dt

        def _disp(v) -> str:
            return str(v) if v is not None else "—"

        def _fmt_dbm(v) -> str:
            return f"{float(v):.1f} dBm" if v is not None else "—"

        def _fmt_db(v) -> str:
            return f"{float(v):.1f} dB" if v is not None else "—"

        def _quality(rsrp) -> str:
            if rsrp is None:
                return ""
            v = float(rsrp)
            if v >= -80:  return "  — Excellent"
            if v >= -90:  return "  — Good"
            if v >= -100: return "  — Fair"
            return "  — Poor"

        # Header
        ts = sig.get("ts")
        if ts:
            self._sig_ts.setText(f"  ·  {_dt.datetime.fromtimestamp(ts).strftime('%H:%M:%S')}")
        nt   = sig.get("network_type")
        bars = sig.get("signal_bars")
        self._sig_network_type.setText(f"  {nt}" if nt else "")
        if bars is not None:
            self._sig_bars.setText(f"  {'●' * bars}{'○' * (5 - bars)}  {bars}/5")
        else:
            self._sig_bars.setText("")

        # Connection strip
        mcc, mnc = sig.get("mcc"), sig.get("mnc")
        self._sig_operator.setText(f"{mcc}-{mnc}" if mcc and mnc else "—")
        cell = sig.get("cell_id")
        enb  = sig.get("enb_id")
        self._sig_cell.setText(
            f"{cell}  (eNB: {enb})" if cell and enb else _disp(cell)
        )
        self._sig_ip.setText(_disp(sig.get("wan_ip")))

        # 5G NR
        nr_rsrp = sig.get("nr5g_rsrp_dbm")
        self._sig_5g_band.setText(_disp(sig.get("nr5g_band")))
        self._sig_5g_rsrp.setText(_fmt_dbm(nr_rsrp) + _quality(nr_rsrp))
        _s.themed_ss(self._sig_5g_rsrp, lambda v=nr_rsrp: (
            f"color:{_rsrp_color(v)}; font-size:11px; font-weight:bold;"
            f" border:none; background:transparent;"
        ))
        self._sig_5g_sinr.setText(_fmt_db(sig.get("nr5g_sinr_db")))
        self._sig_5g_rsrq.setText(_fmt_db(sig.get("nr5g_rsrq_db")))
        self._sig_5g_pci.setText(_disp(sig.get("nr5g_pci")))
        self._sig_5g_arfcn.setText(_disp(sig.get("nr5g_arfcn")))

        # LTE Primary
        lte_rsrp = sig.get("lte_rsrp_dbm")
        self._sig_lte_band.setText(_disp(sig.get("lte_band")))
        self._sig_lte_rsrp.setText(_fmt_dbm(lte_rsrp) + _quality(lte_rsrp))
        _s.themed_ss(self._sig_lte_rsrp, lambda v=lte_rsrp: (
            f"color:{_rsrp_color(v)}; font-size:11px; font-weight:bold;"
            f" border:none; background:transparent;"
        ))
        self._sig_lte_snr.setText(_fmt_db(sig.get("lte_snr_db")))
        self._sig_lte_rsrq.setText(_fmt_db(sig.get("lte_rsrq_db")))
        self._sig_lte_pci.setText(_disp(sig.get("lte_pci")))
        self._sig_lte_earfcn.setText(_disp(sig.get("lte_earfcn")))

        self._signal_panel.setVisible(True)

    # ── Server fetching ───────────────────────────────────────────────────────

    def _fetch_servers(self) -> None:
        from workers.speed_test_worker import FetchServersWorker

        if self._fetch_worker and self._fetch_worker.isRunning():
            return

        self._server_hint.setText("Fetching servers…")
        self._server_list.clear()
        item = QListWidgetItem("Connecting to Speedtest network…")
        item.setForeground(QColor(_s.TEXT_MUTED))
        self._server_list.addItem(item)

        self._fetch_worker = FetchServersWorker(limit=20, preferred_location=self._preferred_location or None, parent=self)
        self._fetch_worker.servers_ready.connect(self._on_servers_ready)
        self._fetch_worker.status_changed.connect(self._on_fetch_status)
        self._fetch_worker.error.connect(self._on_fetch_error)
        self._fetch_worker.start()

    def showEvent(self, event) -> None:  # type: ignore[override]
        """Auto-refresh server list if it is more than 30 minutes old."""
        super().showEvent(event)
        from ui.table_utils import restore_column_widths
        restore_column_widths(self._hist_table, "speed_test")
        import time
        if time.time() - self._last_fetch_ts > 1800:
            self._fetch_servers()
        self._refresh_last_run_chip()
        # 3c: a plan set or changed in Settings shows on the chart and tile on return.
        if get_plan_speed_mbps() != getattr(self, "_chart_plan_mbps", 0.0):
            self._refresh_history_chart()
            self._set_download_sub_label(self._last_download_mbps)

    @pyqtSlot()
    def _refresh_last_run_chip(self) -> None:
        """Update the 'Last run' chip from the scan registry."""
        try:
            import json
            from PyQt6.QtCore import QSettings
            from ui.tabs_helpers import _scan_age_str
            raw = QSettings("NetSentinel", "NetSentinel").value(
                "scan_registry/state", "{}", type=str
            )
            reg = json.loads(raw)
            ts = reg.get("Speed Test", {}).get("ts", 0)
            self._page_header_bar.set_chip_by_key("last_run", f"Last run: {_scan_age_str(ts)}")
        except Exception:
            pass  # non-fatal — chip stays at its last value

    @pyqtSlot(list)
    def _on_servers_ready(self, servers: list) -> None:
        import time
        self._last_fetch_ts = time.time()
        self._servers = servers
        self._server_list.clear()
        self._populate_server_list(servers)
        count = len(servers)
        self._server_hint.setText(f"{count} server{'s' if count != 1 else ''} nearby")
        # Select the pinned server; with no pin, row 0 (the fastest). Guarded so this
        # programmatic pick is never saved as a pin. A pin missing from the list stays
        # the server tests use, and the pin row says so (3d) — never a silent row 0.
        pinned = next((sv for sv in servers if sv.get("id") == self._pinned_server_id), None) \
            if self._pinned_server_id else None
        self._pin_missing = bool(self._pinned_server_id) and pinned is None
        if pinned and not self._pinned_server_name:
            self._save_pin(pinned)   # a pin saved before 3d had no name: fill it in
        self._restoring_selection = True
        try:
            if self._pin_missing:
                self._server_list.setCurrentRow(-1)
                self._selected_server_id = self._pinned_server_id
            else:
                row = 0
                for i in range(self._server_list.count()):
                    item = self._server_list.item(i)
                    if pinned and item and item.data(Qt.ItemDataRole.UserRole) == self._pinned_server_id:
                        row = i
                        break
                if self._server_list.count() > 0:
                    self._server_list.setCurrentRow(row)
        finally:
            self._restoring_selection = False
        self._refresh_pin_row()

    @pyqtSlot(str)
    def _on_fetch_status(self, msg: str) -> None:
        self._server_hint.setText(msg)
        if self._server_list.count() == 1:
            item = self._server_list.item(0)
            if item:
                item.setText(msg)

    @pyqtSlot(str)
    def _on_fetch_error(self, msg: str) -> None:
        self._server_list.clear()
        err_item = QListWidgetItem(worker_error_text(WE.SPEED_SERVER_LIST))
        err_item.setToolTip(_s.safe_tooltip(msg))
        err_item.setForeground(QColor(_s.RED))
        record_worker_error(WE.SPEED_SERVER_LIST, msg)
        self._server_list.addItem(err_item)
        self._server_hint.setText("Could not fetch server list — auto-best will be used")

    def _populate_server_list(self, servers: list) -> None:
        for s in servers:
            lat_str = f"{s['latency_ms']:.0f} ms" if 0 < s["latency_ms"] < 9999 else "—"
            text = (
                f"{s['city']} — {s['name']}   "
                f"({s['country']})   {lat_str}"
            )
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            item.setToolTip(_s.safe_tooltip(f"Host: {s['host']}"))
            self._server_list.addItem(item)

    @pyqtSlot(str)
    def _filter_servers(self, text: str) -> None:
        text = text.strip().lower()
        for i in range(self._server_list.count()):
            item = self._server_list.item(i)
            if item:
                item.setHidden(bool(text) and text not in item.text().lower())

    @pyqtSlot()
    def _on_server_selected(self) -> None:
        cur = self._server_list.currentItem()
        if cur:
            server_id = cur.data(Qt.ItemDataRole.UserRole)
            if not server_id:
                return  # a status row ("Connecting…"), not a server
            self._selected_server_id = server_id
            if not self._restoring_selection:
                # A click on a server pins it (3d).
                server = next((sv for sv in self._servers if sv.get("id") == server_id),
                              {"id": server_id})
                self._save_pin(server)
                self._pin_missing = False
                self._refresh_pin_row()

    def _save_pin(self, server: dict) -> None:
        self._pinned_server_id = server["id"]
        self._pinned_server_name = server.get("name", "") or ""
        self._pinned_server_city = server.get("city", "") or ""
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue("speed_test/preferred_server_id", self._pinned_server_id)
        qs.setValue("speed_test/preferred_server_name", self._pinned_server_name)
        qs.setValue("speed_test/preferred_server_city", self._pinned_server_city)

    def _forget_pin(self, qs: QSettings) -> None:
        for key in ("preferred_server_id", "preferred_server_name", "preferred_server_city"):
            qs.remove(f"speed_test/{key}")
        self._pinned_server_id = None
        self._pinned_server_name = ""
        self._pinned_server_city = ""
        self._pin_missing = False

    @pyqtSlot()
    def _on_unpin(self) -> None:
        self._forget_pin(QSettings("NetSentinel", "NetSentinel"))
        self._selected_server_id = None
        self._restoring_selection = True
        try:
            if self._servers and self._server_list.count() > 0:
                self._server_list.setCurrentRow(0)   # the fastest — used, not saved
        finally:
            self._restoring_selection = False
        self._refresh_pin_row()

    def _refresh_pin_row(self) -> None:
        if not self._pinned_server_id:
            dot, token = "○", "TEXT_MUTED"
            text = "Not pinned — tests use the fastest nearby server. Click a server to pin it."
        else:
            where = ", ".join(x for x in (self._pinned_server_name, self._pinned_server_city) if x) \
                or f"server {self._pinned_server_id}"
            if self._pin_missing:
                dot, token = "●", "AMBER"
                text = f"Pinned: {where} — not in today's nearby list. Tests try it first."
            else:
                dot, token = "●", "GREEN"
                text = f"Pinned: {where}"
        self._pin_dot.setText(dot)
        _s.themed_ss(self._pin_dot, "color:{%s}; font-size:11px; background:transparent; border:none;" % token)
        self._pin_lbl.setText(text)
        self._btn_unpin.setVisible(bool(self._pinned_server_id))

    def _save_location(self) -> None:
        """Store what the location box holds; blank means auto-detect."""
        self._preferred_location = self._location_box.text().strip()
        qs = QSettings("NetSentinel", "NetSentinel")
        if self._preferred_location:
            qs.setValue("speed_test/preferred_location", self._preferred_location)
        else:
            qs.remove("speed_test/preferred_location")

    @pyqtSlot(str)
    def _on_location_edited(self, _text: str) -> None:
        """Save per keystroke, so leaving the page or closing the app loses nothing.
        The server list and any pinned server only change on Search."""
        self._save_location()
        self._server_hint.setText(
            "Location saved. Click Search to list its servers." if self._preferred_location
            else "Location cleared. Click Search to detect it automatically.")

    @pyqtSlot()
    def _on_location_search(self) -> None:
        self._save_location()
        # stale pin from a prior (different) search
        self._forget_pin(QSettings("NetSentinel", "NetSentinel"))
        self._selected_server_id = None
        self._refresh_pin_row()
        self._fetch_servers()

    @pyqtSlot()
    def _on_reset_location(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.remove("speed_test/preferred_location")
        self._forget_pin(qs)
        self._preferred_location = ""
        self._selected_server_id = None
        self._location_box.clear()
        self._refresh_pin_row()
        self._fetch_servers()

    # ── Engine badge ──────────────────────────────────────────────────────────

    def _refresh_engine_badge(self) -> None:
        """Update the engine badge based on what _find_ookla_cli() returns."""
        try:
            from modules.speed_tester import _find_ookla_cli
            cli = _find_ookla_cli()
        except Exception:
            cli = None

        if cli:
            self._engine_lbl.setText(f"Engine: Ookla CLI ✓")
            _s.themed_ss(self._engine_lbl, "font-size:10px; background:transparent; border:none;"
                " color:{GREEN}; padding:0 4px;")
        else:
            try:
                import speedtest  # noqa: F401
                label = "Engine: speedtest-cli"
            except ImportError:
                label = "Engine: Pure-Python"
            self._engine_lbl.setText(label)
            _s.themed_ss(self._engine_lbl, "font-size:10px; background:transparent; border:none;"
                " color:{AMBER}; padding:0 4px;")

    # ── Ookla CLI banner callback ─────────────────────────────────────────────

    @pyqtSlot()
    def _on_ookla_installed(self) -> None:
        """Called after OoklaCliBanner successfully installs the Ookla CLI."""
        self._refresh_engine_badge()
        self._set_status("\u2713  Ookla CLI installed \u2014 rerun the test for 1 Gbps+ speeds.")

    # ── Test execution ────────────────────────────────────────────────────────

    @pyqtSlot()
    def start_test(self) -> None:
        """Run a Speed Test from elsewhere in the app (Network Grade's Download buttons,
        the command palette).

        Does nothing if one is already running; test_completed / test_failed report the
        result either way. Never starts a network scan (RULE-UX5)."""
        self._run_test()

    def _run_test(self) -> None:
        from workers.speed_test_worker import SpeedTestWorker

        if self._test_worker and self._test_worker.isRunning():
            return
        self.last_run_not_testable = False
        _s.themed_ss(self._status_lbl, "color:{TEXT_SECONDARY}; font-size:11px;"
            " background:transparent; border:none;")

        # Reset display
        self._btn_run.setEnabled(False)
        self._btn_run.setText("⏳  Testing… (~20 s)")
        self._hist_stack.setCurrentIndex(1)  # hide CTA while test is in progress
        self._lbl_ping.setText("—")
        self._lbl_down.setText("—")
        self._lbl_up.setText("—")
        self._set_download_sub_label(0.0)
        self._gauge.reset()
        self._anim_current = 0.0
        self._set_status("Connecting to server…")

        # Snapshot BEFORE pause: modem_pause_requested → _on_modem_disconnect →
        # hw_state.clear_modem(), so we must read the plugin snapshot first.
        _zte_host = self._zte_host
        _zte_pw   = self._zte_password
        _modem_snapshot = None
        if not (_zte_host and _zte_pw):
            from modules.network_infrastructure import hw_state
            _modem_snapshot = hw_state.modem_signal
            if (_modem_snapshot or {}).get("from_last_run"):
                _modem_snapshot = None      # the signal of last night says nothing about this test
        self.modem_pause_requested.emit()

        self._test_worker = SpeedTestWorker(
            server_id=self._selected_server_id,
            zte_host=_zte_host,
            zte_password=_zte_pw,
            modem_snapshot=_modem_snapshot,
            preferred_location=self._preferred_location or None,
            parent=self,
        )
        self._test_worker.phase_changed.connect(self._on_phase_changed)
        self._test_worker.speed_sample.connect(self._on_speed_sample)
        self._test_worker.result_ready.connect(self._on_result_ready)
        self._test_worker.error.connect(self._on_test_error)
        self._test_worker.not_testable.connect(self._on_test_not_testable)
        self._test_worker.finished.connect(self._refresh_last_run_chip)     # after its result
        self._test_worker.start()

    @pyqtSlot(str, str)
    def _on_phase_changed(self, phase: str, message: str) -> None:
        if not self.isVisible():
            return
        self._set_status(message)
        if phase == "ping":
            # Parse ping value from message e.g. "Ping: 50 ms → …"
            try:
                ping_val = float(message.split(":")[1].split("ms")[0].strip())
                self._lbl_ping.setText(f"{ping_val:.0f}")
            except (IndexError, ValueError):
                pass  # non-fatal
            self._gauge.set_value(0.0, "download")
            self._gauge.set_status("Starting…")

        elif phase == "download":
            self._anim_phase   = "download"
            self._anim_current = 0.0
            self._anim_target  = 0.0
            self._anim_timer.start()
            self._gauge.set_value(0.0, "download")

        elif phase == "upload":
            self._anim_timer.stop()
            # Lock download result on gauge
            self._anim_phase   = "upload"
            self._anim_current = 0.0
            self._anim_target  = 0.0
            self._anim_timer.start()
            self._gauge.set_value(0.0, "upload")

        elif phase == "done":
            self._anim_timer.stop()

    @pyqtSlot(float, str)
    def _on_speed_sample(self, mbps: float, phase: str) -> None:
        """Receive a live throughput sample and update the gauge target."""
        if not self.isVisible():
            return
        self._anim_phase  = phase
        self._anim_target = mbps
        if not self._anim_timer.isActive():
            self._anim_timer.start()

    @pyqtSlot(object)
    def _on_result_ready(self, result: object) -> None:
        # Always: unblock modem monitoring, reset button, emit signal.
        self.modem_resume_requested.emit()
        self._anim_timer.stop()
        self._btn_run.setEnabled(True)
        self._btn_run.setText("▶   Run Speed Test")
        # S1 — a server that stopped answering measured nothing: still saved (below),
        # but it is a failure, not a 0 Mbps result (no tiles, rank, average or drop).
        failed = is_failed_speed_test(result.download_mbps, result.ping_ms)
        if not failed:
            self.test_completed.emit(result)

        sig = getattr(result, "modem_signal", None)

        # Always: persist to database regardless of page visibility.
        if self._store:
            try:
                record_speed_test(
                    self._store,
                    download_mbps=result.download_mbps,
                    upload_mbps=result.upload_mbps,
                    ping_ms=result.ping_ms,
                    server_name=result.server_name,
                    server_city=result.server_city,
                    server_country=result.server_country,
                    network_type=sig.get("network_type")   if sig else None,
                    signal_bars=sig.get("signal_bars")     if sig else None,
                    nr5g_rsrp=sig.get("nr5g_rsrp_dbm")    if sig else None,
                    nr5g_sinr=sig.get("nr5g_sinr_db")     if sig else None,
                    nr5g_band=sig.get("nr5g_band")         if sig else None,
                    lte_rsrp=sig.get("lte_rsrp_dbm")      if sig else None,
                    lte_band=sig.get("lte_band")           if sig else None,
                    cell_id=sig.get("cell_id")             if sig else None,
                    enb_id=sig.get("enb_id")               if sig else None,
                    mcc=sig.get("mcc")                     if sig else None,
                    mnc=sig.get("mnc")                     if sig else None,
                    wan_ip=sig.get("wan_ip")               if sig else None,
                    nr5g_rsrq=sig.get("nr5g_rsrq_db")     if sig else None,
                    nr5g_pci=sig.get("nr5g_pci")           if sig else None,
                    nr5g_arfcn=sig.get("nr5g_arfcn")       if sig else None,
                    lte_snr=sig.get("lte_snr_db")          if sig else None,
                    lte_rsrq=sig.get("lte_rsrq_db")        if sig else None,
                    lte_pci=sig.get("lte_pci")             if sig else None,
                    lte_earfcn=sig.get("lte_earfcn")       if sig else None,
                )
            except Exception:
                pass  # never let a DB write break the UI

        if failed:
            self._show_failed_result(result)
            return

        # Skip pure UI updates when page is not in view.
        if not self.isVisible():
            return

        self._lbl_ping.setText(f"{result.ping_ms:.0f}")
        self._start_tile_count_up(result.download_mbps, result.upload_mbps)
        self._set_download_sub_label(result.download_mbps)
        self._maybe_ask_plan_speed()

        # Animate gauge to final download value, then hold
        self._anim_phase   = "download"
        self._anim_target  = result.download_mbps
        self._anim_timer.start()
        self._set_status(
            f"✓  {result.server_name}, {result.server_city} — "
            f"↓ {result.download_mbps:.1f}  ↑ {result.upload_mbps:.1f}  Mbps"
        )

        # S8-5: comparative context — "this is your Xth fastest test…"
        comparison_text = None
        history_60d = None
        if self._store:
            try:
                import time as _time
                history_60d = self._store.query_speed_test_history(hours=1440.0, limit=400)
                comparison_text = _compute_speed_comparison(
                    history_60d, _time.time(), result.download_mbps,
                    server_name=result.server_name or "",
                )
            except Exception:
                comparison_text = None
        self._comparison_lbl.setText(comparison_text or "")
        self._comparison_lbl.setVisible(bool(comparison_text))

        # Speed-drop warning: flag a severe drop vs. the user's recent typical.
        # history_60d already includes the just-recorded test as the newest
        # (first) entry, so prior samples exclude it via [1:]. 3d: against this
        # server's own tests once it has enough for the check, else every server.
        if self._store and history_60d:
            prior, same = same_server_points(
                history_60d[1:], result.server_name or "",
                min_tests=max(SAME_SERVER_MIN_TESTS, DROP_MIN_SAMPLES))
            verdict = evaluate_speed_drop(
                result.download_mbps, [p.download_mbps for p in prior],
                server_name=(result.server_name or "") if same else "")
            if verdict.is_drop:
                steps_html = "".join(f"<li>{s}</li>" for s in verdict.steps)
                self._drop_banner.setText(
                    f"<b>{verdict.headline}</b><ul style='margin:4px 0 0 16px'>{steps_html}</ul>"
                )
                _s.themed_ss(self._drop_banner, lambda sev=verdict.severity: (
                    f"background:{_s.RED_BG if sev == 'High' else _s.AMBER_BG};"
                    f" border:1px solid {_s.RED if sev == 'High' else _s.AMBER};"
                    f" border-radius:{CARD_RADIUS};"
                    f"color:{_s.TEXT_PRIMARY}; padding:8px 12px; font-size:11px;"
                ))
                self._drop_banner.setVisible(True)
                self.speed_drop_detected.emit({
                    "headline": verdict.headline,
                    "severity": verdict.severity,
                    "current_mbps": verdict.current_mbps,
                    "typical_mbps": verdict.typical_mbps,
                    "drop_pct": verdict.drop_pct,
                })
            else:
                self._drop_banner.setVisible(False)
        else:
            self._drop_banner.setVisible(False)

        # Show modem signal snapshot panel if present
        if sig:
            self._update_signal_panel(sig)

        # Add to history
        self._add_history_row(result)

        # S9-3: one-time contextual prompt after a slow result, pointing at the
        # trend history this page already builds up automatically (S8-4).
        if _is_slow_speed_result(result.download_mbps) and hasattr(self, "_page_header_bar"):
            self._page_header_bar.show_first_visit_banner(
                "speedtest_slow_result_tip",
                "That's a slow result. NetSentinel tracks every speed test automatically — "
                "scroll down to see your 7-day and 30-day trend, or set up Scheduled Scans "
                "to test automatically and catch ISP throttling patterns.",
            )

    # ── 3c: plan speed ────────────────────────────────────────────────────────

    def _build_plan_prompt(self, layout) -> None:
        """'What download speed does your internet plan promise?' — hidden until a
        successful test finds no plan set and the question not yet answered."""
        frame = QFrame()
        frame.setObjectName("planPrompt")
        _s.themed_ss(frame, lambda: _s.qss_frame("planPrompt", border_left=f"3px solid {_s.ACCENT}"))
        box = QVBoxLayout(frame)
        box.setContentsMargins(12, 8, 12, 8)
        box.setSpacing(6)

        question = QLabel("What download speed does your internet plan promise?")
        _s.themed_ss(question, "color:{TEXT_PRIMARY}; font-size:12px; font-weight:bold;"
            " background:transparent; border:none;")
        box.addWidget(question)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._plan_spin = QDoubleSpinBox()
        self._plan_spin.setRange(0, 100_000)
        self._plan_spin.setDecimals(0)
        self._plan_spin.setSuffix(" Mbps")
        self._plan_spin.setMinimumWidth(120)
        self._plan_spin.valueChanged.connect(
            lambda v: self._plan_save_btn.setEnabled(v > 0))
        self._plan_spin.lineEdit().returnPressed.connect(self._on_plan_save)
        row.addWidget(self._plan_spin)
        self._plan_save_btn = QPushButton("Save")
        self._plan_save_btn.setEnabled(False)
        self._plan_save_btn.clicked.connect(self._on_plan_save)
        row.addWidget(self._plan_save_btn)
        self._plan_later_btn = QPushButton("Not now")
        self._plan_later_btn.clicked.connect(self._on_plan_not_now)
        row.addWidget(self._plan_later_btn)
        row.addStretch(1)
        box.addLayout(row)

        hint = QLabel("Change it any time in Settings → Internet plan")
        _s.themed_ss(hint, "color:{TEXT_MUTED}; font-size:10px;"
            " background:transparent; border:none;")
        box.addWidget(hint)

        frame.setVisible(False)
        layout.addWidget(frame)
        self._plan_prompt = frame
        self._last_download_mbps = 0.0

    def _maybe_ask_plan_speed(self) -> None:
        if get_plan_speed_mbps() > 0:
            return
        if QSettings("NetSentinel", "NetSentinel").value(PLAN_PROMPT_DONE_KEY, False, type=bool):
            return
        self._plan_prompt.setVisible(True)

    def _close_plan_prompt(self) -> None:
        QSettings("NetSentinel", "NetSentinel").setValue(PLAN_PROMPT_DONE_KEY, True)
        self._plan_prompt.setVisible(False)

    def _on_plan_save(self) -> None:
        plan = float(self._plan_spin.value())
        if plan <= 0:
            return
        set_plan_speed_mbps(plan)
        self._close_plan_prompt()
        self._set_download_sub_label(self._last_download_mbps)
        self._refresh_history_chart()
        self._set_status(f"✓  Plan saved: {plan:.0f} Mbps. "
                         "Change it any time in Settings → Internet plan.")

    def _on_plan_not_now(self) -> None:
        self._close_plan_prompt()

    def _set_download_sub_label(self, download_mbps: float) -> None:
        """Download tile sub-label: '% of your plan' when a plan is set (amber below 60 %)."""
        self._last_download_mbps = download_mbps
        text, amber = _plan_sub_label(download_mbps, get_plan_speed_mbps())
        self._unit_down.setText(text)
        _s.themed_ss(self._unit_down, lambda a=amber: (
            f"color:{_s.AMBER if a else _s.TEXT_SECONDARY}; font-size:10px;"
            " border:none; background:transparent;"))

    def _start_tile_count_up(self, download_mbps: float, upload_mbps: float) -> None:
        """ANIM-5: Tween the download/upload stat tiles from 0 → final value (600 ms, OutExpo)."""
        from ui.theme import _reduce_motion
        if _reduce_motion():
            self._lbl_down.setText(f"{download_mbps:.1f}")
            self._lbl_up.setText(f"{upload_mbps:.1f}")
            return

        def _make_anim(target: float, label) -> QVariantAnimation:
            anim = QVariantAnimation(self)
            anim.setDuration(600)
            anim.setEasingCurve(QEasingCurve.Type.OutExpo)
            anim.setStartValue(0.0)
            anim.setEndValue(float(target))
            anim.valueChanged.connect(lambda v, lbl=label: lbl.setText(f"{v:.1f}"))
            anim.start()
            return anim

        # Stop any in-flight animations from a previous test run
        if self._down_count_anim:
            self._down_count_anim.stop()
        if self._up_count_anim:
            self._up_count_anim.stop()

        self._down_count_anim = _make_anim(download_mbps, self._lbl_down)
        self._up_count_anim   = _make_anim(upload_mbps,   self._lbl_up)

    def _show_failed_result(self, result) -> None:
        """S1 — the test ran but measured nothing. Like _on_test_error, no isVisible()
        guard (RULE-SURF1): a scheduled run must still leave a Failed row and a red dot."""
        for anim in (self._down_count_anim, self._up_count_anim):
            if anim:
                anim.stop()
        self._gauge.set_value(0.0, "idle")
        self._gauge.set_status("FAILED")
        for lbl in (self._lbl_ping, self._lbl_down, self._lbl_up):
            lbl.setText("—")
        self._set_download_sub_label(0.0)
        server = result.server_name or "The test server"
        where = f" ({result.server_city})" if result.server_city else ""
        msg = (
            f"{STATUS_ICON_WARN} Speed test failed: {server}{where} stopped responding, so "
            "nothing was measured. This test won’t count in your history or averages. "
            "Try again, or pick another server."
        )
        self._set_status(msg)
        self._comparison_lbl.setVisible(False)
        self._drop_banner.setVisible(False)
        self._add_history_row(result)
        self.test_failed.emit(msg)

    @pyqtSlot(str)
    def _on_test_error(self, msg: str) -> None:
        self.modem_resume_requested.emit()
        self._anim_timer.stop()
        self._btn_run.setEnabled(True)
        self._btn_run.setText("▶   Run Speed Test")
        # RULE-SURF1: no isVisible() guard here. A scheduled test runs whether or
        # not this page is on screen, and returning early left the failure with no
        # history row, no status and no scan-registry entry — so the flyout dot
        # kept the previous success. None of these calls need the page visible.
        self._gauge.set_value(0.0, "idle")
        self._gauge.set_status("ERROR")
        show_worker_error(self._status_lbl, msg, WE.SPEED_TEST)
        self._add_history_row(None, error=msg)
        self.test_failed.emit(msg)

    @pyqtSlot(object)
    def _on_test_not_testable(self, exc: object) -> None:
        """No test server could be reached: say "could not test", never a speed or a crash.

        test_failed still fires, so every caller waiting on a run (Network Grade) completes;
        last_run_not_testable tells the scan registry to show VIOLET, not RED."""
        self.modem_resume_requested.emit()
        self._anim_timer.stop()
        self._btn_run.setEnabled(True)
        self._btn_run.setText("▶   Run Speed Test")
        self._gauge.set_value(0.0, "idle")
        self._gauge.set_status("NOT TESTED")
        show_worker_error(self._status_lbl, exc, WE.SPEED_SERVERS_UNREACHABLE)
        _s.themed_ss(self._status_lbl, "color:{VIOLET}; font-size:11px;"
            " background:transparent; border:none;")
        self._add_history_row(None, not_testable=True)
        self.last_run_not_testable = True
        self.test_failed.emit(worker_error_text(WE.SPEED_SERVERS_UNREACHABLE))

    # ── Animation ─────────────────────────────────────────────────────────────

    @pyqtSlot()
    def _anim_tick(self) -> None:
        """Smoothly ramp gauge needle toward target."""
        step = max((self._anim_target - self._anim_current) * 0.15, 1.0)
        self._anim_current = min(self._anim_current + step, self._anim_target)
        self._gauge.set_value(self._anim_current, self._anim_phase)
        if abs(self._anim_current - self._anim_target) < 0.5 and self._anim_target > 0:
            self._anim_timer.stop()

    # ── History ───────────────────────────────────────────────────────────────

    def _add_history_row(self, result, error: str = "", not_testable: bool = False) -> None:
        self._hist_stack.setCurrentIndex(1)  # reveal table
        self._hist_table.insertRow(0)  # newest at top
        sig = None

        result_failed = bool(result) and is_failed_speed_test(result.download_mbps, result.ping_ms)
        if result:
            backend = getattr(result, "backend", "") or "OK"
            backend_color = _s.GREEN if backend == "Ookla CLI" else _s.AMBER
            sig = getattr(result, "modem_signal", None)
            band = (sig.get("nr5g_band") or sig.get("lte_band") or "—") if sig else "—"
            rsrp = (sig.get("nr5g_rsrp_dbm") if sig and sig.get("nr5g_rsrp_dbm") is not None
                    else (sig.get("lte_rsrp_dbm") if sig else None))
            rsrp_str = f"{rsrp:.1f}" if rsrp is not None else "—"
            rsrp_color = _rsrp_color(rsrp)
            lte_sinr_str, lte_sinr_color = _fmt_sinr(sig.get("lte_snr_db")  if sig else None)
            nr5_sinr_str, nr5_sinr_color = _fmt_sinr(sig.get("nr5g_sinr_db") if sig else None)
            cells = [
                result.timestamp.replace("T", "  "),
                result.server_name,
                f"{result.server_city}, {result.server_country}",
                f"{result.ping_ms:.0f}",
                f"{result.download_mbps:.1f} Mbps",
                f"{result.upload_mbps:.1f} Mbps",
                band,
                rsrp_str,
                lte_sinr_str,
                nr5_sinr_str,
                backend,
            ]
            colors = [None, None, None, None,
                      _s.GREEN if result.download_mbps >= 25 else _s.AMBER,
                      _s.GREEN if result.upload_mbps >= 5  else _s.AMBER,
                      None, rsrp_color, lte_sinr_color, nr5_sinr_color, backend_color]
            if result_failed:
                cells[3:6] = [_failed_ping_text(result.ping_ms), "—", "—"]
                colors[3:6] = [_s.RED, None, None]
                cells[10], colors[10] = "● Failed", _s.RED
        elif not_testable:
            cells = ["—"] * 10 + ["● Not tested"]
            colors = [None]*10 + [_s.VIOLET]
        else:
            cells = ["—", "—", "—", "—", "—", "—", "—", "—", "—", "—", "Error"]
            colors = [None]*10 + [_s.RED]

        for col, (val, col_color) in enumerate(zip(cells, colors)):
            item = QTableWidgetItem(str(val))
            if col_color:
                item.setForeground(QColor(col_color))
            if col == 0:
                item.setData(Qt.ItemDataRole.UserRole, sig)
            if col == 4 and result and not result_failed:
                item.setData(Qt.ItemDataRole.UserRole, result.download_mbps)
            self._hist_table.setItem(0, col, item)

        self._hist_table.scrollToTop()
        self._apply_baseline_markers()
        self._refresh_history_chart()

    # ── Status helper ─────────────────────────────────────────────────────────
    @staticmethod
    def _point_to_sig_dict(p) -> Optional[dict]:
        """Reconstruct a signal dict from a SpeedTestPoint for _update_signal_panel."""
        if not any([p.network_type, p.signal_bars is not None,
                    p.nr5g_rsrp is not None, p.lte_rsrp is not None]):
            return None
        return {
            "ts":            p.ts,
            "network_type":  p.network_type,
            "signal_bars":   p.signal_bars,
            "mcc":           getattr(p, "mcc", None),
            "mnc":           getattr(p, "mnc", None),
            "cell_id":       getattr(p, "cell_id", None),
            "enb_id":        getattr(p, "enb_id", None),
            "wan_ip":        getattr(p, "wan_ip", None),
            "nr5g_band":     p.nr5g_band,
            "nr5g_rsrp_dbm": p.nr5g_rsrp,
            "nr5g_sinr_db":  p.nr5g_sinr,
            "nr5g_rsrq_db":  getattr(p, "nr5g_rsrq", None),
            "nr5g_pci":      getattr(p, "nr5g_pci", None),
            "nr5g_arfcn":    getattr(p, "nr5g_arfcn", None),
            "lte_band":      p.lte_band,
            "lte_rsrp_dbm":  p.lte_rsrp,
            "lte_snr_db":    getattr(p, "lte_snr", None),
            "lte_rsrq_db":   getattr(p, "lte_rsrq", None),
            "lte_pci":       getattr(p, "lte_pci", None),
            "lte_earfcn":    getattr(p, "lte_earfcn", None),
        }

    def set_global_hours(self, hours: float) -> None:
        self._history_hours = max(1.0, hours)
        if not self.isVisible():
            return
        if self._test_worker is not None and self._test_worker.isRunning():
            self._test_worker.quit()
            self._test_worker.wait(400)
        self._hist_table.setRowCount(0)
        self._load_history_from_db()

    def _load_history_from_db(self) -> None:
        """Populate history table from MetricStore on page load."""
        if not self._store:
            return
        try:
            # S1 — the table is the one place a failed test is listed, as "● Failed".
            points = self._store.query_speed_test_history(
                hours=self._history_hours, include_failed=True)
            for p in points:
                import datetime as _dt
                p_failed = is_failed_speed_test(p.download_mbps, p.ping_ms)
                ts_str = _dt.datetime.fromtimestamp(p.ts).strftime("%Y-%m-%d  %H:%M:%S")
                row = self._hist_table.rowCount()
                self._hist_table.insertRow(row)
                band = getattr(p, "nr5g_band", None) or getattr(p, "lte_band", None) or "—"
                rsrp = (getattr(p, "nr5g_rsrp", None)
                        if getattr(p, "nr5g_rsrp", None) is not None
                        else getattr(p, "lte_rsrp", None))
                rsrp_str = f"{rsrp:.1f}" if rsrp is not None else "—"
                lte_sinr_str, lte_sinr_color = _fmt_sinr(getattr(p, "lte_snr",   None))
                nr5_sinr_str, nr5_sinr_color = _fmt_sinr(getattr(p, "nr5g_sinr", None))
                sig = self._point_to_sig_dict(p)
                cells = [
                    ts_str,
                    p.server_name or "",
                    f"{p.server_city or ''}, {p.server_country or ''}".strip(", "),
                    f"{p.ping_ms:.0f}",
                    f"{p.download_mbps:.1f} Mbps",
                    f"{p.upload_mbps:.1f} Mbps",
                    band,
                    rsrp_str,
                    lte_sinr_str,
                    nr5_sinr_str,
                    "Recorded",
                ]
                clrs = [None, None, None, None,
                        _s.GREEN if p.download_mbps >= 25 else _s.AMBER,
                        _s.GREEN if p.upload_mbps >= 5  else _s.AMBER,
                        None, _rsrp_color(rsrp), lte_sinr_color, nr5_sinr_color, _s.TEXT_SECONDARY]
                if p_failed:
                    cells[3:6] = [_failed_ping_text(p.ping_ms), "—", "—"]
                    clrs[3:6] = [_s.RED, None, None]
                    cells[10], clrs[10] = "● Failed", _s.RED
                for col, (val, col_color) in enumerate(zip(cells, clrs)):
                    item = QTableWidgetItem(str(val))
                    if col_color:
                        item.setForeground(QColor(col_color))
                    if col == 0:
                        item.setData(Qt.ItemDataRole.UserRole, sig)
                    if col == 4 and not p_failed:
                        item.setData(Qt.ItemDataRole.UserRole, p.download_mbps)
                    self._hist_table.setItem(row, col, item)
            if self._hist_table.rowCount() > 0:
                self._hist_stack.setCurrentIndex(1)
        except Exception:
            pass  # DB not available yet is fine
        self._apply_baseline_markers()
        self._refresh_history_chart()

    def _disconnect_hist_hover(self) -> None:
        if self._hist_chart_cid is not None:
            try:
                self._hist_chart_canvas.mpl_disconnect(self._hist_chart_cid)
            except Exception:
                pass  # non-fatal
            self._hist_chart_cid = None

    def hideEvent(self, event) -> None:
        self._disconnect_hist_hover()
        super().hideEvent(event)

    def refresh_theme(self) -> None:
        """Live theme switch: recolour the gauge and the history trend chart."""
        gauge = getattr(self, "_gauge", None)
        if gauge is not None and hasattr(gauge, "refresh_theme"):
            gauge.refresh_theme()
        fig = getattr(self, "_hist_chart_fig", None)
        if fig is not None:
            fig.set_facecolor(_s.BG_CARD)
            self._refresh_history_chart()

    def _refresh_history_chart(self) -> None:
        """VIZ-5: Rebuild the download/upload history line chart."""
        import datetime as _dt
        import matplotlib.dates as _mdates

        self._disconnect_hist_hover()
        fig = self._hist_chart_fig
        fig.clear()
        ax = fig.add_subplot(111)
        ax.set_facecolor(_s.CHART_PLOT_BG)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["bottom"].set_color(_s.CHART_SPINE)
        ax.spines["left"].set_color(_s.CHART_SPINE)
        ax.tick_params(colors=_s.TEXT_SECONDARY, labelsize=8)
        ax.grid(True, color=_s.CHART_GRID, linewidth=0.8, linestyle="-")
        ax.set_ylabel("Mbps", fontsize=8, color=_s.TEXT_SECONDARY)

        if not self._store:
            fig.subplots_adjust(left=0.07, right=0.99, top=0.90, bottom=0.22)
            self._hist_chart_canvas.draw_idle()
            self._time_of_day_lbl.setVisible(False)
            return

        try:
            all_points = self._store.query_speed_test_history(
                hours=self._history_hours, include_failed=True)
        except Exception:
            all_points = []
        # S1 — failed tests measured nothing: no line through them, only a red × on
        # the time axis so the failure is still visible.
        points = [p for p in all_points
                  if not is_failed_speed_test(p.download_mbps, p.ping_ms)]
        failed_dates = [_dt.datetime.fromtimestamp(p.ts) for p in all_points
                        if is_failed_speed_test(p.download_mbps, p.ping_ms)]

        if len(points) < 2:
            ax.text(0.5, 0.5, "Not enough data yet — run more speed tests",
                    ha="center", va="center", transform=ax.transAxes,
                    color=_s.TEXT_SECONDARY, fontsize=9)
            fig.subplots_adjust(left=0.07, right=0.99, top=0.90, bottom=0.22)
            self._hist_chart_canvas.draw_idle()
            self._time_of_day_lbl.setVisible(False)
            return

        pts_sorted = sorted(points, key=lambda p: p.ts)
        dates = [_dt.datetime.fromtimestamp(p.ts) for p in pts_sorted]
        dl    = [p.download_mbps for p in pts_sorted]
        ul    = [p.upload_mbps   for p in pts_sorted]

        _dl_color = _color_download()
        # 3d: filled markers on "your" server (pinned, else most tested); hollow on any
        # other — results from different servers are not comparable.
        ref = reference_server(pts_sorted, pinned=self._pinned_server_name)
        mine = [i for i, p in enumerate(pts_sorted) if (p.server_name or "Unknown server") == ref]
        mine_set = set(mine)
        other = [i for i in range(len(pts_sorted)) if i not in mine_set]
        for series, colour, label in ((dl, _dl_color, "↓ Download"),
                                      (ul, _color_upload(), "↑ Upload")):
            ax.plot(dates, series, color=colour, linewidth=1.5, marker="o", markersize=3.5,
                    markevery=mine, label=label, zorder=3)
            if other:
                ax.plot([dates[i] for i in other], [series[i] for i in other],
                        linestyle="none", marker="o", markersize=4.5, markerfacecolor="none",
                        markeredgecolor=colour, markeredgewidth=1.2, zorder=3)
        if other:
            ax.plot([], [], linestyle="none", marker="o", markersize=4.5,
                    markerfacecolor="none", markeredgecolor=_s.TEXT_SECONDARY,
                    label="Other server")
        self._hist_chart_hollow = len(other)
        if failed_dates:
            ax.plot(failed_dates, [0.0] * len(failed_dates), linestyle="none",
                    marker="x", markersize=6, markeredgewidth=1.6, color=_s.RED,
                    label="Failed test", zorder=4, clip_on=False)

        # ── S8-4: 7/30-day rolling average overlay — only when there's enough span ──
        span_days = (pts_sorted[-1].ts - pts_sorted[0].ts) / 86400.0
        # "Your" server only: a slower server in the mix would look like a slower line.
        mine_pts = [pts_sorted[i] for i in mine]
        mine_dates = [dates[i] for i in mine]
        if span_days >= 7:
            avg7 = _rolling_average_download(mine_pts, 7.0)
            ax.plot(mine_dates, avg7, color=_dl_color, linewidth=1.0,
                    linestyle="--", alpha=0.5, label="7-day avg", zorder=2)
        if span_days >= 30:
            avg30 = _rolling_average_download(mine_pts, 30.0)
            ax.plot(mine_dates, avg30, color=_dl_color, linewidth=1.0,
                    linestyle=":", alpha=0.5, label="30-day avg", zorder=2)

        # 3c: what the plan promises, when the user has told us.
        plan = get_plan_speed_mbps()
        if plan > 0:
            ax.axhline(plan, color=_s.TEXT_SECONDARY, linewidth=1.0, linestyle="--",
                       label=f"Plan {plan:.0f} Mbps", zorder=1)
        self._chart_plan_mbps = plan

        ax.xaxis.set_major_formatter(_mdates.DateFormatter("%m/%d"))
        ax.xaxis.set_major_locator(_mdates.AutoDateLocator(maxticks=6))
        ax.legend(loc="upper left", fontsize=8, frameon=False)

        insight = _time_of_day_insight(mine_pts)
        self._time_of_day_lbl.setText(insight or "")
        self._time_of_day_lbl.setVisible(bool(insight))

        fig.subplots_adjust(left=0.07, right=0.99, top=0.90, bottom=0.25)
        self._hist_chart_canvas.draw_idle()

        self._hist_chart_pts = list(zip(dates, dl, ul, pts_sorted))

        annot = ax.annotate(
            "", xy=(0, 0), xytext=(8, 8), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc=_s.BG_CARD, ec=_s.CHART_SPINE, lw=0.8),
            fontsize=8, color=_s.TEXT_PRIMARY,
            arrowprops=dict(arrowstyle="->", color=_s.TEXT_SECONDARY, lw=0.8),
        )
        annot.set_visible(False)
        self._hist_chart_annot = annot

        def _on_hover(event):
            if event.inaxes != ax or not self._hist_chart_pts:
                annot.set_visible(False)
                self._hist_chart_canvas.draw_idle()
                return
            x_cur = event.xdata
            best_i, best_d = 0, float("inf")
            for i, (d, _dl, _ul, _p) in enumerate(self._hist_chart_pts):
                dist = abs(_mdates.date2num(d) - x_cur)
                if dist < best_d:
                    best_d, best_i = dist, i
            d, dl_v, ul_v, p = self._hist_chart_pts[best_i]
            annot.set_text(_hist_point_tooltip(d, dl_v, ul_v, p))
            annot.xy = (_mdates.date2num(d), dl_v)
            annot.set_visible(True)
            self._hist_chart_canvas.draw_idle()

        self._hist_chart_cid = self._hist_chart_canvas.mpl_connect(
            "motion_notify_event", _on_hover
        )

    @pyqtSlot()
    def _on_history_row_selected(self) -> None:
        row = self._hist_table.currentRow()
        if row < 0:
            return
        item = self._hist_table.item(row, 0)
        if item is None:
            return
        sig = item.data(Qt.ItemDataRole.UserRole)
        if sig:
            self._update_signal_panel(sig)
        else:
            self._signal_panel.setVisible(False)

    def _set_status(self, text: str) -> None:
        self._status_lbl.setText(text)

    # ── ACT-4: speed test baseline ────────────────────────────────────────────

    def _on_hist_context_menu(self, pos) -> None:
        from PyQt6.QtCore import QSettings
        from PyQt6.QtWidgets import QMenu
        row = self._hist_table.rowAt(pos.y())
        if row < 0:
            return
        qs = QSettings("NetSentinel", "NetSentinel")
        baseline_ts = str(qs.value("speed_test/baseline_ts", "") or "")
        it0 = self._hist_table.item(row, 0)
        if it0 is None:
            return
        row_ts = it0.text().lstrip("★ ").strip()
        menu = QMenu(self)
        _s.themed_ss(menu, "QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; font-size:11px;"
            " border:1px solid {BORDER}; }}"
            "QMenu::item:selected {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}")
        if row_ts == baseline_ts:
            act = menu.addAction("Clear baseline")
            act.setIcon(_make_close_icon(_s.TEXT_MUTED))
            act.triggered.connect(self._clear_baseline)
        else:
            act = menu.addAction("★  Set as baseline")
            act.triggered.connect(lambda: self._set_baseline(row))
        menu.exec(self._hist_table.viewport().mapToGlobal(pos))

    def _set_baseline(self, row: int) -> None:
        from PyQt6.QtCore import QSettings
        it0 = self._hist_table.item(row, 0)
        if it0 is None:
            return
        ts_str = it0.text().lstrip("★ ").strip()
        QSettings("NetSentinel", "NetSentinel").setValue("speed_test/baseline_ts", ts_str)
        self._apply_baseline_markers()

    def _clear_baseline(self) -> None:
        from PyQt6.QtCore import QSettings
        QSettings("NetSentinel", "NetSentinel").remove("speed_test/baseline_ts")
        self._apply_baseline_markers()

    def _apply_baseline_markers(self) -> None:
        from PyQt6.QtCore import QSettings
        qs = QSettings("NetSentinel", "NetSentinel")
        baseline_ts_str = str(qs.value("speed_test/baseline_ts", "") or "")

        baseline_row = -1
        baseline_dl = 0.0
        for r in range(self._hist_table.rowCount()):
            it = self._hist_table.item(r, 0)
            if it is None:
                continue
            raw = it.text().lstrip("★ ").strip()
            if baseline_ts_str and raw == baseline_ts_str:
                baseline_row = r
                dl_it = self._hist_table.item(r, 4)
                if dl_it is not None:
                    v = dl_it.data(Qt.ItemDataRole.UserRole)
                    if v is not None:
                        try:
                            baseline_dl = float(v)
                        except (TypeError, ValueError):
                            pass  # non-fatal
                break

        for r in range(self._hist_table.rowCount()):
            it0 = self._hist_table.item(r, 0)
            if it0 is None:
                continue
            raw_ts = it0.text().lstrip("★ ").strip()
            if r == baseline_row:
                it0.setText(f"★  {raw_ts}")
                it0.setForeground(QColor(_s.ACCENT))
            else:
                it0.setText(raw_ts)
                it0.setForeground(QColor(_s.TEXT_PRIMARY))

            dl_it = self._hist_table.item(r, 4)
            if dl_it is None:
                continue
            raw_dl = dl_it.data(Qt.ItemDataRole.UserRole)
            if raw_dl is None:
                continue
            try:
                dl = float(raw_dl)
            except (TypeError, ValueError):
                continue

            if baseline_dl > 0 and r != baseline_row:
                delta = dl - baseline_dl
                sign = "↑" if delta >= 0 else "↓"
                c = _s.GREEN if delta >= 0 else _s.RED
                dl_it.setText(f"{dl:.1f}  {delta:+.0f} {sign}")
                dl_it.setForeground(QColor(c))
            else:
                dl_it.setText(f"{dl:.1f} Mbps")
                dl_it.setForeground(QColor(_s.GREEN if dl >= 25 else _s.AMBER))
