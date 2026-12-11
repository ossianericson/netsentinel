"""test_widget_alias_guard.py — never keep a widget under a second attribute name (RULE-SURF1).

MECHANISM:
``PluginDevicePage`` built its banner as a frame holding a label and kept
``self._banner = self._banner_lbl`` "so old code paths still work". ``_show_banner()``
showed the frame; the clean-poll path hid ``self._banner`` — which was the label. The
frame stayed on screen as an empty crimson bar, and every later message on the page had
no text. Reading ``self._banner.setVisible(False)``, nobody can tell which widget it
touches.

A "shows one widget of a group, hides another" scan would not have caught it (the hide
went through the alias, and the frame was hidden on another path too); the alias itself
was the only static signal. So: within a class, ``self._a = self._b`` is an offender
when ``self._b`` was built from a widget constructor in the same class. Copies of plain
values (ids, numbers, QColor, QTimer) are not widgets and are not flagged.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCAN_DIRS = ("ui", "plugins")

# NetSentinel widget classes are named for what they are; Qt's come from QtWidgets.
_PROJECT_WIDGET = re.compile(
    r"^_?\w*(Label|Frame|Widget|Button|Banner|Bar|Card|Panel|Strip|Tile|View|Table|Box|Dialog|Page)$"
)


def _qt_widget_classes() -> set[str]:
    from PyQt6 import QtWidgets

    return {
        name for name in dir(QtWidgets)
        if isinstance(getattr(QtWidgets, name), type)
        and issubclass(getattr(QtWidgets, name), QtWidgets.QWidget)
    }


def _self_attr(node: ast.AST) -> str | None:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return None


def _ctor_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Attribute):
            return f.attr
        if isinstance(f, ast.Name):
            return f.id
    return ""


def find_widget_aliases(source: str, qt_widgets: set[str]) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    for cls in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ClassDef)):
        assigns = [n for n in ast.walk(cls) if isinstance(n, ast.Assign) and len(n.targets) == 1]
        widgets = set()
        for n in assigns:
            name = _self_attr(n.targets[0])
            ctor = _ctor_name(n.value)
            if name and ctor and (ctor in qt_widgets or _PROJECT_WIDGET.match(ctor)):
                widgets.add(name)
        for n in assigns:
            alias, original = _self_attr(n.targets[0]), _self_attr(n.value)
            if alias and original in widgets and alias != original:
                hits.append((n.lineno, f"{cls.name}: self.{alias} = self.{original}"))
    return hits


def test_no_widget_is_kept_under_a_second_name():
    qt_widgets = _qt_widget_classes()
    offenders: list[str] = []
    for d in SCAN_DIRS:
        for path in sorted((ROOT / d).rglob("*.py")):
            for lineno, what in find_widget_aliases(path.read_text(encoding="utf-8-sig"), qt_widgets):
                offenders.append(f"{path.relative_to(ROOT).as_posix()}:{lineno}  {what}")

    assert not offenders, (
        "a widget is kept under a second attribute name — a show/hide through one name "
        "cannot be told apart from the other, which left an empty banner frame on screen "
        "(RULE-SURF1). Use the original attribute everywhere, and give a banner one "
        "_show_…()/_hide_…() pair that addresses its container. Offenders:\n  "
        + "\n  ".join(offenders)
    )


_BAD_SAMPLES = {
    "the Deco banner alias": (
        "class P:\n"
        "    def __init__(self):\n"
        "        self._banner_frame = QFrame()\n"
        "        self._banner_lbl = QLabel()\n"
        "        self._banner = self._banner_lbl\n"
    ),
    "a project widget": (
        "class P:\n"
        "    def build(self):\n"
        "        self._card = HealthStatusCard(self)\n"
        "    def later(self):\n"
        "        self._status_card = self._card\n"
    ),
    "a module-qualified Qt widget": (
        "class P:\n"
        "    def __init__(self):\n"
        "        self._btn = QtWidgets.QPushButton('Run')\n"
        "        self._run_btn = self._btn\n"
    ),
}

_GOOD_SAMPLES = {
    "copying an id": (
        "class P:\n"
        "    def __init__(self):\n"
        "        self._scan_id = 3\n"
        "        self._fitted_scan_id = self._scan_id\n"
    ),
    "copying a QColor": (
        "class P:\n"
        "    def __init__(self):\n"
        "        self._colour = QColor('#fff')\n"
        "        self._prev_colour = self._colour\n"
    ),
    "copying a QTimer handle": (
        "class P:\n"
        "    def __init__(self):\n"
        "        self._timer = QTimer(self)\n"
        "        self._active = self._timer\n"
    ),
}


@pytest.mark.parametrize("src", _BAD_SAMPLES.values(), ids=list(_BAD_SAMPLES))
def test_guard_flags_every_shape(src):
    assert find_widget_aliases(src, _qt_widget_classes()), f"guard blind spot — not flagged:\n{src}"


@pytest.mark.parametrize("src", _GOOD_SAMPLES.values(), ids=list(_GOOD_SAMPLES))
def test_guard_passes_correct_code(src):
    assert not find_widget_aliases(src, _qt_widget_classes()), f"false positive:\n{src}"


def test_qt_widget_list_is_live():
    """The Qt class list must be real — an empty set would only rely on the name regex."""
    qt = _qt_widget_classes()
    assert {"QLabel", "QFrame", "QPushButton"} <= qt
    assert "QTimer" not in qt and "QColor" not in qt
