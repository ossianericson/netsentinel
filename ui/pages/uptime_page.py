"""
UptimePage — per-device uptime / SLA percentage view (T2#13).

Shows uptime % per monitored IP for the last 24h / 7d / 30d.
KPI tiles: fleet average, worst device, best device, total monitored.
Auto-refreshes every 5 minutes or when the availability worker emits
cycle_done.
"""

from __future__ import annotations

import time
from datetime import datetime
from typing import Optional

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.expanding_table import ExpandingTable, SortKeyItem, host_sort_key
from ui.widgets.context_menu import install_copy_menu
from ui.widgets.empty_state_card import EmptyStateCard

from modules.metric_store import MetricStore
from modules.network_log_writer import format_uptime
from modules.uptime_summary import (
    DAY, MONTH, WEEK, average_uptime, devices_checked, history_missing, row_name, sleeps, uptime_over,
)
from ui.styles import (
    STATUS_ICON_CRIT, STATUS_ICON_OK, STATUS_ICON_UNKNOWN,
    STATUS_ICON_WARN,
)
from ui import styles as _s

# Uptime % thresholds for colouring
_CRIT  = 95.0   # < 95% → red
_WARN  = 99.0   # < 99% → amber
# ≥ 99% → green

_SLEEPS     = "SLEEPS"
_SLEEPS_TIP = "Phones, tablets and watches do not answer while they sleep. That is no fault."


def _uptime_color(pct: float) -> str:
    if pct < _CRIT:
        return _s.RED
    if pct < _WARN:
        return _s.AMBER
    return _s.GREEN


class UptimePage(QWidget):
    """Displays per-device uptime percentages for 24h / 7d / 30d windows."""

    scan_requested = pyqtSignal()

    _WINDOWS = [
        ("24h",  24.0),
        ("7d",   168.0),
        ("30d",  720.0),
    ]

    def __init__(self, store: Optional[MetricStore] = None, parent=None):
        super().__init__(parent)
        self._store = store
        self._rows: list = []
        self._coverage_h: Optional[float] = None
        self._coverage_at: Optional[float] = None
        self._setup_ui()
        self._refresh()
        # Auto-refresh every 5 min — deliberately NOT started here (RULE-WIN18).
        # The lazy page-builder constructs this page shortly after startup
        # whether or not the user ever opens it, so a timer started at
        # construction rebuilds the whole table for the entire session on a page
        # nobody has looked at. showEvent() starts it; hideEvent() stops it.
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(300_000)
        self._refresh_timer.timeout.connect(self._refresh)

    # ── UI construction ───────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        title = QLabel("Uptime & SLA")
        _s.themed_ss(title, "font-size: 18px; font-weight: bold; color: {TEXT_PRIMARY};")
        layout.addWidget(title)
        subtitle = QLabel(
            "Per-device availability percentages derived from background monitoring samples."
        )
        _s.themed_ss(subtitle, "font-size: 11px; color: {TEXT_SECONDARY};")
        layout.addWidget(subtitle)

        self._content_stack = QStackedWidget()

        # ── Page 0: empty state ───────────────────────────────────────────────
        empty = EmptyStateCard(
            icon="▲",
            title="No uptime history yet",
            what_it_shows=(
                "Uptime percentage for every device on your network over the last 24 hours, "
                "7 days, and 30 days — updated automatically by the background availability monitor. "
                "History starts building as soon as monitoring is on."
            ),
            why_it_matters=(
                "99.9% uptime still means about 9 hours of downtime "
                "per year — catch intermittent devices before they become critical failures."
            ),
            btn_label="Start Monitoring",
        )
        empty.clicked.connect(self.scan_requested)
        self._content_stack.addWidget(empty)

        # ── Page 1: content ───────────────────────────────────────────────────
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        self._kpi_devices = self._make_kpi("DEVICES MONITORED", "—", "ACCENT")
        self._kpi_fleet   = self._make_kpi("FLEET AVG (24H)",   "—", "GREEN")
        self._kpi_best    = self._make_kpi("BEST DEVICE (24H)", "—", "GREEN")
        self._kpi_worst   = self._make_kpi("WORST DEVICE",      "—", "AMBER")
        for w in (self._kpi_devices, self._kpi_fleet, self._kpi_best, self._kpi_worst):
            kpi_row.addWidget(w)
        kpi_row.addStretch()
        cl.addLayout(kpi_row)

        card = QFrame()
        _s.themed_ss(card, "QFrame {{ background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: {CARD_RADIUS}; }}")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        title_bar = QFrame()
        title_bar.setFixedHeight(32)
        _s.themed_ss(title_bar, "background: {BG_CARD}; border-bottom: 1px solid {CARD_HDR_BORDER};")
        tb_layout = QHBoxLayout(title_bar)
        tb_layout.setContentsMargins(10, 0, 10, 0)
        lbl = QLabel("Device Uptime Summary")
        _s.themed_ss(lbl, "font-size: 13px; font-weight: bold; color: {TEXT_PRIMARY};")
        tb_layout.addWidget(lbl)
        tb_layout.addStretch()
        hint = QLabel("Green ≥99% · Amber ≥95% · Red <95%")
        _s.themed_ss(hint, "font-size: 11px; color: {TEXT_SECONDARY};")
        tb_layout.addWidget(hint)
        self._last_refresh_lbl = QLabel("")
        _s.themed_ss(self._last_refresh_lbl, "font-size: 10px; color: {TEXT_MUTED}; padding-left: 12px;")
        tb_layout.addWidget(self._last_refresh_lbl)
        card_layout.addWidget(title_bar)

        self._table = ExpandingTable(
            0, 6,
            detail_builder=lambda r: self._build_uptime_detail(r),
            detail_height=100,
        )
        self._table.setHorizontalHeaderLabels(
            ["IP ADDRESS", "HOSTNAME", "UPTIME 24H", "UPTIME 7D", "UPTIME 30D", "STATUS"]
        )
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        # Status is a QLabel per cell, which ResizeToContents measures without the cell padding
        # (4px 5px below) and only on the rows in view: sized in _populate() instead.
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(ExpandingTable.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(ExpandingTable.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(True)
        self._table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        _s.themed_ss(self._table, """
            QTableWidget {{
                border: none; gridline-color: {TABLE_ROW_BORDER};
                font-size: 11px; color: {TEXT_PRIMARY};
                alternate-background-color: {BG_ALT_ROW};
            }}
            QHeaderView::section {{
                background-color: {TH_BG}; color: {TH_TEXT};
                font-size: 11px; font-weight: bold;
                padding: 4px 5px; border: none;
            }}
            QTableWidget::item {{ padding: 4px 5px; }}
            QTableWidget::item:hover {{ background: {BG_HOVER}; }}
            QTableWidget::item:selected {{
                background: {TABLE_SEL}; color: {TEXT_PRIMARY};
            }}
            """)
        self._table.setShowGrid(True)
        self._table.setWordWrap(False)
        self._table.verticalHeader().setDefaultSectionSize(24)

        def _upt_copy_host():
            r = self._table.currentRow()
            if r >= 0:
                it = self._table.item(r, 1) or self._table.item(r, 0)
                if it:
                    from PyQt6.QtWidgets import QApplication as _QApp
                    _QApp.clipboard().setText(it.text())

        def _upt_export_row():
            r = self._table.currentRow()
            if r < 0:
                return
            headers = [self._table.horizontalHeaderItem(c).text()
                       for c in range(self._table.columnCount())]
            values  = [(self._table.item(r, c).text() if self._table.item(r, c) else "")
                       for c in range(self._table.columnCount())]
            from PyQt6.QtWidgets import QApplication as _QApp
            _QApp.clipboard().setText(",".join(headers) + "\n" + ",".join(values))

        def _upt_how_to_fix():
            r = self._table.currentRow()
            if r < 0:
                return
            ip_it = self._table.item(r, 0)
            ip = ip_it.text() if ip_it else ""
            row_data = next((x for x in self._rows if x.get("ip") == ip), None)
            if not row_data:
                return
            pct_24 = row_data.get("24.0")
            hostname = row_data.get("hostname") or ip
            if pct_24 is None:
                msg = (
                    f"<b>{hostname}</b> — no uptime data collected yet.<br><br>"
                    "The background availability monitor hasn't captured samples for this device. "
                    "Make sure monitoring is running (Start Core Monitors on the Overview page)."
                )
            elif pct_24 >= _WARN:
                msg = f"<b>{hostname}</b> shows {format_uptime(pct_24)} uptime — looks healthy, no action required."
            else:
                msg = (
                    f"<b>{hostname}</b> shows {format_uptime(pct_24)} uptime over the last 24 hours.<br><br>"
                    "<b>Steps to investigate:</b><br>"
                    "1. Open <b>Availability History</b> to see the exact outage timestamps.<br>"
                    "2. Check whether this device legitimately powers off (laptop, phone, IoT).<br>"
                    "3. For always-on infrastructure: check cabling, switch port, and power supply.<br>"
                    "4. Review <b>Inventory Changes</b> for JOIN / LEFT events around the same time.<br>"
                    "5. Add the device to <b>Service Heartbeat</b> for port-level monitoring."
                )
            QMessageBox.information(self, "How to Fix", msg)

        def _upt_show_timeline():
            from PyQt6.QtWidgets import QApplication as _QA
            from ui.nav.labels import NavLabel as _L
            win = _QA.instance().activeWindow()
            if hasattr(win, "_nav_rail_go_to"):
                win._nav_rail_go_to(_L.NETWORK_TIMELINE)

        install_copy_menu(self._table, [
            ("separator",       None),
            ("Copy host",       _upt_copy_host),
            ("separator",       None),
            ("Export row",      _upt_export_row),
            ("separator",       None),
            ("Show in Timeline", _upt_show_timeline),
            ("separator",       None),
            ("How to Fix",      _upt_how_to_fix),
        ])

        card_layout.addWidget(self._table)
        cl.addWidget(card, stretch=1)
        self._content_stack.addWidget(content)

        layout.addWidget(self._content_stack, stretch=1)

    # ── KPI helpers ───────────────────────────────────────────────────────────

    def _make_kpi(self, label: str, value: str, accent_name: str) -> QFrame:
        frame = QFrame()
        _s.themed_ss(frame, lambda a=accent_name: (
            f"QFrame {{ background: {_s.BG_CARD}; border: 1px solid {_s.BORDER}; "
            f"border-left: 3px solid {getattr(_s, a)}; }}"
        ))
        frame.setMinimumWidth(110)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(2)
        lbl = QLabel(label)
        _s.themed_ss(lbl, "font-size: 9px; font-weight: bold; color: {TEXT_SECONDARY};")
        val = QLabel(value)
        _s.themed_ss(val, "font-size: 22px; font-weight: bold; color: {TEXT_PRIMARY};")
        val.setObjectName(f"kpi_val_{label}")
        lay.addWidget(lbl)
        lay.addWidget(val)
        return frame

    def _set_kpi(self, frame: QFrame, label: str, value) -> None:
        w = frame.findChild(QLabel, f"kpi_val_{label}")
        if w:
            w.setText(str(value))

    # ── Data refresh ──────────────────────────────────────────────────────────

    def _refresh(self) -> None:
        if not self._store:
            return
        rows = self._store.query_uptime_table()
        self._populate(rows)

    def on_cycle_done(self, _result: dict) -> None:
        """Slot — connected to AvailabilityWorker.cycle_done."""
        if self.isVisible():        # adding up a month takes a second; showEvent() does it
            self._refresh()

    # ── Table population ──────────────────────────────────────────────────────

    def _populate(self, rows: list) -> None:
        self._rows = list(rows)
        if not rows:
            return
        self._content_stack.setCurrentIndex(1)
        self._table.setSortingEnabled(False)
        self._table.clear_detail()
        self._table.setRowCount(0)

        # The tiles are about the devices in the home that are watched now (uptime_summary.py):
        # an internet address and a guest of last week are rows, not devices.
        home = devices_checked(rows)
        fleet_avg = average_uptime(rows)
        best  = max(home, key=lambda r: r["24.0"], default=None)
        worst = min(home, key=lambda r: r["24.0"], default=None)

        status_width = 0
        for r in rows:
            row_idx = self._table.rowCount()
            self._table.insertRow(row_idx)

            self._table.setItem(row_idx, 0, SortKeyItem(r["ip"], host_sort_key(r["ip"])))
            self._table.setItem(row_idx, 1, self._cell(row_name(r)))
            icon, word, token = self._status_of(r)
            for column, hours in ((2, DAY), (3, WEEK), (4, MONTH)):
                cell = self._pct_cell(uptime_over(r, hours), judge=word != _SLEEPS)
                if missing := history_missing(r, hours):
                    cell.setToolTip(_s.safe_tooltip(missing))
                self._table.setItem(row_idx, column, cell)

            dot = QLabel(f"{icon}  {word}")
            if word == _SLEEPS:
                dot.setToolTip(_SLEEPS_TIP)
            dot.setStyleSheet(
                f"color: {getattr(_s, token)}; font-size: 11px; "
                f"font-weight: bold; padding-left: 4px; border: none;"
            )
            dot.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self._table.setCellWidget(row_idx, 5, dot)
            dot.ensurePolished()
            status_width = max(status_width, dot.sizeHint().width())
        # + the cell padding (2 x 5 px) and the grid line, which the label does not get
        self._table.setColumnWidth(5, max(status_width + 11, 90))

        # Update KPIs
        self._set_kpi(self._kpi_devices, "DEVICES MONITORED", str(len(home)))
        self._set_kpi(self._kpi_fleet,   "FLEET AVG (24H)",
                      format_uptime(fleet_avg))
        self._set_kpi(self._kpi_best,    "BEST DEVICE (24H)",
                      format_uptime(best["24.0"] if best else None))
        self._set_kpi(self._kpi_worst,   "WORST DEVICE",
                      f"{format_uptime(worst['24.0'])} ({(worst.get('hostname') or worst['ip'])[:28]})"
                      if worst else "—")

        self._table.setSortingEnabled(True)
        self._last_refresh_lbl.setText(
            f"Updated {datetime.now().strftime('%H:%M:%S')}{self._coverage_text()}"
        )

    def _coverage_text(self) -> str:
        """How much of the 30 days was really monitored: the windows count samples only,
        so after one evening "30D" means that evening. Re-read every 10 minutes at most."""
        now = time.monotonic()
        if self._store and (self._coverage_at is None or now - self._coverage_at > 600):
            self._coverage_h = self._store.query_monitored_hours(hours=720.0)
            self._coverage_at = now
        if self._coverage_h is None or self._coverage_h >= 700:
            return ""
        if self._coverage_h < 1:
            return " · less than an hour of monitoring so far"
        return f" · {self._coverage_h:.0f} h of monitoring in the last 30 days"

    # ── Detail panel ──────────────────────────────────────────────────────────

    def _build_uptime_detail(self, logical_row: int) -> QWidget:
        # By address, not by index: the table is sorted, self._rows is not, so the index
        # opened another device's figures.
        ip_it = self._table.item(logical_row, 0)
        r = next((x for x in self._rows if ip_it and x["ip"] == ip_it.text()), None)
        if r is None:
            return QWidget()

        pct_24, pct_7d, pct_30d = (uptime_over(r, hours) for hours in (DAY, WEEK, MONTH))
        icon, word, token = self._status_of(r)
        status_text, status_color = f"{icon} {word}", getattr(_s, token)

        outer = QWidget()
        outer.setStyleSheet(
            f"QWidget {{ background:{_s.BG_HOVER}; border:none;"
            f" border-left:3px solid {status_color}; }}"
        )
        lay = QHBoxLayout(outer)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(32)

        def _hdr(t):
            l = QLabel(t)
            _s.themed_ss(l, "font-size:10px; font-weight:bold; color:{TEXT_MUTED}; background:transparent; border:none;")
            return l

        def _val(t, c=_s.TEXT_PRIMARY):
            l = QLabel(str(t))
            l.setStyleSheet(f"font-size:11px; color:{c}; background:transparent; border:none;")
            return l

        col1 = QWidget()
        col1.setStyleSheet("QWidget { background:transparent; border:none; }")
        g1 = QFormLayout(col1)
        g1.setContentsMargins(0, 0, 0, 0)
        g1.setSpacing(3)
        g1.setHorizontalSpacing(12)
        g1.addRow(_hdr("IP Address"), _val(r["ip"]))
        g1.addRow(_hdr("Hostname"),   _val(row_name(r)))
        g1.addRow(_hdr("Status"),     _val(status_text, status_color))

        col2 = QWidget()
        col2.setStyleSheet("QWidget { background:transparent; border:none; }")
        g2 = QFormLayout(col2)
        g2.setContentsMargins(0, 0, 0, 0)
        g2.setSpacing(3)
        g2.setHorizontalSpacing(12)
        def _pct_col(p): return _uptime_color(p) if p is not None else _s.TEXT_SECONDARY
        g2.addRow(_hdr("Uptime 24h"),  _val(format_uptime(pct_24),  _pct_col(pct_24)))
        g2.addRow(_hdr("Uptime 7d"),   _val(format_uptime(pct_7d),  _pct_col(pct_7d)))
        g2.addRow(_hdr("Uptime 30d"),  _val(format_uptime(pct_30d), _pct_col(pct_30d)))

        lay.addWidget(col1)
        lay.addWidget(col2)
        lay.addStretch()
        return outer

    # ── Table helpers ─────────────────────────────────────────────────────────

    def _status_of(self, r: dict) -> tuple[str, str, str]:
        """(icon, word, colour token) for a row, from the worst figure that it shows. A device that
        was not checked today is not "healthy": it left, or the app was closed."""
        if r.get("24.0") is None:
            return STATUS_ICON_UNKNOWN, "NO DATA", "TEXT_SECONDARY"
        worst = min(p for p in (uptime_over(r, hours) for hours in (DAY, WEEK, MONTH)) if p is not None)
        if worst >= _WARN:
            return STATUS_ICON_OK, "HEALTHY", "GREEN"
        if sleeps(self._store, r["ip"]):
            return STATUS_ICON_UNKNOWN, _SLEEPS, "TEXT_SECONDARY"
        if worst < _CRIT:
            return STATUS_ICON_CRIT, "DEGRADED", "RED"
        return STATUS_ICON_WARN, "WARNING", "AMBER"

    def _pct_cell(self, pct, judge: bool = True) -> QTableWidgetItem:
        item = SortKeyItem(format_uptime(pct), -1.0 if pct is None else pct)
        if pct is not None and judge:
            item.setForeground(QColor(_uptime_color(pct)))
        item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        return item

    @staticmethod
    def _cell(text: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    # ── Public navigation slot ────────────────────────────────────────────────

    def focus_on_host(self, ip: str, mac: str = "") -> None:
        """Public slot — scroll to and select the uptime row for this host."""
        if not ip or ip in ("—", ""):
            return
        for row in range(self._table.rowCount()):
            ip_it = self._table.item(row, 0)
            if ip_it and ip_it.text() == ip:
                self._table.setCurrentCell(row, 0)
                self._table.scrollToItem(ip_it)
                break

    # ── Timer lifecycle ───────────────────────────────────────────────────────

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh()
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def hideEvent(self, event) -> None:
        """Stop the auto-refresh while the page isn't visible (RULE-WIN15)."""
        self._refresh_timer.stop()
        super().hideEvent(event)
