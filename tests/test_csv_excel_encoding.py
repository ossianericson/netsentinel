"""Every CSV the app writes opens correctly in Excel (regional plan 5.2).

Excel opens a CSV without a UTF-8 BOM in the system's legacy codepage — GBK on Chinese
Windows, cp1252 on English and Swedish — so "小米路由器" and "Åsa" came out garbled.
Writers use encoding="utf-8-sig" (BOM at the start of a new file only; appending to an
existing file adds none). Readers use "utf-8-sig" too, which accepts files with and without
a BOM — read with "utf-8", the BOM glues itself to the first column name.

Scope: `with open(..., encoding=...) as f:` blocks that hand `f` to csv.writer,
csv.DictWriter, csv.reader or csv.DictReader. Text built in memory and written another way
(write_text, zipfile) is covered by behaviour tests in test_exporter.py and
test_report_exporter.py.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_CSV_CALLS = {"writer", "DictWriter", "reader", "DictReader"}


def _open_encoding(call: ast.expr) -> str | None:
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id == "open"):
        return None
    for kw in call.keywords:
        if kw.arg == "encoding" and isinstance(kw.value, ast.Constant):
            return str(kw.value.value)
    return "<none>"


def _hands_to_csv(body: list[ast.stmt], name: str) -> bool:
    for stmt in body:
        for node in ast.walk(stmt):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in _CSV_CALLS and node.args
                    and isinstance(node.args[0], ast.Name) and node.args[0].id == name):
                return True
    return False


def _violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.With):
            continue
        for item in node.items:
            enc = _open_encoding(item.context_expr)
            if enc is None or not isinstance(item.optional_vars, ast.Name):
                continue
            if enc != "utf-8-sig" and _hands_to_csv(node.body, item.optional_vars.id):
                found.append(f"{path.relative_to(_ROOT).as_posix()}:{node.lineno} "
                             f"(encoding={enc})")
    return found


def test_csv_files_are_opened_with_utf8_sig():
    """Fix: open(path, mode, newline="", encoding="utf-8-sig")."""
    offenders = []
    for folder in ("modules", "ui", "workers"):
        for path in sorted((_ROOT / folder).rglob("*.py")):
            offenders += _violations(path)
    assert offenders == [], f"CSV opened without utf-8-sig: {offenders}"


def test_the_guard_sees_a_violation(tmp_path, monkeypatch):
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import csv\n"
        "def f(p):\n"
        "    with open(p, 'w', newline='', encoding='utf-8') as fh:\n"
        "        csv.writer(fh).writerow(['a'])\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "_ROOT", tmp_path)
    assert _violations(bad) == ["bad.py:3 (encoding=utf-8)"]
