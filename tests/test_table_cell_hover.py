"""First-run plan D6: a table cell too long for its column shows its full text on hover.

Long free text (a verdict, a vendor, a file path) ends in "…" in a narrow column; hovering
the cell shows all of it (owner decision 4, 2026-12-18).
"""
import html
import re

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QTableWidget

from ui.tabs_helpers import _add_row


def _plain(tip: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", tip))


def test_a_long_cell_shows_its_full_text_on_hover(qt_app):
    table = QTableWidget(0, 3)
    verdict = "Recognised vendor: Google Chromecast / Google Home. No action needed."
    _add_row(table, ["192.168.1.20", "CLEAN", verdict])
    assert _plain(table.item(0, 2).toolTip()) == verdict


def test_a_short_cell_has_no_hover_text(qt_app):
    table = QTableWidget(0, 2)
    _add_row(table, ["192.168.1.20", "CLEAN"])
    assert table.item(0, 1).toolTip() == ""
