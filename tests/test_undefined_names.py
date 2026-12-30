"""A name that is used but defined nowhere fails only when that line runs.

Session 26: ``app.py::_keep_schedule_across_restarts`` used ``QSettings`` without importing it,
so every scheduled check threw its result away with "name 'QSettings' is not defined".
Every test replaced the function's callers and none ran it.
"""
import ast
import builtins
import symtable
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_FILES = sorted(
    [*_ROOT.glob("*.py"), *(f for d in ("modules", "nethelper", "ui", "workers") for f in (_ROOT / d).rglob("*.py"))]
)
_ALWAYS = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__package__", "__class__"}


def _undefined(source: str, name: str = "x.py") -> set:
    """Global names read somewhere in ``source`` that nothing in it defines."""
    top = symtable.symtable(source, name, "exec")
    defined = {s.get_name() for s in top.get_symbols()
               if s.is_assigned() or s.is_imported() or s.is_namespace()}
    read: set = set()

    def walk(table) -> None:
        for sym in table.get_symbols():
            if sym.is_global() and sym.is_assigned():
                defined.add(sym.get_name())            # "global X" in a function
            if sym.is_referenced() and (table is top or sym.is_global()):
                read.add(sym.get_name())
        for child in table.get_children():
            if child.get_type() != "annotation":
                walk(child)

    walk(top)
    missing = read - defined - _ALWAYS
    if missing:                                         # type hints are never evaluated here
        used = {n.id for n in ast.walk(_without_hints(ast.parse(source))) if isinstance(n, ast.Name)}
        missing &= used
    return missing


def _without_hints(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.returns = None
        if isinstance(node, ast.arg):
            node.annotation = None
        if isinstance(node, ast.AnnAssign):
            node.annotation = ast.Constant("")
    return tree


@pytest.mark.parametrize("path", _FILES, ids=lambda p: str(p.relative_to(_ROOT)))
def test_no_module_uses_a_name_it_never_defines(path):
    if path.name == "styles.py":
        pytest.skip("its colour names are put into globals() by apply_theme()")
    assert not _undefined(path.read_text(encoding="utf-8-sig"), path.name)


def test_the_check_itself_sees_the_fault():
    bad = "def f():\n    return lambda: QSettings('a')\n"
    assert _undefined(bad) == {"QSettings"}
    assert not _undefined("from q import QSettings\n" + bad)
    assert not _undefined("def f(x: 'Later') -> Later:\n    y: Later = 1\n    return y\n")
