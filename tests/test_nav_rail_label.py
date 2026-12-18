"""First-run plan D2: the word under each rail icon names its section."""
import pytest

pytest.importorskip("PyQt6")

from ui.nav.rail import _RailButton


@pytest.mark.parametrize("section, word", [
    ("Getting Started", "Start"),    # not "Getting"
    ("Discover", "Discover"),
    ("Security Audit", "Security"),
])
def test_the_rail_shows_one_word_for_each_section(qt_app, section, word):
    assert _RailButton("grid", section)._short_label == word


def test_the_menu_pin_button_has_room_for_its_mark(qt_app):
    """The 24 px pin button took the app's 'padding: 5px 14px', so it was blank (RULE-QSS5)."""
    from PyQt6.QtGui import QFontMetrics
    from ui.nav.rail import _FlyoutPanel
    from ui.styles import MAIN_STYLE, get_app_qss, _suspend_repaints
    with _suspend_repaints():
        qt_app.setStyleSheet(MAIN_STYLE + get_app_qss())
    panel = _FlyoutPanel()
    try:
        panel.resize(280, 400)
        panel.show()
        qt_app.processEvents()
        btn = panel._pin_btn
        need = QFontMetrics(btn.font()).horizontalAdvance(btn.text())
        assert btn.sizeHint().width() <= btn.width() and need <= btn.width(), (
            f"'{btn.text()}' needs {btn.sizeHint().width()} px in a {btn.width()} px button")
    finally:
        panel.deleteLater()
        with _suspend_repaints():
            qt_app.setStyleSheet("")
        qt_app.processEvents()
