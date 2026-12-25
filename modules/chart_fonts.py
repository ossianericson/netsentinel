"""chart_fonts.py — let matplotlib charts draw text in every script.

matplotlib draws chart text with DejaVu Sans, which has no CJK, Hangul or Thai glyphs, so a
device named "小米路由器" rendered as empty boxes in every chart and exported topology PNG.
Qt widgets are unaffected: Qt falls back to a system font on its own; matplotlib does not.

install() keeps the font matplotlib resolves today first, so Latin text is unchanged, then
appends the installed system fonts below. matplotlib (3.6+) falls back glyph by glyph only
across families named in ``font.family`` itself; a list under ``font.sans-serif`` is
searched only for its first installed entry.

keep_font_list() keeps matplotlib's list of the fonts on this PC between two starts.

Leaf module: no first-party imports (RULE-LINT5). Called once by each entry point.
"""
from __future__ import annotations

import os
from pathlib import Path

# Order matters only between fonts covering the same script: Simplified Chinese before
# Traditional, so shared ideographs take the Simplified forms.
_FALLBACK_CANDIDATES: tuple[str, ...] = (
    # Windows
    "Microsoft YaHei", "Microsoft JhengHei", "Yu Gothic", "Meiryo", "Malgun Gothic",
    "Leelawadee UI", "Nirmala UI", "Segoe UI",
    # macOS
    "PingFang SC", "PingFang TC", "Hiragino Sans", "Apple SD Gothic Neo",
    # Linux
    "Noto Sans CJK SC", "Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK KR",
    "Noto Sans",
)


def install() -> list[str]:
    """Set ``font.family`` to the current font plus installed fallbacks; return the list."""
    from matplotlib import font_manager, rcParams

    primary = font_manager.FontProperties(
        fname=font_manager.findfont(font_manager.FontProperties())
    ).get_name()
    installed = {f.name for f in font_manager.fontManager.ttflist}
    families = [primary] + [name for name in _FALLBACK_CANDIDATES if name in installed]
    rcParams["font.family"] = families
    return families


def keep_font_list(folder: Path) -> None:
    """Let matplotlib keep its list of fonts in ``folder``. Call before it is imported.

    PyInstaller gives it a new, empty temp folder at every start, so the packed app read every font
    on the PC again each time before its window opened. The hard exit then left that folder behind.
    matplotlib notices by itself when a font in the list is gone.
    """
    given = os.environ.get("MPLCONFIGDIR", "")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return     # nowhere to keep it: read the fonts again, as before
    os.environ["MPLCONFIGDIR"] = str(folder)
    try:
        os.rmdir(given)
    except OSError:
        pass  # none was given, or it is in use: only an empty folder may go
