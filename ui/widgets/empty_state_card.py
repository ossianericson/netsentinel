"""
EmptyStateCard — reusable empty state widget (Sprint A2).

Structure:
    [icon]
    Title
    [the fields that the button reads, if any]
    [the one button that fills the page]   or a note, on a page that fills by itself

    What this page shows
    One sentence describing the data visible after a scan.

    Why it matters
    One sentence on the problem it helps catch.

Without ``btn_label`` the card has no button: the page fills by itself (``note`` says so), or
the button that fills it is on the page already. A button that does nothing never stands here.

Usage::

    from ui.widgets.empty_state_card import EmptyStateCard

    card = EmptyStateCard(
        icon="◆",
        title="Device Inventory",
        what_it_shows="Every device connected to your network — phones, laptops, smart TVs, routers — with IP, MAC, and manufacturer.",
        why_it_matters="You can't secure a device you don't know exists.",
        btn_label="Scan Network",
    )
    card.clicked.connect(self.scan_requested.emit)
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui import styles as _s


class EmptyStateCard(QWidget):
    """
    Informative empty state shown when a page has no scan data yet.

    Signals
    -------
    clicked : ()
        Emitted when the CTA button is clicked.
    """

    clicked = pyqtSignal()

    def __init__(
        self,
        icon: str,
        title: str,
        what_it_shows: str,
        why_it_matters: str,
        btn_label: str = "",
        parent: QWidget | None = None,
        *,
        note: str = "",
        fields: tuple = (),
    ) -> None:
        super().__init__(parent)
        self._build(icon, title, what_it_shows, why_it_matters, btn_label, note, fields)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build(
        self,
        icon: str,
        title: str,
        what_it_shows: str,
        why_it_matters: str,
        btn_label: str,
        note: str,
        fields: tuple,
    ) -> None:
        # On a short page (the Tips panel open, a panel below it) the card scrolls: neither
        # its sentences nor the page's bottom edge are cut.
        host = QVBoxLayout(self)
        host.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("emptyStateScroll")
        scroll.viewport().setObjectName("emptyStateViewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("emptyStateBody")
        scroll.setStyleSheet(
            "QScrollArea#emptyStateScroll, QWidget#emptyStateViewport, QWidget#emptyStateBody"
            " { background: transparent; border: none; }")
        scroll.setWidget(body)
        host.addWidget(scroll)

        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch()

        # Card frame
        # By its name: a frame for every QWidget in it would reach the fields too, and one around a
        # number field makes its +/- dead under Windows 11 (style_spinbox()).
        card = QWidget()
        card.setObjectName("emptyStateCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        _s.themed_ss(card, "#emptyStateCard {{ background:{BG_CARD}; border:1px solid {BORDER};"
            " border-radius:8px; }}")
        card.setFixedWidth(480)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(32, 28, 32, 28)
        card_lay.setSpacing(12)

        texts: list[QLabel] = []

        # Icon
        icon_lbl = QLabel(icon)
        _s.themed_ss(icon_lbl, "font-size:32px; color:{ACCENT}; border:none; background:transparent;")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_lay.addWidget(icon_lbl)

        # Title
        title_lbl = QLabel(title)
        title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_lbl.setWordWrap(True)
        _s.themed_ss(title_lbl, "font-size:15px; font-weight:bold; color:{TEXT_PRIMARY};"
            " border:none; background:transparent;")
        card_lay.addWidget(title_lbl)

        # The button comes before the explanation: at the end of the card it was below the edge
        # of a small laptop's window, and the page looked as if there was nothing to do.
        if fields:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addStretch()
            for field in fields:
                row.addWidget(field)
            row.addStretch()
            card_lay.addLayout(row)
        if btn_label:
            card_lay.addLayout(self._button_row(btn_label))
        if note:
            note_lbl = QLabel(note)
            note_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            note_lbl.setWordWrap(True)
            _s.themed_ss(note_lbl, "font-size:12px; color:{TEXT_SECONDARY}; border:none; background:transparent;")
            card_lay.addWidget(note_lbl)
            texts.append(note_lbl)

        card_lay.addSpacing(4)

        # "What this page shows"
        show_hdr = QLabel("What this page shows")
        _s.themed_ss(show_hdr, "font-size:10px; font-weight:600; color:{TEXT_SECONDARY}; text-transform:uppercase;"
            " letter-spacing:0.5px; border:none; background:transparent;")
        card_lay.addWidget(show_hdr)

        show_body = QLabel(what_it_shows)
        show_body.setWordWrap(True)
        show_body.setAlignment(Qt.AlignmentFlag.AlignLeft)
        _s.themed_ss(show_body, "font-size:12px; color:{TEXT_PRIMARY}; border:none; background:transparent;")
        card_lay.addWidget(show_body)

        card_lay.addSpacing(4)

        # "Why it matters"
        why_hdr = QLabel("Why it matters")
        _s.themed_ss(why_hdr, "font-size:10px; font-weight:600; color:{TEXT_SECONDARY}; text-transform:uppercase;"
            " letter-spacing:0.5px; border:none; background:transparent;")
        card_lay.addWidget(why_hdr)

        why_body = QLabel(why_it_matters)
        why_body.setWordWrap(True)
        why_body.setAlignment(Qt.AlignmentFlag.AlignLeft)
        _s.themed_ss(why_body, "font-size:12px; color:{TEXT_PRIMARY}; border:none; background:transparent;")
        card_lay.addWidget(why_body)

        # A squeezed card must not cut a sentence: each keeps the height its fixed width
        # needs (480 less the margins and the border), so the layout gives up spare room first.
        for lbl in (*texts, title_lbl, show_body, why_body):
            lbl.ensurePolished()
            lbl.setMinimumHeight(lbl.heightForWidth(480 - 2 * 32 - 2))

        # Centre the card horizontally
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(card)
        h.addStretch()
        outer.addLayout(h)
        outer.addStretch()

    def _button_row(self, btn_label: str) -> QHBoxLayout:
        btn = QPushButton(btn_label.replace("&", "&&"))     # a single "&" is a shortcut mark
        btn.setFixedHeight(34)
        _s.themed_ss(btn, "QPushButton {{ background:{ACCENT}; color:{WHITE}; border:none;"
            " border-radius:4px; font-size:12px; font-weight:bold;"
            " padding:0 20px; }}"
            "QPushButton:hover {{ background:{ACCENT_LITE}; color:{WHITE}; }}"
            "QPushButton:pressed {{ background:{ACCENT_DARK}; color:{WHITE}; }}")
        btn.clicked.connect(self.clicked.emit)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(btn)
        row.addStretch()
        return row
