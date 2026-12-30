"""
One of the three buttons that minimise, maximise and close the window.

Windows has a font with these signs ("Segoe MDL2 Assets"), and its own title bars use it. Where that font is missing, the
same signs are drawn: as characters all three were one empty box on Linux and macOS.
"""
from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor, QFontDatabase, QPainter, QPen
from PyQt6.QtWidgets import QPushButton, QStyle

from ui import styles as _s

FONT = "Segoe MDL2 Assets"
MINIMISE, MAXIMISE, RESTORE, CLOSE = "\uE921", "\uE922", "\uE923", "\uE8BB"


@lru_cache(maxsize=1)
def _font_is_here() -> bool:
    return FONT in QFontDatabase.families()


class _ChromeButton(QPushButton):          # tools/monkey_test.py knows the buttons by this name
    def initStyleOption(self, option):
        """Without Qt's focus ring, which would bleed over the edge, as in a native title bar."""
        super().initStyleOption(option)
        option.state = option.state & ~QStyle.StateFlag.State_HasFocus
        if not _font_is_here():
            option.text = ""

    def paintEvent(self, event):
        super().paintEvent(event)
        if _font_is_here():
            return
        lit = self.underMouse() or self.isDown() or bool(self.property("ncHover"))
        with QPainter(self) as painter:
            painter.setPen(QPen(QColor(_s.WHITE if lit else _s.NAV_BAR_FG), 1.0))
            middle = QPointF(self.width() // 2 + 0.5, self.height() // 2 + 0.5)       # on the pixels, so thin lines stay sharp
            box = QRectF(middle - QPointF(5, 5), middle + QPointF(5, 5))
            sign = self.text()
            if sign == MINIMISE:
                painter.drawLine(QPointF(box.left(), middle.y()), QPointF(box.right(), middle.y()))
            elif sign == MAXIMISE:
                painter.drawRect(box)
            elif sign == RESTORE:
                painter.drawRect(box.adjusted(0, 2, -2, 0))
                painter.drawPolyline([box.topLeft() + QPointF(2, 2), box.topLeft() + QPointF(2, 0), box.topRight(),
                                      box.bottomRight() - QPointF(0, 2), box.bottomRight() - QPointF(2, 2)])
            elif sign == CLOSE:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(painter.pen().color(), 1.4))       # slanted lines look thinner
                painter.drawLine(box.topLeft(), box.bottomRight())
                painter.drawLine(box.topRight(), box.bottomLeft())
