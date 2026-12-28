"""
BaselinePage — Configuration baseline snapshot UI.

Lets users capture point-in-time snapshots of network device inventory
(IP, MAC, hostname, open ports) and SNMP data, then compare any two
snapshots to detect configuration drift.

Features:
  - KPI tiles: snapshot count, last taken, drift status
  - Snapshots table: ts, label, device count, port count
  - Take Snapshot button (runs discovery in background QThread)
  - Delete Snapshot button
  - Compare button (select two rows) → shows diff card
  - Diff card: added/removed devices, port changes per device, SNMP changes

Architecture rules:
  • All colours from ui/styles — no hardcoded hex values.
  • No blocking I/O on the main thread (QThread for scan).
  • MetricStore injected via constructor.
"""
from __future__ import annotations

import time
from typing import List, Optional

from PyQt6.QtCore import Qt, QSettings, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from ui import worker_error_catalogue as WE
from ui.error_display import edit_not_saved, export_failed, show_worker_error
from ui.styles import (
    HTML_TEXT,
)
from ui.widgets.context_menu import install_copy_menu
from ui.widgets.empty_state_card import EmptyStateCard
from modules.config_baseline import (
    ConfigSnapshot, SnapshotDiff,
    build_snapshot_from_scan, devices_from_discovery, diff_snapshots,
    list_snapshots as _list_snapshots,
    store_snapshot as _store_snapshot,
    delete_snapshot as _delete_snapshot,
    load_snapshot as _load_snapshot,
)

_BLESSED_KEY = "baseline/blessed_snapshot_id"


def _blessed_snapshot_id() -> int:
    """Return the id of the user-blessed baseline snapshot, or 0 if none set.

    V6 Sprint 4.3 — the config-drift auto-diff (evaluate_config_drift_checks
    in alert_engine_checks4.py) compares each scheduled discovery scan's
    snapshot against whichever snapshot the user last marked with
    ``★ Set as Baseline``. Public so ui/scan_wiring.py can read it without
    importing the page widget.
    """
    return int(QSettings("NetSentinel", "NetSentinel").value(_BLESSED_KEY, 0, type=int) or 0)


def _set_blessed_snapshot_id(snapshot_id: int) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(_BLESSED_KEY, snapshot_id)


# ── Port name helpers (V5: port/service diff enrichment) ─────────────────────

_WELL_KNOWN_PORTS: dict = {
    20: "FTP-data", 21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP",
    53: "DNS", 67: "DHCP", 68: "DHCP", 80: "HTTP", 110: "POP3",
    111: "RPC", 119: "NNTP", 123: "NTP", 135: "MSRPC", 137: "NetBIOS",
    138: "NetBIOS", 139: "NetBIOS", 143: "IMAP", 161: "SNMP", 162: "SNMP",
    179: "BGP", 194: "IRC", 389: "LDAP", 443: "HTTPS", 445: "SMB",
    465: "SMTPS", 500: "IKE", 514: "Syslog", 515: "LPD", 587: "SMTP",
    631: "IPP", 636: "LDAPS", 993: "IMAPS", 995: "POP3S",
    1080: "SOCKS", 1194: "OpenVPN", 1433: "MSSQL", 1521: "Oracle",
    1723: "PPTP", 1883: "MQTT", 2049: "NFS", 2181: "ZooKeeper",
    3306: "MySQL", 3389: "RDP", 3690: "SVN", 4443: "HTTPS-alt",
    4444: "Metasploit", 4899: "Radmin", 5000: "UPnP/dev", 5432: "PostgreSQL",
    5555: "ADB", 5900: "VNC", 5985: "WinRM", 5986: "WinRM-S",
    6379: "Redis", 6667: "IRC", 8080: "HTTP-alt", 8443: "HTTPS-alt",
    8888: "Jupyter", 9000: "PHP-FPM", 9090: "Prometheus", 9200: "ElasticSearch",
    27017: "MongoDB", 27018: "MongoDB",
}

# Ports where an unexpected open is a security concern
_SUSPICIOUS_PORTS: frozenset = frozenset({
    23, 111, 135, 137, 138, 139, 445,
    4444, 4899, 5555, 6667,
})


def _port_label(port: int) -> str:
    """Return 'PORT (service)' or just 'PORT'."""
    svc = _WELL_KNOWN_PORTS.get(port)
    return f"{port} ({svc})" if svc else str(port)


def _opened_port_color(port: int) -> str:
    """Return a colour token for a newly opened port."""
    if port in _SUSPICIOUS_PORTS:
        return _s.RED
    return _s.AMBER


# ── Background worker ─────────────────────────────────────────────────────────

class _SnapshotWorker(QThread):
    """Runs combined_discovery in a background thread and emits the result."""

    result_ready = pyqtSignal(object)   # combined_discovery.DiscoveryResult
    status       = pyqtSignal(str)      # what discovery is doing now
    error        = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self):
        try:
            from modules.combined_discovery import discover
            self.result_ready.emit(discover(progress_cb=self.status.emit))
        except Exception as exc:  # noqa: BLE001
            self.error.emit(str(exc))


# ── Helper widgets ────────────────────────────────────────────────────────────

def _page_header(title: str, subtitle: str = "") -> QFrame:
    container = QFrame()
    container.setObjectName("pageHeader")
    _s.themed_ss(container, "QFrame#pageHeader {{ background: transparent; border: none;"
        " border-bottom: 1px solid {BORDER}; }}")
    vbox = QVBoxLayout(container)
    vbox.setContentsMargins(20, 16, 20, 12)
    vbox.setSpacing(2)
    t = QLabel(title)
    _s.themed_ss(t, "color:{TEXT_PRIMARY}; font-size:18px; font-weight:bold;"
        "padding:0; background:transparent; border:none;")
    vbox.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        _s.themed_ss(s, "color:{TEXT_SECONDARY}; font-size:11px;"
            "padding:0; background:transparent; border:none;")
        vbox.addWidget(s)
    return container


def _card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    _s.themed_ss(card, "QFrame#card{{background:{BG_CARD};border:1px solid {BORDER};border-radius:{CARD_RADIUS};}}")
    cl = QVBoxLayout(card)
    cl.setContentsMargins(0, 0, 0, 0)
    cl.setSpacing(0)
    tb = QFrame()
    tb.setFixedHeight(32)
    _s.themed_ss(tb, "background:{BG_CARD};border-bottom:1px solid {CARD_HDR_BORDER};")
    tbl = QHBoxLayout(tb)
    tbl.setContentsMargins(12, 0, 12, 0)
    lbl = QLabel(title)
    _s.themed_ss(lbl, "color:{TEXT_PRIMARY};font-weight:bold;font-size:13px;")
    tbl.addWidget(lbl)
    tbl.addStretch()
    cl.addWidget(tb)
    body = QWidget()
    _s.themed_ss(body, "background:{BG_CARD};")
    bl = QVBoxLayout(body)
    bl.setContentsMargins(16, 12, 16, 14)
    bl.setSpacing(8)
    cl.addWidget(body)
    return card, bl


def _kpi_tile(label: str, value: str, accent_name: str = "ACCENT") -> QWidget:
    w = QFrame()
    _s.themed_ss(w, lambda an=accent_name: (
        f"QFrame{{background:{_s.BG_CARD};border:1px solid {_s.BORDER};"
        f"border-left:3px solid {getattr(_s, an)};min-width:110px;}}"
    ))
    vl = QVBoxLayout(w)
    vl.setContentsMargins(10, 8, 10, 8)
    vl.setSpacing(2)
    lbl = QLabel(label.upper())
    _s.themed_ss(lbl, "color:{TEXT_SECONDARY};font-size:9px;font-weight:bold;")
    val = QLabel(value)
    _s.themed_ss(val, "color:{TEXT_PRIMARY};font-size:22px;font-weight:bold;")
    val.setObjectName("kpi_val")
    vl.addWidget(lbl)
    vl.addWidget(val)
    return w


def _btn(text: str, primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(26)
    if primary:
        _s.themed_ss(b, "QPushButton{{background:{ACCENT};color:{WHITE};border:none;"
            "border-radius:2px;padding:0 14px;font-size:11px;font-weight:bold;}}"
            "QPushButton:hover{{background:{ACCENT_DARK};}}"
            "QPushButton:disabled{{background:{BORDER};color:{TEXT_SECONDARY};}}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    else:
        _s.themed_ss(b, "QPushButton{{background:{BG_CARD};color:{TEXT_SECONDARY};border:1px solid {BORDER};"
            "border-radius:2px;padding:0 12px;font-size:11px;}}"
            "QPushButton:hover{{color:{ACCENT};border-color:{ACCENT};}}"
            "QPushButton:disabled{{color:{BORDER};}}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
    return b


# ── Main page ─────────────────────────────────────────────────────────────────

class BaselinePage(QWidget):
    """Configuration baseline snapshot and diff page."""

    drift_detected = pyqtSignal(str)   # message describing the drift found
    scan_requested = pyqtSignal()      # emitted by the empty-state CTA button

    def __init__(self, store=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("contentArea")
        self._store = store
        self._snapshots: List[ConfigSnapshot] = []
        self._worker: Optional[_SnapshotWorker] = None
        self.scan_requested.connect(self._take_snapshot)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        outer.addWidget(_page_header(
            "Configuration Baseline Snapshots",
            "Capture network state and compare snapshots to detect configuration drift",
        ))

        # ACT-7: auto-snapshot schedule strip
        outer.addWidget(self._build_schedule_strip())

        # KPI row
        self._kpi_count   = _kpi_tile("Snapshots",    "—")
        self._kpi_last    = _kpi_tile("Last Taken",   "—")
        self._kpi_drift   = _kpi_tile("Last Diff",    "—", "GREEN")
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        kpi_row.addWidget(self._kpi_count)
        kpi_row.addWidget(self._kpi_last)
        kpi_row.addWidget(self._kpi_drift)
        kpi_row.addStretch()
        outer.addLayout(kpi_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background:transparent;")

        inner = QWidget()
        _s.themed_ss(inner, "background:{BG_DARK};")
        il = QVBoxLayout(inner)
        il.setContentsMargins(16, 8, 16, 16)
        il.setSpacing(12)

        il.addWidget(self._build_snapshots_card())
        self._diff_card_widget = self._build_diff_card()
        self._diff_card_widget.setVisible(False)
        il.addWidget(self._diff_card_widget)
        il.addStretch()

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        self._load_snapshots()

    # ── Snapshots card ────────────────────────────────────────────────────────

    def _build_snapshots_card(self) -> QWidget:
        card, bl = _card("Snapshots")

        self._snap_table = QTableWidget(0, 5)
        self._snap_table.setHorizontalHeaderLabels(
            ["Taken", "Label", "Devices", "Open Ports", "ID"]
        )
        self._snap_table.horizontalHeader().setStretchLastSection(False)
        self._snap_table.horizontalHeader().setSectionResizeMode(
            1, __import__("PyQt6.QtWidgets", fromlist=["QHeaderView"]).QHeaderView.ResizeMode.Stretch
        )
        self._snap_table.verticalHeader().setVisible(False)
        self._snap_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._snap_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._snap_table.setSelectionMode(QTableWidget.SelectionMode.MultiSelection)
        self._snap_table.setAlternatingRowColors(True)
        self._snap_table.setFixedHeight(220)
        self._snap_table.setColumnHidden(4, True)  # hide ID column
        _s.themed_ss(self._snap_table, "QTableWidget{{border:none;font-size:11px;color:{TEXT_PRIMARY};"
            "gridline-color:{BORDER};alternate-background-color:{BG_ALT_ROW};}}"
            "QHeaderView::section{{background:{TH_BG};color:{TH_TEXT};"
            "font-size:10px;font-weight:bold;padding:3px 5px;border:none;}}"
            "QTableWidget::item{{padding:2px 5px;}}")
        for w, col in zip((140, 0, 70, 80), range(4)):
            if w:
                self._snap_table.setColumnWidth(col, w)
        def _snap_export_row():
            r = self._snap_table.currentRow()
            if r < 0:
                return
            headers = [self._snap_table.horizontalHeaderItem(c).text()
                       for c in range(self._snap_table.columnCount())]
            values  = [(self._snap_table.item(r, c).text()
                        if self._snap_table.item(r, c) else "")
                       for c in range(self._snap_table.columnCount())]
            from PyQt6.QtWidgets import QApplication as _QApp
            _QApp.clipboard().setText(",".join(headers) + "\n" + ",".join(values))

        def _snap_reset_baseline():
            self._delete_snapshot()

        install_copy_menu(self._snap_table, [
            ("separator",      None),
            ("Export row",     _snap_export_row),
            ("separator",      None),
            ("★ Set as Baseline", self._bless_selected_snapshot),
            ("Reset baseline", _snap_reset_baseline),
        ])
        bl.addWidget(self._snap_table)

        self._empty_lbl = EmptyStateCard(
            icon="◇",
            title="No snapshots yet",
            what_it_shows=(
                "Point-in-time snapshots of every device's IP, MAC, hostname, "
                "and open ports — plus SNMP data — so you can compare any two "
                "moments and see exactly what changed. Taking the first snapshot "
                "takes about 30 seconds."
            ),
            why_it_matters=(
                "Configuration drift is silent. A new open port or a changed "
                "hostname often signals a breach or misconfiguration that went unnoticed."
            ),
            btn_label="Take First Snapshot",
        )
        self._empty_lbl.clicked.connect(self.scan_requested.emit)
        self._panel_btn = self._empty_lbl.findChild(QPushButton)
        bl.addWidget(self._empty_lbl)

        # Plain-English explanation (visible alongside table once snapshots exist)
        _explain = QLabel(
            "A baseline snapshot records your current device list and open ports. "
            "Future snapshots are compared against it to detect unauthorized changes."
        )
        _explain.setWordWrap(True)
        _s.themed_ss(_explain, "color:{TEXT_SECONDARY}; font-size:11px; padding:2px 0;")
        bl.addWidget(_explain)

        # Label input + action buttons
        action_row = QHBoxLayout()
        action_row.setSpacing(8)

        self._label_edit = QLineEdit()
        self._label_edit.setPlaceholderText("Snapshot label (optional)")
        self._label_edit.setFixedHeight(26)
        self._label_edit.setMaximumWidth(240)
        _s.themed_ss(self._label_edit, "QLineEdit{{background:{BG_CARD};color:{TEXT_PRIMARY};border:1px solid {BORDER};"
            "border-radius:2px;padding:0 6px;font-size:11px;}}"
            "QLineEdit:focus{{border-color:{ACCENT};}}")

        self._btn_take   = _btn("Take Snapshot", primary=True)
        self._btn_delete = _btn("Delete")
        self._btn_compare = _btn("Compare Selected (2)")
        self._btn_compare.setToolTip(_s.safe_tooltip("Select exactly 2 rows, then click Compare"))

        self._btn_take.clicked.connect(self._take_snapshot)
        self._btn_delete.clicked.connect(self._delete_snapshot)
        self._btn_compare.clicked.connect(self._compare_snapshots)

        action_row.addWidget(self._label_edit)
        action_row.addWidget(self._btn_take)
        action_row.addWidget(self._btn_delete)
        action_row.addWidget(self._btn_compare)
        action_row.addStretch()
        bl.addLayout(action_row)

        # Status label
        self._status_lbl = QLabel("")
        _s.themed_ss(self._status_lbl, "color:{TEXT_SECONDARY};font-size:10px;")
        bl.addWidget(self._status_lbl)

        return card

    # ── Diff card ─────────────────────────────────────────────────────────────

    def _build_diff_card(self) -> QWidget:
        card, bl = _card("Snapshot Comparison — Drift Report")

        self._diff_summary = QLabel("")
        _s.themed_ss(self._diff_summary, "color:{TEXT_PRIMARY};font-size:11px;padding:4px 0;")
        bl.addWidget(self._diff_summary)

        self._diff_table = QTableWidget(0, 3)
        self._diff_table.setHorizontalHeaderLabels(["Host (IP)", "Category", "Change"])
        self._diff_table.horizontalHeader().setStretchLastSection(True)
        self._diff_table.verticalHeader().setVisible(False)
        self._diff_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._diff_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._diff_table.setAlternatingRowColors(True)
        self._diff_table.setMinimumHeight(180)
        _s.themed_ss(self._diff_table, "QTableWidget{{border:none;font-size:11px;color:{TEXT_PRIMARY};"
            "gridline-color:{BORDER};alternate-background-color:{BG_ALT_ROW};}}"
            "QHeaderView::section{{background:{TH_BG};color:{TH_TEXT};"
            "font-size:10px;font-weight:bold;padding:3px 5px;border:none;}}"
            "QTableWidget::item{{padding:2px 5px;}}")
        for w, col in zip((130, 100), range(2)):
            self._diff_table.setColumnWidth(col, w)
        def _diff_export_row():
            r = self._diff_table.currentRow()
            if r < 0:
                return
            headers = [self._diff_table.horizontalHeaderItem(c).text()
                       for c in range(self._diff_table.columnCount())]
            values  = [(self._diff_table.item(r, c).text()
                        if self._diff_table.item(r, c) else "")
                       for c in range(self._diff_table.columnCount())]
            from PyQt6.QtWidgets import QApplication as _QApp
            _QApp.clipboard().setText(",".join(headers) + "\n" + ",".join(values))

        install_copy_menu(self._diff_table, [
            ("separator",  None),
            ("Export row", _diff_export_row),
        ])
        bl.addWidget(self._diff_table)

        btn_export_diff = _btn("↓ Export HTML")
        btn_export_diff.clicked.connect(self._export_diff_html)
        diff_btn_row = QHBoxLayout()
        diff_btn_row.addWidget(btn_export_diff)
        diff_btn_row.addStretch()
        bl.addLayout(diff_btn_row)

        return card

    # ── Data loading ──────────────────────────────────────────────────────────

    def _load_snapshots(self) -> None:
        if self._store is None:
            return
        self._snapshots = _list_snapshots(self._store, limit=200)
        self._refresh_table()
        self._update_kpis()

    def _refresh_table(self) -> None:
        self._snap_table.setRowCount(0)
        self._empty_lbl.setVisible(not self._snapshots)
        # Before the first snapshot the panel has the only start button (RULE-UX5), and the empty
        # table pushed it off the page.
        for w in (self._snap_table, self._btn_take, self._btn_delete, self._btn_compare):
            w.setVisible(bool(self._snapshots))
        blessed_id = _blessed_snapshot_id()
        for snap in self._snapshots:
            row = self._snap_table.rowCount()
            self._snap_table.insertRow(row)
            ts_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(snap.ts))
            total_ports = sum(len(d.open_ports) for d in snap.devices)
            # Take Snapshot scans no ports: 0 would claim that none are open.
            ports_checked = any(d.ports_checked for d in snap.devices)
            label = snap.label or "(no label)"
            if snap.id == blessed_id:
                label = f"★ {label}"
            for col, val in enumerate([
                ts_str,
                label,
                str(len(snap.devices)),
                str(total_ports) if ports_checked else "—",
                str(snap.id),
            ]):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self._snap_table.setItem(row, col, item)

    # ── V6 Sprint 4.3: blessed baseline (config drift auto-diff target) ────────

    def _bless_selected_snapshot(self) -> None:
        """Mark the selected snapshot as the trusted reference for config-drift
        alerts (evaluate_config_drift_checks in alert_engine_checks4.py). The
        next scheduled discovery scan diffs against this snapshot instead of
        the previous auto-snapshot."""
        row = self._snap_table.currentRow()
        if row < 0 or row >= len(self._snapshots):
            return
        snap = self._snapshots[row]
        _set_blessed_snapshot_id(snap.id)
        self._status_lbl.setText(
            f"★ {snap.label or '(no label)'} set as baseline for config-drift alerts."
        )
        self._refresh_table()

    def _update_kpis(self) -> None:
        count = len(self._snapshots)
        last  = time.strftime("%Y-%m-%d", time.localtime(self._snapshots[0].ts)) if self._snapshots else "—"
        self._kpi_count.findChild(QLabel, "kpi_val").setText(str(count))
        self._kpi_last.findChild(QLabel, "kpi_val").setText(last)

    # ── Take snapshot ─────────────────────────────────────────────────────────

    def _show_running(self, running: bool) -> None:
        for button, at_rest in ((self._btn_take, "Take Snapshot"), (self._panel_btn, "Take First Snapshot")):
            button.setEnabled(not running)
            button.setText("Scanning…" if running else at_rest)

    @pyqtSlot()
    def _take_snapshot(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        self._show_running(True)
        self._status_lbl.setText("Discovery running…")
        label = self._label_edit.text().strip()

        self._worker = _SnapshotWorker(parent=None)
        self._worker.result_ready.connect(lambda result: self._on_scan_done(result, label))
        self._worker.status.connect(self._status_lbl.setText)
        self._worker.error.connect(self._on_scan_error)
        self._worker.start()

    def _on_scan_done(self, result, label: str) -> None:
        if result.error or result.not_testable:
            # An empty snapshot would read as "every device is gone" in the next comparison.
            self._on_scan_error(result.error or result.not_testable_reason)
            return
        devices = result.devices
        if self._store:
            snap = build_snapshot_from_scan(
                devices_from_discovery(devices, self._store.get_known_devices()), label=label)
            try:
                _store_snapshot(self._store, snap)
            except Exception as exc:  # disk full, or the database is busy
                self._on_scan_error(exc)
                return
        self._show_running(False)
        self._label_edit.clear()
        self._status_lbl.setText(
            f"Snapshot captured — {len(devices)} device(s) found."
        )
        self._load_snapshots()

    def _on_scan_error(self, err: "str | BaseException") -> None:
        self._show_running(False)
        show_worker_error(self._status_lbl, err, WE.BASELINE_SNAPSHOT)

    # ── Delete snapshot ───────────────────────────────────────────────────────

    @pyqtSlot()
    def _delete_snapshot(self) -> None:
        rows = self._snap_table.selectionModel().selectedRows()
        if not rows:
            return
        ids = []
        for idx in rows:
            id_item = self._snap_table.item(idx.row(), 4)
            if id_item:
                ids.append(int(id_item.text()))
        if not ids:
            return
        reply = QMessageBox.question(
            self,
            "Delete Snapshot(s)",
            f"Delete {len(ids)} snapshot(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            for sid in ids:
                _delete_snapshot(self._store, sid)
        except Exception as exc:
            edit_not_saved("the deletion", exc, "What is still in the list was not deleted.")
        self._load_snapshots()
        self._diff_card_widget.setVisible(False)

    # ── Compare snapshots ─────────────────────────────────────────────────────

    @pyqtSlot()
    def _compare_snapshots(self) -> None:
        rows = self._snap_table.selectionModel().selectedRows()
        if len(rows) != 2:
            self._status_lbl.setText("Select exactly 2 snapshots to compare.")
            return

        ids = []
        for idx in rows:
            id_item = self._snap_table.item(idx.row(), 4)
            if id_item:
                ids.append(int(id_item.text()))
        if len(ids) != 2:
            return

        s1 = _load_snapshot(self._store, ids[0])
        s2 = _load_snapshot(self._store, ids[1])
        if not s1 or not s2:
            self._status_lbl.setText("Could not load snapshots.")
            return

        # old = the earlier one
        old, new = (s1, s2) if s1.ts <= s2.ts else (s2, s1)
        diff = diff_snapshots(old, new)
        self._show_diff(diff, old, new)

    def _show_diff(self, diff: SnapshotDiff, old: ConfigSnapshot, new: ConfigSnapshot) -> None:
        old_ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(old.ts))
        new_ts = time.strftime("%Y-%m-%d %H:%M", time.localtime(new.ts))
        self._diff_summary.setText(
            f"Comparing <b>{old_ts} ({old.label or 'baseline'})</b> → "
            f"<b>{new_ts} ({new.label or 'current'})</b> — {diff.summary()}"
        )

        # Update drift KPI
        drift_txt = "Yes" if diff.has_drift else "None"
        drift_col_name = "RED" if diff.has_drift else "GREEN"
        kpi = self._kpi_drift.findChild(QLabel, "kpi_val")
        if kpi:
            kpi.setText(drift_txt)
            _s.themed_ss(kpi, lambda dc=drift_col_name: (
                f"color:{getattr(_s, dc)};font-size:22px;font-weight:bold;"
            ))

        if diff.has_drift:
            self.drift_detected.emit(
                f"Config drift detected: {diff.summary()} ({old_ts} → {new_ts})"
            )

        self._diff_table.setRowCount(0)

        def _add_row(ip: str, category: str, change: str, color: str):
            row = self._diff_table.rowCount()
            self._diff_table.insertRow(row)
            for col, val in enumerate([ip, category, change]):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                from PyQt6.QtGui import QColor
                item.setForeground(QColor(color))
                self._diff_table.setItem(row, col, item)

        for ip in diff.added_devices:
            _add_row(ip, "Device", "Added", _s.GREEN)
        for ip in diff.removed_devices:
            _add_row(ip, "Device", "Removed", _s.RED)
        for ip, ch in sorted(diff.changed_ports.items()):
            for p in ch.get("added", []):
                col = _opened_port_color(p)
                risk_tag = " ⚠" if p in _SUSPICIOUS_PORTS else ""
                _add_row(ip, "Port Opened", f"{_port_label(p)}{risk_tag}", col)
            for p in ch.get("removed", []):
                _add_row(ip, "Port Closed", _port_label(p), _s.TEXT_MUTED)
        for ip, ch in sorted(diff.changed_fields.items()):
            for field_name, vals in ch.items():
                _add_row(ip, field_name.capitalize(),
                         f"{vals['old'] or '(blank)'} → {vals['new'] or '(blank)'}", _s.AMBER)
        for ip, oid_ch in sorted(diff.changed_snmp.items()):
            for oid, vals in oid_ch.items():
                _add_row(ip, f"SNMP/{oid}", f"{vals['old']} → {vals['new']}", _s.AMBER)

        if self._diff_table.rowCount() == 0:
            _add_row("—", "—", "No changes detected between these snapshots", _s.GREEN)

        self._diff_card_widget.setVisible(True)
        self._last_diff_summary = self._diff_summary.text()

    def _export_diff_html(self) -> None:
        from PyQt6.QtWidgets import QFileDialog
        from ui.widgets.toast import ToastManager
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Drift Report", "baseline_diff.html", "HTML files (*.html)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )
        if not path:
            return
        tbl = self._diff_table
        rows_html = ""
        for r in range(tbl.rowCount()):
            cells = ""
            for c in range(tbl.columnCount()):
                it = tbl.item(r, c)
                txt = it.text() if it else ""
                fg = it.foreground().color().name() if it else HTML_TEXT
                cells += f'<td style="padding:4px 8px;color:{fg}">{txt}</td>'
            rows_html += f"<tr>{cells}</tr>\n"
        summary_txt = getattr(self, "_last_diff_summary", "")
        html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>NetSentinel Baseline Diff</title>
<style>body{{font-family:sans-serif;background:{_s.BG_DARK};padding:16px}}
table{{border-collapse:collapse;width:100%;background:{_s.BG_CARD};box-shadow:0 1px 3px {_s.BORDER}}}
th{{background:{_s.ACCENT};color:{_s.WHITE};padding:6px 8px;text-align:left}}
tr:nth-child(even){{background:{_s.BG_ALT_ROW}}}
</style></head><body>
<h2>NetSentinel — Baseline Drift Report</h2>
<p>{summary_txt}</p>
<table><tr><th>Host (IP)</th><th>Category</th><th>Change</th></tr>
{rows_html}</table>
</body></html>"""
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(html)
        except Exception as exc:
            export_failed(exc, WE.EXPORT_BASELINE_DIFF, retry=self._export_diff_html)
        else:
            import os
            ToastManager.show(f"✓ Saved to {os.path.basename(path)}", "success")

    # ── ACT-7: schedule strip ─────────────────────────────────────────────────

    def _build_schedule_strip(self) -> QFrame:
        strip = QFrame()
        _s.themed_ss(strip, "QFrame {{ background:{BG_HOVER}; border:none;"
            " border-bottom:1px solid {BORDER}; }}")
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(16, 6, 16, 6)
        lay.setSpacing(8)

        self._sched_lbl = QLabel()
        _s.themed_ss(self._sched_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        lay.addWidget(self._sched_lbl)
        lay.addStretch()

        # Inline edit widget (hidden until [Edit] clicked)
        self._sched_edit_widget = QFrame()
        self._sched_edit_widget.setStyleSheet("QFrame { background:transparent; border:none; }")
        edit_lay = QHBoxLayout(self._sched_edit_widget)
        edit_lay.setContentsMargins(0, 0, 0, 0)
        edit_lay.setSpacing(6)
        _every_lbl = QLabel("every")
        _s.themed_ss(_every_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        self._sched_spin = QSpinBox()
        self._sched_spin.setRange(1, 10)
        self._sched_spin.setValue(3)
        self._sched_spin.setFixedWidth(_s.SPINBOX_WIDTH_PLAIN)
        self._sched_spin.setFixedHeight(24)
        # background-color/color/font-size ONLY -- border/padding make the
        # +/- buttons unclickable under windows11 (see style_spinbox() docstring).
        _s.themed_ss(self._sched_spin, "font-size:11px; color:{TEXT_PRIMARY}; background:{BG_CARD};")
        _s.style_spinbox(self._sched_spin)
        _scans_lbl = QLabel("scans")
        _s.themed_ss(_scans_lbl, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
        btn_save = QPushButton("Save")
        btn_save.setFixedHeight(24)
        _s.themed_ss(btn_save, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:3px; padding:0 10px; font-size:11px; }}"
            "QPushButton:hover {{ background:{ACCENT_DARK}; }}"
            "QPushButton:pressed {{ color:{TEXT_PRIMARY}; }}")
        btn_save.clicked.connect(self._save_schedule)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.setFixedHeight(24)
        _s.themed_ss(btn_cancel, "QPushButton {{ background:transparent; color:{TEXT_MUTED}; border:1px solid {BORDER};"
            " border-radius:3px; padding:0 8px; font-size:11px; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{TEXT_MUTED}; }}")
        btn_cancel.clicked.connect(self._cancel_schedule_edit)
        edit_lay.addWidget(_every_lbl)
        edit_lay.addWidget(self._sched_spin)
        edit_lay.addWidget(_scans_lbl)
        edit_lay.addWidget(btn_save)
        edit_lay.addWidget(btn_cancel)
        self._sched_edit_widget.setVisible(False)
        lay.addWidget(self._sched_edit_widget)

        self._sched_btn = QPushButton()
        self._sched_btn.setFixedHeight(24)
        _s.themed_ss(self._sched_btn, lambda: (
            f"QPushButton {{ background:transparent; color:{_s.ACCENT}; border:1px solid {_s.alpha(_s.ACCENT, 0x44)};"
            f" border-radius:3px; padding:0 10px; font-size:11px; }}"
            f"QPushButton:hover {{ background:{_s.alpha(_s.ACCENT, 0x18)}; }}"
            f"QPushButton:pressed {{ background:{_s.BG_HOVER}; color:{_s.ACCENT}; }}"
        ))
        self._sched_btn.clicked.connect(self._toggle_schedule_edit)
        lay.addWidget(self._sched_btn)

        self._refresh_schedule_strip()
        return strip

    def _refresh_schedule_strip(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        enabled = qs.value("baseline/auto_snapshot", False, type=bool)
        every = int(qs.value("baseline/auto_snapshot_every", 3) or 3)
        if enabled:
            self._sched_lbl.setText(
                f"Auto-snapshot: every {every} scan{'s' if every != 1 else ''}"
            )
            self._sched_btn.setText("Edit")
        else:
            self._sched_lbl.setText("Auto-snapshot: off")
            self._sched_btn.setText("Enable")

    def _toggle_schedule_edit(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        enabled = qs.value("baseline/auto_snapshot", False, type=bool)
        if not enabled:
            # Enable immediately with default interval
            qs.setValue("baseline/auto_snapshot", True)
        every = int(qs.value("baseline/auto_snapshot_every", 3) or 3)
        self._sched_spin.setValue(every)
        self._sched_edit_widget.setVisible(True)
        self._sched_btn.setVisible(False)

    def _save_schedule(self) -> None:
        qs = QSettings("NetSentinel", "NetSentinel")
        qs.setValue("baseline/auto_snapshot", True)
        qs.setValue("baseline/auto_snapshot_every", self._sched_spin.value())
        self._sched_edit_widget.setVisible(False)
        self._sched_btn.setVisible(True)
        self._refresh_schedule_strip()

    def _cancel_schedule_edit(self) -> None:
        self._sched_edit_widget.setVisible(False)
        self._sched_btn.setVisible(True)

