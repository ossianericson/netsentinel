"""RULE-LINT8: every `self._CONSTANT` read in ui/ must be defined somewhere.

The Dashboard is assembled from mixins spread over many files, so a class
constant can be defined in one file and read in another. Deleting the
definition (v2.7.2's legacy-nav removal took `_MONITOR_PAGES` with it) leaves
the read looking perfectly normal: no linter or type check flags an attribute
read on `self`, and the AttributeError only appears when the code path runs.

This scans `ui/` (plus the entry points) for loads of `self.<NAME>` where NAME
is UPPER_CASE — the constant convention — and requires a definition of that
name somewhere in the scanned code: a class-body assignment, or an assignment
to `self.<NAME>` / `cls.<NAME>`. Constants inherited from Qt (e.g. a class
using `self.Shape`) are listed in `_EXTERNAL`.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_ROOTS = [_REPO / "ui", _REPO / "app.py", _REPO / "cli.py", _REPO / "svc.py"]
_CONST = re.compile(r"^_*[A-Z][A-Z0-9_]*$")

# Names provided by a base class outside this repo (Qt enums and the like).
# Each entry needs a reason; keep it short.
_EXTERNAL: dict[str, str] = {}


def _files() -> list[Path]:
    out: list[Path] = []
    for root in _ROOTS:
        if root.is_file():
            out.append(root)
        elif root.is_dir():
            out.extend(sorted(root.rglob("*.py")))
    return out


def _scan(sources: dict[str, str]) -> tuple[set[str], list[tuple[str, int, str]]]:
    """Return (defined constant names, [(file, line, name)] reads)."""
    defined: set[str] = set()
    reads: list[tuple[str, int, str]] = []
    for name, src in sources.items():
        tree = ast.parse(src, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for stmt in node.body:
                    targets: list[ast.expr] = []
                    if isinstance(stmt, ast.Assign):
                        targets = stmt.targets
                    elif isinstance(stmt, ast.AnnAssign):
                        targets = [stmt.target]
                    for t in targets:
                        if isinstance(t, ast.Name) and _CONST.match(t.id):
                            defined.add(t.id)
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in ("self", "cls")
                and _CONST.match(node.attr)
            ):
                if isinstance(node.ctx, ast.Store):
                    defined.add(node.attr)
                elif isinstance(node.ctx, ast.Load):
                    reads.append((name, node.lineno, node.attr))
    return defined, reads


def _undefined(sources: dict[str, str]) -> list[str]:
    defined, reads = _scan(sources)
    return sorted(
        f"{f}:{line}: self.{attr}"
        for f, line, attr in reads
        if attr not in defined and attr not in _EXTERNAL
    )


def test_every_self_constant_read_in_ui_is_defined():
    sources = {
        str(p.relative_to(_REPO)): p.read_text(encoding="utf-8") for p in _files()
    }
    missing = _undefined(sources)
    assert not missing, (
        "These `self.<CONSTANT>` reads have no definition anywhere in ui/ or the "
        "entry points — the read raises AttributeError when it runs (RULE-LINT8). "
        "Restore the class-level definition, or remove the read:\n  "
        + "\n  ".join(missing)
    )


def test_the_check_catches_a_constant_whose_definition_was_deleted():
    # The v2.7.2 shape: the read lives in one mixin, the definition was deleted.
    reader = (
        "class _NavBuilderMixin:\n"
        "    def _build_palette_items(self):\n"
        "        return self._MONITOR_PAGES.get('x')\n"
    )
    assert _undefined({"builder.py": reader}) == ["builder.py:3: self._MONITOR_PAGES"]

    definer = "class _Other:\n    _MONITOR_PAGES: dict = {}\n"
    assert _undefined({"builder.py": reader, "other.py": definer}) == []

    assigned = "class _Third:\n    def __init__(self):\n        self._MONITOR_PAGES = {}\n"
    assert _undefined({"builder.py": reader, "third.py": assigned}) == []
