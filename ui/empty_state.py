"""EmptyStateOverlay — zero-boilerplate empty-table placeholder.

Usage:
    EmptyStateOverlay(table, icon="◎", title="No devices found",
                      subtitle="Click Scan to begin")

The overlay positions itself over the table viewport and shows/hides
automatically as rows are added or removed.  No layout restructuring needed.
"""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ui.styles import themed_ss

# A table that is empty after a check that ran.
NOTHING_TO_LIST = ("Nothing to list", "The line above the table says what the last check found.")


class EmptyStateOverlay(QWidget):
    def __init__(self, table, icon: str = "◎", title: str = "No data",
                 subtitle: str = "", parent=None):
        super().__init__(table.viewport())
        self._table = table

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(6)
        lay.addStretch()        # centred by stretches: a centred layout clips a wrapped line (RULE-UI2)

        self._icon_lbl = QLabel(icon)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        themed_ss(
            self._icon_lbl,
            "color:{BORDER}; font-size:40px; background:transparent; border:none;",
        )

        self._title_lbl = QLabel(title)
        self._title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        themed_ss(
            self._title_lbl,
            "color:{TEXT_SECONDARY}; font-size:13px; font-weight:600;"
            "background:transparent; border:none;",
        )

        lay.addWidget(self._icon_lbl)
        lay.addWidget(self._title_lbl)

        self._sub_lbl = QLabel()
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setWordWrap(True)
        self._sub_lbl.setMaximumWidth(480)
        themed_ss(
            self._sub_lbl,
            "color:{TEXT_MUTED}; font-size:11px;"
            "background:transparent; border:none;",
        )
        lay.addWidget(self._sub_lbl)
        lay.addStretch()
        self.say(title, subtitle)

        # Watch viewport resize so overlay always fills it
        table.viewport().installEventFilter(self)

        # Watch model changes
        model = table.model()
        if model:
            model.rowsInserted.connect(self._refresh)
            model.rowsRemoved.connect(self._refresh)
            model.modelReset.connect(self._refresh)

        self._refresh()

    def say(self, title: str, subtitle: str = "") -> None:
        """Why the table is empty now. A check that could not run is not one that found nothing."""
        self._title_lbl.setText(title)
        self._sub_lbl.setText(subtitle)
        self._sub_lbl.setVisible(bool(subtitle))

    def eventFilter(self, obj, event):
        if obj is self._table.viewport() and event.type() == QEvent.Type.Resize:
            self.resize(obj.size())
        return False

    def _refresh(self):
        empty = self._table.rowCount() == 0
        self.setVisible(empty)
        if empty:
            self.resize(self._table.viewport().size())
            self.raise_()
