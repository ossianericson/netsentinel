"""How well each text on an always-dark bar (header, Home's strip, status bar) can be read.

The bars stay dark in the light theme too, so a colour meant for a white page can vanish on
them. This reads the style sheets the widgets really have, in every state a user meets.
"""
from __future__ import annotations

import re

from tests.test_contrast import WCAG_AA, WCAG_AA_LARGE, contrast_ratio

_RULE = re.compile(r"([^{}]*)\{([^{}]*)\}")
_NUMBERS = re.compile(r"[\d.]+")


def _over(colour: str, below: str) -> str:
    """``colour`` as it looks on top of the opaque ``below``, both as #RRGGBB."""
    if colour in ("", "transparent", "none"):
        return below
    if colour.startswith("#"):
        return colour
    r, g, b, a = (float(n) for n in _NUMBERS.findall(colour))
    a = a / 255 if a > 1 else a
    under = [int(below[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(c * a + u * (1 - a)):02X}" for c, u in zip((r, g, b), under))


def _states(sheet: str) -> dict:
    """{"": {...}, ":hover": {...}, ...} of the widget's own rules (not of its popup)."""
    rules = _RULE.findall(sheet) or [("", sheet)]
    found: dict = {}
    for selectors, body in rules:
        values = {k.strip(): v.strip() for k, _, v in
                  (line.partition(":") for line in body.split(";")) if v}
        for selector in selectors.split(","):
            selector = selector.strip()
            if " " in selector or "::" in selector:
                continue
            state = selector[selector.index(":"):] if ":" in selector else ""
            found.setdefault(state, {}).update(values)
    return found


def too_faint(root, bar: str) -> list[str]:
    """Every text below ``root`` that is hard to read on the bar colour, with its state.

    A button that fills itself with a colour under the mouse needs 3:1, as every filled
    button in tests/test_contrast.py; everything else needs 4.5:1.
    """
    from PyQt6.QtWidgets import QAbstractButton, QComboBox, QLabel
    faint = []
    for w in [root, *root.findChildren(QLabel), *root.findChildren(QAbstractButton),
              *root.findChildren(QComboBox)]:
        text = w.currentText() if isinstance(w, QComboBox) else getattr(w, "text", str)()
        states = _states(w.styleSheet())
        base = states.get("", {})
        if len(text.strip()) == 0 or text.strip() == "|" or "color" not in base:
            continue
        for state, values in states.items():
            both = {**base, **values}
            background = both.get("background", "")
            ground = _over(background, bar)
            ratio = contrast_ratio(_over(both["color"], ground), ground)
            if ratio < (WCAG_AA_LARGE if background.startswith("#") else WCAG_AA):
                faint.append(f"{text!r}{state}: {both['color']} on {ground} is {ratio:.2f}:1")
    return faint


def white_strokes(bar) -> list[int]:
    """The x of every column of ``bar`` with 12 near-white pixels on top of each other: a line or
    a box in a colour that was meant for a white page. No letter is that tall."""
    image = bar.grab().toImage()
    found = []
    for x in range(image.width()):
        run = 0
        for y in range(image.height()):
            c = image.pixelColor(x, y)
            run = run + 1 if min(c.red(), c.green(), c.blue()) > 0xCC else 0
            if run >= 12:
                found.append(x)
                break
    return found
