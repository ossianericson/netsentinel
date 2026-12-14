"""RULE-UI4: a layout constructed on a widget must not be passed to addLayout().

`QFormLayout(w)` installs itself as `w`'s layout, so it already has a parent, and
`QLayout::addChildLayout()` (behind `addLayout()` / `insertLayout()`) refuses any layout with a
parent: a qWarning, nothing added, nothing raised. The owning widget is never placed and its whole
section is missing from the screen (Active Connections' Address column, chaos run 2026-12-13).

`QWidget.setLayout()` is not covered: it moves a layout off its previous widget and works.
"""
from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_LAYOUT_CLASSES = {
    "QBoxLayout", "QVBoxLayout", "QHBoxLayout", "QFormLayout", "QGridLayout", "QStackedLayout",
}
_ADD_METHODS = {"addLayout": 0, "insertLayout": 1}   # method -> index of the layout argument


def _callee_name(call: ast.Call) -> str | None:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return None


def find_violations(source: str, filename: str = "<src>") -> list[str]:
    """Per function: names bound to `QXxxLayout(<parent>)` that reach addLayout/insertLayout."""
    out: list[str] = []
    for fn in ast.walk(ast.parse(source, filename)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        parented: dict[str, int] = {}
        for node in ast.walk(fn):
            if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                    and _callee_name(node.value) in _LAYOUT_CLASSES
                    and (node.value.args or any(k.arg == "parent" for k in node.value.keywords))):
                for target in node.targets:
                    parented[ast.unparse(target)] = node.lineno
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            idx = _ADD_METHODS.get(node.func.attr)
            if idx is None or len(node.args) <= idx:
                continue
            name = ast.unparse(node.args[idx])
            if name in parented:
                out.append(
                    f"{filename}:{node.lineno}: {ast.unparse(node)} — {name} was built on a widget "
                    f"at line {parented[name]}, so it already has a parent and Qt will refuse it. "
                    f"Add the widget that owns it instead (addWidget), RULE-UI4."
                )
    return out


def test_no_widget_owned_layout_is_added_as_a_child_layout():
    violations: list[str] = []
    for path in sorted((REPO / "ui").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        violations += find_violations(path.read_text(encoding="utf-8"), rel)
    assert not violations, "\n".join(violations)


def test_guard_sees_the_shape_it_exists_for():
    bad = (
        "def build(lay):\n"
        "    addr = QWidget()\n"
        "    ag = QFormLayout(addr)\n"
        "    lay.addLayout(ag, 1)\n"
        "    self_ = None\n"
        "    self_.row = QHBoxLayout(parent=addr)\n"
        "    lay.insertLayout(0, self_.row)\n"
    )
    assert len(find_violations(bad)) == 2


def test_guard_allows_the_correct_forms():
    good = (
        "def build(lay, body):\n"
        "    addr = QWidget()\n"
        "    ag = QFormLayout(addr)\n"
        "    lay.addWidget(addr, 1)\n"          # the fix
        "    row = QHBoxLayout()\n"
        "    lay.addLayout(row)\n"              # an unparented layout is fine
        "    root = QHBoxLayout(body)\n"
        "    body.setLayout(root)\n"            # setLayout moves a layout; not this rule
    )
    assert find_violations(good) == []
