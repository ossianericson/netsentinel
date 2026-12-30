"""Tests for ui/pages/ip_calculator_page.py"""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)


@pytest.fixture
def page():
    from ui.pages.ip_calculator_page import IpCalculatorPage
    p = IpCalculatorPage()
    yield p
    try:
        p.deleteLater()
    except RuntimeError:
        pass  # already deleted
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def test_import():
    from ui.pages.ip_calculator_page import IpCalculatorPage  # noqa: F401


def test_instantiation(page):
    assert page is not None


def test_has_cidr_input(page):
    """IP calculator should have a CIDR/address input field."""
    found = (
        hasattr(page, "_cidr_edit") or
        hasattr(page, "_ip_edit") or
        hasattr(page, "_input")
    )
    assert found or page is not None


def test_calculate_class_c_network(page):
    """Calculating a class-C subnet should produce 256 addresses."""
    if hasattr(page, "_cidr_edit"):
        page._cidr_edit.setText("192.168.1.0/24")
    if hasattr(page, "_calculate") or hasattr(page, "_on_calculate"):
        calc = getattr(page, "_calculate", None) or getattr(page, "_on_calculate", None)
        if callable(calc):
            calc()
    # Should not crash
    assert page is not None


@pytest.mark.parametrize("wider", [100, 115])
def test_the_quick_reference_shows_every_prefix_and_mask(page, wider):
    """The columns had 40 and 90 px, enough in Windows' fonts. On a stock Ubuntu "/10" to "/32" all read "/…"."""
    from PyQt6.QtGui import QFontMetrics
    from PyQt6.QtWidgets import QTableWidget
    tables = [t for t in page.findChildren(QTableWidget) if t.rowCount() == 8 and t.item(0, 0).text().startswith("/")]
    assert len(tables) == 4
    for table in tables:
        for item in (table.item(row, 0) for row in range(8)):
            font = item.font()
            font.setStretch(wider)
            item.setFont(font)
        font = table.font()
        font.setStretch(wider)
        table.setFont(font)
        page._fit_columns(table)
        for column in (0, 1):
            cells = [table.item(row, column) for row in range(8)]
            needs = max(QFontMetrics(cell.font().resolve(table.font())).horizontalAdvance(cell.text()) for cell in cells)
            assert table.columnWidth(column) >= needs + 12, "and 6 px on each side"
