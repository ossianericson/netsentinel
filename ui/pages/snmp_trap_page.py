"""
SnmpTrapPage — live SNMP trap viewer (T2#10).

Shows a live table of received SNMPv1/v2c traps with:
  • KPI tiles: Total Traps, v1 Traps, v2c Traps, Parse Errors
  • Live table: Time / Source IP / Version / Community / Trap Type / OID
  • Double-click row → varbind detail panel

Architecture rules:
  • Light content area, cards, no dark backgrounds
  • 24px row height (RULE 3)
  • No blocking I/O on main thread (RULE 4)
  • parent=w at all banner/widget constructions (RULE-WIN7)
"""

from __future__ import annotations

import datetime
from typing import Optional

from PyQt6.QtCore    import Qt, pyqtSlot
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QSizePolicy,
    QTableWidgetItem, QVBoxLayout, QWidget, QPushButton,
    QFrame, QTextEdit,
)

from ui.widgets.empty_state_card import EmptyStateCard
from ui.widgets.context_menu import install_copy_menu

from modules.metric_store import MetricStore
from ui.tabs_helpers import _table
from ui import styles as _s
from ui.dialog_utils import run_dialog
from ui.error_display import show_worker_error
from modules.app_health_catalogue import SNMP_TRAP_RECEIVER


# ── Helpers (mirrors dashboard helpers, no dependency on dashboard) ───────────

def _card(title: str) -> tuple[QWidget, QVBoxLayout]:
    outer = QFrame()
    outer.setObjectName("card")
    _s.themed_ss(outer, "QFrame#card {{ background:{BG_CARD}; border:1px solid {BORDER}; border-radius:{CARD_RADIUS}; }}")
    outer_lay = QVBoxLayout(outer)
    outer_lay.setContentsMargins(0, 0, 0, 0)
    outer_lay.setSpacing(0)

    title_bar = QLabel(title)
    _s.themed_ss(title_bar, "QLabel {{ background:{BG_CARD}; border-bottom:1px solid {CARD_HDR_BORDER};"
        " padding:4px 12px; font-size:13px; font-weight:bold; color:{TEXT_PRIMARY}; }}")
    outer_lay.addWidget(title_bar)

    body = QWidget()
    _s.themed_ss(body, "background:{BG_CARD}; border:none;")
    body_lay = QVBoxLayout(body)
    body_lay.setContentsMargins(0, 0, 0, 0)
    body_lay.setSpacing(0)
    outer_lay.addWidget(body)
    return outer, body_lay


def _kpi_tile(label: str, value: str = "0") -> tuple[QWidget, QLabel]:
    tile = QWidget()
    _s.themed_ss(tile, "QWidget {{ background:{BG_CARD}; border:1px solid {BORDER};"
        " border-left:3px solid {ACCENT}; }}")
    tile.setMinimumWidth(110)
    tile.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(8, 4, 8, 4)
    lay.setSpacing(2)
    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "font-size:9px; font-weight:bold; color:{TEXT_SECONDARY}; border:none;")
    val = QLabel(value)
    _s.themed_ss(val, "font-size:22px; font-weight:bold; color:{TEXT_PRIMARY}; border:none;")
    lay.addWidget(lbl)
    lay.addWidget(val)
    return tile, val


# ── Page ──────────────────────────────────────────────────────────────────────

_MAX_ROWS = 500    # cap live table at 500 rows to prevent memory growth


class SnmpTrapPage(QWidget):
    """Live SNMP trap viewer page."""

    def __init__(self, store: Optional[MetricStore] = None, parent=None):
        super().__init__(parent)
        self._store     = store
        self._total     = 0
        self._v1_count  = 0
        self._v2c_count = 0
        self._err_count = 0
        self._listen_port: int = 0
        self._setup_ui()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _setup_ui(self) -> None:
        _s.themed_ss(self, "QWidget {{ background:{BG_DARK}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # Page title
        from ui.widgets.page_header import PageHeaderBar
        _hdr = PageHeaderBar("SNMP Trap Receiver", subtitle="Listens for alert messages sent by network devices like routers and switches.")
        _hdr.show_first_visit_banner(
            "snmp_trap",
            "Most home routers don't send SNMP traps, but managed switches and enterprise "
            "APs often do. If this page stays empty, your hardware likely isn't configured "
            "to send traps here.",
        )
        root.addWidget(_hdr)

        # Status bar
        self._status_lbl = QLabel("Not listening.")
        _s.themed_ss(self._status_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent;")
        # S5: the receiver's error shows the Home strip's condition text, longer than one line.
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        # KPI row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        tile_total, self._kpi_total   = _kpi_tile("Total Traps")
        tile_v1,    self._kpi_v1      = _kpi_tile("v1 Traps")
        tile_v2c,   self._kpi_v2c     = _kpi_tile("v2c Traps")
        tile_err,   self._kpi_errors  = _kpi_tile("Parse Errors")
        kpi_row.addWidget(tile_total)
        kpi_row.addWidget(tile_v1)
        kpi_row.addWidget(tile_v2c)
        kpi_row.addWidget(tile_err)
        kpi_row.addStretch()
        root.addLayout(kpi_row)

        # Trap table card
        card, card_body = _card("Received Traps")
        self._table = _table([
            "Time", "Source IP", "Version", "Community", "Trap Type", "OID"
        ])
        self._table.setColumnWidth(0, 80)
        self._table.setColumnWidth(1, 130)
        self._table.setColumnWidth(2, 50)
        self._table.setColumnWidth(3, 90)
        self._table.setColumnWidth(4, 150)
        self._table.doubleClicked.connect(self._show_detail)

        def _snmp_copy_oid():
            r = self._table.currentRow()
            if r >= 0:
                it = self._table.item(r, 5)
                if it:
                    from PyQt6.QtWidgets import QApplication as _QApp
                    _QApp.clipboard().setText(it.text())

        def _snmp_copy_source():
            r = self._table.currentRow()
            if r >= 0:
                it = self._table.item(r, 1)
                if it:
                    from PyQt6.QtWidgets import QApplication as _QApp
                    _QApp.clipboard().setText(it.text())

        install_copy_menu(self._table, [
            ("separator",    None),
            ("Copy OID",     _snmp_copy_oid),
            ("Copy source",  _snmp_copy_source),
        ])

        card_body.addWidget(self._table)

        # Empty state (replaces table when no traps received)
        self._empty_state = EmptyStateCard(
            icon="⊲",
            title="Waiting for SNMP traps",
            what_it_shows=(
                "Real-time SNMP v1/v2c traps from routers and switches — "
                "link-up/down events, interface changes, and custom OID alerts."
            ),
            why_it_matters=(
                "SNMP traps let network devices push alerts to you instantly, "
                "instead of waiting for your next poll cycle."
            ),
            btn_label="Waiting for traps…",
        )
        # The receiver listens automatically at startup — there is no config
        # UI to send the user to, so the CTA is informational only.
        self._empty_state.findChild(QPushButton).setEnabled(False)
        card_body.addWidget(self._empty_state)

        root.addWidget(card, 1)
        self._sync_empty()

    # ── Slots ─────────────────────────────────────────────────────────────────

    @pyqtSlot(dict)
    def on_trap_received(self, trap: dict) -> None:
        self._total += 1
        version = trap.get("version", "?")
        if version == "v1":
            self._v1_count += 1
        elif version == "v2c":
            self._v2c_count += 1
        if trap.get("raw_error"):
            self._err_count += 1

        self._kpi_total.setText(str(self._total))
        self._kpi_v1.setText(str(self._v1_count))
        self._kpi_v2c.setText(str(self._v2c_count))
        self._kpi_errors.setText(str(self._err_count))

        ts_str = datetime.datetime.fromtimestamp(trap.get("ts", 0)).strftime("%H:%M:%S")
        row = self._table.rowCount()
        # Prune oldest rows to keep table bounded
        if row >= _MAX_ROWS:
            self._table.removeRow(0)
            row = self._table.rowCount()
        self._table.insertRow(row)

        cols = [
            ts_str,
            trap.get("src_ip", "?"),
            trap.get("version", "?"),
            trap.get("community", "?"),
            trap.get("trap_type", "?"),
            trap.get("trap_oid", "?"),
        ]
        for col, val in enumerate(cols):
            item = QTableWidgetItem(str(val))
            # Colour error rows amber
            if trap.get("raw_error"):
                item.setForeground(__import__("PyQt6.QtGui", fromlist=["QColor"]).QColor(_s.AMBER))
            self._table.setItem(row, col, item)

        # Store full trap data for detail view
        self._table.item(row, 0).setData(Qt.ItemDataRole.UserRole, trap)
        self._table.scrollToBottom()
        self._sync_empty()

    @pyqtSlot(str)
    def on_status(self, msg: str) -> None:
        self._listen_port = _parse_port(msg)
        self._status_lbl.setText(f"● {msg}")
        _s.themed_ss(self._status_lbl, "font-size:11px; color:{GREEN}; background:transparent;")

    @pyqtSlot(str)
    def on_error(self, msg: str) -> None:
        show_worker_error(self._status_lbl, msg, SNMP_TRAP_RECEIVER)
        _s.themed_ss(self._status_lbl, "font-size:11px; color:{RED}; background:transparent;")

    # ── Detail dialog ─────────────────────────────────────────────────────────

    def _show_detail(self, index) -> None:
        item = self._table.item(index.row(), 0)
        if not item:
            return
        trap = item.data(Qt.ItemDataRole.UserRole)
        if not trap:
            return
        dlg = _TrapDetailDialog(trap, parent=self)
        run_dialog(dlg)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _sync_empty(self) -> None:
        has_rows = self._table.rowCount() > 0
        self._table.setVisible(has_rows)
        self._empty_state.setVisible(not has_rows)


class _TrapDetailDialog(QDialog):
    def __init__(self, trap: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Trap Detail — {trap.get('src_ip','?')} ({trap.get('trap_type','?')})")
        self.setMinimumSize(520, 340)
        lay = QVBoxLayout(self)
        lay.setSpacing(6)

        info = (
            f"Time:       {datetime.datetime.fromtimestamp(trap.get('ts',0)).strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Source:     {trap.get('src_ip','?')}:{trap.get('src_port','?')}\n"
            f"Version:    {trap.get('version','?')}\n"
            f"Community:  {trap.get('community','?')}\n"
            f"Trap Type:  {trap.get('trap_type','?')}\n"
            f"OID:        {trap.get('trap_oid','?')}\n"
        )
        if trap.get("raw_error"):
            info += f"\nParse error: {trap['raw_error']}\n"

        info_lbl = QLabel(info)
        _s.themed_ss(info_lbl, "font-size:11px; color:{TEXT_PRIMARY}; font-family:'Consolas','Courier New',monospace;")
        lay.addWidget(info_lbl)

        vb_lbl = QLabel("Variable Bindings:")
        _s.themed_ss(vb_lbl, "font-size:11px; font-weight:bold; color:{TEXT_PRIMARY};")
        lay.addWidget(vb_lbl)

        vb_text = QTextEdit()
        vb_text.setReadOnly(True)
        _s.themed_ss(vb_text, "font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD};"
            " border:1px solid {BORDER}; font-family:'Consolas','Courier New',monospace;")
        varbinds = trap.get("varbinds", [])
        if varbinds:
            vb_text.setPlainText("\n".join(f"  {oid}  =  {val}" for oid, val in varbinds))
        else:
            vb_text.setPlainText("  (none)")
        lay.addWidget(vb_text, 1)

        btn = QPushButton("Close")
        btn.setFixedHeight(30)
        _s.themed_ss(btn, "font-size:11px; color:{ACCENT}; border:1px solid {ACCENT};"
            " background:{BG_CARD}; padding:0 16px; border-radius:4px;")
        btn.clicked.connect(self.accept)
        lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignRight)


def _parse_port(status_msg: str) -> int:
    """Extract port number from status string like 'Listening on UDP :162'."""
    try:
        return int(status_msg.rsplit(":", 1)[-1])
    except (ValueError, IndexError):
        return 0
