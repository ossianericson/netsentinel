"""ui/widgets/chrome_button.py: minimise, maximise and close can be told apart on every system.

They were characters of "Segoe MDL2 Assets", which only Windows has. On Linux and macOS all three were the same empty
box (seen in the packed app on Ubuntu 24.04, 2026-12-29)."""
from __future__ import annotations

import itertools

import pytest

pytest.importorskip("PyQt6")

from ui import styles as _s  # noqa: E402
from ui.widgets import chrome_button as m  # noqa: E402

SIGNS = {"minimise": "\uE921", "maximise": "\uE922", "restore": "\uE923", "close": "\uE8BB"}


@pytest.fixture
def picture(qt_app, monkeypatch):
    """What a button with this sign looks like, on a PC with or without the font of Windows."""
    made = []

    def look(sign, font_is_here=False, hover=False):
        monkeypatch.setattr(m, "_font_is_here", lambda: font_is_here)
        button = m._ChromeButton(sign)
        button.setStyleSheet(f"QPushButton {{ background:{_s.BG_CARD}; border:none; min-width:46px; min-height:42px; }}")
        button.setProperty("ncHover", hover)
        button.resize(46, 42)
        made.append(button)
        return button.grab().toImage()
    yield look
    for button in made:
        button.deleteLater()


def test_no_two_signs_look_the_same(picture):
    for one, other in itertools.combinations(SIGNS, 2):
        assert picture(SIGNS[one]) != picture(SIGNS[other]), f"{one} looks like {other}"


def test_each_sign_is_in_the_middle_and_not_empty(picture):
    empty = picture("")
    for name, sign in SIGNS.items():
        image = picture(sign)
        drawn = [(x, y) for x in range(image.width()) for y in range(image.height()) if image.pixel(x, y) != empty.pixel(x, y)]
        assert drawn, name
        xs, ys = [x for x, _ in drawn], [y for _, y in drawn]
        assert abs((min(xs) + max(xs)) / 2 - image.width() / 2) <= 2, name
        assert 6 <= max(xs) - min(xs) <= 14 and max(ys) - min(ys) <= 14, name


def test_windows_goes_on_with_its_own_font(picture):
    """There the text is drawn, as before, and nothing on top of it."""
    assert picture(SIGNS["close"], font_is_here=True) != picture(SIGNS["close"])


def test_it_lights_up_under_the_mouse(picture):
    assert picture(SIGNS["close"], hover=True) != picture(SIGNS["close"])
