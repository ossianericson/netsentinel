"""Tests for modules/chart_fonts.py — chart text in every script (regional plan 5.1).

matplotlib draws text with DejaVu Sans, which has no CJK, Hangul or Thai glyphs, so a
device named "小米路由器" rendered as empty boxes in every chart. chart_fonts.install()
keeps the current font first (Latin text unchanged) and adds installed system fonts as
per-glyph fallbacks.
"""
from __future__ import annotations

import ast
import warnings
from pathlib import Path

import pytest
from matplotlib import font_manager, rc_context, use

use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from modules import chart_fonts  # noqa: E402

_CJK_FONTS = {"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC"}


def _installed() -> set[str]:
    return {f.name for f in font_manager.fontManager.ttflist}


def _missing_glyph_warnings(text: str) -> list[str]:
    fig = Figure()
    FigureCanvasAgg(fig)   # a bare Figure's base canvas draw() renders nothing
    fig.add_subplot(111).set_title(text)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig.canvas.draw()
    return [str(w.message) for w in caught if "missing from font" in str(w.message)]


@pytest.mark.skipif(not (_CJK_FONTS & _installed()), reason="no CJK system font installed")
def test_chinese_device_name_renders_without_missing_glyphs():
    with rc_context():
        chart_fonts.install()
        assert _missing_glyph_warnings("小米路由器") == []


@pytest.mark.skipif(not ({"Malgun Gothic", "Leelawadee UI"} <= _installed()),
                    reason="Korean/Thai Windows fonts not installed")
def test_korean_and_thai_render_without_missing_glyphs():
    with rc_context():
        chart_fonts.install()
        assert _missing_glyph_warnings("한국어 ไทย") == []


def test_latin_text_keeps_the_font_it_had_before():
    with rc_context():
        before = font_manager.findfont(font_manager.FontProperties())
        families = chart_fonts.install()
        assert font_manager.findfont(font_manager.FontProperties()) == before
        assert families[0] == font_manager.FontProperties(fname=before).get_name()


def test_fonts_that_are_not_installed_are_not_listed(monkeypatch):
    monkeypatch.setattr(chart_fonts, "_FALLBACK_CANDIDATES",
                        ("No Such Font Family", "DejaVu Sans Mono"))
    with rc_context():
        families = chart_fonts.install()
    assert "No Such Font Family" not in families
    assert "DejaVu Sans Mono" in families   # ships with matplotlib, so always installed


_ROOT = Path(__file__).resolve().parent.parent
_FIGURE_MODULES = {"matplotlib.figure", "matplotlib.pyplot"}


def _builds_figures(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in _FIGURE_MODULES:
            return True
        if isinstance(node, ast.ImportFrom) and node.module == "matplotlib" and any(
            a.name == "pyplot" for a in node.names
        ):
            return True
        if isinstance(node, ast.Import) and any(a.name in _FIGURE_MODULES for a in node.names):
            return True
    return False


def _calls_install(tree: ast.AST) -> bool:
    func_aliases: set[str] = set()
    module_aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "modules.chart_fonts":
            func_aliases |= {a.asname or a.name for a in node.names if a.name == "install"}
        if isinstance(node, ast.ImportFrom) and node.module == "modules":
            module_aliases |= {a.asname or a.name for a in node.names if a.name == "chart_fonts"}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in func_aliases:
            return True
        if (isinstance(f, ast.Attribute) and f.attr == "install"
                and isinstance(f.value, ast.Name) and f.value.id in module_aliases):
            return True
    return False


def test_every_module_that_builds_a_chart_installs_the_fallback_fonts():
    """A chart module that skips install() draws non-Latin names as empty boxes.

    Fix: right after the module's matplotlib imports (or inside the function that builds
    the figure, if matplotlib is imported there), add
        from modules.chart_fonts import install as _install_chart_fonts
        _install_chart_fonts()
    """
    offenders = []
    for folder in ("modules", "ui", "workers"):
        for path in sorted((_ROOT / folder).rglob("*.py")):
            if path.name == "chart_fonts.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            if _builds_figures(tree) and not _calls_install(tree):
                offenders.append(path.relative_to(_ROOT).as_posix())
    assert offenders == [], f"These modules build charts without chart_fonts.install(): {offenders}"


def test_install_twice_gives_the_same_list():
    with rc_context():
        first = chart_fonts.install()
        assert chart_fonts.install() == first
        assert len(first) == len(set(first))
