"""
ui/widgets/quick_check_window.py — QuickCheckWindow (S8-2).

A compact 300x200 frameless floating window showing the current ambient
health status and the most relevant finding, without navigating to the
full app. Opened via Ctrl+Shift+H or the tray menu "Quick Check" action.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s
from ui.styles import CARD_RADIUS
from ui.widgets.device_detail_pane import _wire_close_icon

_STATE_ICON = {"green": "✓", "amber": "⚠", "red": "✗", "unknown": "○"}
_STATE_COLOUR = {"green": "GREEN", "amber": "AMBER", "red": "RED", "unknown": "TEXT_MUTED"}


class QuickCheckWindow(QFrame):
    """Standalone floating window — the app-wide verdict + top open problem."""

    def __init__(self, verdict, headline: str, problems: list,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setFixedSize(300, 200)
        self.setObjectName("quickCheckWindow")
        self.setStyleSheet(
            f"QFrame#quickCheckWindow {{ background:{_s.BG_CARD};"
            f" border:1px solid {_s.BORDER}; border-radius:{CARD_RADIUS}; }}"
        )
        self._setup_ui()
        self._icon_lbl.setText(_STATE_ICON.get(verdict.state, "○"))
        self._set_icon_style(_STATE_COLOUR.get(verdict.state, "TEXT_MUTED"))
        self._headline_lbl.setText(headline)
        top = problems[-1] if problems else {}      # oldest first, so the last is newest
        self._finding_lbl.setText(str(top.get("message") or verdict.sub_text))

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 10, 12)
        outer.setSpacing(8)

        top_row = QHBoxLayout()
        title = QLabel("Quick Check")
        title.setStyleSheet(
            f"font-size:11px; font-weight:bold; color:{_s.TEXT_SECONDARY};"
            " background:transparent; border:none; letter-spacing:1px;"
        )
        close_btn = QPushButton()
        close_btn.setFixedSize(20, 20)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _wire_close_icon(close_btn)
        close_btn.setStyleSheet(
            f"QPushButton {{ background:transparent; border:none; padding:0; }}"
            f"QPushButton:hover {{ background:transparent; }}"
            f"QPushButton:pressed {{ background:transparent; }}"
        )
        close_btn.clicked.connect(self.close)
        top_row.addWidget(title)
        top_row.addStretch()
        top_row.addWidget(close_btn)
        outer.addLayout(top_row)

        icon_row = QHBoxLayout()
        icon_row.setSpacing(10)
        self._icon_lbl = QLabel("○")
        self._icon_lbl.setFixedWidth(32)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._set_icon_style("TEXT_MUTED")
        self._headline_lbl = QLabel("Gathering health data…")
        self._headline_lbl.setWordWrap(True)
        self._headline_lbl.setStyleSheet(
            f"font-size:12px; font-weight:bold; color:{_s.TEXT_PRIMARY};"
            " background:transparent; border:none;"
        )
        icon_row.addWidget(self._icon_lbl)
        icon_row.addWidget(self._headline_lbl, 1)
        outer.addLayout(icon_row)

        finding_hdr = QLabel("TOP FINDING")
        finding_hdr.setStyleSheet(
            f"font-size:9px; color:{_s.TEXT_SECONDARY}; background:transparent;"
            " border:none; letter-spacing:1px;"
        )
        outer.addWidget(finding_hdr)

        self._finding_lbl = QLabel("—")
        self._finding_lbl.setWordWrap(True)
        self._finding_lbl.setStyleSheet(
            f"font-size:11px; color:{_s.TEXT_SECONDARY}; background:transparent; border:none;"
        )
        outer.addWidget(self._finding_lbl, 1)
        outer.addStretch()

    def _set_icon_style(self, colour_name: str) -> None:
        _s.themed_ss(self._icon_lbl, lambda cn=colour_name: (
            f"font-size:26px; font-weight:bold; color:{getattr(_s, cn)};"
            " background:transparent; border:none;"
        ))
