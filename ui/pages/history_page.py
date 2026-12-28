"""
HistoryPage — persistent time-series graphs page (T1#5).

Displays RTT history, device availability, and state-change events read from
MetricStore. Zoom controls: 1h / 12h / 24h / 7d / 90d. The 90d window draws
from the daily_rollup table (min/avg/max per day) instead of raw rtt_sample
rows, which are pruned at 30 days — see _HistoryRefreshWorker._fetch().

Architecture rules observed:
  • This file imports PyQt6 and ui/styles — it is a UI page.
  • All MetricStore queries run in _HistoryRefreshWorker (off the main thread).
  • MetricStore is injected as a constructor parameter.
  • All colours come from ui/styles — no hardcoded hex values.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Dict, List, Optional

import matplotlib
matplotlib.use("QtAgg")  # must be set before figure imports
import matplotlib.dates as mdates
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from modules.chart_fonts import install as _install_chart_fonts
from modules.internet_state import is_internet_host
from modules.network_log_writer import format_uptime
_install_chart_fonts()   # non-Latin text drew as empty boxes (DejaVu Sans only)

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from ui import styles as _s
from ui.expanding_table import host_sort_key
from ui.styles import (
    CHART_PURPLE,
)

if TYPE_CHECKING:
    from modules.metric_store import MetricStore


# ── Chart style helpers ───────────────────────────────────────────────────────
# Colour lists are read live (via _s) so a theme switch recolours the series.
# CHART_PURPLE is theme-independent (module constant), so it stays a bare import.

def _series_colors() -> list:
    return [_s.ACCENT, _s.GREEN, _s.AMBER, _s.TEXT_SECONDARY, _s.RED, CHART_PURPLE]


def _state_colors() -> dict:
    return {"UP": _s.GREEN, "DEGRADED": _s.AMBER, "DOWN": _s.RED}


def _style_ax(ax, title: str) -> None:
    ax.set_facecolor(_s.CHART_PLOT_BG)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("bottom", "left"):
        ax.spines[spine].set_color(_s.CHART_SPINE)
    ax.tick_params(colors=_s.TEXT_SECONDARY, labelsize=8)
    ax.set_title(title, color=_s.CHART_TITLE, fontsize=10, fontweight="bold", pad=6)
    ax.grid(True, color=_s.CHART_GRID, linewidth=0.7, axis="y")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=8))


def _legend_colours() -> dict:
    return {"facecolor": _s.BG_CARD, "edgecolor": _s.CHART_SPINE, "labelcolor": _s.TEXT_PRIMARY}


def _zoom_btn_style(active: bool) -> str:
    if active:
        return (
            f"QPushButton {{ font-size:11px; background:{_s.ACCENT}; color:{_s.WHITE};"
            f" border:1px solid {_s.ACCENT}; border-radius:3px; }}"
        )
    return (
        f"QPushButton {{ font-size:11px; background:{_s.BG_CARD}; color:{_s.ACCENT};"
        f" border:1px solid {_s.BTN_DISABLED_BORDER}; border-radius:3px; }}"
        f"QPushButton:hover {{ background:{_s.BG_HOVER}; }}"
    )


# ── KPI tile ─────────────────────────────────────────────────────────────────

class _KpiTile(QFrame):
    """Small stat card: coloured left border, micro-label + large number."""

    def __init__(self, label: str, value: str = "—", accent_name: str = "ACCENT", parent=None):
        super().__init__(parent)
        self.setObjectName("kpiTile")
        self.setFixedHeight(56)
        _s.themed_ss(self, lambda an=accent_name: (
            f"QFrame#kpiTile {{"
            f"  background:{_s.BG_CARD}; border:1px solid {_s.BORDER};"
            f"  border-left:3px solid {getattr(_s, an)}; border-radius:0;"
            f"}}"
        ))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(2)

        self._lbl = QLabel(label.upper())
        _s.themed_ss(self._lbl, "font-size:9px; font-weight:600; color:{TEXT_SECONDARY};"
            " letter-spacing:0.5px; background:transparent; border:none;")
        self._val = QLabel(value)
        _s.themed_ss(self._val, "font-size:22px; font-weight:700; color:{TEXT_PRIMARY};"
            " background:transparent; border:none;")
        layout.addWidget(self._lbl)
        layout.addWidget(self._val)

    def set_value(self, v: str) -> None:
        self._val.setText(v)


# ── Chart card ────────────────────────────────────────────────────────────────

class _ChartCard(QFrame):
    """White card wrapping a matplotlib figure."""

    def __init__(self, title: str, height: int = 220, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        _s.themed_ss(
            self,
            "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:{CARD_RADIUS}; }}",
        )
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Card title bar
        hdr = QWidget()
        hdr.setFixedHeight(32)
        _s.themed_ss(
            hdr,
            "background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER};",
        )
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(12, 0, 12, 0)
        lbl = QLabel(title)
        _s.themed_ss(
            lbl,
            "font-size:13px; font-weight:bold; color:{TEXT_PRIMARY};"
            "background:transparent; border:none;",
        )
        hl.addWidget(lbl)
        outer.addWidget(hdr)

        # Figure
        self._fig = Figure(figsize=(8, height / 96), dpi=96, facecolor=_s.BG_CARD)
        self._ax  = self._fig.add_subplot(111)
        self._fig.set_tight_layout({"pad": 0.8})  # applied once; avoids per-redraw accumulation
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._canvas.setFixedHeight(height)
        _s.themed_ss(self._canvas, "background:{BG_CARD}; border:none;")
        outer.addWidget(self._canvas)

    def refresh_theme(self) -> None:
        """Live theme switch: re-read the figure facecolor (frame/header/canvas
        backgrounds re-apply automatically via the themed_ss registry)."""
        self._fig.set_facecolor(_s.BG_CARD)
        self._canvas.draw_idle()

    @property
    def ax(self):
        return self._ax

    @property
    def fig(self):
        return self._fig

    @property
    def canvas(self):
        return self._canvas

    def clear_for_hide(self) -> None:
        """Release matplotlib artists on page hide to reduce RSS."""
        self._ax.cla()
        self._canvas.draw_idle()


# ── Background refresh worker ─────────────────────────────────────────────────

class _HistoryRefreshWorker(QThread):
    """
    Runs all MetricStore queries for HistoryPage off the main thread.

    Fetches RTT series, device state history, and uptime percentages for the
    requested time window, then emits the pre-fetched data as a dict so the
    UI thread only needs to do rendering — no DB calls on the main thread.

    Signals
    -------
    result_ready(dict)  — always emitted (even on error, with empty data)
    """

    result_ready: pyqtSignal = pyqtSignal(dict)

    _CHART_HOST_LIMIT = 6  # cap series plotted in RTT / availability charts

    # Stability Sprint 2 (G4): rtt_sample raw rows are pruned at 30 days
    # (MetricStore default retain_days). Beyond that, only daily_rollup has
    # data — the worker switches sources rather than querying a table that
    # has nothing left to return.
    _RAW_RETENTION_HOURS = 30 * 24

    def __init__(
        self,
        store: "MetricStore",
        window_h: int,
        selected: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._store    = store
        self._window_h = window_h
        self._selected = selected  # "(all hosts)" or a specific host string

    def run(self) -> None:
        try:
            data = self._fetch()
        except Exception:
            data = {
                "window_h": self._window_h,
                "selected": self._selected,
                "hosts": [],
                "series_hosts": [],
                "rtt_series": {},
                "state_series": {},
                "uptime": {},
            }
        self.result_ready.emit(data)

    def _fetch(self) -> dict:
        store = self._store
        h     = self._window_h
        use_rollup = h > self._RAW_RETENTION_HOURS

        if use_rollup:
            # query_all_rtt_hosts() only sees rtt_sample, which is pruned at
            # the 30-day raw retention window — a host with no recent raw
            # activity but real daily_rollup history would otherwise vanish
            # from the long-term view entirely.
            all_hosts: List[str] = store.query_rollup_hosts("rtt_ms")
        else:
            all_hosts = store.query_all_rtt_hosts(
                hours=min(h, self._RAW_RETENTION_HOURS)
            )

        all_hosts = sorted(all_hosts, key=_in_order)

        # Determine which hosts to fetch detailed series data for
        if self._selected and self._selected not in ("", "(all hosts)"):
            if self._selected in all_hosts:
                series_hosts = [self._selected]
            else:
                series_hosts = all_hosts[: self._CHART_HOST_LIMIT]
        else:
            series_hosts = all_hosts[: self._CHART_HOST_LIMIT]

        rtt_series: Dict[str, list]    = {}
        state_series: Dict[str, list]  = {}
        uptime: Dict[str, Optional[float]] = {}
        rtt_summary = None
        rollup_series: Dict[str, list] = {}

        if use_rollup:
            for host in series_hosts:
                rollup_series[host] = store.query_daily_rollup("rtt_ms", host=host)
        else:
            for host in series_hosts:
                rtt_series[host]   = store.query_rtt_history(host, hours=h)
                state_series[host] = store.query_device_state_history(host, hours=h)
            # The figures above the charts are about every host chosen, not the few drawn.
            one = self._selected if self._selected in all_hosts else None
            uptime = {host: store.query_uptime_pct(host, hours=h)
                      for host in ([one] if one else all_hosts)}
            rtt_summary = store.query_rtt_summary(hours=h, host=one)

        return {
            "window_h": h,
            "selected": self._selected,
            "hosts": all_hosts,
            "series_hosts": series_hosts,
            "rtt_series": rtt_series,
            "state_series": state_series,
            "uptime": uptime,
            "rtt_summary": rtt_summary,
            "rollup_mode": use_rollup,
            "rollup_series": rollup_series,
        }


# A check every minute; a longer gap means nothing was measured in between.
_CHECK_S, _GAP_S = 60, 300


def availability_runs(points) -> List[tuple]:
    """[(start, end, state)] in epoch seconds: checks in a row with the same state are one bar.

    Every check used to be a bar of its own, 24 minutes wide (1/60 of a day, meant as a
    minute): the next checks were painted over a short outage, and it could not be seen."""
    runs: List[tuple] = []
    for i, pt in enumerate(points):
        following = points[i + 1].ts if i + 1 < len(points) else None
        end = following if following is not None and following - pt.ts <= _GAP_S else pt.ts + _CHECK_S
        if runs and runs[-1][2] == pt.state and runs[-1][1] == pt.ts:
            runs[-1] = (runs[-1][0], end, pt.state)
        else:
            runs.append((pt.ts, end, pt.state))
    return runs


def _chart_title(title: str, data: dict) -> str:
    """Say so when the chart cannot show every host. The internet addresses that the app checks are
    no devices: counted as such, they made 17 under a tile that says 15 (RULE-SURF3)."""
    drawn, hosts = data.get("series_hosts", []), data.get("hosts", [])
    if data.get("selected") not in (None, "", "(all hosts)") or len(drawn) >= len(hosts):
        return title
    shown, total = (sum(not is_internet_host(h) for h in some) for some in (drawn, hosts))
    internet = "the internet and " if len(drawn) > shown else ""
    return f"{title}: {internet}the first {shown} of {total} devices, choose one under Host"


def _in_order(host: str) -> tuple:
    """The internet first, then the devices by address: "the first 4" are the ones a person expects."""
    return not is_internet_host(host), host_sort_key(host)


def _name_of(host: str) -> str:
    """The address, and a word when it is one on the internet."""
    return f"{host} (internet)" if is_internet_host(host) else host


# ── Main page ────────────────────────────────────────────────────────────────

_WINDOWS = {
    "1h":  1,
    "12h": 12,
    "24h": 24,
    "7d":  168,
    # Stability Sprint 2 (G4): beyond raw rtt_sample retention (30 days), the
    # RTT chart switches to daily_rollup — see _HistoryRefreshWorker._fetch().
    "90d": 2160,
}


class HistoryPage(QWidget):
    """
    Full-page persistent history view.

    Parameters
    ----------
    store : MetricStore | None
        Injected from app.py. If None the page shows a "no data store" placeholder.
    parent : QWidget | None
    """

    scan_requested = pyqtSignal()  # emitted by the empty-state CTA; wire to _start_full_scan

    REFRESH_MS = 30_000   # re-query every 30 s

    def __init__(self, store: "Optional[MetricStore]" = None, parent=None):
        super().__init__(parent)
        self._store = store
        self._window_h = 1     # hours currently displayed
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(self.REFRESH_MS)
        self._auto_timer.timeout.connect(self._refresh)
        self._hover_cid: "Optional[int]" = None
        self._hover_annot = None
        self._hover_pts: list = []
        self._refresh_worker: Optional[_HistoryRefreshWorker] = None
        self._refresh_pending = False  # a refresh was requested while one was in flight

        self._build_ui()

        if store:
            self._refresh()
            self._auto_timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._store and not self._auto_timer.isActive():
            self._auto_timer.start()
        if self._store:
            self._refresh()

    def hideEvent(self, event) -> None:
        self._disconnect_hover()
        self._hover_pts = []
        self._refresh_pending = False  # drop any queued refresh — page is hidden
        # Stop any in-flight worker so it doesn't call back into hidden UI
        if self._refresh_worker and self._refresh_worker.isRunning():
            try:
                self._refresh_worker.result_ready.disconnect()
            except RuntimeError:
                pass  # already disconnected
            self._refresh_worker.quit()
            self._refresh_worker.wait(300)
        # Release matplotlib artist memory (removes figures from Gcf manager)
        try:
            import matplotlib.pyplot as _plt
            _plt.close(self._rtt_card.fig)
            _plt.close(self._avail_card.fig)
            self._rtt_card.clear_for_hide()
            self._avail_card.clear_for_hide()
        except Exception:
            pass  # non-fatal — page may be partially initialised
        super().hideEvent(event)

    def _disconnect_hover(self) -> None:
        if self._hover_cid is not None:
            try:
                self._rtt_card.canvas.mpl_disconnect(self._hover_cid)
            except Exception:
                pass  # non-fatal
            self._hover_cid = None

    def _setup_rtt_hover(self, rtt_series: dict) -> None:
        """VIZ-4: connect motion_notify_event for hover tooltip on RTT chart.

        Accepts pre-fetched rtt_series dict (host → list[RTTPoint]) so no
        additional DB queries are made on the main thread.
        """
        import datetime
        self._disconnect_hover()
        if not rtt_series:
            return
        pts_data = []
        for host, pts in rtt_series.items():
            for p in pts:
                if p.rtt_ms >= 0:
                    pts_data.append((
                        datetime.datetime.fromtimestamp(p.ts),
                        p.rtt_ms,
                        getattr(p, "jitter_ms", None),
                        getattr(p, "loss_pct", None),
                        host,
                    ))
        if not pts_data:
            return
        self._hover_pts = pts_data
        ax = self._rtt_card.ax
        self._hover_annot = ax.annotate(
            "", xy=(0, 0), xytext=(10, 10),
            textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.4", fc=_s.BG_CARD, ec=_s.CHART_SPINE, alpha=0.9),
            fontsize=9,
            color=_s.TEXT_PRIMARY,
        )
        self._hover_annot.set_visible(False)

        def _on_move(event):
            if event.inaxes != ax or not self._hover_pts:
                if self._hover_annot:
                    self._hover_annot.set_visible(False)
                    self._rtt_card.canvas.draw_idle()
                return
            import datetime as _dt
            ex = event.xdata
            if ex is None:
                return
            best = min(self._hover_pts, key=lambda p: abs(
                _dt.datetime.toordinal(p[0]) + p[0].hour / 24.0 - ex
            ))
            jit_str  = f"{best[2]:.1f} ms" if best[2] is not None else "—"
            loss_str = f"{best[3]:.1f}%" if best[3] is not None else "—"
            label = (
                f"{best[4]}\n"
                f"RTT: {best[1]:.1f} ms\n"
                f"Jitter: {jit_str}  Loss: {loss_str}"
            )
            self._hover_annot.xy = (best[0], best[1])
            self._hover_annot.set_text(label)
            self._hover_annot.set_visible(True)
            self._rtt_card.canvas.draw_idle()

        self._hover_cid = self._rtt_card.canvas.mpl_connect("motion_notify_event", _on_move)

    # ── Build ─────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # ── Page title row ────────────────────────────────────────────────────
        from ui.widgets.page_header import PageHeaderBar as _PHB
        _title_hdr = _PHB("Availability History", subtitle="Shows the up/down history for each monitored device over the selected time range.")
        root.addWidget(_title_hdr)
        title_row = QHBoxLayout()
        title_row.addStretch()

        # Zoom buttons
        self._zoom_btns: dict[str, QPushButton] = {}
        for label in _WINDOWS:
            btn = QPushButton(label)
            btn.setFixedSize(48, 26)
            btn.setCheckable(True)
            _s.themed_ss(btn, lambda: _zoom_btn_style(False))
            btn.clicked.connect(lambda checked, l=label: self._set_window(l))
            self._zoom_btns[label] = btn
            title_row.addWidget(btn)

        # Host selector
        self._host_combo = QComboBox()
        self._host_combo.setFixedWidth(160)
        _s.themed_ss(self._host_combo, "font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD};"
            "border:1px solid {BORDER}; padding:2px 6px;")
        self._host_combo.currentTextChanged.connect(self._on_host_changed)
        title_row.addWidget(QLabel("Host:"))
        title_row.addWidget(self._host_combo)

        # Refresh button
        refresh_btn = QPushButton("↻ Refresh")
        refresh_btn.setFixedHeight(26)
        _s.themed_ss(refresh_btn, "QPushButton {{ font-size:11px; color:{ACCENT};"
            " background:{BG_CARD}; border:1px solid {ACCENT}; border-radius:3px; padding:0 8px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        refresh_btn.clicked.connect(self._refresh)
        title_row.addWidget(refresh_btn)
        root.addLayout(title_row)

        # Loading label — shown while worker runs
        self._loading_lbl = QLabel("Loading…")
        self._loading_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(self._loading_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        self._loading_lbl.hide()
        root.addWidget(self._loading_lbl)

        # Content stack: page 0 = empty state, page 1 = data content
        self._content_stack = QStackedWidget()

        # ── Page 0: empty state ────────────────────────────────────────────────
        _empty_w = QWidget()
        _el = QVBoxLayout(_empty_w)
        _el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _el.setSpacing(10)
        _el.setContentsMargins(40, 60, 40, 60)

        _icon_lbl = QLabel("◌")
        _icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _s.themed_ss(_icon_lbl, "font-size:40px; color:{BORDER}; background:transparent; border:none;")
        _desc_lbl = QLabel(
            "No monitoring data yet. Run a scan to discover devices: availability "
            "monitoring begins automatically after the first scan."
        )
        _desc_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _desc_lbl.setWordWrap(True)
        _desc_lbl.setMinimumWidth(420)      # the centred column is as wide as its widest widget
        _s.themed_ss(_desc_lbl, "color:{TEXT_SECONDARY}; font-size:11px; background:transparent; border:none;")
        _btn_cta = QPushButton("Start Monitoring")
        _btn_cta.setObjectName("btnScan")
        _btn_cta.setFixedHeight(34)
        _btn_cta.clicked.connect(self.scan_requested.emit)
        _el.addWidget(_icon_lbl)
        _el.addSpacing(4)
        _el.addWidget(_desc_lbl)
        _el.addSpacing(8)
        _el.addWidget(_btn_cta, alignment=Qt.AlignmentFlag.AlignCenter)
        self._content_stack.addWidget(_empty_w)

        # ── Page 1: content ────────────────────────────────────────────────────
        _content_w = QWidget()
        _cl = QVBoxLayout(_content_w)
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.setSpacing(8)

        # KPI row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_uptime  = _KpiTile("Uptime",    "—", "GREEN")
        self._kpi_avg_rtt = _KpiTile("Avg RTT",   "—", "ACCENT")
        self._kpi_min_rtt = _KpiTile("Min RTT",   "—", "GREEN")
        self._kpi_max_rtt = _KpiTile("Max RTT",   "—", "RED")
        self._kpi_hosts   = _KpiTile("Devices Monitored", "—", "ACCENT")
        for tile in (self._kpi_uptime, self._kpi_avg_rtt, self._kpi_min_rtt,
                     self._kpi_max_rtt, self._kpi_hosts):
            kpi_row.addWidget(tile)
        kpi_row.addStretch()
        _cl.addLayout(kpi_row)

        # Scrollable chart area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        _s.themed_ss(scroll, "background:{BG_DARK}; border:none;")
        inner = QWidget()
        _s.themed_ss(inner, "background:{BG_DARK};")
        self._charts_layout = QVBoxLayout(inner)
        self._charts_layout.setContentsMargins(0, 0, 0, 0)
        self._charts_layout.setSpacing(10)
        scroll.setWidget(inner)
        _cl.addWidget(scroll, 1)

        # Chart cards (created once, redrawn on refresh)
        self._rtt_card   = _ChartCard("RTT History (ms)",    height=220)
        self._avail_card = _ChartCard("Device Availability", height=160)
        self._charts_layout.addWidget(self._rtt_card)
        self._charts_layout.addWidget(self._avail_card)
        self._charts_layout.addStretch()

        self._content_stack.addWidget(_content_w)
        root.addWidget(self._content_stack, 1)

        # Set initial zoom button state
        self._set_window("1h")

    # ── Window / host selection ───────────────────────────────────────────────

    def _set_window(self, label: str) -> None:
        self._window_h = _WINDOWS[label]
        for lbl, btn in self._zoom_btns.items():
            active = lbl == label
            btn.setChecked(active)
            _s.themed_ss(btn, lambda a=active: _zoom_btn_style(a))
        self._refresh()

    def set_global_hours(self, hours: float) -> None:
        """TIME-1: map global hours to the nearest zoom level and refresh."""
        sorted_windows = sorted(_WINDOWS.items(), key=lambda x: x[1])
        best = sorted_windows[-1][0]
        for label, h in sorted_windows:
            if hours <= h:
                best = label
                break
        self._set_window(best)

    def _on_host_changed(self, host: str) -> None:
        self._refresh()

    def _set_controls_enabled(self, enabled: bool) -> None:
        for btn in self._zoom_btns.values():
            btn.setEnabled(enabled)
        self._host_combo.setEnabled(enabled)
        self._loading_lbl.setVisible(not enabled)

    # ── Async refresh ─────────────────────────────────────────────────────────

    @pyqtSlot()
    def _refresh(self) -> None:
        if not self._store or not self.isVisible():
            return
        if self._refresh_worker and self._refresh_worker.isRunning():
            # A fetch is already in flight. _HistoryRefreshWorker.run() never
            # calls exec(), so QThread.quit() cannot stop it — starting a
            # second worker here would let concurrent fetches pile up (each
            # issuing up to _CHART_HOST_LIMIT hosts x 3 MetricStore queries).
            # Coalesce instead: queue this request and let it run once the
            # in-flight worker's `finished` signal fires (see _on_worker_finished).
            self._refresh_pending = True
            return
        self._start_refresh_worker()

    def _chosen_host(self) -> str:
        return self._host_combo.currentData() or self._host_combo.currentText()

    def _start_refresh_worker(self) -> None:
        selected = self._chosen_host()
        self._refresh_pending = False      # this one answers it
        self._set_controls_enabled(False)

        # RULE-WIN8: the previous worker is a child of self and is not freed
        # merely by reassigning this reference -- delete it explicitly before
        # replacing it, or it leaks one instance per navigation into this page.
        stale = self._refresh_worker
        if stale is not None:
            try:
                stale.deleteLater()
            except RuntimeError:
                pass  # already gone

        self._refresh_worker = _HistoryRefreshWorker(
            self._store, self._window_h, selected, parent=self
        )
        self._refresh_worker.result_ready.connect(self._on_history_data)
        self._refresh_worker.finished.connect(self._on_worker_finished)
        self._refresh_worker.start()

    @pyqtSlot()
    def _on_worker_finished(self) -> None:
        """Fires when the worker's run() returns — independent of whether
        result_ready is still connected (hideEvent disconnects it, but
        QThread.finished always fires exactly once)."""
        if self._refresh_pending:
            self._refresh_pending = False
            # Not _start_refresh_worker(): a click can have started the next worker while this
            # signal was in the queue, and deleting one that runs ends the app.
            self._refresh()

    @pyqtSlot(dict)
    def _on_history_data(self, data: dict) -> None:
        """Render charts using pre-fetched data from _HistoryRefreshWorker."""
        self._set_controls_enabled(True)

        hosts = data.get("hosts", [])
        has_data = bool(hosts)
        self._content_stack.setCurrentIndex(1 if has_data else 0)

        self._populate_host_combo_from_data(hosts, data.get("selected", ""))

        if not has_data:
            return

        self._last_data = data   # cached so a live theme switch can re-render
        self._draw_rtt(data)
        self._draw_availability(data)
        self._update_kpis(data)

    def refresh_theme(self) -> None:
        """Live theme switch: recolour both chart cards and re-render the last
        fetched data so the matplotlib series adopt the new palette."""
        for card in (getattr(self, "_rtt_card", None),
                     getattr(self, "_avail_card", None)):
            if card is not None and hasattr(card, "refresh_theme"):
                card.refresh_theme()
        data = getattr(self, "_last_data", None)
        if data:
            self._draw_rtt(data)
            self._draw_availability(data)

    def _populate_host_combo_from_data(self, hosts: list, selected: str) -> None:
        self._host_combo.blockSignals(True)
        self._host_combo.clear()
        if hosts:
            self._host_combo.addItem("(all hosts)")
            for h in sorted(hosts, key=_in_order):
                self._host_combo.addItem(_name_of(h), h)
            idx = self._host_combo.findData(selected)
            self._host_combo.setCurrentIndex(max(0, idx))
        self._host_combo.blockSignals(False)

    # ── Draw (all accept pre-fetched data; no DB calls on main thread) ─────────

    def _draw_rtt(self, data: dict) -> None:
        if data.get("rollup_mode"):
            self._draw_rtt_rollup(data)
            return
        import datetime
        ax = self._rtt_card.ax
        ax.cla()
        _style_ax(ax, _chart_title("RTT History (ms)", data))

        series_hosts = data.get("series_hosts", [])
        rtt_series   = data.get("rtt_series", {})

        colors = _series_colors()
        plotted = False
        for i, host in enumerate(series_hosts):
            pts   = rtt_series.get(host, [])
            if not pts:
                continue
            color = colors[i % len(colors)]
            times_ok = [datetime.datetime.fromtimestamp(p.ts) for p in pts if p.rtt_ms >= 0]
            rtts_ok  = [p.rtt_ms for p in pts if p.rtt_ms >= 0]
            times_to = [datetime.datetime.fromtimestamp(p.ts) for p in pts if p.rtt_ms < 0]

            if times_ok:
                ax.plot(times_ok, rtts_ok, color=color, linewidth=1.5,
                        label=_name_of(host), alpha=0.9)
                ax.fill_between(times_ok, rtts_ok, alpha=0.08, color=color)
                plotted = True
            if times_to:
                ax.scatter(times_to, [0] * len(times_to),
                           color=_s.RED, marker="x", s=30, zorder=5)

        if not plotted:
            ax.text(0.5, 0.5, "No RTT data in this window",
                    ha="center", va="center", color=_s.TEXT_SECONDARY,
                    fontsize=10, transform=ax.transAxes)
        else:
            ax.set_ylabel("RTT (ms)", color=_s.TEXT_SECONDARY, fontsize=9)
            if len(series_hosts) > 1:
                ax.legend(fontsize=8, framealpha=0.9, loc="upper right", **_legend_colours())
            ax.axhline(100, color=_s.AMBER, linewidth=1.0, linestyle="--", alpha=0.7, zorder=2)
            ax.text(1.0, 100, " 100ms threshold", color=_s.AMBER, fontsize=8,
                    va="bottom", ha="right", transform=ax.get_yaxis_transform(), alpha=0.8)

        self._rtt_card.canvas.draw_idle()
        self._setup_rtt_hover(rtt_series)

    def _draw_rtt_rollup(self, data: dict) -> None:
        """Long-term view (90d): daily min/avg/max band from daily_rollup,
        since raw rtt_sample rows this old have already been pruned (G4)."""
        import datetime
        self._disconnect_hover()  # no per-sample hover in rollup mode
        ax = self._rtt_card.ax
        ax.cla()
        _style_ax(ax, "RTT History (ms) — daily rollup")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

        series_hosts  = data.get("series_hosts", [])
        rollup_series = data.get("rollup_series", {})

        colors = _series_colors()
        plotted = False
        for i, host in enumerate(series_hosts):
            pts = rollup_series.get(host, [])
            if not pts:
                continue
            color = colors[i % len(colors)]
            days  = [datetime.datetime.strptime(p.day, "%Y-%m-%d") for p in pts]
            mins  = [p.min for p in pts]
            avgs  = [p.avg for p in pts]
            maxs  = [p.max for p in pts]
            ax.plot(days, avgs, color=color, linewidth=1.5, label=_name_of(host), alpha=0.9)
            ax.fill_between(days, mins, maxs, alpha=0.12, color=color)
            plotted = True

        if not plotted:
            ax.text(0.5, 0.5, "No long-term data yet — check back after 30+ days",
                    ha="center", va="center", color=_s.TEXT_SECONDARY,
                    fontsize=10, transform=ax.transAxes)
        else:
            ax.set_ylabel("RTT (ms)", color=_s.TEXT_SECONDARY, fontsize=9)
            if len(series_hosts) > 1:
                ax.legend(fontsize=8, framealpha=0.9, loc="upper right", **_legend_colours())

        self._rtt_card.canvas.draw_idle()

    def _draw_availability(self, data: dict) -> None:
        import datetime
        ax = self._avail_card.ax
        ax.cla()
        _style_ax(ax, _chart_title("Device Availability", data))

        series_hosts  = data.get("series_hosts", [])
        state_series  = data.get("state_series", {})

        if not series_hosts:
            ax.text(0.5, 0.5, "No availability data in this window",
                    ha="center", va="center", color=_s.TEXT_SECONDARY,
                    fontsize=10, transform=ax.transAxes)
            self._avail_card.canvas.draw_idle()
            return

        ips = series_hosts
        ax.set_yticks(range(len(ips)))
        ax.set_yticklabels([_name_of(ip) for ip in ips[::-1]], fontsize=8, color=_s.TEXT_PRIMARY)
        ax.set_ylim(-0.5, len(ips) - 0.5)

        state_colors = _state_colors()
        for y, ip in enumerate(reversed(ips)):
            for start, end, state in availability_runs(state_series.get(ip, [])):
                left = mdates.date2num(datetime.datetime.fromtimestamp(start))
                ax.barh(y, (end - start) / 86400, left=left, height=0.6,
                        color=state_colors.get(state, _s.TEXT_MUTED), linewidth=0)

        import matplotlib.patches as mpatches
        patches = [mpatches.Patch(color=v, label=k) for k, v in state_colors.items()]
        ax.legend(handles=patches, fontsize=8, loc="upper right", framealpha=0.9, **_legend_colours())
        ax.xaxis_date()

        self._avail_card.canvas.draw_idle()

    def _update_kpis(self, data: dict) -> None:
        hosts      = data.get("hosts", [])
        rtt_series = data.get("rtt_series", {})
        uptime_map = data.get("uptime", {})

        self._kpi_hosts.set_value(str(sum(not is_internet_host(h) for h in hosts)))

        if data.get("rollup_mode"):
            self._update_kpis_rollup(data)
            return

        if not rtt_series:
            for tile in (self._kpi_uptime, self._kpi_avg_rtt,
                         self._kpi_min_rtt, self._kpi_max_rtt):
                tile.set_value("—")
            return

        # One chosen host shows its own; all of them, the average of the devices in the home.
        uptimes = [u for h, u in uptime_map.items()
                   if u is not None and (len(uptime_map) == 1 or not is_internet_host(h))]
        self._kpi_uptime.set_value(format_uptime(sum(uptimes) / len(uptimes) if uptimes else None))

        summary = data.get("rtt_summary")
        if summary:
            for tile, value in zip((self._kpi_avg_rtt, self._kpi_min_rtt, self._kpi_max_rtt), summary):
                tile.set_value(f"{value:.0f} ms")
        else:
            for tile in (self._kpi_avg_rtt, self._kpi_min_rtt, self._kpi_max_rtt):
                tile.set_value("—")

    def _update_kpis_rollup(self, data: dict) -> None:
        """KPI tiles for the 90d rollup view — weighted avg across daily
        rows (weighted by sample count per day), plus overall min/max.
        Uptime isn't tracked in daily_rollup, so that tile stays blank."""
        rollup_series = data.get("rollup_series", {})
        self._kpi_uptime.set_value("—")

        weighted_sum = 0.0
        total_n = 0
        all_mins: list = []
        all_maxs: list = []
        for pts in rollup_series.values():
            for p in pts:
                weighted_sum += p.avg * p.n
                total_n += p.n
                all_mins.append(p.min)
                all_maxs.append(p.max)

        if total_n:
            self._kpi_avg_rtt.set_value(f"{weighted_sum / total_n:.0f} ms")
            self._kpi_min_rtt.set_value(f"{min(all_mins):.0f} ms")
            self._kpi_max_rtt.set_value(f"{max(all_maxs):.0f} ms")
        else:
            for tile in (self._kpi_avg_rtt, self._kpi_min_rtt, self._kpi_max_rtt):
                tile.set_value("—")

    # ── External API (called by AvailabilityWorker signal) ────────────────────

    @pyqtSlot(dict)
    def on_cycle_done(self, _result: dict) -> None:
        """Slot connected to AvailabilityWorker.cycle_done — triggers a refresh."""
        self._refresh()
