"""
MaintenancePage — UI for managing maintenance windows.

Allows users to define time-bounded suppression windows per host (or all hosts).
While a window is active, alerts for the covered hosts are silently dropped.

Features:
  - KPI tiles: active windows, next expiry, suppressed alerts
  - Windows table: label, hosts, start, end, status (Active / Scheduled / Expired)
  - Add / Edit / Delete / Disable controls
  - Suppression log (last 500 suppressed alerts)
  - Persistence via QSettings key "maintenance/windows_json"
  - Auto-purge windows expired > 7 days ago on page load

Architecture rules:
  • All colours from ui/styles — no hardcoded hex values.
  • MaintenanceWindowManager injected via set_manager().
  • QSettings used for persistence.
"""
from __future__ import annotations

import time
from typing import Optional

from PyQt6.QtCore import Qt, QSettings, QTimer, pyqtSlot
from PyQt6.QtWidgets import (
    QCheckBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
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
from PyQt6.QtCore import QDateTime

from ui import styles as _s
from modules.maintenance_window import (
    MaintenanceWindow, MaintenanceWindowManager,
)
from ui.widgets.context_menu import install_copy_menu
from ui.widgets.empty_state_card import EmptyStateCard
from ui.dialog_utils import run_dialog


# ── Helpers ───────────────────────────────────────────────────────────────────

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


def _btn(text: str, primary: bool = False, danger: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(26)
    if primary:
        _s.themed_ss(b, "QPushButton{{background:{ACCENT};color:{WHITE};border:none;"
            "border-radius:2px;padding:0 14px;font-size:11px;font-weight:bold;}}"
            "QPushButton:hover{{background:{ACCENT_DARK};color:{WHITE};}}"
            "QPushButton:pressed{{background:{ACCENT_DARK};color:{WHITE};}}"
            "QPushButton:disabled{{background:{BORDER};color:{TEXT_SECONDARY};}}")
    elif danger:
        _s.themed_ss(b, "QPushButton{{background:{BG_CARD};color:{RED};border:1px solid {RED};"
            "border-radius:2px;padding:0 12px;font-size:11px;}}"
            "QPushButton:hover{{background:{RED};color:{WHITE};}}"
            "QPushButton:pressed{{background:{RED};color:{WHITE};}}")
    else:
        _s.themed_ss(b, "QPushButton{{background:{BG_CARD};color:{TEXT_SECONDARY};border:1px solid {BORDER};"
            "border-radius:2px;padding:0 12px;font-size:11px;}}"
            "QPushButton:hover{{color:{ACCENT};border-color:{ACCENT};background:{BG_CARD};}}"
            "QPushButton:pressed{{color:{ACCENT};border-color:{ACCENT};background:{BG_CARD};}}"
            "QPushButton:disabled{{color:{BORDER};}}")
    return b


def _window_status(w: MaintenanceWindow) -> tuple[str, str]:
    """Return (status_text, color)."""
    if not w.active:
        return "Disabled", _s.TEXT_SECONDARY
    if w.daily_start_hour is not None and w.daily_end_hour is not None:
        # Recurring window -- absolute start_ts/end_ts are dummy/ignored
        # (see MaintenanceWindow.is_currently_active docstring); status can
        # only ever be Active-now or Recurring (never Expired/Scheduled,
        # which describe a one-off window that has passed or not begun yet).
        return ("Active", _s.GREEN) if w.is_currently_active else ("Recurring", _s.AMBER)
    now = int(time.time())
    if w.end_ts < now:
        return "Expired", _s.TEXT_SECONDARY
    if w.start_ts > now:
        return "Scheduled", _s.AMBER
    return "Active", _s.GREEN


# ── Add/Edit dialog ───────────────────────────────────────────────────────────

class _WindowDialog(QDialog):
    """Modal dialog for creating or editing a MaintenanceWindow."""

    def __init__(self, window: Optional[MaintenanceWindow] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add Maintenance Window" if window is None else "Edit Maintenance Window")
        self.setFixedWidth(460)
        _s.themed_ss(self, "background:{BG_CARD};color:{TEXT_PRIMARY};font-size:11px;")

        form = QFormLayout(self)
        form.setSpacing(10)
        form.setContentsMargins(16, 16, 16, 16)
        self._form = form

        _lineedit_ss = (
            "QLineEdit{{background:{BG_CARD};color:{TEXT_PRIMARY};border:1px solid {BORDER};"
            "border-radius:2px;padding:0 6px;font-size:11px;}}"
        )

        self._label = QLineEdit(window.label if window else "")
        self._label.setPlaceholderText("e.g. Router firmware upgrade")
        _s.themed_ss(self._label, _lineedit_ss)
        form.addRow("Label:", self._label)

        self._hosts = QLineEdit(", ".join(window.hosts) if window else "")
        self._hosts.setPlaceholderText("192.168.1.1, 10.0.0.1  (blank = all hosts)")
        _s.themed_ss(self._hosts, _lineedit_ss)
        form.addRow("Hosts:", self._hosts)

        now_qt = QDateTime.currentDateTime()
        self._start = QDateTimeEdit(now_qt)
        self._start.setDisplayFormat("yyyy-MM-dd HH:mm")
        self._start.setCalendarPopup(True)
        if window:
            self._start.setDateTime(QDateTime.fromSecsSinceEpoch(window.start_ts))
        form.addRow("Start:", self._start)

        end_default = QDateTime.fromSecsSinceEpoch(
            window.end_ts if window else int(time.time()) + 3600
        )
        self._end = QDateTimeEdit(end_default)
        self._end.setDisplayFormat("yyyy-MM-dd HH:mm")
        self._end.setCalendarPopup(True)
        self._end_row_label = QLabel("End:")
        form.addRow(self._end_row_label, self._end)

        is_recurring = bool(window and window.daily_start_hour is not None and window.daily_end_hour is not None)

        self._recurring_chk = QCheckBox("Recurring daily window (e.g. nightly quiet hours)")
        self._recurring_chk.setChecked(is_recurring)
        self._recurring_chk.toggled.connect(self._on_recurring_toggled)
        form.addRow("", self._recurring_chk)

        self._recur_start_hour = QSpinBox()
        self._recur_start_hour.setRange(0, 23)
        self._recur_start_hour.setValue(window.daily_start_hour if is_recurring else 22)
        self._recur_start_hour.setFixedWidth(_s.SPINBOX_WIDTH_PLAIN)
        # background-color/color/font-size ONLY -- the global MAIN_STYLE QSpinBox
        # rule has border/padding, which makes the +/- buttons unclickable under
        # windows11 (see style_spinbox() docstring) -- override it here.
        _s.themed_ss(self._recur_start_hour, "QSpinBox {{ background:{BG_CARD}; font-size:11px; color:{TEXT_PRIMARY}; }}")
        _s.style_spinbox(self._recur_start_hour)
        self._recur_start_row_label = QLabel("Daily start hour (0-23):")
        form.addRow(self._recur_start_row_label, self._recur_start_hour)

        self._recur_end_hour = QSpinBox()
        self._recur_end_hour.setRange(0, 23)
        self._recur_end_hour.setValue(window.daily_end_hour if is_recurring else 7)
        self._recur_end_hour.setFixedWidth(_s.SPINBOX_WIDTH_PLAIN)
        _s.themed_ss(self._recur_end_hour, "QSpinBox {{ background:{BG_CARD}; font-size:11px; color:{TEXT_PRIMARY}; }}")
        _s.style_spinbox(self._recur_end_hour)
        self._recur_end_row_label = QLabel("Daily end hour (0-23):")
        form.addRow(self._recur_end_row_label, self._recur_end_hour)

        self._on_recurring_toggled(is_recurring)

        self._active = QCheckBox("Enabled")
        self._active.setChecked(window.active if window else True)
        form.addRow("", self._active)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._validate)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _on_recurring_toggled(self, recurring: bool) -> None:
        self._form.setRowVisible(self._start, not recurring)
        self._form.setRowVisible(self._end, not recurring)
        self._form.setRowVisible(self._recur_start_hour, recurring)
        self._form.setRowVisible(self._recur_end_hour, recurring)

    def _validate(self):
        if not self._label.text().strip():
            QMessageBox.warning(self, "Validation", "Label is required.")
            return
        if self._recurring_chk.isChecked():
            if self._recur_start_hour.value() == self._recur_end_hour.value():
                QMessageBox.warning(self, "Validation", "Daily start and end hour must differ.")
                return
        elif self._end.dateTime() <= self._start.dateTime():
            QMessageBox.warning(self, "Validation", "End time must be after start time.")
            return
        self.accept()

    def get_window(self, existing_id: str = "") -> MaintenanceWindow:
        hosts_raw = self._hosts.text().strip()
        hosts = [h.strip() for h in hosts_raw.split(",") if h.strip()] if hosts_raw else []
        recurring = self._recurring_chk.isChecked()
        return MaintenanceWindow(
            id=existing_id or "",
            label=self._label.text().strip(),
            hosts=hosts,
            start_ts=self._start.dateTime().toSecsSinceEpoch(),
            end_ts=self._end.dateTime().toSecsSinceEpoch(),
            active=self._active.isChecked(),
            daily_start_hour=self._recur_start_hour.value() if recurring else None,
            daily_end_hour=self._recur_end_hour.value() if recurring else None,
        )


# ── Main page ─────────────────────────────────────────────────────────────────

def persist_windows(manager: MaintenanceWindowManager) -> None:
    """Save every maintenance window — shared with What's Wrong?'s settle window."""
    QSettings("NetSentinel", "NetSentinel").setValue("maintenance/windows_json", manager.to_json())


class MaintenancePage(QWidget):
    """Maintenance window management page."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("contentArea")
        self._manager: Optional[MaintenanceWindowManager] = None
        self._content_stack = None  # set during __init__ below

        # Auto-refresh timer (updates Active/Scheduled/Expired status every
        # minute) — deliberately NOT started here (RULE-WIN18). The lazy
        # page-builder constructs this page shortly after startup whether or not
        # the user ever opens it, so a timer started at construction rebuilds
        # the whole table for the entire session on a page nobody has looked at.
        # showEvent() starts it; hideEvent() stops it.
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._refresh_table)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        outer.addWidget(_page_header(
            "Maintenance Windows",
            "Suppress alerts for selected hosts during planned maintenance",
        ))

        self._kpi_active    = _kpi_tile("Active",     "—", "GREEN")
        self._kpi_scheduled = _kpi_tile("Scheduled",  "—", "AMBER")
        self._kpi_suppressed = _kpi_tile("Suppressed", "—", "RED")
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        for w in (self._kpi_active, self._kpi_scheduled, self._kpi_suppressed):
            kpi_row.addWidget(w)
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
        il.addWidget(self._build_windows_card())
        il.addWidget(self._build_log_card())
        il.addStretch()
        scroll.setWidget(inner)

        # ── Empty state + content stack ───────────────────────────────────────
        from PyQt6.QtWidgets import QStackedWidget
        self._content_stack = QStackedWidget()

        _empty = EmptyStateCard(
            icon="◈",
            title="Maintenance Windows",
            what_it_shows=(
                "Scheduled suppression windows — while a window is active, alerts for "
                "selected hosts are silently dropped so planned work doesn't flood your inbox."
            ),
            why_it_matters=(
                "Without maintenance windows, every restart or config change during planned "
                "work triggers false alerts. One window removes all that noise."
            ),
            btn_label="Add Maintenance Window",
        )
        _empty.clicked.connect(self._add_window)
        self._content_stack.addWidget(_empty)   # index 0 — empty state
        self._content_stack.addWidget(scroll)   # index 1 — content
        outer.addWidget(self._content_stack, 1)

    # ── Windows card ──────────────────────────────────────────────────────────

    def _build_windows_card(self) -> QWidget:
        card, bl = _card("Maintenance Windows")

        self._win_table = QTableWidget(0, 6)
        self._win_table.setHorizontalHeaderLabels(
            ["Label", "Hosts", "Start", "End", "Duration", "Status"]
        )
        self._win_table.horizontalHeader().setStretchLastSection(False)
        self._win_table.horizontalHeader().setSectionResizeMode(
            0, __import__("PyQt6.QtWidgets", fromlist=["QHeaderView"]).QHeaderView.ResizeMode.Stretch
        )
        self._win_table.verticalHeader().setVisible(False)
        self._win_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._win_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._win_table.setAlternatingRowColors(True)
        self._win_table.setFixedHeight(200)
        _s.themed_ss(self._win_table, "QTableWidget{{border:none;font-size:11px;color:{TEXT_PRIMARY};"
            "gridline-color:{BORDER};alternate-background-color:{BG_ALT_ROW};}}"
            "QHeaderView::section{{background:{TH_BG};color:{TH_TEXT};"
            "font-size:10px;font-weight:bold;padding:3px 5px;border:none;}}"
            "QTableWidget::item{{padding:2px 5px;}}")
        for w, col in zip((0, 140, 130, 130, 70), range(1, 6)):
            self._win_table.setColumnWidth(col, w)

        def _win_copy_label():
            r = self._win_table.currentRow()
            if r >= 0:
                it = self._win_table.item(r, 0)
                if it:
                    from PyQt6.QtWidgets import QApplication as _QApp
                    _QApp.clipboard().setText(it.text())

        def _win_delete():
            self._delete_window()

        def _win_edit():
            self._edit_window()

        install_copy_menu(self._win_table, [
            ("separator",      None),
            ("Copy label",     _win_copy_label),
            ("separator",      None),
            ("Edit window",    _win_edit),
            ("separator",      None),
            ("Delete window",  _win_delete),
        ])

        bl.addWidget(self._win_table)

        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        btn_add    = _btn("+ Add Window", primary=True)
        btn_edit   = _btn("Edit")
        btn_delete = _btn("Delete", danger=True)
        btn_add.clicked.connect(self._add_window)
        btn_edit.clicked.connect(self._edit_window)
        btn_delete.clicked.connect(self._delete_window)
        action_row.addWidget(btn_add)
        action_row.addWidget(btn_edit)
        action_row.addWidget(btn_delete)
        action_row.addStretch()
        bl.addLayout(action_row)
        return card

    # ── Suppression log card ──────────────────────────────────────────────────

    def _build_log_card(self) -> QWidget:
        card, bl = _card("Suppression Log")

        self._log_table = QTableWidget(0, 5)
        self._log_table.setHorizontalHeaderLabels(
            ["Time", "Window", "Host", "Severity", "Alert"]
        )
        self._log_table.horizontalHeader().setStretchLastSection(True)
        self._log_table.verticalHeader().setVisible(False)
        self._log_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._log_table.setAlternatingRowColors(True)
        self._log_table.setFixedHeight(180)
        _s.themed_ss(self._log_table, "QTableWidget{{border:none;font-size:11px;color:{TEXT_PRIMARY};"
            "gridline-color:{BORDER};alternate-background-color:{BG_ALT_ROW};}}"
            "QHeaderView::section{{background:{TH_BG};color:{TH_TEXT};"
            "font-size:10px;font-weight:bold;padding:3px 5px;border:none;}}"
            "QTableWidget::item{{padding:2px 5px;}}")
        for w, col in zip((110, 140, 120, 70), range(4)):
            self._log_table.setColumnWidth(col, w)

        def _log_copy_alert():
            r = self._log_table.currentRow()
            if r >= 0:
                it = self._log_table.item(r, 4)
                if it:
                    from PyQt6.QtWidgets import QApplication as _QApp
                    _QApp.clipboard().setText(it.text())

        install_copy_menu(self._log_table, [
            ("separator",    None),
            ("Copy alert",   _log_copy_alert),
        ])

        bl.addWidget(self._log_table)

        btn_row = QHBoxLayout()
        btn_refresh = _btn("Refresh Log")
        btn_clear   = _btn("Clear Log")
        btn_refresh.clicked.connect(self._refresh_log)
        btn_clear.clicked.connect(self._clear_log)
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        bl.addLayout(btn_row)
        return card

    # ── Manager injection ─────────────────────────────────────────────────────

    def set_manager(self, manager: MaintenanceWindowManager) -> None:
        self._manager = manager
        self._load()

    # ── Persistence ───────────────────────────────────────────────────────────

    def _save(self) -> None:
        if self._manager is None:
            return
        persist_windows(self._manager)

    def _load(self) -> None:
        if self._manager is None:
            return
        qs = QSettings("NetSentinel", "NetSentinel")
        raw = qs.value("maintenance/windows_json", "[]")
        self._manager.load_from_json(raw)
        self._manager.purge_expired(older_than_days=7)
        self._refresh_table()
        self._update_kpis()

    # ── Table refresh ─────────────────────────────────────────────────────────

    @pyqtSlot()
    def _refresh_table(self) -> None:
        if self._manager is None:
            return
        from PyQt6.QtGui import QColor
        self._win_table.setRowCount(0)
        windows = self._manager.get_windows()
        for w in windows:
            row = self._win_table.rowCount()
            self._win_table.insertRow(row)
            hosts_str  = ", ".join(w.hosts) if w.hosts else "(all hosts)"
            if w.daily_start_hour is not None and w.daily_end_hour is not None:
                start_str = f"Daily {w.daily_start_hour:02d}:00"
                end_str   = f"Daily {w.daily_end_hour:02d}:00"
                span_h    = (w.daily_end_hour - w.daily_start_hour) % 24
                dur_str   = f"{span_h} h/day"
            else:
                start_str  = time.strftime("%Y-%m-%d %H:%M", time.localtime(w.start_ts))
                end_str    = time.strftime("%Y-%m-%d %H:%M", time.localtime(w.end_ts))
                dur_str    = f"{w.duration_minutes} min"
            status, color = _window_status(w)
            for col, val in enumerate([w.label, hosts_str, start_str, end_str, dur_str, status]):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, w.id)
                if col == 5:
                    item.setForeground(QColor(color))
                self._win_table.setItem(row, col, item)
        self._update_kpis()
        if self._content_stack is not None:
            self._content_stack.setCurrentIndex(1 if windows else 0)

    def _update_kpis(self) -> None:
        if self._manager is None:
            return
        now = int(time.time())
        windows = self._manager.get_windows()
        active    = sum(1 for w in windows if w.is_currently_active)
        scheduled = sum(1 for w in windows if w.active and w.start_ts > now)
        suppressed = len(self._manager.get_suppression_log())
        for tile, val, col_name in [
            (self._kpi_active,     str(active),    "GREEN" if active else "TEXT_SECONDARY"),
            (self._kpi_scheduled,  str(scheduled), "AMBER" if scheduled else "TEXT_SECONDARY"),
            (self._kpi_suppressed, str(suppressed), "RED" if suppressed else "TEXT_SECONDARY"),
        ]:
            lbl = tile.findChild(QLabel, "kpi_val")
            if lbl:
                lbl.setText(val)
                _s.themed_ss(lbl, lambda cn=col_name: (
                    f"color:{getattr(_s, cn)};font-size:22px;font-weight:bold;"
                ))

    # ── CRUD actions ──────────────────────────────────────────────────────────

    @pyqtSlot()
    def _add_window(self) -> None:
        dlg = _WindowDialog(parent=self)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        w = dlg.get_window()
        if self._manager:
            self._manager.add_window(w)
            self._save()
            self._refresh_table()

    @pyqtSlot()
    def _edit_window(self) -> None:
        wid = self._selected_window_id()
        if not wid or self._manager is None:
            return
        existing = next((w for w in self._manager.get_windows() if w.id == wid), None)
        if existing is None:
            return
        dlg = _WindowDialog(window=existing, parent=self)
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return
        updated = dlg.get_window(existing_id=wid)
        self._manager.update_window(updated)
        self._save()
        self._refresh_table()

    @pyqtSlot()
    def _delete_window(self) -> None:
        wid = self._selected_window_id()
        if not wid or self._manager is None:
            return
        reply = QMessageBox.question(
            self, "Delete Window", "Delete the selected maintenance window?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._manager.remove_window(wid)
        self._save()
        self._refresh_table()

    def _selected_window_id(self) -> Optional[str]:
        rows = self._win_table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self._win_table.item(rows[0].row(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    # ── Log actions ───────────────────────────────────────────────────────────

    @pyqtSlot()
    def _refresh_log(self) -> None:
        if self._manager is None:
            return
        from PyQt6.QtGui import QColor
        entries = self._manager.get_suppression_log()
        self._log_table.setRowCount(0)
        _sev_color = {"CRITICAL": _s.RED, "WARNING": _s.AMBER, "INFO": _s.ACCENT}
        for e in reversed(entries):
            row = self._log_table.rowCount()
            self._log_table.insertRow(row)
            ts_str = time.strftime("%H:%M:%S", time.localtime(e.ts))
            for col, val in enumerate([ts_str, e.window_label, e.host, e.severity, e.message]):
                item = QTableWidgetItem(str(val))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if col == 3:
                    item.setForeground(QColor(_sev_color.get(e.severity, _s.TEXT_PRIMARY)))
                self._log_table.setItem(row, col, item)

    @pyqtSlot()
    def _clear_log(self) -> None:
        if self._manager:
            self._manager.clear_suppression_log()
        self._log_table.setRowCount(0)
        self._update_kpis()

    # ── Timer lifecycle ───────────────────────────────────────────────────────

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._timer.isActive():
            self._timer.start()

    def hideEvent(self, event) -> None:
        """Stop the auto-refresh while the page isn't visible (RULE-WIN15)."""
        self._timer.stop()
        super().hideEvent(event)
