"""
Home Automation Hub page.

Layout
──────
  Top:    Page title + subtitle
  KPI row: Total / Online / Offline / Detected-today
  Filter bar: Room filter | Category filter | Search | + Add | Scan button
  Middle splitter:
    Left  (60%): Device table
    Right (40%): Detail panel (slides in on row select)
  Bottom: Pinned widget strip (horizontal scroll of live mini-tiles)
"""

from __future__ import annotations

import datetime
import time
from typing import Dict, List, Optional

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from modules.chart_fonts import install as _install_chart_fonts
_install_chart_fonts()   # non-Latin text drew as empty boxes (DejaVu Sans only)

from PyQt6.QtCore import Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from modules.device_admin import (
    record_ha_detected, update_device_ha_info, upsert_known_device,
)
from ui.dialog_utils import run_dialog
from ui import worker_error_catalogue as WE
from ui.error_display import show_worker_error
from ui.tabs_helpers import _make_scroll_area

# ── Category definitions ──────────────────────────────────────────────────────

_CATEGORIES = [
    ("home_automation", "Home Automation"),
    ("smart_hub",       "Smart Hub"),
    ("lighting",        "Lighting"),
    ("media_player",    "Media Player"),
    ("smart_tv",        "Smart TV"),
    ("smart_speaker",   "Smart Speaker"),
    ("smart_plug",      "Smart Plug"),
    ("thermostat",      "Thermostat"),
    ("security",        "Security"),
    ("camera",          "Camera"),
    ("unknown",         "Unknown"),
]

_CAT_DISPLAY = {k: v for k, v in _CATEGORIES}

_CAT_ICON = {
    "home_automation": "🏠",
    "smart_hub":       "🔗",
    "lighting":        "💡",
    "media_player":    "🔊",
    "smart_tv":        "📺",
    "smart_speaker":   "🔈",
    "smart_plug":      "🔌",
    "thermostat":      "🌡",
    "security":        "🔒",
    "camera":          "📷",
    "unknown":         "❓",
}

_STATUS_COLOR = {"UP": "GREEN", "DOWN": "RED", "DEGRADED": "AMBER", "UNKNOWN": "TEXT_MUTED"}


def _status_color(status: str) -> str:
    return getattr(_s, _STATUS_COLOR.get(status, "TEXT_MUTED"))


# ── Helpers ───────────────────────────────────────────────────────────────────

def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    _s.themed_ss(frame, "QFrame#card {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:0; }}")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    hdr = QFrame()
    hdr.setFixedHeight(32)
    _s.themed_ss(hdr, "background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER}; border-radius:0;")
    hl = QHBoxLayout(hdr)
    hl.setContentsMargins(12, 0, 10, 0)
    t = QLabel(title.upper())
    _s.themed_ss(t, "color:{TEXT_PRIMARY}; font-weight:bold; font-size:11px;"
        " letter-spacing:0.5px; background:transparent; border:none;")
    hl.addWidget(t)
    hl.addStretch()
    outer.addWidget(hdr)

    body = QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    outer.addLayout(body, 1)
    return frame, body


def _kpi_tile(label: str, color_name: str = "ACCENT") -> tuple[QFrame, QLabel]:
    """Return (tile_frame, value_label)."""
    tile = QFrame()
    _s.themed_ss(tile, lambda cn=color_name: (
        f"background:{_s.BG_CARD}; border:1px solid {_s.BORDER};"
        f" border-left:3px solid {getattr(_s, cn)}; border-radius:0;"
    ))
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(12, 8, 12, 8)
    lay.setSpacing(2)

    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "color:{TEXT_MUTED}; font-size:9px; font-weight:bold;"
        " letter-spacing:0.5px; border:none; background:transparent;")
    val = QLabel("—")
    _s.themed_ss(val, "color:{TEXT_PRIMARY}; font-size:22px; font-weight:bold;"
        " border:none; background:transparent;")
    lay.addWidget(lbl)
    lay.addWidget(val)
    return tile, val


# ── Device Edit Dialog ────────────────────────────────────────────────────────

class _DeviceEditDialog(QDialog):
    """Edit custom_name, room, category, notes for a device."""

    def __init__(self, device_data: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Device")
        self.setMinimumWidth(420)
        _s.themed_ss(self, "background:{BG_DARK}; color:{TEXT_PRIMARY};")
        form = QFormLayout(self)
        form.setSpacing(8)

        _inp = (
            "QLineEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:4px 8px;"
            " font-size:11px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}"
        )
        _cbo = (
            "QComboBox {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:3px 8px;"
            " font-size:11px; }}"
        )

        self._name  = QLineEdit(device_data.get("custom_name") or "")
        self._name.setPlaceholderText("e.g. Living Room Hub")
        _s.themed_ss(self._name, _inp)

        self._room  = QLineEdit(device_data.get("room") or "")
        self._room.setPlaceholderText("e.g. Living Room")
        _s.themed_ss(self._room, _inp)

        self._cat   = QComboBox()
        _s.themed_ss(self._cat, _cbo)
        for key, label in _CATEGORIES:
            self._cat.addItem(f"{_CAT_ICON.get(key, '')}  {label}", key)
        cur_cat = device_data.get("category", "unknown")
        for i in range(self._cat.count()):
            if self._cat.itemData(i) == cur_cat:
                self._cat.setCurrentIndex(i)
                break

        self._notes = QPlainTextEdit(device_data.get("notes") or "")
        self._notes.setMaximumHeight(80)
        _s.themed_ss(self._notes, "QPlainTextEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:4px;"
            " font-size:11px; }}")

        form.addRow("Friendly Name:", self._name)
        form.addRow("Room:",          self._room)
        form.addRow("Category:",      self._cat)
        form.addRow("Notes:",         self._notes)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def values(self) -> dict:
        return {
            "custom_name": self._name.text().strip() or None,
            "room":        self._room.text().strip() or None,
            "category":    self._cat.currentData(),
            "notes":       self._notes.toPlainText().strip() or None,
        }


# ── RTT mini-chart for detail panel ──────────────────────────────────────────

class _RttMiniChart(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._fig    = Figure(figsize=(3.5, 1.4), dpi=96, facecolor=_s.BG_CARD)
        self._ax     = self._fig.add_subplot(111)
        self._fig.set_layout_engine("tight", pad=0.5)  # applied once; avoids per-redraw accumulation
        self._canvas = FigureCanvas(self._fig)
        self._canvas.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        _s.themed_ss(self._canvas, "background:{BG_CARD}; border:none;")
        self._last_points: list = []   # remembered so a theme switch can redraw
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._canvas)
        self._draw_empty()

    def _draw_empty(self) -> None:
        ax = self._ax
        ax.cla()
        ax.set_facecolor(_s.CHART_PLOT_BG)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color(_s.CHART_SPINE)
        ax.spines["bottom"].set_color(_s.CHART_SPINE)
        ax.tick_params(colors=_s.TEXT_SECONDARY, labelsize=8)
        ax.set_xlabel("", fontsize=0)
        ax.set_ylabel("RTT ms", color=_s.TEXT_SECONDARY, fontsize=8)
        ax.text(0.5, 0.5, "No data", transform=ax.transAxes,
                ha="center", va="center", color=_s.TEXT_MUTED, fontsize=9)
        ax.grid(True, color=_s.CHART_GRID, linewidth=0.6)
        self._canvas.draw_idle()

    def plot(self, points: list) -> None:
        """points: list of RttPoint objects."""
        self._last_points = list(points) if points else []
        ax = self._ax
        ax.cla()
        ax.set_facecolor(_s.CHART_PLOT_BG)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color(_s.CHART_SPINE)
        ax.spines["bottom"].set_color(_s.CHART_SPINE)
        ax.tick_params(colors=_s.TEXT_SECONDARY, labelsize=8)
        ax.set_ylabel("RTT ms", color=_s.TEXT_SECONDARY, fontsize=8)
        ax.grid(True, color=_s.CHART_GRID, linewidth=0.6)

        if not points:
            self._draw_empty()
            return

        ts   = [p.ts for p in points]
        rtts = [p.rtt_ms if p.rtt_ms >= 0 else None for p in points]
        now  = time.time()
        x    = [(now - t) / 60 for t in ts]   # minutes ago: now is at the right edge
        y    = [r if r is not None else float("nan") for r in rtts]
        drops = [xi for xi, ri in zip(x, rtts) if ri is None]

        ax.plot(x, y, color=_s.ACCENT, linewidth=1.2)
        if drops:
            ax.scatter(drops, [0] * len(drops), color=_s.RED, marker="x", s=30)

        ax.invert_xaxis()
        ax.set_xlabel("Min ago", color=_s.TEXT_SECONDARY, fontsize=8)
        self._canvas.draw_idle()

    def refresh_theme(self) -> None:
        """Live theme switch: re-read the figure facecolor and redraw the last
        data (canvas background re-applies via the themed_ss registry)."""
        self._fig.set_facecolor(_s.BG_CARD)
        self.plot(self._last_points)


# ── Pinned widget mini-tile ───────────────────────────────────────────────────

class _PinnedTile(QFrame):
    """Small status tile for a pinned HA device."""

    unpin_requested = None  # connected per-instance

    def __init__(self, device: dict, parent=None):
        super().__init__(parent)
        self._mac = device.get("mac", "")
        self.setFixedSize(160, 80)
        _s.themed_ss(self, "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-left:3px solid {ACCENT}; border-radius:0; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(2)

        name = device.get("custom_name") or device.get("hostname") or device.get("mac", "?")
        self._name_lbl = QLabel(name[:22])
        _s.themed_ss(self._name_lbl, "font-size:11px; font-weight:bold; color:{TEXT_PRIMARY};"
            " border:none; background:transparent;")

        cat   = device.get("category", "unknown")
        icon  = _CAT_ICON.get(cat, "❓")
        room  = device.get("room") or ""
        self._sub_lbl = QLabel(f"{icon}  {room}" if room else icon)
        _s.themed_ss(self._sub_lbl, "font-size:10px; color:{TEXT_SECONDARY};"
            " border:none; background:transparent;")

        status = device.get("status", "UNKNOWN")
        self._status_lbl = QLabel(f"● {status}")
        _s.themed_ss(self._status_lbl, lambda st=status: (
            f"font-size:10px; font-weight:bold; color:{_status_color(st)};"
            f" border:none; background:transparent;"
        ))

        lay.addWidget(self._name_lbl)
        lay.addWidget(self._sub_lbl)
        lay.addWidget(self._status_lbl)

    def update_status(self, status: str) -> None:
        self._status_lbl.setText(f"● {status}")
        _s.themed_ss(self._status_lbl, lambda st=status: (
            f"font-size:10px; font-weight:bold; color:{_status_color(st)};"
            f" border:none; background:transparent;"
        ))

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        _s.themed_ss(menu, "QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; font-size:11px; }}"
            "QMenu::item:selected {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}")
        unpin = menu.addAction("Unpin from Overview")
        action = menu.exec(event.globalPos())
        if action == unpin and self.unpin_requested:
            self.unpin_requested(self._mac)


# ── Main page ─────────────────────────────────────────────────────────────────

class HomeAutomationPage(QWidget):
    """
    Home Automation Hub — discover, label, and monitor HA devices.
    """

    navigate_to    = pyqtSignal(str)
    scan_requested = pyqtSignal()  # emitted when user clicks Scan Network

    def __init__(self, store=None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._store = store
        self._devices: List[dict] = []        # cached rows for table display
        self._pinned_tiles: Dict[str, _PinnedTile] = {}
        self._ha_worker   = None
        self._mac_worker  = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(120_000)   # 2-min auto-refresh
        self._refresh_timer.timeout.connect(self._load_devices)

        self._setup_ui()
        self._load_devices()
        self._refresh_timer.start()

    def refresh_theme(self) -> None:
        """Live theme switch: forward to the embedded RTT mini-chart so its
        matplotlib figure adopts the new palette."""
        chart = getattr(self, "_rtt_chart", None)
        if chart is not None and hasattr(chart, "refresh_theme"):
            chart.refresh_theme()

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        # Scrolls rather than cutting its bottom off when the page is short (Tips open).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        outer.addWidget(_make_scroll_area(inner))
        root = QVBoxLayout(inner)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Page header
        title = QLabel("Home Automation Hub")
        _s.themed_ss(title, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
            " background:transparent; border:none;")
        sub = QLabel(
            "Discover, label and monitor smart home devices on your network"
        )
        _s.themed_ss(sub, "color:{TEXT_SECONDARY}; font-size:11px;"
            " background:transparent; border:none; padding:0 0 4px 0;")
        root.addWidget(title)
        root.addWidget(sub)

        # ── KPI row ───────────────────────────────────────────────────────────
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_total,    self._lbl_total    = _kpi_tile("Total Devices",    "ACCENT")
        self._kpi_online,   self._lbl_online   = _kpi_tile("Online Now",       "GREEN")
        self._kpi_offline,  self._lbl_offline  = _kpi_tile("Offline",          "RED")
        self._kpi_detected, self._lbl_detected = _kpi_tile("Auto-Detected",    "AMBER")
        for tile in (self._kpi_total, self._kpi_online,
                     self._kpi_offline, self._kpi_detected):
            kpi_row.addWidget(tile, 1)
        root.addLayout(kpi_row)

        # ── Filter / action row ───────────────────────────────────────────────
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        cbo_style = (
            "QComboBox {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:4px 8px;"
            " font-size:11px; min-height:26px; }}"
            "QComboBox::drop-down {{ border:none; }}"
        )
        inp_style = (
            "QLineEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:4px 8px;"
            " font-size:11px; }}"
            "QLineEdit:focus {{ border-color:{ACCENT}; }}"
        )

        self._room_filter = QComboBox()
        _s.themed_ss(self._room_filter, cbo_style)
        self._room_filter.setMinimumWidth(130)
        self._room_filter.addItem("All Rooms", None)
        self._room_filter.currentIndexChanged.connect(self._apply_filters)

        self._cat_filter  = QComboBox()
        _s.themed_ss(self._cat_filter, cbo_style)
        self._cat_filter.setMinimumWidth(150)
        self._cat_filter.addItem("All Categories", None)
        for key, label in _CATEGORIES[:-1]:   # exclude 'unknown'
            self._cat_filter.addItem(f"{_CAT_ICON.get(key, '')}  {label}", key)
        self._cat_filter.currentIndexChanged.connect(self._apply_filters)

        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search name, IP, MAC…")
        self._search_box.setClearButtonEnabled(True)
        _s.themed_ss(self._search_box, inp_style)
        self._search_box.textChanged.connect(self._apply_filters)

        btn_scan = QPushButton("⊕  Scan Network")
        btn_scan.setObjectName("btnScan")
        btn_scan.setFixedHeight(30)
        btn_scan.setToolTip(_s.safe_tooltip("Scan all known devices for HA protocol signatures"))
        btn_scan.clicked.connect(self._run_ha_scan)
        btn_scan.clicked.connect(lambda: self.scan_requested.emit())

        btn_add = QPushButton("＋  Add Device")
        btn_add.setObjectName("btnNetRefresh")
        btn_add.setFixedHeight(30)
        btn_add.setToolTip(_s.safe_tooltip("Pre-register a device by MAC address"))
        btn_add.clicked.connect(self._add_device_dialog)

        filter_row.addWidget(QLabel("Room:"))
        filter_row.addWidget(self._room_filter)
        filter_row.addWidget(QLabel("Category:"))
        filter_row.addWidget(self._cat_filter)
        filter_row.addWidget(self._search_box, 1)
        filter_row.addWidget(btn_scan)
        filter_row.addWidget(btn_add)
        root.addLayout(filter_row)

        # ── Status label ──────────────────────────────────────────────────────
        self._status_lbl = QLabel("")
        _s.themed_ss(self._status_lbl, "color:{TEXT_SECONDARY}; font-size:11px;"
            " background:transparent; border:none;")
        self._status_lbl.setWordWrap(True)  # an explained database error is ~220 characters (S6b)
        root.addWidget(self._status_lbl)

        # ── Main splitter: device table | detail panel ────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        _s.themed_ss(splitter, "QSplitter::handle {{ background:{BORDER}; width:1px; }}")

        # Device table
        tbl_card, tbl_body = _card("Devices")
        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Status", "Name", "Room", "Category", "IP", "MAC / Vendor", "Last Seen",
        ])
        self._tbl.horizontalHeader().setStretchLastSection(True)
        self._tbl.setAlternatingRowColors(True)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.setShowGrid(True)
        self._tbl.verticalHeader().setDefaultSectionSize(24)
        # The name has a width of its own: as the stretching column it got what the others left
        # over beside the detail panel, which was nothing ("…").
        self._tbl.setColumnWidth(0, 85)
        self._tbl.setColumnWidth(1, 170)
        self._tbl.setColumnWidth(2, 90)
        self._tbl.setColumnWidth(3, 145)
        self._tbl.setColumnWidth(4, 110)
        self._tbl.setColumnWidth(5, 160)
        self._tbl.setColumnWidth(6, 120)
        _s.themed_ss(self._tbl, "QTableWidget {{ border:none; font-size:11px; color:{TEXT_PRIMARY}; }}"
            "QHeaderView::section {{"
            "  background:{TH_BG}; color:{TH_TEXT}; font-size:11px;"
            "  font-weight:bold; padding:4px 5px; border:none;"
            "  border-right:1px solid {TH_BORDER};"
            "}}"
            "QTableWidget::item:selected {{ background:{TABLE_SEL}; color:{TEXT_PRIMARY}; }}"
            "QTableWidget::item:alternate {{ background:{BG_ALT_ROW}; }}"
            "QTableWidget::item {{ border-bottom:1px solid {TABLE_ROW_BORDER}; }}")
        self._tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tbl.customContextMenuRequested.connect(self._context_menu)
        self._tbl.selectionModel().currentRowChanged.connect(
            lambda cur, _prev: self._on_row_selected(cur.row())
        )
        # Stacked: page 0 = empty state, page 1 = table
        self._tbl_stack = QStackedWidget()

        _empty_ha = QWidget()
        _elay = QVBoxLayout(_empty_ha)
        _elay.setSpacing(10)
        _elay.setContentsMargins(40, 8, 40, 8)
        _elay.addStretch()              # not setAlignment(): it cuts a text that wraps (RULE-UI2)
        _empty_ha_desc = QLabel(
            "No Home Automation devices found yet.\n\n"
            "Run a full network scan first. Then press Scan Network here:\n"
            "it asks each device found whether it is a smart-home device.\n\n"
            "For live state and events, connect an MQTT broker\n"
            "in the MQTT / Home Assistant settings."
        )
        _empty_ha_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _empty_ha_desc.setWordWrap(True)
        _s.themed_ss(_empty_ha_desc, "color:{TEXT_SECONDARY}; font-size:11px; background:transparent; border:none;")
        _btn_mqtt = QPushButton("Configure MQTT / Home Assistant →")
        _btn_mqtt.setFlat(True)
        _btn_mqtt.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(_btn_mqtt, "QPushButton{{color:{ACCENT};font-size:11px;background:transparent;"
            "border:none;padding:4px 0;}}"
            "QPushButton:hover{{color:{ACCENT_DARK};}}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ACCENT}; }}")
        _btn_mqtt.clicked.connect(
            lambda: self.navigate_to.emit("MQTT / Home Assistant")
        )
        _elay.addWidget(_empty_ha_desc)
        _elay.addWidget(_btn_mqtt, alignment=Qt.AlignmentFlag.AlignCenter)
        _elay.addStretch()
        self._tbl_stack.addWidget(_empty_ha)
        self._tbl_stack.addWidget(self._tbl)

        tbl_body.addWidget(self._tbl_stack)
        splitter.addWidget(tbl_card)

        # Detail panel
        self._detail_panel = self._build_detail_panel()
        splitter.addWidget(self._detail_panel)
        splitter.setSizes([620, 340])

        root.addWidget(splitter, 3)

        # ── Pinned widget strip ───────────────────────────────────────────────
        pin_card, pin_body = _card("Pinned Devices (Overview Widgets)")
        pin_body.setContentsMargins(8, 8, 8, 8)

        self._pin_scroll = QScrollArea()
        self._pin_scroll.setWidgetResizable(True)
        self._pin_scroll.setFixedHeight(96)
        self._pin_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._pin_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        _s.themed_ss(self._pin_scroll, "QScrollArea {{ border:none; background:{BG_DARK}; }}")

        self._pin_container = QWidget()
        _s.themed_ss(self._pin_container, "background:{BG_DARK};")
        self._pin_layout = QHBoxLayout(self._pin_container)
        self._pin_layout.setContentsMargins(0, 4, 0, 4)
        self._pin_layout.setSpacing(8)
        self._pin_layout.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self._pin_empty_lbl = QLabel(
            "No pinned devices yet — right-click a device → Pin to Overview"
        )
        _s.themed_ss(self._pin_empty_lbl, "color:{TEXT_MUTED}; font-size:11px; background:transparent; border:none;")
        self._pin_layout.addWidget(self._pin_empty_lbl)

        self._pin_scroll.setWidget(self._pin_container)
        pin_body.addWidget(self._pin_scroll)
        root.addWidget(pin_card)

    def _build_detail_panel(self) -> QWidget:
        panel = QFrame()
        _s.themed_ss(panel, "QFrame {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-left:3px solid {BORDER}; }}")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        self._det_name = QLabel("Select a device")
        _s.themed_ss(self._det_name, "font-size:14px; font-weight:bold; color:{TEXT_PRIMARY};"
            " border:none; background:transparent;")
        self._det_name.setWordWrap(True)

        self._det_status = QLabel("")
        _s.themed_ss(self._det_status, "font-size:11px; color:{TEXT_SECONDARY}; border:none; background:transparent;")

        self._det_meta = QLabel("")
        _s.themed_ss(self._det_meta, "font-size:11px; color:{TEXT_PRIMARY}; border:none; background:transparent;")
        self._det_meta.setWordWrap(True)

        self._rtt_chart = _RttMiniChart()

        btn_row = QHBoxLayout()
        self._btn_edit = QPushButton("✏  Edit")
        self._btn_edit.setObjectName("btnNetRefresh")
        self._btn_edit.setFixedHeight(26)
        self._btn_edit.clicked.connect(self._edit_selected)

        self._btn_pin = QPushButton("Pin to Overview")
        self._btn_pin.setObjectName("btnNetRefresh")
        self._btn_pin.setFixedHeight(26)
        self._btn_pin.clicked.connect(self._pin_selected)

        self._btn_lookup = QPushButton("⊕  Look up MAC")
        self._btn_lookup.setObjectName("btnNetRefresh")
        self._btn_lookup.setFixedHeight(26)
        self._btn_lookup.setToolTip(_s.safe_tooltip("Look up vendor for this MAC address online"))
        self._btn_lookup.clicked.connect(self._lookup_mac)

        btn_row.addWidget(self._btn_edit)
        btn_row.addWidget(self._btn_pin)
        btn_row.addWidget(self._btn_lookup)
        btn_row.addStretch()

        lay.addWidget(self._det_name)
        lay.addWidget(self._det_status)
        lay.addWidget(self._det_meta)
        lay.addWidget(self._rtt_chart)
        lay.addLayout(btn_row)
        lay.addStretch()

        return panel

    # ── Device loading ────────────────────────────────────────────────────────

    def _load_devices(self) -> None:
        """Load all HA-categorised devices from MetricStore."""
        if not self._store:
            self._set_status("No database — run a scan to populate devices")
            return
        try:
            devices = self._store.query_ha_devices()
            self._devices = [self._kd_to_dict(d) for d in devices]
        except Exception as exc:
            show_worker_error(self._status_lbl, exc, WE.HA_LOAD)
            self._devices = []

        self._rebuild_filters()
        self._populate_table(self._devices)
        self._update_kpis()
        self._rebuild_pins()

    def _kd_to_dict(self, kd) -> dict:
        """Convert KnownDevice to a plain dict for table/UI use."""
        return {
            "mac":         kd.mac,
            "ip":          kd.ip or "",
            "hostname":    kd.hostname or "",
            "vendor":      kd.vendor or "",
            "device_type": kd.device_type or "",
            "custom_name": kd.custom_name or "",
            "room":        kd.room or "",
            "category":    kd.category,
            "notes":       kd.notes or "",
            "is_pinned":   kd.is_pinned,
            "first_seen":  kd.first_seen,
            "last_seen":   kd.last_seen,
            "status":      "UNKNOWN",   # refreshed separately
        }

    def _rebuild_filters(self) -> None:
        """Repopulate room combo box from current device list."""
        rooms = sorted({d["room"] for d in self._devices if d["room"]})
        cur_room = self._room_filter.currentData()
        self._room_filter.blockSignals(True)
        self._room_filter.clear()
        self._room_filter.addItem("All Rooms", None)
        for r in rooms:
            self._room_filter.addItem(r, r)
        # Restore selection
        for i in range(self._room_filter.count()):
            if self._room_filter.itemData(i) == cur_room:
                self._room_filter.setCurrentIndex(i)
                break
        self._room_filter.blockSignals(False)

    def _populate_table(self, devices: List[dict]) -> None:
        self._tbl_stack.setCurrentIndex(0 if not devices else 1)
        self._tbl.setRowCount(0)
        for d in devices:
            row = self._tbl.rowCount()
            self._tbl.insertRow(row)

            status = d.get("status", "UNKNOWN")
            status_item = QTableWidgetItem(f"●  {status}")
            status_item.setForeground(QColor(_status_color(status)))

            name = d.get("custom_name") or d.get("hostname") or d.get("mac", "?")
            cat  = d.get("category", "unknown")
            icon = _CAT_ICON.get(cat, "❓")
            last = ""
            if d.get("last_seen"):
                try:
                    last = datetime.datetime.fromtimestamp(
                        d["last_seen"]
                    ).strftime("%Y-%m-%d %H:%M")
                except Exception:
                    pass  # non-fatal

            vendor_str = d.get("vendor") or d.get("device_type") or ""
            mac_str    = d.get("mac", "")
            mac_vendor = f"{mac_str}" + (f"  {vendor_str}" if vendor_str else "")

            cells = [
                status_item,
                QTableWidgetItem(("📌 " if d.get("is_pinned") else "") + name),
                QTableWidgetItem(d.get("room", "")),
                QTableWidgetItem(f"{icon}  {_CAT_DISPLAY.get(cat, cat)}"),
                QTableWidgetItem(d.get("ip", "")),
                QTableWidgetItem(mac_vendor),
                QTableWidgetItem(last),
            ]
            cells[0] = status_item
            for col in range(1, len(cells)):
                self._tbl.setItem(row, col, cells[col])
            self._tbl.setItem(row, 0, status_item)

            # Store MAC in row data for lookup
            self._tbl.item(row, 0).setData(Qt.ItemDataRole.UserRole, d.get("mac", ""))

    def _update_kpis(self) -> None:
        total   = len(self._devices)
        online  = sum(1 for d in self._devices if d.get("status") == "UP")
        offline = sum(1 for d in self._devices if d.get("status") == "DOWN")
        self._lbl_total.setText(str(total))
        self._lbl_online.setText(str(online))
        self._lbl_offline.setText(str(offline))
        # Detected = devices with a non-manual category
        detected = sum(
            1 for d in self._devices if d.get("category", "unknown") != "unknown"
        )
        self._lbl_detected.setText(str(detected))

    # ── Filtering ─────────────────────────────────────────────────────────────

    @pyqtSlot()
    def _apply_filters(self) -> None:
        room_filter = self._room_filter.currentData()
        cat_filter  = self._cat_filter.currentData()
        text        = self._search_box.text().strip().lower()

        for row in range(self._tbl.rowCount()):
            d = self._devices[row] if row < len(self._devices) else {}
            hide = False
            if room_filter and d.get("room") != room_filter:
                hide = True
            if cat_filter and d.get("category") != cat_filter:
                hide = True
            if text:
                searchable = " ".join([
                    d.get("custom_name", ""), d.get("hostname", ""),
                    d.get("ip", ""), d.get("mac", ""), d.get("vendor", ""),
                    d.get("room", ""),
                ]).lower()
                if text not in searchable:
                    hide = True
            self._tbl.setRowHidden(row, hide)

    # ── Detail panel ──────────────────────────────────────────────────────────

    @pyqtSlot(int)
    def _on_row_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._devices):
            return
        d = self._devices[row]
        name = d.get("custom_name") or d.get("hostname") or d.get("mac", "?")
        self._det_name.setText(name)

        status = d.get("status", "UNKNOWN")
        self._det_status.setText(f"● {status}")
        _s.themed_ss(self._det_status, lambda st=status: (
            f"font-size:12px; font-weight:bold; color:{_status_color(st)};"
            f" border:none; background:transparent;"
        ))

        meta_parts = []
        if d.get("ip"):       meta_parts.append(f"IP: {d['ip']}")
        if d.get("mac"):      meta_parts.append(f"MAC: {d['mac']}")
        if d.get("vendor"):   meta_parts.append(f"Vendor: {d['vendor']}")
        if d.get("room"):     meta_parts.append(f"Room: {d['room']}")
        if d.get("notes"):    meta_parts.append(f"Notes: {d['notes']}")
        self._det_meta.setText("\n".join(meta_parts))

        # Load RTT history
        if self._store and d.get("ip"):
            try:
                pts = self._store.query_rtt_history(d["ip"], hours=24)
                self._rtt_chart.plot(pts)
            except Exception:
                self._rtt_chart._draw_empty()

    # ── Actions ───────────────────────────────────────────────────────────────

    @pyqtSlot()
    def _edit_selected(self) -> None:
        row = self._tbl.currentRow()
        if row < 0 or row >= len(self._devices):
            return
        self._open_edit_dialog(self._devices[row])

    def _open_edit_dialog(self, device: dict) -> None:
        dlg = _DeviceEditDialog(device, parent=self)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        mac = device.get("mac", "")
        if self._store and mac:
            try:
                update_device_ha_info(self._store, mac=mac, **vals)
            except Exception as exc:
                show_worker_error(self._status_lbl, exc, WE.HA_SAVE)
                return
        # Update local cache
        device.update(vals)
        self._rebuild_filters()
        self._populate_table(self._devices)
        self._update_kpis()
        self._rebuild_pins()

    @pyqtSlot()
    def _pin_selected(self) -> None:
        row = self._tbl.currentRow()
        if row < 0 or row >= len(self._devices):
            return
        d = self._devices[row]
        mac = d.get("mac", "")
        new_pinned = not d.get("is_pinned", False)
        if self._store and mac:
            try:
                update_device_ha_info(self._store, mac=mac, is_pinned=new_pinned)
            except Exception:
                pass  # non-fatal
        d["is_pinned"] = new_pinned
        self._populate_table(self._devices)
        self._rebuild_pins()
        self._btn_pin.setText("Unpin" if new_pinned else "Pin to Overview")

    @pyqtSlot()
    def _lookup_mac(self) -> None:
        row = self._tbl.currentRow()
        if row < 0 or row >= len(self._devices):
            return
        mac = self._devices[row].get("mac", "")
        if not mac:
            return
        self._set_status(f"Looking up {mac} online…")
        from workers.ha_worker import MacLookupWorker
        self._mac_worker = MacLookupWorker(mac, parent=self)
        self._mac_worker.result_ready.connect(self._on_mac_lookup_done)
        self._mac_worker.error.connect(lambda e: show_worker_error(self._status_lbl, e, WE.MAC_LOOKUP))
        self._mac_worker.start()

    @pyqtSlot(str, str)
    def _on_mac_lookup_done(self, mac: str, vendor: str) -> None:
        if vendor:
            self._set_status(f"✓  {mac} → {vendor}")
            # Persist vendor to DB
            if self._store:
                try:
                    upsert_known_device(self._store, mac=mac, vendor=vendor)
                except Exception:
                    pass  # non-fatal
            # Update local cache
            for d in self._devices:
                if d.get("mac") == mac:
                    d["vendor"] = vendor
                    break
            self._populate_table(self._devices)
        else:
            self._set_status(f"⚠  No vendor found for {mac}")

    @pyqtSlot()
    def _run_ha_scan(self) -> None:
        from workers.ha_worker import HaScanWorker

        if self._ha_worker and self._ha_worker.isRunning():
            return

        # Every known device plus the ones listed here. Scanning only the listed ones
        # meant that after the first match no new device could ever be found.
        hosts = [{"ip": d["ip"], "mac": d["mac"]}
                 for d in self._devices if d.get("ip")]
        if self._store:
            try:
                all_dev = self._store.get_known_devices()
                listed = {h["mac"] for h in hosts}
                hosts += [
                    {"ip": kd.ip, "mac": kd.mac}
                    for kd in all_dev.values() if kd.ip and kd.mac not in listed
                ]
            except Exception:
                pass  # non-fatal

        if not hosts:
            self._set_status("No known devices to scan — run a device scan first")
            return

        self._set_status(f"Scanning {len(hosts)} hosts for HA signatures…")
        self._ha_worker = HaScanWorker(hosts, parent=self)
        self._ha_worker.status.connect(self._set_status)
        self._ha_worker.results_ready.connect(self._on_ha_scan_done)
        self._ha_worker.error.connect(lambda e: show_worker_error(self._status_lbl, e, WE.HA_SCAN))
        self._ha_worker.start()

    @pyqtSlot(list)
    def _on_ha_scan_done(self, matches: list) -> None:
        from modules.ha_detector import ha_category

        count = len(matches)
        self._set_status(f"✓  HA scan complete — {count} signature(s) found")

        named: set = set()   # a device keeps its first (strongest) name in this scan
        for match in matches:
            # Record in DB
            if self._store:
                try:
                    record_ha_detected(
                        self._store,
                        ip=match.ip, mac=match.mac,
                        ha_type=match.ha_type,
                        confidence=match.confidence,
                        detail=match.detail,
                    )
                    # Auto-categorise + upsert the device
                    # An unconfirmed open port is a hint: it is recorded, but it does not
                    # rename the device. Neither does a second service on the same box
                    # (a Home Assistant server also runs MQTT).
                    if match.mac and match.confidence != "low" and match.mac not in named:
                        named.add(match.mac)
                        upsert_known_device(
                            self._store,
                            mac=match.mac, ip=match.ip,
                            device_type=match.label,
                            # last_seen moves only for a device that answered
                            ts=int(time.time()) if match.answered else None,
                        )
                        update_device_ha_info(
                            self._store,
                            mac=match.mac,
                            category=ha_category(match.ha_type),
                        )
                except Exception:
                    pass  # non-fatal

        self._load_devices()

    def _add_device_dialog(self) -> None:
        """Pre-register a device by MAC address (not yet on network)."""
        import re
        dlg = QDialog(self)
        dlg.setWindowTitle("Add Device Manually")
        dlg.setMinimumWidth(380)
        _s.themed_ss(dlg, "background:{BG_DARK}; color:{TEXT_PRIMARY};")
        form = QFormLayout(dlg)
        form.setSpacing(8)

        _inp = (
            "QLineEdit {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:4px 8px;"
            " font-size:11px; }}"
        )
        mac_edit  = QLineEdit(); mac_edit.setPlaceholderText("aa:bb:cc:dd:ee:ff")
        _s.themed_ss(mac_edit, _inp)
        name_edit = QLineEdit(); name_edit.setPlaceholderText("Friendly name")
        _s.themed_ss(name_edit, _inp)
        room_edit = QLineEdit(); room_edit.setPlaceholderText("e.g. Kitchen")
        _s.themed_ss(room_edit, _inp)
        cat_cbo   = QComboBox()
        _s.themed_ss(cat_cbo, "QComboBox {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; border-radius:3px; padding:3px 8px;"
            " font-size:11px; }}")
        for key, label in _CATEGORIES:
            cat_cbo.addItem(f"{_CAT_ICON.get(key, '')}  {label}", key)

        form.addRow("MAC Address:", mac_edit)
        form.addRow("Name:",        name_edit)
        form.addRow("Room:",        room_edit)
        form.addRow("Category:",    cat_cbo)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return

        mac = mac_edit.text().strip()
        if not re.fullmatch(
            r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", mac
        ):
            self._set_status("⚠  Invalid MAC address format")
            return

        if self._store:
            try:
                upsert_known_device(self._store, mac=mac.lower())
                update_device_ha_info(
                    self._store,
                    mac=mac.lower(),
                    custom_name=name_edit.text().strip() or None,
                    room=room_edit.text().strip() or None,
                    category=cat_cbo.currentData(),
                )
            except Exception as exc:
                show_worker_error(self._status_lbl, exc, WE.HA_ADD)
                return

        self._set_status(f"✓  Device {mac} added")
        self._load_devices()

    # ── Context menu ──────────────────────────────────────────────────────────

    def _context_menu(self, pos) -> None:
        row = self._tbl.rowAt(pos.y())
        if row < 0 or row >= len(self._devices):
            return
        d = self._devices[row]

        menu = QMenu(self)
        _s.themed_ss(menu, "QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY};"
            " border:1px solid {BORDER}; font-size:11px; padding:4px; }}"
            "QMenu::item {{ padding:5px 20px; }}"
            "QMenu::item:selected {{ background:{BG_HOVER}; color:{TEXT_PRIMARY}; }}")
        act_edit   = menu.addAction("✏  Edit Device…")
        pin_label  = "📌  Unpin from Overview" if d.get("is_pinned") else "📌  Pin to Overview"
        act_pin    = menu.addAction(pin_label)
        menu.addSeparator()
        act_lookup = menu.addAction("🌐  Look Up MAC Online")
        act_copy_ip  = menu.addAction("Copy IP")
        act_copy_mac = menu.addAction("Copy MAC")

        action = menu.exec(self._tbl.viewport().mapToGlobal(pos))
        if action == act_edit:
            self._open_edit_dialog(d)
        elif action == act_pin:
            self._tbl.setCurrentRow(row)
            self._pin_selected()
        elif action == act_lookup:
            self._tbl.setCurrentRow(row)
            self._lookup_mac()
        elif action == act_copy_ip:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(d.get("ip", ""))
        elif action == act_copy_mac:
            from PyQt6.QtWidgets import QApplication
            QApplication.clipboard().setText(d.get("mac", ""))

    # ── Pinned widget strip ───────────────────────────────────────────────────

    def _rebuild_pins(self) -> None:
        pinned = [d for d in self._devices if d.get("is_pinned")]

        # Remove existing tiles no longer pinned
        for mac in list(self._pinned_tiles):
            if not any(d.get("mac") == mac for d in pinned):
                tile = self._pinned_tiles.pop(mac)
                self._pin_layout.removeWidget(tile)
                tile.deleteLater()

        # Add new tiles
        for d in pinned:
            mac = d.get("mac", "")
            if mac not in self._pinned_tiles:
                tile = _PinnedTile(d, parent=self._pin_container)
                tile.unpin_requested = self._unpin_device
                self._pinned_tiles[mac] = tile
                self._pin_layout.addWidget(tile)
            else:
                self._pinned_tiles[mac].update_status(d.get("status", "UNKNOWN"))

        self._pin_empty_lbl.setVisible(len(pinned) == 0)

    def _unpin_device(self, mac: str) -> None:
        if self._store and mac:
            try:
                update_device_ha_info(self._store, mac=mac, is_pinned=False)
            except Exception:
                pass  # non-fatal
        for d in self._devices:
            if d.get("mac") == mac:
                d["is_pinned"] = False
        self._populate_table(self._devices)
        self._rebuild_pins()

    # ── Public: called by availability worker when a cycle completes ──────────

    def on_availability_update(self, states: dict) -> None:
        """
        states: {ip: "UP" | "DOWN" | "DEGRADED"}
        Called from the dashboard when the availability monitor fires.
        """
        ip_to_status = {ip: s for ip, s in states.items()}
        for d in self._devices:
            d["status"] = ip_to_status.get(d.get("ip", ""), "UNKNOWN")
        self._populate_table(self._devices)
        self._update_kpis()
        self._rebuild_pins()

    # ── Status helper ─────────────────────────────────────────────────────────

    def _set_status(self, text: str) -> None:
        self._status_lbl.setText(text)
