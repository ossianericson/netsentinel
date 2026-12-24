"""Carry the colours of everything on screen over to another theme.

``styles.themed_ss()`` renders the style sheets it knows again. This module does the rest: sheets
that were set directly, colours that reached a template as a value, coloured words in rich text
and the colours of table cells. Without it a change from dark to light left page titles, buttons
and whole columns in the old theme's colours, some of them invisible, until the next start.

A colour is looked up by what it is used for, because one colour can be several tokens: in the
dark theme the body text has the same white as the label of a blue button.
"""
from __future__ import annotations

import re
from typing import Mapping

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import QApplication, QLabel, QTableWidget, QTreeWidget, QTreeWidgetItemIterator

_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}(?![0-9A-Fa-f])|rgba?\([^)]*\)")
_BLOCK = re.compile(r"\{[^{}]*\}")
_DECLARATION = re.compile(r"([a-z-]+)(\s*:\s*)([^;{}\"'>]+)")
_FILL = re.compile(r"background(?:-color)?\s*:\s*(#[0-9A-Fa-f]{6})")

#: Where tokens share a colour, the first of these is the one that was meant.
_USES = {
    "text": ("TEXT_PRIMARY", "TEXT_SECONDARY", "TEXT_MUTED", "ACCENT", "RED", "AMBER", "GREEN"),
    "text on a fill": ("WHITE", "TH_TEXT", "TEXT_SECONDARY", "ACCENT", "RED", "AMBER", "GREEN"),
    "fill": ("BG_CARD", "BG_DARK", "BG_HOVER", "BG_ALT_ROW", "ACCENT", "RED", "AMBER", "GREEN",
             "TEXT_PRIMARY", "TEXT_SECONDARY", "TEXT_MUTED"),
    "line": ("BORDER", "ACCENT", "RED", "AMBER", "GREEN", "BTN_DISABLED_BORDER",
             "TEXT_PRIMARY", "TEXT_SECONDARY", "TEXT_MUTED"),
}
#: Text on these is white in both themes.
_STRONG_FILLS = ("ACCENT", "ACCENT_DARK", "ACCENT_LITE", "RED", "AMBER", "GREEN", "VIOLET",
                 "AUDIT_RED", "TH_BG")


def _key(colour: str) -> str:
    return colour.replace(" ", "").upper()


class ThemeChange:
    """The way from one palette ({token: colour}) to another."""

    def __init__(self, old: Mapping[str, str], new: Mapping[str, str]) -> None:
        self._maps: dict = {}
        for use, first in _USES.items():
            colours = self._maps[use] = {}
            for token in (*first, *old):
                colours.setdefault(_key(old[token]), new[token])
        self._strong = {_key(old[token]) for token in _STRONG_FILLS}

    def colour(self, colour: str, use: str) -> str:
        """What ``colour`` of the old theme is in the new one; any other colour is unchanged."""
        colours = self._maps[use]
        if _key(colour) in colours:
            return colours[_key(colour)]
        parts = re.findall(r"[\d.]+", colour) if colour.startswith("rgba") else []
        if len(parts) == 4:             # styles.alpha(token, opacity)
            new = colours.get("#%02X%02X%02X" % tuple(int(p) for p in parts[:3]), "")
            if new.startswith("#"):
                r, g, b = (int(new[i:i + 2], 16) for i in (1, 3, 5))
                return f"rgba({r},{g},{b},{parts[3]})"
        return colour

    def css(self, css: str) -> str:
        """A style sheet, or a rich text, whose colours were all set for the old theme."""
        def block(text: str) -> str:
            fill = _FILL.search(text)
            on_fill = fill is not None and _key(fill.group(1)) in self._strong

            def declaration(m: re.Match) -> str:
                name = m.group(1)
                use = ("fill" if "background" in name else
                       "line" if "border" in name or name in ("gridline-color", "outline") else
                       "text on a fill" if on_fill else "text")
                return m.group(1) + m.group(2) + _COLOUR.sub(
                    lambda c: self.colour(c.group(0), use), m.group(3))
            return _DECLARATION.sub(declaration, text)

        return _BLOCK.sub(lambda m: block(m.group(0)), css) if "{" in css else block(css)

    def rendered_again(self, before: str, after: str) -> str:
        """``after``: a template that was just rendered with the new theme. A colour that did not
        change (``before``) had come into the template as a value of the old one."""
        old, new = _COLOUR.findall(before), _COLOUR.findall(after)
        if len(old) != len(new) or not any(a == b for a, b in zip(old, new)):
            return after
        moved = iter(_COLOUR.findall(self.css(after)))
        wanted = [m if a == b else b for a, b, m in zip(old, new, moved)]
        return _COLOUR.sub(lambda _m, colours=iter(wanted): next(colours), after)

    def everything(self, but: Mapping) -> None:
        """Every widget of the app; the style sheets of ``but`` are up to date already."""
        app = QApplication.instance()
        for w in app.allWidgets() if app is not None else ():
            css = "" if w in but else w.styleSheet()
            if css and (moved := self.css(css)) != css:
                w.setStyleSheet(moved)
            if isinstance(w, QLabel) and "color:" in w.text():
                w.setText(self.css(w.text()))
            elif isinstance(w, QTableWidget):
                quiet = w.blockSignals(True)        # a new colour is no edit
                for row in range(w.rowCount()):
                    for column in range(w.columnCount()):
                        item = w.item(row, column)
                        if item is not None:
                            self._cell(item.data, item.setData)
                w.blockSignals(quiet)
            elif isinstance(w, QTreeWidget):
                quiet = w.blockSignals(True)
                items = QTreeWidgetItemIterator(w)
                while (branch := items.value()) is not None:
                    for column in range(w.columnCount()):
                        self._cell(lambda role, b=branch, c=column: b.data(c, role),
                                   lambda role, value, b=branch, c=column: b.setData(c, role, value))
                    items += 1
                w.blockSignals(quiet)

    def _cell(self, read, write) -> None:
        for role, use in ((Qt.ItemDataRole.ForegroundRole, "text"),
                          (Qt.ItemDataRole.BackgroundRole, "fill")):
            value = read(role)
            colour = value.color() if isinstance(value, QBrush) else value
            if isinstance(colour, QColor) and colour.alpha() == 255:
                new = self.colour(colour.name(), use)
                if new.startswith("#") and new.upper() != colour.name().upper():
                    write(role, QBrush(QColor(new)))
