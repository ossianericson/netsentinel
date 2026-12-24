"""
Overview Page — configurable live dashboard (Backlog #1).

Users arrange a set of live data tiles in a 3-column grid.
Tiles auto-refresh from MetricStore and worker signals.
Drag-and-drop reordering is available in "Edit Layout" mode.
Tile order is persisted in QSettings under "overview/tile_order".

Tile types
----------
device_count    — devices found by the last scan
fleet_uptime    — average 24 h uptime % across all monitored hosts
service_status  — TCP service heartbeat summary (up / down)
tls_status      — TLS certificate health (OK / expiring / expired)
rtt_summary     — average RTT and packet-loss from the last cycle
network_grade   — letter grade from the last benchmark run
alert_feed      — last 5 fired alerts
event_feed      — last 5 device-state events from MetricStore

Architecture rules observed:
  • Light content area, white cards — no dark backgrounds (design system)
  • No blocking I/O on main thread (RULE 4)
  • parent=grid_container for all tile construction — a parentless widget is a top-level window (RULE-WIN7)
  • Tile parent widget kept in named local var, never via .parent()
  • All colours imported from ui.styles (RULE 1)
"""


from __future__ import annotations

from typing import Dict, List, Optional

from PyQt6.QtCore import QSettings, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QMenu,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from modules.metric_store import MetricStore
from ui.widgets.empty_state_card import EmptyStateCard
from ui.widgets.jargon_tooltip import get_definition
from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import export_failed, save_png
from ui.nav.labels import NavLabel as L
from ui.widgets.overview_tile import (
    _COLS, _SETTINGS_KEY, _LAYOUT_VER,
    _TILE_HEIGHT,  # noqa: F401 — re-exported for test imports
    _BaseTile,
    _SecurityScanPanel,
    _TILE_CLASSES, _DEFAULT_ORDER,
    # Backwards-compatible re-exports — consumed by tests and security_overview_page.py
    DeviceCountTile, ServiceStatusTile, TlsStatusTile, RttSummaryTile,  # noqa: F401
    NetworkGradeTile, AlertFeedTile, EventFeedTile,  # noqa: F401
)

# Explicit re-export list so CodeQL recognises these as intentional re-exports.
__all__ = [
    "OverviewPage",
    "_TILE_HEIGHT",
    "DeviceCountTile", "ServiceStatusTile", "TlsStatusTile", "RttSummaryTile",
    "NetworkGradeTile", "AlertFeedTile", "EventFeedTile",
]


class OverviewPage(QWidget):
    """
    Configurable live dashboard — drag-and-drop tile grid.

    Signal routes expected from app.py:
      on_cycle_done(result_dict: dict)
      on_cert_done(results: list)
      on_svc_done(results: list)
      on_alert(alert)
      on_grade(grade: str, score: float)
    """

    #: Emitted when the user clicks "What's Wrong?"; carries the target page label.
    navigate_to = pyqtSignal(str)
    #: Emitted when the Modem Signal tile is clicked (modem plugin active).
    modem_tile_clicked = pyqtSignal()
    #: Emitted when the user requests a Quick Network Assessment (M1–M5 bundle).
    scan_requested = pyqtSignal()
    #: Emitted when the user clicks "▣ Report" — run all modules + open HTML report.
    report_requested = pyqtSignal()
    #: Emitted when the user clicks "⬇ Export…" — export last scan results.
    export_requested = pyqtSignal()
    #: Emitted when the user requests security tool runs; carries list of nav labels.
    security_scan_requested = pyqtSignal(list)

    def __init__(self, store: Optional[MetricStore] = None, parent=None):
        super().__init__(parent)
        self._store      = store
        self._edit_mode  = False
        self._scanning   = False
        self._has_results = False
        self._hidden: set = self._load_hidden()
        self._tile_order = self._load_order()
        self._edit_snapshot_order: List[str] = list(self._tile_order)
        self._edit_snapshot_hidden: set = set(self._hidden)
        self._tiles: Dict[str, _BaseTile] = {}
        self._filler: Optional[QWidget]   = None
        self._card_data  = None  # CardData instance; None until first benchmark
        self._setup_ui()
        self._build_tiles()
        # Defer store-backed refresh — parented timer so it is destroyed with
        # this widget and never fires after the C++ object is gone (RULE UX6).
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(self._refresh_store_tiles)
        _t.start(1500)
        # OVERVIEW-5: refresh all tile age labels every 60 s
        self._age_timer = QTimer(self)
        self._age_timer.setInterval(60_000)
        self._age_timer.timeout.connect(self._refresh_tile_ages)
        self._age_timer.start()

    # ── UI shell ──────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        _s.themed_ss(self, "QWidget {{ background:{BG_DARK}; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 8)
        root.setSpacing(10)

        # Header row
        hdr = QHBoxLayout()
        title_lbl = QLabel("Dashboard")
        _s.themed_ss(title_lbl, "font-size:18px; font-weight:bold; color:{TEXT_PRIMARY};"
            " background:transparent;")
        sub_lbl = QLabel("Live dashboard — drag tiles to rearrange in Edit Layout mode.")
        sub_lbl.setWordWrap(True)
        _s.themed_ss(sub_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        hdr.addLayout(title_col, 1)

        self._diagnose_btn = QPushButton("What's Wrong?")
        _s.themed_ss(self._diagnose_btn, "QPushButton {{ background:{BG_CARD}; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:4px 14px;"
            " font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._diagnose_btn.setToolTip(_s.safe_tooltip("Run a full diagnosis to find out what is wrong"))
        self._diagnose_btn.clicked.connect(
            lambda: self.navigate_to.emit("What's Wrong?")
        )
        hdr.addWidget(self._diagnose_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        _btn_qss = (
            f"QPushButton {{ background:{_s.BG_CARD}; color:{_s.ACCENT};"
            f" border:1px solid {_s.ACCENT}; padding:4px 14px;"
            f" font-size:11px; border-radius:4px; }}"
            f"QPushButton:hover {{ background:{_s.BG_HOVER}; }}"
            f"QPushButton:disabled {{ color:{_s.TEXT_SECONDARY}; border-color:{_s.TEXT_SECONDARY}; }}"
        )
        self._share_btn = QPushButton("Share Card ▾")
        self._share_btn.setStyleSheet(_btn_qss)
        self._share_btn.setToolTip(_s.safe_tooltip("Export network health card as PNG or HTML"))
        self._share_btn.clicked.connect(self._show_share_menu)
        hdr.addWidget(self._share_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        self._edit_btn = QPushButton("Edit Layout")
        self._edit_btn.setCheckable(True)
        _s.themed_ss(self._edit_btn, "QPushButton {{ background:{BG_CARD}; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:4px 14px;"
            " font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:checked {{ background:{ACCENT}; color:{WHITE}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._edit_btn.toggled.connect(self._on_edit_toggled)
        hdr.addWidget(self._edit_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        self._cancel_edit_btn = QPushButton("Cancel")
        _s.themed_ss(self._cancel_edit_btn, "QPushButton {{ background:{BG_CARD}; color:{TEXT_SECONDARY};"
            " border:1px solid {BORDER}; padding:4px 14px;"
            " font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._cancel_edit_btn.setToolTip(_s.safe_tooltip("Discard layout changes made since entering Edit Layout"))
        self._cancel_edit_btn.clicked.connect(self._on_cancel_edit)
        self._cancel_edit_btn.hide()
        hdr.addWidget(self._cancel_edit_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        self._report_btn = QPushButton("▣  Report")
        _s.themed_ss(self._report_btn, "QPushButton {{ background:{BG_CARD}; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:4px 14px;"
            " font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:disabled {{ color:{TEXT_SECONDARY}; border-color:{TEXT_SECONDARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._report_btn.setToolTip(_s.safe_tooltip(
            "Run all modules + diagnostics and auto-open the full HTML report"
        ))
        self._report_btn.clicked.connect(self.report_requested.emit)
        hdr.addWidget(self._report_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        self._export_btn = QPushButton("⬇  Export…")
        _s.themed_ss(self._export_btn, "QPushButton {{ background:{BG_CARD}; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:4px 14px;"
            " font-size:11px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{BG_HOVER}; }}"
            "QPushButton:disabled {{ color:{TEXT_SECONDARY}; border-color:{TEXT_SECONDARY}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._export_btn.setToolTip(_s.safe_tooltip("Export last scan results as HTML, JSON, or CSV"))
        self._export_btn.setEnabled(False)
        self._export_btn.clicked.connect(self.export_requested.emit)
        hdr.addWidget(self._export_btn, alignment=Qt.AlignmentFlag.AlignBottom)

        root.addLayout(hdr)

        # Hero summary strip — always visible, 4 stat pills
        hero = QHBoxLayout()
        hero.setSpacing(8)
        _pill_qss = (
            f"QLabel {{ background:{_s.BG_CARD}; border:1px solid {_s.BORDER};"
            f" border-radius:4px; padding:4px 14px;"
            f" font-size:11px; color:{_s.TEXT_PRIMARY}; }}"
        )
        self._hero_devices = QLabel("⬡  Devices: —")
        self._hero_grade   = QLabel("◈  Grade: —")
        self._hero_alerts  = QLabel("◬  Alerts: 0")
        self._hero_svc     = QLabel("◆  Services: —")
        for _pill in (self._hero_devices, self._hero_grade,
                      self._hero_alerts, self._hero_svc):
            _pill.setStyleSheet(_pill_qss)
            hero.addWidget(_pill)
        hero.addStretch()
        root.addLayout(hero)

        # ── Grade explanation panel ───────────────────────────────────────────
        self._grade_toggle = QPushButton("▶  How is this grade calculated?")
        self._grade_toggle.setFlat(True)
        self._grade_toggle.setCheckable(True)
        self._grade_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._grade_toggle, "QPushButton {{ color:{TEXT_SECONDARY}; font-size:10px; background:transparent;"
            " border:none; padding:0; text-align:left; }}"
            "QPushButton:hover {{ color:{ACCENT}; }}"
            "QPushButton:pressed {{ color:{ACCENT_DARK}; }}")
        self._grade_toggle.toggled.connect(self._toggle_grade_panel)
        root.addWidget(self._grade_toggle)

        self._grade_panel = self._build_grade_panel()
        self._grade_panel.hide()
        root.addWidget(self._grade_panel)

        # Add-tile strip — only visible in edit mode when tiles are hidden
        self._add_strip = QWidget()
        _s.themed_ss(self._add_strip, "QWidget {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:4px; }}")
        self._add_strip_layout = QHBoxLayout(self._add_strip)
        self._add_strip_layout.setContentsMargins(10, 6, 10, 6)
        self._add_strip_layout.setSpacing(8)
        _add_lbl = QLabel("Add tile:")
        _s.themed_ss(_add_lbl, "font-size:11px; color:{TEXT_SECONDARY}; border:none; background:transparent;")
        self._add_strip_layout.addWidget(_add_lbl)
        self._add_strip_layout.addStretch()
        self._add_strip.hide()
        root.addWidget(self._add_strip)

        # ── CTA bar — full-width Quick Network Assessment launcher ────────────
        _cta = QFrame()
        _cta.setObjectName("ctaBar")
        _s.themed_ss(_cta, "QFrame#ctaBar {{ background:{BG_CARD}; border:1px solid {ACCENT};"
            " border-radius:6px; }}")
        _cta_lay = QHBoxLayout(_cta)
        _cta_lay.setContentsMargins(16, 10, 12, 10)
        _cta_lay.setSpacing(12)

        _cta_text = QVBoxLayout()
        _cta_text.setSpacing(2)
        _cta_head = QLabel("Quick Network Assessment")
        _s.themed_ss(_cta_head, "font-size:12px; font-weight:bold; color:{TEXT_PRIMARY};"
            " border:none; background:transparent;")
        self._scan_sub = QLabel(
            "Discover every device on your network, measure DNS and connection stability, "
            "and surface active threats — all in one scan."
        )
        self._scan_sub.setWordWrap(True)
        _s.themed_ss(self._scan_sub, "font-size:10px; color:{TEXT_SECONDARY}; border:none; background:transparent;")
        _cta_text.addWidget(_cta_head)
        _cta_text.addWidget(self._scan_sub)

        self._scan_btn = QPushButton("▶  Scan Network")
        self._scan_btn.setFixedHeight(34)
        self._scan_btn.setMinimumWidth(145)
        self._scan_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._scan_btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " font-size:12px; font-weight:bold; padding:0 18px; border-radius:4px; }}"
            "QPushButton:hover {{ background:{ACCENT_LITE}; }}"
            "QPushButton:disabled {{ background:{TEXT_SECONDARY}; color:{WHITE}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        self._scan_btn.clicked.connect(self._on_scan_clicked)
        _cta_lay.addLayout(_cta_text, 1)
        _cta_lay.addWidget(self._scan_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(_cta)

        # ── Content stack: page 0 = empty state, page 1 = tile grid ─────────────
        self._content_stack = QStackedWidget()
        _s.themed_ss(self._content_stack, "QStackedWidget {{ background:{BG_DARK}; border:none; }}")

        # Page 0 — empty state
        _empty_card = EmptyStateCard(
            icon="⬡",
            title="No scan results yet",
            what_it_shows=(
                "Devices, network grade, active alerts, and stability metrics — "
                "all updated live as scans run. Run a scan to populate this dashboard — "
                "devices appear first, the full scan takes about a minute."
            ),
            why_it_matters=(
                "A single dashboard to know whether your network is healthy right now "
                "without switching between pages."
            ),
            btn_label="Scan my network →",
        )
        _empty_card.clicked.connect(self.scan_requested.emit)
        self._content_stack.addWidget(_empty_card)

        # Page 1 — tile grid (scroll area)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        _s.themed_ss(scroll, "QScrollArea {{ background:{BG_DARK}; border:none; }}")

        self._grid_container = QWidget()
        _s.themed_ss(self._grid_container, "background:{BG_DARK};")
        self._grid_layout = QGridLayout(self._grid_container)
        self._grid_layout.setSpacing(10)
        self._grid_layout.setContentsMargins(0, 0, 0, 0)
        for c in range(_COLS):
            self._grid_layout.setColumnStretch(c, 1)

        scroll.setWidget(self._grid_container)
        self._content_stack.addWidget(scroll)

        root.addWidget(self._content_stack, 1)

        # ── Security scan panel — collapsed by default ────────────────────────
        self._security_panel = _SecurityScanPanel(self)
        self._security_panel.run_clicked.connect(
            lambda labels: self.security_scan_requested.emit(labels)
        )
        root.addWidget(self._security_panel)

    # ── Tile management ───────────────────────────────────────────────────────

    def _build_tiles(self) -> None:
        _rerun_ids = {"device_count", "rtt_summary", "service_status", "tls_status", "network_grade"}
        for tile_id, cls in _TILE_CLASSES.items():
            if tile_id not in self._tiles:
                # parent=grid_container (RULE-WIN7); parent kept in a named local var
                _rcb = (lambda: self.scan_requested.emit()) if tile_id in _rerun_ids else None
                tile = cls(
                    store=self._store,
                    swap_cb=self.swap_tiles,
                    remove_cb=self._remove_tile,
                    rerun_cb=_rcb,
                    parent=self._grid_container,
                )
                self._tiles[tile_id] = tile
        for tile in self._tiles.values():
            tile.expand_toggled.connect(self._on_tile_expand_toggled)
            tile.navigate_requested.connect(self.navigate_to)
        alert_tile = self._tiles.get("alert_feed")
        if alert_tile is not None:
            alert_tile.alert_clicked.connect(self._on_alert_navigate)
        event_tile = self._tiles.get("event_feed")
        if event_tile is not None:
            event_tile.viewall_clicked.connect(
                lambda: self.navigate_to.emit("Network Logger")
            )
        modem_tile = self._tiles.get("modem_signal")
        if modem_tile is not None:
            modem_tile.clicked.connect(self.modem_tile_clicked.emit)
        self._reflow()

    def _on_tile_expand_toggled(self, expanding_tile) -> None:
        """Collapse all other tiles when one expands (OVERVIEW-1)."""
        for tile in self._tiles.values():
            if tile is not expanding_tile and tile._expanded:
                tile.toggle_expand()

    # ── Grade explanation panel ───────────────────────────────────────────────

    _GRADE_DIMENSIONS = [
        ("Uptime",               "% of ping probes that succeed over 24 hours. Failures indicate outages.",
         L.AVAILABILITY_HISTORY),
        ("Latency",              "Average round-trip time to your gateway. High latency causes delays in every app.",
         "DNS & Stability"),
        ("Jitter",               "How much your latency varies. High jitter causes choppy voice and video calls.",
         "DNS & Stability"),
        ("DNS Speed",            "How quickly your DNS resolver turns domain names into IP addresses.",
         "DNS & Stability"),
        # G1 c/d — the latest Speed Test of the last 7 days (never the Health Check's 2 MB
        # probe), scored as a share of the plan speed or the user's usual speed
        # (network_benchmark._score_download, speed_drop_detector.download_reference).
        ("Download Speed",       "Your latest Speed Test (last 7 days), compared with your plan "
                                 "speed, or with the median of your last 10 tests if no plan "
                                 "is set.",
         "Network Grade"),
        ("Device Safety",        "Risk score across all discovered devices based on open ports and known CVEs.",
         L.DEVICE_RISK_SCORE),
        ("STP Health",           "Spanning Tree Protocol integrity — detects rogue network bridges causing outage cycles.",
         "Rogue Bridge (STP)"),
        ("Broadcast Storm Level","Rate of broadcast/multicast packets — high rates slow every device on the network.",
         "Broadcast Storm"),
    ]

    def _build_grade_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("gradePanel")
        _s.themed_ss(panel, "QFrame#gradePanel {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:4px; }}")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        hdr = QLabel("How the Network Grade is calculated")
        _s.themed_ss(hdr, "font-size:11px; font-weight:bold; color:{TEXT_PRIMARY};"
            " background:transparent; border:none;")
        lay.addWidget(hdr)

        # Glossary lookup: map dimension names to glossary keys for tooltip enrichment
        _GLOSS_KEYS = {
            "Jitter": "Jitter", "Latency": "Latency", "Uptime": "Uptime",
            "STP Health": "STP", "DNS Speed": "DNS",
        }
        for name, desc, target in self._GRADE_DIMENSIONS:
            row = QHBoxLayout()
            row.setSpacing(6)

            link_btn = QPushButton(name)
            link_btn.setFlat(True)
            link_btn.setFixedWidth(148)
            link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            _s.themed_ss(link_btn, "QPushButton {{ color:{ACCENT}; font-size:10px; font-weight:bold;"
                " background:transparent; border:none; padding:0; text-align:left; }}"
                "QPushButton:hover {{ color:{ACCENT_DARK}; }}"
                "QPushButton:pressed {{ color:{ACCENT_DARK}; }}")
            _gloss_key = _GLOSS_KEYS.get(name)
            if _gloss_key:
                _defn = get_definition(_gloss_key)
                if _defn:
                    link_btn.setToolTip(_s.safe_tooltip(_defn))
            link_btn.clicked.connect(
                lambda _=False, t=target: self.navigate_to.emit(t)
            )

            desc_lbl = QLabel(desc)
            desc_lbl.setWordWrap(True)
            _s.themed_ss(desc_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")

            row.addWidget(link_btn)
            row.addWidget(desc_lbl, 1)
            lay.addLayout(row)

        # G1 a — the coverage rule, stated where the grade is explained.
        from modules.network_benchmark import _WEIGHTS, MIN_CHECKS_FOR_GRADE
        rule_lbl = QLabel("Only checks that ran count toward the grade. With fewer than "
                          f"{MIN_CHECKS_FOR_GRADE} of {len(_WEIGHTS)}, no letter is given.")
        rule_lbl.setWordWrap(True)
        _s.themed_ss(rule_lbl, "font-size:10px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        lay.addWidget(rule_lbl)

        return panel

    def _toggle_grade_panel(self, checked: bool) -> None:
        self._grade_panel.setVisible(checked)
        arrow = "▼" if checked else "▶"
        self._grade_toggle.setText(f"{arrow}  How is this grade calculated?")

    def _on_scan_clicked(self) -> None:
        if not self._scanning:
            self.scan_requested.emit()

    def set_scanning(self, running: bool) -> None:
        self._scanning = running
        self._scan_btn.setEnabled(not running)
        if running:
            self._scan_btn.setText("Scanning…")
            self._scan_sub.setText("Scan in progress — tiles will update as each module completes.")
        else:
            self._scan_btn.setText("▶  Rescan" if self._has_results else "▶  Scan Network")
            self._scan_sub.setText("Discover devices  ·  check stability  ·  detect threats")

    def _show_tiles(self) -> None:
        """Switch from empty state to tile grid (one-way; never goes back)."""
        if self._content_stack.currentIndex() != 1:
            self._content_stack.setCurrentIndex(1)

    def set_has_results(self, has_data: bool) -> None:
        self._has_results = has_data
        if has_data:
            self._show_tiles()
        if not self._scanning:
            self._scan_btn.setText("▶  Rescan" if has_data else "▶  Scan Network")

    def set_report_running(self, running: bool) -> None:
        """Disable/re-enable the Report button while a full report is in progress."""
        self._report_btn.setEnabled(not running)
        self._report_btn.setText("▣  Running…" if running else "▣  Report")

    def set_export_enabled(self, enabled: bool) -> None:
        """Enable the Export button once scan results are available."""
        self._export_btn.setEnabled(enabled)

    def _on_alert_navigate(self, rule_type: str, host: str) -> None:
        _MAP = {
            "SERVICE_DOWN":   "Service Heartbeat",
            "CERT_EXPIRY":    "TLS & Exposure",
            "CERT_EXPIRED":   "TLS & Exposure",
            "RTT_THRESHOLD":  "DNS & Stability",
            "LOSS_THRESHOLD": "DNS & Stability",
            "HOST_DOWN":      "Availability History",
            "HOST_DEGRADED":  "Availability History",
            "FLAP":           "Availability History",
            "NEW_DEVICE":     "Devices",
            "DEVICE_GONE":    "Devices",
        }
        self.navigate_to.emit(_MAP.get(rule_type, "Devices"))

    def _reflow(self) -> None:
        """Remove all grid items (hide tiles, delete filler), then re-add in order."""
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            w = item.widget()
            if w is None:
                continue
            if w is self._filler:
                self._filler = None
                w.deleteLater()

        # Hide every tile unconditionally — catches tiles that were never added to the
        # layout (e.g. tiles removed from _DEFAULT_ORDER but still in _TILE_CLASSES).
        # Without this, parented-but-unlayout'd widgets render at (0,0) of the container.
        for tile in self._tiles.values():
            tile.hide()

        visible = [self._tiles[tid] for tid in self._tile_order if tid in self._tiles]
        for idx, tile in enumerate(visible):
            self._grid_layout.addWidget(tile, idx // _COLS, idx % _COLS)
            tile.show()

        # Filler row to absorb vertical stretch
        self._filler = QWidget(self._grid_container)
        self._filler.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._filler.setStyleSheet("background:transparent; border:none;")
        fill_row = (len(self._tile_order) + _COLS - 1) // _COLS
        self._grid_layout.addWidget(self._filler, fill_row, 0, 1, _COLS)
        self._grid_layout.setRowStretch(fill_row, 1)

    def swap_tiles(self, src_id: str, dst_id: str) -> None:
        if src_id == dst_id:
            return
        if src_id not in self._tile_order or dst_id not in self._tile_order:
            return
        i = self._tile_order.index(src_id)
        j = self._tile_order.index(dst_id)
        self._tile_order[i], self._tile_order[j] = (
            self._tile_order[j], self._tile_order[i]
        )
        self._save_order()
        self._reflow()

    # ── Edit mode ─────────────────────────────────────────────────────────────

    def _on_edit_toggled(self, checked: bool) -> None:
        self._edit_mode = checked
        self._edit_btn.setText("Save Layout" if checked else "Edit Layout")
        self._cancel_edit_btn.setVisible(checked)
        for tile in self._tiles.values():
            tile.set_edit_mode(checked)
        if checked:
            self._edit_snapshot_order = list(self._tile_order)
            self._edit_snapshot_hidden = set(self._hidden)
            self._refresh_add_strip()
        else:
            self._add_strip.hide()
            self._save_order()

    def _on_cancel_edit(self) -> None:
        """Discard any tile reordering/hide/add made since entering Edit Layout."""
        self._tile_order = list(getattr(self, "_edit_snapshot_order", self._tile_order))
        self._hidden = set(getattr(self, "_edit_snapshot_hidden", self._hidden))
        self._save_order()
        self._reflow()
        self._edit_btn.blockSignals(True)
        self._edit_btn.setChecked(False)
        self._edit_btn.blockSignals(False)
        self._edit_mode = False
        self._edit_btn.setText("Edit Layout")
        self._cancel_edit_btn.hide()
        for tile in self._tiles.values():
            tile.set_edit_mode(False)
        self._refresh_add_strip()

    # ── Data slots ────────────────────────────────────────────────────────────

    @pyqtSlot(dict)
    def on_cycle_done(self, result: dict) -> None:
        """One ping cycle of the INTERNET hosts: latency and loss of the connection.

        LAN devices have their own cycle (on_device_states). Feeding both here made the
        tile flip between the two and count every sleeping phone as packet loss.
        """
        self._show_tiles()
        t = self._tiles.get("rtt_summary")
        if t:
            t.update_cycle(result.get("rtts", {}))
            t.mark_scanned()

    def on_device_states(self, states: dict) -> None:
        """One ping cycle of the LAN devices."""
        t = self._tiles.get("device_count")
        if t and states:
            t.update_states(states)

    def set_device_count(self, n: int) -> None:
        """The app's one device count, pushed by Dashboard after a scan or restore."""
        t = self._tiles.get("device_count")
        if t:
            t.set_count(n)
        self._hero_devices.setText(f"⬡  Devices: {n}")

    def set_last_scan(self, ts: float) -> None:
        t = self._tiles.get("device_count")
        if t:
            t.mark_scanned(ts)

    def set_open_problems(self, n: int, critical: bool) -> None:
        """Open problems (alert_types.needs_attention) — the status bar's number."""
        pill_colour = _s.BORDER if n == 0 else _s.RED if critical else _s.AMBER
        _s.themed_ss(self._hero_alerts, lambda pill_colour=pill_colour: f"QLabel {{ background:{_s.BG_CARD}; border:1px solid {pill_colour};"
            f" border-radius:4px; padding:4px 14px;"
            f" font-size:11px; color:{_s.TEXT_PRIMARY}; }}")
        self._hero_alerts.setText(f"◬  Alerts: {n}")

    def refresh_scan_status(self) -> None:
        """Re-read the scan registry into the Scan Status tile."""
        t = self._tiles.get("scan_status")
        if t:
            t.refresh()

    @pyqtSlot(list)
    def on_cert_done(self, _results: list) -> None:
        t = self._tiles.get("tls_status")
        if t:
            t.refresh(self._store)
            t.mark_scanned()

    @pyqtSlot(list)
    def on_svc_done(self, results: list) -> None:
        t = self._tiles.get("service_status")
        if t:
            t.update_services(results)
            t.mark_scanned()
        if results:
            up  = sum(1 for r in results if (r.get("status") if isinstance(r, dict) else getattr(r, "status", "")) == "UP")
            dn  = len(results) - up
            pill_colour = _s.RED if dn else _s.GREEN
            _s.themed_ss(self._hero_svc, lambda pill_colour=pill_colour: f"QLabel {{ background:{_s.BG_CARD}; border:1px solid {pill_colour};"
                f" border-radius:4px; padding:4px 14px;"
                f" font-size:11px; color:{_s.TEXT_PRIMARY}; }}")
            self._hero_svc.setText(
                f"◆  Services: {up} up" + (f" / {dn} ↓" if dn else "")
            )

    def on_alert(self, alert) -> None:
        t = self._tiles.get("alert_feed")
        if t:
            t.push_alert(alert)

    @pyqtSlot(dict)
    def on_modem_signal(self, data: dict) -> None:
        """Route modem signal data to ModemSignalTile."""
        t = self._tiles.get("modem_signal")
        if t:
            t.on_modem_signal(data)

    def set_card_data(self, card_data) -> None:
        """Receive a CardData instance from the dashboard after each benchmark."""
        self._card_data = card_data

    def _show_share_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Save PNG…",  self._export_png)
        menu.addAction("Copy PNG",   self._copy_png)
        menu.addAction("Save HTML…", self._export_html)
        menu.exec(self._share_btn.mapToGlobal(self._share_btn.rect().bottomLeft()))

    def _render_pixmap(self):
        from ui.widgets.diagnostic_card_widget import render_card_widget
        from modules.diagnostic_card import build_card_data
        card = self._card_data or build_card_data(None, None, self._store)
        widget = render_card_widget(card)
        widget.show()          # must be visible for grab() to paint correctly
        widget.hide()
        return widget.grab()

    def _export_png(self) -> None:
        if not self._card_data:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Card as PNG",
            f"netsentinel_card_{self._card_data.generated_at[:10]}.png",
            "PNG images (*.png)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if path:
            try:
                save_png(self._render_pixmap(), path)
            except OSError as exc:
                export_failed(exc, WE.EXPORT_CARD, retry=self._export_png)

    def _copy_png(self) -> None:
        if not self._card_data:
            return
        QApplication.clipboard().setPixmap(self._render_pixmap())

    def _export_html(self) -> None:
        if not self._card_data:
            return
        from pathlib import Path
        from modules.report_exporter import save_card_html
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Card as HTML",
            f"netsentinel_card_{self._card_data.generated_at[:10]}.html",
            "HTML files (*.html)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if path:
            try:
                out = save_card_html(self._card_data.to_dict(), Path(path))
            except OSError as exc:
                export_failed(exc, WE.EXPORT_CARD, retry=self._export_html)
                return
            import webbrowser
            webbrowser.open(out.as_uri())

    def on_grade(self, grade: str, score: float = 0.0,
                 coverage: "tuple[int, int] | None" = None) -> None:
        """coverage = (checks measured, checks total) — G1: shown on the tile when the
        grade is "N/A" (too few checks), which renders as "—", never as a red "N"."""
        from ui.widgets.grade_coverage_box import grade_letter
        t = self._tiles.get("network_grade")
        if t:
            t.update_grade(grade, score, coverage=coverage)
            t.mark_scanned()
        letter = grade_letter(grade) if grade else "–"
        _grade_colours = {"A": _s.GREEN, "B": _s.GREEN, "C": _s.AMBER, "D": _s.RED, "F": _s.RED}
        pill_colour = _grade_colours.get(letter, _s.BORDER)
        _s.themed_ss(self._hero_grade, lambda pill_colour=pill_colour: f"QLabel {{ background:{_s.BG_CARD}; border:1px solid {pill_colour};"
            f" border-radius:4px; padding:4px 14px;"
            f" font-size:11px; color:{_s.TEXT_PRIMARY}; }}")
        self._hero_grade.setText(f"◈  Grade: {letter}")

    def on_trend_result(self, report) -> None:
        """Receive a TrendReport from the dashboard and push to TrendStatusTile."""
        t = self._tiles.get("trend_status")
        if t:
            t.on_trend_result(report)

    # ── Persistence ───────────────────────────────────────────────────────────

    def _load_order(self) -> List[str]:
        qs = QSettings("NetSentinel", "NetSentinel")
        # One-time migration: reset to current _DEFAULT_ORDER when layout version changes.
        try:
            stored_ver = int(qs.value("overview/layout_version", "1") or "1")
        except (ValueError, TypeError):
            stored_ver = 1
        if stored_ver < _LAYOUT_VER:
            qs.setValue("overview/layout_version", str(_LAYOUT_VER))
            qs.remove(_SETTINGS_KEY)
            qs.remove("overview/hidden_tiles")
            self._hidden = set()
            return list(_DEFAULT_ORDER)
        saved = qs.value(_SETTINGS_KEY, None)
        if saved:
            order = [s for s in str(saved).split(",") if s in _TILE_CLASSES]
            for tid in _DEFAULT_ORDER:
                if tid not in order and tid not in self._hidden:
                    order.append(tid)
            return order
        return [tid for tid in _DEFAULT_ORDER if tid not in self._hidden]

    def _save_order(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue(_SETTINGS_KEY, ",".join(self._tile_order))
        qs.setValue("overview/hidden_tiles", ",".join(sorted(self._hidden)))

    def _load_hidden(self) -> set:
        qs = QSettings("NetSentinel", "NetSentinel")
        saved = qs.value("overview/hidden_tiles", None)
        if saved:
            return {s for s in str(saved).split(",") if s in _TILE_CLASSES}
        return set()

    def _remove_tile(self, tile_id: str) -> None:
        if tile_id not in _TILE_CLASSES:
            return
        self._hidden.add(tile_id)
        if tile_id in self._tile_order:
            self._tile_order.remove(tile_id)
        self._save_order()
        self._reflow()
        self._refresh_add_strip()

    def _add_tile(self, tile_id: str) -> None:
        if tile_id not in _TILE_CLASSES:
            return
        self._hidden.discard(tile_id)
        if tile_id not in self._tile_order:
            self._tile_order.append(tile_id)
        self._save_order()
        self._reflow()
        self._refresh_add_strip()

    def _refresh_add_strip(self) -> None:
        # Clear tile buttons between label (index 0) and stretch (last item)
        while self._add_strip_layout.count() > 2:
            item = self._add_strip_layout.takeAt(1)
            w = item.widget()
            if w:
                w.deleteLater()

        if not self._hidden or not self._edit_mode:
            self._add_strip.hide()
            return

        for tile_id in _DEFAULT_ORDER:
            if tile_id not in self._hidden:
                continue
            cls = _TILE_CLASSES.get(tile_id)
            if cls is None:
                continue
            btn = QPushButton(f"＋  {cls.TILE_LABEL}")
            btn.setFixedHeight(24)
            _s.themed_ss(btn, "QPushButton {{ background:transparent; border:1px solid {ACCENT};"
                " color:{ACCENT}; border-radius:4px; font-size:10px; padding:0 8px; }}"
                "QPushButton:hover {{ background:{ACCENT}; color:{WHITE}; }}"
                "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}")
            btn.clicked.connect(lambda _checked, tid=tile_id: self._add_tile(tid))
            self._add_strip_layout.insertWidget(
                self._add_strip_layout.count() - 1, btn
            )

        self._add_strip.show()

    def _refresh_tile_ages(self) -> None:
        """OVERVIEW-5: refresh the data-age label on every scanned tile."""
        for tile in self._tiles.values():
            tile._update_ts_display()
        self.refresh_scan_status()

    def _refresh_store_tiles(self) -> None:
        try:
            self.objectName()   # raises RuntimeError if C++ object already deleted
        except RuntimeError:
            return
        for tid in ("tls_status", "event_feed", "recent_events"):
            t = self._tiles.get(tid)
            if t:
                t.refresh(self._store)
        self.refresh_scan_status()
        if self._store:
            try:
                devices = self._store.get_known_devices()
                if devices:
                    self.set_has_results(True)
            except Exception:
                pass  # non-fatal
