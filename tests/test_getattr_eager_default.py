"""RULE-LINT9: a `getattr()` default must not call `.get()` on the same object.

Python evaluates every argument before the call, so in
`getattr(d, "ip", d.get("ip", "?"))` the `d.get(...)` runs first, even when
`d` is a dataclass. A dataclass has no `.get`, so the expression raises
AttributeError for exactly the objects the `getattr` was written for.
`modules/report_html.py` did this for every device and BPDU row from v2.1.13
to v2.7.3, so Full Report, Export HTML and PDF export failed after every real
scan (the tests passed dicts only).

The guard flags `getattr(X, name, D)` where D contains a call `X.get(...)`,
unless D is a conditional expression (`X.get(...) if isinstance(X, dict) else
...`), which only runs the `.get` for a dict.
"""
from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
_ROOTS = [_REPO / "modules", _REPO / "ui", _REPO / "workers",
          _REPO / "app.py", _REPO / "cli.py", _REPO / "svc.py"]


def _files() -> list[Path]:
    out: list[Path] = []
    for root in _ROOTS:
        if root.is_file():
            out.append(root)
        elif root.is_dir():
            out.extend(sorted(root.rglob("*.py")))
    return out


def _violations(src: str, filename: str) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(src, filename=filename)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "getattr" and len(node.args) == 3):
            continue
        obj, _name, default = node.args
        if not isinstance(obj, ast.Name) or isinstance(default, ast.IfExp):
            continue
        for sub in ast.walk(default):
            if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute)
                    and sub.func.attr == "get"
                    and isinstance(sub.func.value, ast.Name)
                    and sub.func.value.id == obj.id):
                found.append((filename, node.lineno))
                break
    return found


def test_guard_catches_the_eager_default_and_allows_the_guarded_form():
    bad = 'risk = getattr(d, "risk_level", d.get("risk_level", "UNKNOWN"))\n'
    guarded = 'x = getattr(b, "src_mac", b.get("src_mac", "") if isinstance(b, dict) else "")\n'
    other = 'y = getattr(d, "ip", cfg.get("ip"))\n'
    assert _violations(bad, "bad.py") == [("bad.py", 1)]
    assert _violations(guarded, "guarded.py") == []
    assert _violations(other, "other.py") == []


def test_no_getattr_default_calls_get_on_the_same_object():
    found: list[tuple[str, int]] = []
    for path in _files():
        rel = path.relative_to(_REPO).as_posix()
        found.extend(_violations(path.read_text(encoding="utf-8"), rel))
    assert not found, (
        "getattr(X, name, X.get(...)) evaluates X.get() before getattr runs, so it "
        "raises AttributeError on the very objects getattr was meant for (RULE-LINT9). "
        "Branch on isinstance(X, dict) instead — see modules/report_html.py::_field(). "
        f"Offenders: {found}"
    )
