"""
The guided tour's card (ui/guided_tour.py) and the rings around what it points at.

Never blocks or dims anything: the card floats next to its target and the rest of the
window stays usable. It emits ``dismissed`` (×) or ``advanced`` (the action button); the
tour decides what happens next.
"""
from __future__ import annotations

from PyQt6.QtCore import (
    QRectF,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QLabel, QPushButton, QWidget
from ui.styles import (
    CANVAS_AMBER, OVERLAY_BG, OVERLAY_BG3, OVERLAY_FG2,
)
from ui import styles as _s
from ui.widgets.device_detail_pane import _wire_close_icon


class _HighlightRing(QWidget):
    """Transparent overlay that draws a bright border ring around the target widget."""

    _BORDER = 3.5   # amber ring stroke width
    _RADIUS = 8.0
    _MARGIN = 6     # extra padding around the target

    def __init__(self, target: QWidget, parent: QWidget) -> None:
        super().__init__(parent)
        self._target = target
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet("background: transparent; border: none;")
        self._update_geometry()

    def _update_geometry(self) -> None:
        p = self.parent()
        if p is None:
            return
        try:
            if not self._target.isVisible() or self._target.width() == 0:
                self.setGeometry(0, 0, 0, 0)
                return
            m = self._MARGIN
            tl = self._target.mapTo(p, self._target.rect().topLeft())
            x = tl.x() - m
            y = tl.y() - m
            w = self._target.width() + 2 * m
            h = self._target.height() + 2 * m
            # Clamp to parent bounds so the ring border is always visible inside the window
            if x < 0:
                w += x
                x = 0
            if y < 0:
                h += y
                y = 0
            # Clamp right and bottom edges — prevents the ring painting outside the
            # window as a full-width/height amber bar when a target near the edges
            # is highlighted during onboarding.
            if p.width() > 0 and x + w > p.width():
                w = p.width() - x
            if p.height() > 0 and y + h > p.height():
                h = p.height() - y
            self.setGeometry(x, y, max(0, w), max(0, h))
        except Exception:
            pass  # non-fatal — target may be unmapped or deleted

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Dark shadow ring — ensures visibility on light/white backgrounds
        b_shadow = (self._BORDER + 3) / 2
        rect_shadow = QRectF(self.rect()).adjusted(b_shadow, b_shadow, -b_shadow, -b_shadow)
        painter.setPen(QPen(QColor(0, 0, 0, 70), self._BORDER + 3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect_shadow, self._RADIUS + 1, self._RADIUS + 1)
        # Amber ring — visible on dark and blue backgrounds
        b = self._BORDER / 2
        rect = QRectF(self.rect()).adjusted(b + 1, b + 1, -(b + 1), -(b + 1))
        painter.setPen(QPen(QColor(CANVAS_AMBER), self._BORDER))
        painter.drawRoundedRect(rect, self._RADIUS, self._RADIUS)



class CoachMarkOverlay(QWidget):
    """
    Non-blocking floating hint panel — no dim overlay, no mouse interception.

    Rendered as a small card positioned next to the target widget (or bottom-right
    corner of the parent window if no target is set).
    The rest of the UI remains fully interactive at all times.
    """

    dismissed = pyqtSignal()
    advanced  = pyqtSignal()
    #: Second choice on a card that offers two (``secondary_text``); unused otherwise.
    secondary = pyqtSignal()

    _W       = 300
    _H       = 160
    _MARGIN  = 20
    _PADDING = 14

    def __init__(
        self,
        parent: QWidget,
        title: str,
        body: str,
        action_text: str,
        targets: list | None = None,
        secondary_text: str = "",
    ):
        super().__init__(parent)
        targets = targets or []
        self._position_widget = targets[0] if targets else None

        # WA_TranslucentBackground keeps corners transparent; paintEvent fills the background
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self._W, self._H)
        # Transparent stylesheet — background drawn via paintEvent so WA_Translucent works
        self.setStyleSheet("background: transparent; border: none;")

        # Highlight rings around all target widgets (primary + any extras).
        # All rings are parented to the main window (parent) so they render
        # above every intermediate panel and are never clipped by the flyout
        # or any other sibling widget.  mapTo(main_window, …) traverses the
        # full hierarchy and gives correct absolute coordinates.
        self._rings: list[_HighlightRing] = []
        for tw in targets:
            try:
                self._rings.append(_HighlightRing(tw, parent))
            except Exception:
                pass  # non-fatal

        # Title
        title_lbl = QLabel(title, self)
        title_lbl.setGeometry(self._PADDING, self._PADDING,
                               self._W - 2 * self._PADDING - 28, 22)
        _s.themed_ss(title_lbl, "QLabel {{ background: transparent; border: none;"
            " color: {WHITE}; font-size: 13px; font-weight: 600; }}")

        # Body
        body_lbl = QLabel(body, self)
        body_lbl.setGeometry(self._PADDING, 42,
                              self._W - 2 * self._PADDING, 72)
        body_lbl.setWordWrap(True)
        body_lbl.setStyleSheet(
            f"QLabel {{ background: transparent; border: none;"
            f" color: {OVERLAY_FG2}; font-size: 11px; line-height: 1.4; }}"
        )

        # dismiss button
        close_btn = QPushButton(self)
        close_btn.setGeometry(self._W - 32, 4, 28, 28)
        _wire_close_icon(close_btn, "STATUS_OFFLINE")
        _s.themed_ss(close_btn, "QPushButton {{ background: transparent; border: none; }}"
            "QPushButton:hover {{ background: transparent; }}"
            "QPushButton:pressed {{ background: transparent; }}")
        close_btn.clicked.connect(self.dismissed)

        action_btn = QPushButton(action_text, self)
        action_btn.setGeometry(self._W - self._PADDING - 96, self._H - 40, 96, 28)
        # Its own padding: the app's 14 px on each side cut "Start Scan →" short (RULE-QSS5).
        _s.themed_ss(action_btn, "QPushButton {{ background: {OVERLAY_BLUE}; border: none; border-radius: 5px;"
            " color: {WHITE}; font-size: 11px; font-weight: 600; padding: 0 4px; }}"
            "QPushButton:hover {{ background: {OVERLAY_BLUE2}; color: {WHITE}; }}"
            "QPushButton:pressed {{ background: {ACCENT_DARK}; color: {WHITE}; }}")
        action_btn.clicked.connect(self.advanced)

        if secondary_text:
            sec_btn = QPushButton(secondary_text, self)
            # Two choices share the row: widen both to the card's width (the single-button
            # layout above keeps its 96 px).
            action_btn.setGeometry(self._W - self._PADDING - 124, self._H - 40, 124, 28)
            sec_btn.setGeometry(self._PADDING, self._H - 40, self._W - 2 * self._PADDING - 124 - 8, 28)
            _s.themed_ss(sec_btn, "QPushButton {{ background: transparent; border: 1px solid {OVERLAY_FG2};"
                " border-radius: 5px; color: {WHITE}; font-size: 11px; padding: 0 4px; }}"
                "QPushButton:hover {{ border-color: {WHITE}; }}"
                "QPushButton:pressed {{ background: {ACCENT_DARK}; }}")
            sec_btn.clicked.connect(self.secondary)

        # Position-tracking timer — keeps ring and card in sync if the button
        # moves after the mark is shown (e.g. a notification pushes it down).
        self._track_timer = QTimer(self)
        self._track_timer.setInterval(100)
        self._track_timer.timeout.connect(self._sync_positions)

        self._position()

    def show_animated(self) -> None:
        # Show rings immediately so they are visible as soon as possible.
        # ring.show() may queue a LayoutRequest on the button container
        # (since the ring is an unmanaged child of that container), which
        # nudges the button's final position asynchronously.  We defer the
        # geometry refresh and card placement to the next event-loop tick so
        # that LayoutRequest fires first — guaranteeing ring and card both
        # see the same settled button position (no ring/card mismatch).
        for ring in self._rings:
            ring.show()
        _t = QTimer(self)
        _t.setSingleShot(True)
        _t.timeout.connect(self._finish_show)
        _t.start(0)

    def _sync_positions(self) -> None:
        """Re-sync ring geometries and card position to the current button location."""
        for ring in self._rings:
            ring._update_geometry()
            ring.raise_()
        self._position()

    def _finish_show(self) -> None:
        """Called on next event-loop tick after show_animated(); button is settled."""
        self._sync_positions()
        self.show()
        self.raise_()
        self._track_timer.start()

    def close_card(self) -> None:
        """Take the card and its rings off the screen at once."""
        self._track_timer.stop()
        for ring in self._rings:
            ring.hide()
            ring.deleteLater()
        self._rings = []
        self.hide()
        self.deleteLater()

    def _position(self) -> None:
        """Place the card next to its first target, or bottom-right without one."""
        p = self.parent()
        if p is None:
            return
        pw, ph = p.width(), p.height()
        m = self._MARGIN

        ref = self._position_widget
        if ref is not None:
            try:
                if ref.isVisible() and ref.width() > 0:
                    tl = ref.mapTo(p, ref.rect().topLeft())
                    tx, ty = tl.x(), tl.y()
                    tw_w, tw_h = ref.width(), ref.height()

                    below = (tx + tw_w // 2 - self._W // 2,  ty + tw_h + m)
                    right = (tx + tw_w + m,                   ty + tw_h // 2 - self._H // 2)
                    left  = (tx - self._W - m,                ty + tw_h // 2 - self._H // 2)
                    above = (tx + tw_w // 2 - self._W // 2,  ty - self._H - m)

                    # Order: below → right → left → above; fallback = clamped below
                    candidates = [below, right, left, above]
                    for cx, cy in candidates:
                        if m <= cx and cx + self._W <= pw - m and m <= cy and cy + self._H <= ph - m:
                            self.move(cx, cy)
                            return

                    cx = max(m, min(below[0], pw - self._W - m))
                    cy = max(m, min(below[1], ph - self._H - m))
                    self.move(cx, cy)
                    return
            except Exception:
                pass  # target may be deleted or unmapped; fall through

        # Default: bottom-right corner
        self.move(pw - self._W - m, ph - self._H - m)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        # Solid dark background with rounded corners
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(OVERLAY_BG))
        painter.drawRoundedRect(rect, 12.0, 12.0)
        # Border
        painter.setPen(QPen(QColor(OVERLAY_BG3), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 12.0, 12.0)
