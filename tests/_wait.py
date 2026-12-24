"""Waiting for the Dashboard in the subprocess children: for a state, not for a time.

A fixed ``QTest.qWait`` is right only where a test proves that nothing happens. Where something
has to happen, it fails on a busy Windows runner (runs 51100052834 and 51132742472, session 26).
"""
from __future__ import annotations

import time

from PyQt6.QtCore import QAbstractAnimation
from PyQt6.QtTest import QTest

# How long a slow runner may take to get where it should. A test that passes never waits it out.
LIMIT_S = 20.0


def until(ready) -> None:
    """Let the app run until ``ready()``, or until the limit; the assert that follows decides."""
    end = time.monotonic() + LIMIT_S
    while not ready() and time.monotonic() < end:
        QTest.qWait(20)


def arrived(dash, label=None) -> bool:
    """The page is on screen and neither the page fade nor the menu's slide is running.

    Ask for the page after a click in the menu, never for the highlight: the menu highlights
    the item at once and opens its page 120 ms later (``_FlyoutPanel._on_item_clicked``), so
    a test that goes by the highlight runs ahead of the click. Until a page is on screen it has
    no size of its own either: a table on it measures as 638 px wide.
    """
    running = QAbstractAnimation.State.Running
    page = dash._nav_current_page_label
    fade = dash._fade_anim
    return ((label is None or page == label)
            and dash._stack.currentWidget() is dash._nav_label_to_widget.get(page)
            and (fade is None or fade.state() != running)
            and dash._nav_flyout._anim.state() != running)


def go(dash, label) -> None:
    """Open a page and wait until it is on screen."""
    dash._nav_rail_go_to(label)
    until(lambda: arrived(dash, label))
