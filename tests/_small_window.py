"""A page in a window that is too small for it, as on a laptop: what overlaps, what is cut off?"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication, QWidget

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from first_run_walk import layout_faults  # noqa: E402

#: What a page gets of 1080p at 150 %, of half a 1080p screen, and of 1366×768 at 125 %, with the
#: menu open.
SIZES = [(870, 520), (560, 800), (750, 480)]


def load_a_font() -> None:
    """On Windows Qt's "offscreen" screen has no font until somebody loads one. Without any, each
    letter counts as 10 px, and texts need lines that they never need on a real screen."""
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if "Segoe UI" not in QFontDatabase.families():
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
            if (folder / name).exists():
                QFontDatabase.addApplicationFont(str(folder / name))


@contextmanager
def small_window(page: QWidget, size: tuple[int, int]):
    """Shows ``page`` at ``size`` and yields a function that names its faults. The width of a
    text depends on the fonts of the PC, so that is left to tools/first_run_walk.py."""
    window = QWidget()                      # a window of its own would refuse to be this small
    window.resize(*size)
    page.setParent(window)
    page.resize(*size)
    window.show()

    def faults() -> list[str]:
        for _ in range(4):
            QApplication.processEvents()
        return [f for f in layout_faults(page) if "too wide" not in f]

    try:
        yield faults
    finally:
        page.setParent(None)
        window.deleteLater()
