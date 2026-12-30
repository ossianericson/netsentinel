"""
The fonts that the app brings along on Linux.

- Selawik, Microsoft's free font with the widths of Segoe UI. Every column and button was made for those widths, and in the font that
  a stock Ubuntu takes instead, numbers are 7 % wider: a column of ports showed "443…" for 44342.
- The signs that the app draws as characters ("ⓘ", "⎘", "✗", "⬡"). On Linux it depends on the desktop whether a font has them, and
  what none has is an empty box. This font holds signs and no letters (tools/build_signs_font.py makes it).

Letters that Selawik does not have, such as Chinese ones, and emojis come from the desktop's own fonts.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication

_log = logging.getLogger(__name__)

_FILES = ("selawk.ttf", "selawksb.ttf", "selawkb.ttf", "netsentinel-signs.ttf")


def _folder() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent  # type: ignore[attr-defined]
    return base / "assets" / "fonts"


def bring_along(app: Optional[QApplication]) -> None:
    """Once, after QApplication and before the first window. Nothing to do on Windows and macOS."""
    if not sys.platform.startswith("linux") or app is None:
        return
    for name in _FILES:
        if QFontDatabase.addApplicationFont(str(_folder() / name)) < 0:
            _log.warning("%s could not be loaded: texts can be cut, or signs be empty boxes", name)
    QFont.insertSubstitution("Segoe UI", "Selawik")          # for every font that the code asks for by name
    font = QFont("Segoe UI", 9)                              # what Windows gives every app; GNOME gives 11 points
    # Some desktops want full hinting. Every letter is then as wide as whole pixels, and a colon gets one: 1e86a8.
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    app.setFont(font)
