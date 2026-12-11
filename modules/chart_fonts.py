"""chart_fonts.py — let matplotlib charts draw text in every script.

matplotlib draws chart text with DejaVu Sans, which has no CJK, Hangul or Thai glyphs, so a
device named "小米路由器" rendered as empty boxes in every chart and exported topology PNG.
Qt widgets are unaffected: Qt falls back to a system font on its own; matplotlib does not.

install() keeps the font matplotlib resolves today first, so Latin text is unchanged, then
appends the installed system fonts below. matplotlib (3.6+) falls back glyph by glyph only
across families named in ``font.family`` itself; a list under ``font.sans-serif`` is
searched only for its first installed entry.

Leaf module: no first-party imports (RULE-LINT5). Called once by each entry point.
"""
from __future__ import annotations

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
