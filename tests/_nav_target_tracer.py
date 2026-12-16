"""Trace nav calls whose target is not a literal back to the labels it can hold.

test_nav_label_registry.py's literal scan sees ``navigate_to.emit("Devices")`` but not
``navigate_to.emit(t)`` where ``t`` comes out of a table, a dict, a loop or a helper's argument.
That blind spot hid two dead Network Grade links and five in Settings > Active Integrations.

This is a small, deliberately approximate data-flow walk over the AST. It follows the shapes the
tree uses: lambda defaults, local assignments, ``for`` over literal rows, dict/list tables (also
imported ones), tuple unpacking, class attributes, helper parameters (through the helper's
callers), ``return`` values and Qt ``setProperty()``. Anything else is reported as untraced, never
skipped, so the caller decides what to do about it.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterator, NamedTuple

from ui.nav.labels import NavLabel

#: Marks "some value here could not be followed".
_UNTRACED = object()
_MAX_DEPTH = 12
_FUNCS = (ast.Lambda, ast.FunctionDef)


class NavCall(NamedTuple):
    where: str          # "ui/pages/x.py::enclosing_function" — stable when lines move
    lineno: int
    expr: str
    labels: frozenset   # every label the target was traced to
    traced: bool        # False when part of it could not be followed


class NavTargetTracer:
    def __init__(self, root: Path, scan_dirs, goto_funcs) -> None:
        self._goto = frozenset(goto_funcs)
        self._trees: dict[str, ast.AST] = {}
        self._parent: dict[ast.AST, ast.AST] = {}
        self._assigned: dict[str, list] = {}   # name -> [(file, value node)]
        self._calls: dict[str, list] = {}      # called name -> [(file, call node)]
        self._defs: dict[str, list] = {}       # function name -> [(file, def node)]
        for scan_dir in scan_dirs:
            for path in sorted(scan_dir.rglob("*.py")):
                self._index(path.relative_to(root).as_posix(),
                            ast.parse(path.read_text(encoding="utf-8-sig")))

    def _index(self, rel: str, tree: ast.AST) -> None:
        self._trees[rel] = tree
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self._parent[child] = node
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                self._note_assign(rel, node.targets[0], node.value)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                self._note_assign(rel, node.target, node.value)
            elif isinstance(node, ast.Call):
                self._calls.setdefault(_name_of(node.func), []).append((rel, node))
            elif isinstance(node, ast.FunctionDef):
                self._defs.setdefault(node.name, []).append((rel, node))

    def _note_assign(self, rel: str, target: ast.AST, value: ast.AST) -> None:
        name = _name_of(target)
        if name:
            self._assigned.setdefault(name, []).append((rel, value))

    # ── Public ────────────────────────────────────────────────────────────────

    def variable_calls(self) -> Iterator[NavCall]:
        """Every nav call whose target is not itself a literal or a NavLabel member."""
        for rel, tree in self._trees.items():
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and node.args and self._is_nav_call(node.func)):
                    continue
                target = node.args[0]
                if isinstance(target, ast.Constant) or _label(target) is not None:
                    continue
                found = self._values(target, rel, 0)
                func = self._enclosing(node, ast.FunctionDef)
                yield NavCall(
                    f"{rel}::{func.name if func else '<module>'}", node.lineno, ast.unparse(target),
                    # "" is how the tables spell "no link": every caller tests for it first.
                    frozenset(v for v in found if v is not _UNTRACED and v),
                    _UNTRACED not in found,
                )

    def _is_nav_call(self, func: ast.AST) -> bool:
        if not isinstance(func, ast.Attribute):
            return False
        return func.attr in self._goto or (
            func.attr == "emit" and _name_of(func.value) in ("navigate_to", "navigate_requested"))

    # ── Expressions ───────────────────────────────────────────────────────────

    def _values(self, node: ast.AST, rel: str, depth: int) -> set:
        label = _label(node)
        if label is not None:
            return {label}
        if depth > _MAX_DEPTH:
            return {_UNTRACED}
        if isinstance(node, ast.Constant):
            return set()                                   # None: "no target"
        if isinstance(node, ast.BoolOp):
            return self._union(node.values, rel, depth)
        if isinstance(node, ast.IfExp):
            return self._union([node.body, node.orelse], rel, depth)
        if isinstance(node, ast.Name):
            return self._name(node, rel, depth)
        if isinstance(node, ast.Attribute):
            return self._attribute(node, rel, depth)
        if isinstance(node, ast.Subscript):
            key = _label(node.slice)
            return self._keyed(key, rel) if key else self._rows(node.value, rel, None, depth)
        if isinstance(node, ast.Call):
            return self._call(node, rel, depth)
        return {_UNTRACED}

    def _union(self, nodes, rel: str, depth: int) -> set:
        out: set = set()
        for node in nodes:
            out |= self._values(node, rel, depth + 1)
        return out

    def _call(self, node: ast.Call, rel: str, depth: int) -> set:
        name = _name_of(node.func)
        if name == "str" and node.args:
            return self._values(node.args[0], rel, depth + 1)
        if name == "getattr" and len(node.args) >= 2 and _label(node.args[1]):
            attr = ast.Attribute(value=node.args[0], attr=_label(node.args[1]))
            return self._attribute(attr, rel, depth) | self._union(node.args[2:], rel, depth)
        if name == "get" and isinstance(node.func, ast.Attribute) and node.args:
            key = _label(node.args[0])
            found = self._keyed(key, rel) if key else self._rows(node.func.value, rel, None, depth)
            return found | self._union(node.args[1:], rel, depth)
        if name == "property" and node.args and _label(node.args[0]):
            sets = [c.args[1] for r, c in self._calls.get("setProperty", ())
                    if r == rel and len(c.args) == 2 and _label(c.args[0]) == _label(node.args[0])]
            return self._union(sets, rel, depth) or {_UNTRACED}
        out: set = set()
        for def_rel, func in self._prefer_local(self._defs.get(name, ()), rel):
            for stmt in ast.walk(func):
                if isinstance(stmt, ast.Return) and stmt.value is not None:
                    out |= self._values(stmt.value, def_rel, depth + 1)
        return out or {_UNTRACED}

    def _attribute(self, node: ast.Attribute, rel: str, depth: int) -> set:
        out: set = set()
        for other, value in self._assigned.get(node.attr, ()):
            if other == rel:
                out |= self._values(value, rel, depth + 1)
            elif _name_of(node.value) == "self" and _label(value):
                out.add(_label(value))   # a mixin often sets what its page reads
        return out or {_UNTRACED}

    def _keyed(self, key: str, rel: str) -> set:
        """``row["page"]`` / ``row.get("page")``: that key's value in every dict of the file."""
        out = set()
        for node in ast.walk(self._trees[rel]):
            if isinstance(node, ast.Dict):
                out |= {_label(v) for k, v in zip(node.keys, node.values)
                        if k is not None and _label(k) == key and _label(v)}
        return out or {_UNTRACED}

    def _rows(self, table: ast.AST, rel: str, index, depth: int) -> set:
        """The values of a dict/list table — element *index* of each row when rows are tuples."""
        if depth > _MAX_DEPTH:
            return {_UNTRACED}
        if isinstance(table, (ast.Name, ast.Attribute)):
            out: set = set()
            for other, value in self._prefer_local(self._assigned.get(_name_of(table), ()), rel):
                if isinstance(value, (ast.Dict, ast.List, ast.Tuple)):
                    out |= self._rows(value, other, index, depth + 1)
            return out or {_UNTRACED}
        if isinstance(table, ast.Call):
            name = _name_of(table.func)
            if name == "items" and isinstance(table.func, ast.Attribute) and index is not None:
                # (key, value): only the value side of a dict is followed.
                return self._rows(table.func.value, rel, None, depth + 1) if index == 1 else {_UNTRACED}
            if name == "enumerate" and table.args:
                return self._rows(table.args[0], rel, None, depth + 1) if index == 1 else {_UNTRACED}
            return {_UNTRACED}
        rows = (table.values if isinstance(table, ast.Dict)
                else table.elts if isinstance(table, (ast.List, ast.Tuple)) else None)
        if rows is None:
            return {_UNTRACED}
        out = set()
        for row in rows:
            if index is None:
                out |= self._values(row, rel, depth + 1)
            elif isinstance(row, ast.Tuple) and index < len(row.elts):
                out |= self._values(row.elts[index], rel, depth + 1)
            else:
                out.add(_UNTRACED)
        return out

    # ── Names ─────────────────────────────────────────────────────────────────

    def _name(self, node: ast.Name, rel: str, depth: int) -> set:
        scope = self._enclosing(node, *_FUNCS)
        while scope is not None:
            params = [a.arg for a in
                      scope.args.posonlyargs + scope.args.args + scope.args.kwonlyargs]
            if isinstance(scope, ast.Lambda):
                if node.id in params:
                    default = _default_of(scope.args, node.id)
                    return self._values(default, rel, depth + 1) if default is not None else {_UNTRACED}
            else:
                found = self._local(scope, node.id, rel, depth)
                if found is not None:
                    return found
                if node.id in params:
                    return self._parameter(scope, node.id, params, rel, depth)
            scope = self._enclosing(scope, *_FUNCS)
        out: set = set()
        for other, value in self._prefer_local(self._assigned.get(node.id, ()), rel):
            out |= self._values(value, other, depth + 1)
        return out or {_UNTRACED}

    def _local(self, scope: ast.FunctionDef, name: str, rel: str, depth: int):
        """What *name* is bound to inside *scope*, or None when nothing there binds it."""
        out: set = set()
        bound = False
        for node in ast.walk(scope):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == name:
                        bound = True
                        out |= self._values(node.value, rel, depth + 1)
                    elif (i := _position(target, name)) is not None:
                        bound = True
                        out |= self._unpacked(node.value, i, rel, depth)
            elif isinstance(node, (ast.For, ast.comprehension)):
                if isinstance(node.target, ast.Name) and node.target.id == name:
                    bound = True
                    out |= self._rows(node.iter, rel, None, depth)
                elif (i := _position(node.target, name)) is not None:
                    bound = True
                    out |= self._rows(node.iter, rel, i, depth)
        return out if bound else None

    def _unpacked(self, value: ast.AST, i: int, rel: str, depth: int) -> set:
        if isinstance(value, ast.Tuple) and i < len(value.elts):
            return self._values(value.elts[i], rel, depth + 1)
        if isinstance(value, ast.Subscript):
            return self._rows(value.value, rel, i, depth)
        if isinstance(value, ast.Call) and _name_of(value.func) == "get":
            return self._rows(value.func.value, rel, i, depth)
        return {_UNTRACED}

    def _parameter(self, func: ast.FunctionDef, name: str, params, rel: str, depth: int) -> set:
        """A helper's argument: what each of its callers passes."""
        index = params.index(name) - (1 if params[0] == "self" else 0)
        default = _default_of(func.args, name)
        out = self._values(default, rel, depth + 1) if default is not None else set()
        called = False
        for other, call in self._prefer_local(self._calls.get(func.name, ()), rel):
            passed = next((k.value for k in call.keywords if k.arg == name), None)
            if passed is None and index < len(call.args):
                passed = call.args[index]
            if passed is not None:
                called = True
                out |= self._values(passed, other, depth + 1)
        return out if called else out | {_UNTRACED}

    def _enclosing(self, node: ast.AST, *types):
        node = self._parent.get(node)
        while node is not None and not isinstance(node, types):
            node = self._parent.get(node)
        return node

    @staticmethod
    def _prefer_local(entries, rel: str) -> list:
        """Same-file matches when there are any: names like ``_row`` repeat across the tree."""
        return [e for e in entries if e[0] == rel] or list(entries)


def _name_of(node: ast.AST) -> str:
    return getattr(node, "id", None) or getattr(node, "attr", None) or ""


def _label(node: ast.AST):
    """The string a literal or a ``NavLabel`` member stands for, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Attribute) and node.attr in NavLabel.__members__:
        return NavLabel[node.attr].value
    return None


def _position(target: ast.AST, name: str):
    if isinstance(target, ast.Tuple):
        for i, element in enumerate(target.elts):
            if isinstance(element, ast.Name) and element.id == name:
                return i
    return None


def _default_of(args: ast.arguments, name: str):
    positional = args.posonlyargs + args.args
    for arg, default in zip(reversed(positional), reversed(args.defaults)):
        if arg.arg == name:
            return default
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        if arg.arg == name:
            return default
    return None
