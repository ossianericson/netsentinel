"""ui/theme_change.py: everything on screen takes the colours of the other theme.

The whole app is checked in tests/_first_session_child.py
(``test_a_theme_change_leaves_nothing_of_the_old_theme``).
"""
import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import QLabel, QTableWidget, QTableWidgetItem

from ui import styles as _s
from ui.theme_change import ThemeChange

DARK, LIGHT = _s.THEMES["Midnight Pro"], _s.THEMES["Arctic Clean"]
TO_LIGHT, TO_DARK = ThemeChange(DARK, LIGHT), ThemeChange(LIGHT, DARK)


@pytest.fixture
def dark():
    was = _s.get_active_theme_name()
    _s.apply_theme("Midnight Pro")
    yield
    _s.apply_theme(was)


def _css(palette: dict) -> str:
    """A card, a button that turns blue, and the thin border of ``styles.alpha()``."""
    accent = palette["ACCENT"]
    r, g, b = (int(accent[i:i + 2], 16) for i in (1, 3, 5))
    return (f"QFrame {{ background:{palette['BG_CARD']}; border:1px solid {palette['BORDER']}; }}"
            f"QLabel {{ color:{palette['TEXT_PRIMARY']}; }}"
            f"QPushButton:checked {{ background:{accent}; color:{palette['WHITE']}; }}"
            f"QPushButton:hover {{ border-color:rgba({r},{g},{b},0.267); }}")


def test_one_colour_with_two_meanings_goes_two_ways():
    """In the dark theme the body text and the white on a blue button are the same colour."""
    assert DARK["TEXT_PRIMARY"] == DARK["WHITE"]
    assert TO_LIGHT.css(_css(DARK)) == _css(LIGHT)
    assert TO_DARK.css(_css(LIGHT)) == _css(DARK)


def test_a_colour_that_is_no_theme_colour_stays():
    css = "color:#123456; background:rgba(1,2,3,0.5); border:none;"
    assert TO_LIGHT.css(css) == css


def test_rich_text_keeps_its_words():
    said = "<span style='color:%s'>●</span> slow: 30 ms"
    assert TO_LIGHT.css(said % DARK["AMBER"]) == said % LIGHT["AMBER"]


def test_a_colour_that_came_into_a_template_as_a_value(qt_app, dark):
    label = QLabel("Online")
    _s.themed_ss(label, lambda c=_s.GREEN: f"color:{c}; background:{_s.BG_CARD}; border:none;")
    for theme in ("Arctic Clean", "Midnight Pro", "Arctic Clean"):
        _s.apply_theme(theme)
        assert _s.GREEN in label.styleSheet() and _s.BG_CARD in label.styleSheet()
    label.deleteLater()


def test_a_style_given_for_a_state_is_kept(qt_app, dark):
    """The tile was grey when it was built and green once the scan had found no risk. A theme
    change made it grey again."""
    label = QLabel("0")
    _s.themed_ss(label, "color:{TEXT_MUTED}; border:none;")
    label.setStyleSheet(f"color:{_s.GREEN}; border:none;")
    for theme in ("Arctic Clean", "Midnight Pro", "Arctic Clean"):
        _s.apply_theme(theme)
        assert _s.GREEN in label.styleSheet()
    label.deleteLater()


def test_table_cells_follow_and_nobody_takes_it_for_an_edit(qt_app, dark):
    table = QTableWidget(1, 3)
    table.setItem(0, 0, QTableWidgetItem("text"))
    table.setItem(0, 1, QTableWidgetItem("fill"))
    table.setItem(0, 2, QTableWidgetItem("plain"))
    table.item(0, 0).setForeground(QColor(_s.TEXT_PRIMARY))
    table.item(0, 1).setBackground(QBrush(QColor(_s.BG_CARD)))
    edits = []
    table.itemChanged.connect(edits.append)
    _s.apply_theme("Arctic Clean")
    assert table.item(0, 0).foreground().color() == QColor(LIGHT["TEXT_PRIMARY"])
    assert table.item(0, 1).background().color() == QColor(LIGHT["BG_CARD"])
    assert edits == []
    table.deleteLater()


def test_the_users_own_accent_colour_reaches_everything(qt_app, dark):
    label = QLabel("link")
    label.setStyleSheet(f"color:{_s.ACCENT}; border:none;")
    try:
        _s.apply_accent_override("#AA3377")
        assert "#AA3377" in label.styleSheet().upper()
    finally:
        _s.apply_accent_override(None)
    assert _s.ACCENT in label.styleSheet()
    label.deleteLater()
