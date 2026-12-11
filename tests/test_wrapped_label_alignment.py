"""RULE-UI2 guard: a word-wrapped widget is never added to a layout with an alignment.

`addWidget(label, alignment=...)` lays a word-wrapped QLabel out at its narrow
`sizeHint()` width but with the height its cell's full width needs, so the end of
the text is cut off with no ellipsis or error. Five empty-state descriptions
shipped that way (Service Heartbeat, Rogue Bridge (STP), Broadcast Storm, WiFi
Networks, DNS & Stability; fixed in ec02d97). Centre the text with
`setAlignment()` and add the label with no alignment.

The check is per function body (nested defs, classes and lambdas are their own
scope): every `X.setWordWrap(True)` marks `X` (compared by `ast.unparse`), and an
`addWidget(X, ...)` in the same body is a hit when it passes `alignment=` or a
third positional argument that is not an int literal. QBoxLayout's third
positional is the alignment; QGridLayout's `(w, row, col)` passes an int column.
Zero tolerance, no baseline.
"""
from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parent.parent
_UI = _REPO / "ui"

_NESTED_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _own_nodes(fn: ast.FunctionDef | ast.AsyncFunctionDef):
    """Every node in `fn`'s body, without descending into nested scopes."""
    stack = [n for n in fn.body if not isinstance(n, _NESTED_SCOPES)]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(c for c in ast.iter_child_nodes(node) if not isinstance(c, _NESTED_SCOPES))


def _method_call(node: ast.AST, name: str) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == name)


def _passes_alignment(call: ast.Call) -> bool:
    if any(k.arg == "alignment" for k in call.keywords):
        return True
    if len(call.args) >= 3:
        third = call.args[2]
        return not (isinstance(third, ast.Constant) and type(third.value) is int)
    return False


def find_violations(source: str, path: str = "<string>") -> list[str]:
    """`path:line function(): call` for every wrapped widget added with an alignment."""
    hits = []
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nodes = list(_own_nodes(fn))
        wrapped = {
            ast.unparse(n.func.value) for n in nodes
            if _method_call(n, "setWordWrap") and n.args
            and isinstance(n.args[0], ast.Constant) and n.args[0].value is True
        }
        for n in nodes:
            if (wrapped and _method_call(n, "addWidget") and n.args
                    and ast.unparse(n.args[0]) in wrapped and _passes_alignment(n)):
                hits.append(f"{path}:{n.lineno} {fn.name}(): {ast.unparse(n)}")
    return sorted(hits, key=lambda h: (h.split(":")[0], int(h.split(":")[1].split()[0])))


# --- The checker itself must not go blind ---------------------------------------

_KEYWORD_FORM = """
def build(self, lay):
    lbl = QLabel("A long description")
    lbl.setWordWrap(True)
    lay.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignCenter)
"""

_POSITIONAL_FORM = """
def build(self, lay):
    self._desc.setWordWrap(True)
    lay.addWidget(self._desc, 0, Qt.AlignmentFlag.AlignCenter)
"""

_GRID_FORM = """
def build(self, grid):
    lbl = QLabel("A long description")
    lbl.setWordWrap(True)
    grid.addWidget(lbl, 0, 1)
    grid.addWidget(lbl, 2, 0, 1, 2)
"""

_UNWRAPPED_FORM = """
def build(self, lay):
    icon = QLabel("i")
    lay.addWidget(icon, alignment=Qt.AlignmentFlag.AlignCenter)
"""

_NESTED_SCOPE_FORM = """
def build(self, lay):
    lbl = QLabel("A long description")
    def later():
        lbl.setWordWrap(True)
    lay.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignCenter)
"""


@pytest.mark.parametrize("source, expected", [
    pytest.param(_KEYWORD_FORM, 1, id="alignment-keyword"),
    pytest.param(_POSITIONAL_FORM, 1, id="alignment-third-positional"),
    pytest.param(_GRID_FORM, 0, id="grid-row-col-is-not-alignment"),
    pytest.param(_UNWRAPPED_FORM, 0, id="unwrapped-label-may-align"),
    pytest.param(_NESTED_SCOPE_FORM, 0, id="nested-def-is-its-own-scope"),
])
def test_checker_on_synthetic_sources(source, expected):
    assert len(find_violations(textwrap.dedent(source))) == expected


# --- The guard ------------------------------------------------------------------

def test_no_word_wrapped_widget_is_added_with_an_alignment():
    files = sorted(_UI.rglob("*.py"))
    assert len(files) > 100, f"found only {len(files)} files under {_UI}: the scan is not seeing ui/"
    hits = []
    for path in files:
        hits += find_violations(path.read_text(encoding="utf-8"), path.relative_to(_REPO).as_posix())
    assert not hits, (
        "A word-wrapped widget is added with an alignment, so its text is cut off "
        "(RULE-UI2). Drop the alignment from addWidget() and centre the text with "
        "setAlignment() instead:\n  " + "\n  ".join(hits))
