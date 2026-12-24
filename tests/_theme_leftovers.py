"""What still has a colour of the old theme after a theme change (used by the Dashboard children)."""
from __future__ import annotations

import re

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import QLabel, QTableWidget, QWidget

_HEX = re.compile(r"#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])")
_RGB = re.compile(r"rgba?\((\d+), ?(\d+), ?(\d+)")


def _colours(text: str) -> set:
    return ({c.upper() for c in _HEX.findall(text)}
            | {"#%02X%02X%02X" % tuple(map(int, m)) for m in _RGB.findall(text)})


def leftovers(root: QWidget, old: str, new: str) -> list[str]:
    """Widgets, words and table cells below ``root`` with a colour that only ``old`` has."""
    from ui.styles import THEMES
    gone = ({c.upper() for c in THEMES[old].values() if _HEX.fullmatch(c)}
            - _colours(" ".join(THEMES[new].values())))
    # CHART_UP is green in both themes, and has the value of the dark theme's GREEN.
    gone -= {"#4CAF50"}
    found = []
    for w in root.findChildren(QWidget):
        text = w.text() if isinstance(w, QLabel) else ""
        left = (_colours(w.styleSheet()) | (_colours(text) if "color:" in text else set())) & gone
        if left:
            found.append(f"{type(w).__name__} {w.objectName()} {text[:40]!r}: {sorted(left)}")
        if not isinstance(w, QTableWidget):
            continue
        for row in range(w.rowCount()):
            for column in range(w.columnCount()):
                item = w.item(row, column)
                for role in (Qt.ItemDataRole.ForegroundRole, Qt.ItemDataRole.BackgroundRole):
                    value = item.data(role) if item is not None else None
                    colour = value.color() if isinstance(value, QBrush) else value
                    if isinstance(colour, QColor) and colour.name().upper() in gone:
                        found.append(f"cell {item.text()[:30]!r}: {colour.name()}")
    return found
