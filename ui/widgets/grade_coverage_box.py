"""
Network Grade coverage — what a grade did NOT measure, and how to measure it.

G1 a/b (product-surface audit 2026-12-08). A grade covers only the checks that ran. Below
``MIN_CHECKS_FOR_GRADE`` (modules.network_benchmark) it is stored as "N/A" and has no
letter. This module holds:

  • ``grade_letter()`` / ``is_graded()`` — the one place every grade surface (Home ring,
    Dashboard pill and tile, Monitor Overview, tray, Network Grade page) turns "N/A" into
    "—" in a neutral colour instead of slicing it to "N" and painting it red.
  • ``GradeCoverageBox`` — the "Not measured (n)" list under the verdict. Rows are grouped
    by the tool that fills them, so one button can fill several checks.
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ui import styles as _s
from ui.nav.labels import NavLabel as L

NO_GRADE = "N/A"
NO_GRADE_TEXT = "—"


def is_graded(grade: Optional[str]) -> bool:
    """True for a real letter; False for "N/A" (too few checks), "", None."""
    return bool(grade) and grade != NO_GRADE


def grade_letter(grade: Optional[str]) -> str:
    """The letter to display: "A".."F", or "—" when there is no grade."""
    return grade[:1].upper() if is_graded(grade) else NO_GRADE_TEXT  # type: ignore[index]


def coverage_text(measured: int, total: int) -> str:
    """'6 of 8 checks', or 'all 8 checks'."""
    return f"all {total} checks" if measured >= total else f"{measured} of {total} checks"


def score_line(grade: str, score: float, measured: int, total: int) -> str:
    """The Network Grade page's score line."""
    if not is_graded(grade):
        return "Not enough data"
    return f"Score: {score:.0f}/100 · {coverage_text(measured, total)}"


# Action kinds for a group's button.
NAVIGATE = "navigate"
HEALTH_CHECK = "health_check"
SPEED_TEST = "speed_test"

# (dimension names, hint, button text, action kind, nav target) — order is display order.
_GROUPS: Tuple[Tuple[Tuple[str, ...], str, str, str, str], ...] = (
    (("Connection Uptime", "Average Latency", "Jitter (Call Quality)"),
     "Needs the Network Logger running for a while",
     "Open Network Logger →", NAVIGATE, L.NETWORK_LOGGER),
    (("DNS Response Speed",),
     "Measured by the Health Check (it also fills Latency)",
     "Run Health Check", HEALTH_CHECK, ""),
    (("Download Speed",),
     "Needs a Speed Test from the last 7 days",
     "Run Speed Test", SPEED_TEST, ""),
    (("Network Device Safety",),
     "Needs Device Risk Score, after a device scan",
     "Open Device Risk Score →", NAVIGATE, L.DEVICE_RISK_SCORE),
    (("Spanning Tree (STP) Health",),
     "Rogue Bridge (STP) scan",
     "Open Rogue Bridge (STP) →", NAVIGATE, L.ROGUE_BRIDGE_STP),
    (("Broadcast Storm Level",),
     "Broadcast Storm scan",
     "Open Broadcast Storm →", NAVIGATE, L.BROADCAST_STORM),
)


def group_missing(skipped: Sequence[str]) -> List[Tuple[List[str], str, str, str, str]]:
    """Group skipped dimension names by the tool that fills them.

    Returns [(names, hint, button_text, action, target)]. A name no group knows gets a
    row of its own with no button, so nothing missing is ever dropped silently."""
    left = list(skipped)
    rows = []
    for names, hint, btn, action, target in _GROUPS:
        hit = [n for n in names if n in left]
        if hit:
            rows.append((hit, hint, btn, action, target))
            left = [n for n in left if n not in hit]
    for name in left:
        rows.append(([name], "", "", "", ""))
    return rows


class GradeCoverageBox(QFrame):
    """The "Not measured (n)" list. Hidden when every check ran."""

    navigate_to = pyqtSignal(str)
    health_check_requested = pyqtSignal()
    speed_test_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("gradeCoverageBox")
        _s.themed_ss(self, lambda: _s.qss_frame("gradeCoverageBox", radius=4))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        self._title = QLabel("")
        _s.themed_ss(self._title, lambda: _s.qss_label(_s.TEXT_PRIMARY, 11, weight="bold"))
        lay.addWidget(self._title)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(2)
        lay.addLayout(self._rows)
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        _s.themed_ss(self.status_label, lambda: _s.qss_muted_label(11))
        lay.addWidget(self.status_label)
        self.status_label.setVisible(False)
        self._health_btn: Optional[QPushButton] = None
        self._health_running = False
        self._speed_btn: Optional[QPushButton] = None
        self._speed_running = False
        self.setVisible(False)

    # ── Public API ─────────────────────────────────────────────────────────────

    def set_skipped(self, skipped: Sequence[str]) -> None:
        """Rebuild the list for one grade's skipped dimension names."""
        while self._rows.count():
            item = self._rows.takeAt(0)
            w = item.widget() if item is not None else None
            if w is not None:
                w.deleteLater()
        self._health_btn = None
        self._speed_btn = None
        self.status_label.setVisible(False)
        self._title.setText(f"Not measured ({len(skipped)})")
        for names, hint, btn_text, action, target in group_missing(skipped):
            self._rows.addWidget(self._make_row(names, hint, btn_text, action, target))
        self.setVisible(bool(skipped))
        self.set_health_check_running(self._health_running)
        self.set_speed_test_running(self._speed_running)

    def set_health_check_running(self, running: bool) -> None:
        self._health_running = running
        if self._health_btn is not None:
            self._health_btn.setEnabled(not running)
            self._health_btn.setText("Running Health Check…" if running else "Run Health Check")

    def set_speed_test_running(self, running: bool) -> None:
        self._speed_running = running
        if self._speed_btn is not None:
            self._speed_btn.setEnabled(not running)
            self._speed_btn.setText("Running Speed Test…" if running else "Run Speed Test")

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    # ── Internals ──────────────────────────────────────────────────────────────

    def _make_row(self, names: List[str], hint: str, btn_text: str,
                  action: str, target: str) -> QWidget:
        row = QWidget()
        row.setObjectName("gradeCoverageRow")
        row.setStyleSheet("QWidget#gradeCoverageRow { background: transparent; }")
        row.setProperty("names", ", ".join(names))
        row.setProperty("button", btn_text)
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(0)
        name_lbl = QLabel(", ".join(names))
        _s.themed_ss(name_lbl, lambda: _s.qss_label(_s.TEXT_PRIMARY, 11))
        text.addWidget(name_lbl)
        if hint:
            hint_lbl = QLabel(hint)
            _s.themed_ss(hint_lbl, lambda: _s.qss_muted_label(10))
            text.addWidget(hint_lbl)
        h.addLayout(text, 1)
        if btn_text:
            btn = QPushButton(btn_text)
            btn.setObjectName("btnNetRefresh")
            btn.setMinimumWidth(210)  # one column of buttons, whatever the label length
            if action == HEALTH_CHECK:
                btn.clicked.connect(self.health_check_requested)
                self._health_btn = btn
            elif action == SPEED_TEST:
                btn.clicked.connect(self.speed_test_requested)
                self._speed_btn = btn
            else:
                btn.clicked.connect(lambda _=False, t=target: self.navigate_to.emit(t))
            h.addWidget(btn)
        return row
