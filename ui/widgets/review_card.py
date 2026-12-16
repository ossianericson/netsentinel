"""The quiet "leave a review" card under a What's Wrong? result, and the
"Rate NetSentinel" action shared by Help and the command palette.

Never a popup. `modules/review_prompt.py` decides when the card may appear; this
file stores that state in QSettings and opens the review page.
"""
from __future__ import annotations

import datetime
import time
from typing import Iterable

from PyQt6.QtCore import QSettings, Qt, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from modules import review_prompt as _rp
from modules import utils as _utils
from ui import styles as _s
from ui.widgets.toast import ToastManager

STATE_KEY = "review_prompt/state"


def load_state() -> _rp.ReviewState:
    raw = QSettings("NetSentinel", "NetSentinel").value(STATE_KEY, "")
    return _rp.ReviewState.from_json(raw if isinstance(raw, str) else "")


def save_state(state: _rp.ReviewState) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(STATE_KEY, state.to_json())


def note_app_used() -> None:
    """Count today as a day of use. Called once per startup."""
    state = load_state()
    updated = _rp.record_use_day(state, datetime.date.today())
    if updated != state:
        save_state(updated)


def open_review_page() -> bool:
    """Open the Store review page (Store build) or GitHub Discussions (other builds)."""
    url = _utils.review_url()
    if not QDesktopServices.openUrl(QUrl(url)):
        ToastManager.show(f"Couldn't open the review page. The address is {url}", "warning")
        return False
    save_state(_rp.record_done(load_state()))
    return True


class ReviewCard(QFrame):
    """One-line card with two buttons. Starts hidden; `offer()` decides."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._unseen_offer = False
        self.setObjectName("reviewCard")
        _s.themed_ss(self, lambda: _s.qss_frame("reviewCard"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(8)

        store = _utils.is_store_app()
        text = QLabel(
            "Was this useful? An honest review helps other people find NetSentinel."
            if store else
            "Was this useful? Telling others how it went helps them find NetSentinel."
        )
        text.setWordWrap(True)
        _s.themed_ss(text, lambda: _s.qss_label())
        lay.addWidget(text, 1)

        self._review_btn = QPushButton("Write a review" if store else "Share on GitHub")
        _s.themed_ss(self._review_btn,
            "QPushButton {{ background:transparent; color:{ACCENT};"
            " border:1px solid {ACCENT}; padding:3px 10px; font-size:10px;"
            " border-radius:4px; }}"
            "QPushButton:hover {{ background:{ACCENT}; color:{WHITE}; }}"
            "QPushButton:pressed {{ background:{ACCENT_DARK}; color:{WHITE}; }}")
        self._review_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._review_btn.clicked.connect(self._on_review)
        lay.addWidget(self._review_btn)

        self._later_btn = QPushButton("Not now")
        self._later_btn.setFlat(True)
        _s.themed_ss(self._later_btn, lambda: _s.qss_dismiss_button(10, padding="3px 6px"))
        self._later_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._later_btn.clicked.connect(self.hide)
        lay.addWidget(self._later_btn)
        self.hide()

    def offer(self, symptom: str, categories: Iterable[str]) -> None:
        """Show the card if the rules allow it under this result, else hide it."""
        ask = _rp.should_ask(load_state(), time.time(), symptom=symptom, categories=categories)
        self._unseen_offer = ask
        self.setVisible(ask)

    def showEvent(self, event) -> None:
        # Counted here, not in offer(): a run can finish while another page is open.
        super().showEvent(event)
        if self._unseen_offer:
            self._unseen_offer = False
            save_state(_rp.record_shown(load_state(), time.time()))

    def _on_review(self) -> None:
        if open_review_page():
            self.hide()
