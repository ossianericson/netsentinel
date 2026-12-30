"""
Lines for Linux at the top of the window. The first two are in the bar that also tells of new versions.

- The package was updated while NetSentinel was open. This one goes on as the old version until it is ended, and whoever
  starts it from the menu again only gets the old window back.
- It was started with sudo, as every page that listens to the network wanted up to v2.9.4.
- It is a snap, and the user has not yet typed the one command that lets it ping and listen.
"""
from __future__ import annotations

from PyQt6.QtCore import QTimer

from modules.packed_linux import was_replaced
from ui import styles as _s
from ui.npcap_banner import NpcapMissingBanner

UPDATED = "NetSentinel was updated while it was open. Use ⚙ › Quit, then start it again."
_HOW = "https://github.com/ossianericson/netsentinel#from-v294-or-older"
_EVERY_MS = 5000


def _say(window, text: str) -> None:
    window._update_bar_lbl.setText(text)
    window._update_bar.setVisible(True)


def watch_for_an_update(window) -> QTimer:
    """Looks every few seconds, which costs one question to the kernel. Belongs to the window."""
    looking = QTimer(window)

    def look() -> None:
        if was_replaced():
            looking.stop()
            _say(window, UPDATED)
    looking.timeout.connect(look)
    looking.start(_EVERY_MS)
    return looking


def no_need_for_root(window) -> None:
    """For a package that was started with sudo. Its history and settings are root's, so a start without sudo begins
    with empty ones: the link says how to take them along."""
    _say(window, "NetSentinel no longer needs sudo. Start it without, and take your history along: "
                 f'<a href="{_HOW}" style="color:{_s.ACCENT};">how to</a>')


def one_command_for_the_snap(window) -> NpcapMissingBanner:
    """Above every page, for as long as it is true."""
    line = NpcapMissingBanner(window, for_all_pages=True)
    window._content_area_layout.insertWidget(0, line)
    return line
