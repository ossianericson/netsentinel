"""RULE-PERF1: no loop may call both insertRow() and setCellWidget().

Each cell widget holds a persistent model index, and every insertRow() on a
visible table revisits all of them, so filling a table row by row with a widget
in each row is O(n²). Threat Intel's 5,000-row fill blocked the GUI thread for
18 s (the 2026-12-13 chaos-run hang after Update Feeds); sizing the table once
with setRowCount() took it to under 1 s.

BASELINE lists the loops that did this when the guard was added, keyed by file
and enclosing function. Their tables are small today. The baseline may only
shrink: a fixed site must be removed from it, and no new site may be added.
"""
from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent

BASELINE: set[tuple[str, str]] = {
    ("ui/pages/cert_page.py", "_populate"),
    ("ui/pages/inventory_page.py", "_refresh"),
    ("ui/pages/notif_alert_history.py", "_refresh_alert_history"),
    ("ui/pages/security_overview_page.py", "_rebuild_unacked_alerts_table"),
    ("ui/pages/security_overview_page.py", "_rebuild_scan_status_table"),
    ("ui/pages/service_page.py", "_populate"),
    ("ui/pages/trend_page.py", "_populate_table"),
    ("ui/pages/uptime_page.py", "_populate"),
    ("ui/tabs_analysis.py", "_run_iot_monitor"),
    ("ui/tabs_analysis.py", "_run_benchmark"),
    ("ui/tabs_analysis.py", "_drain_iot_alerts"),
}


def _sites(src: str, rel: str) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for fn in ast.walk(ast.parse(src, filename=rel)):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for loop in ast.walk(fn):
            if not isinstance(loop, (ast.For, ast.While)):
                continue
            calls = {n.func.attr for n in ast.walk(loop)
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
            if {"insertRow", "setCellWidget"} <= calls:
                found.add((rel, fn.name))
                break
    return found


def _scan() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for path in sorted((_REPO / "ui").rglob("*.py")):
        rel = path.relative_to(_REPO).as_posix()
        found |= _sites(path.read_text(encoding="utf-8"), rel)
    return found


def test_guard_sees_a_row_by_row_fill_with_cell_widgets():
    bad = ("def fill(t, rows):\n"
           "    for r in rows:\n"
           "        t.insertRow(t.rowCount())\n"
           "        t.setCellWidget(t.rowCount() - 1, 0, None)\n")
    good = ("def fill(t, rows):\n"
            "    t.setRowCount(len(rows))\n"
            "    for i, r in enumerate(rows):\n"
            "        t.setCellWidget(i, 0, None)\n")
    assert _sites(bad, "x.py") == {("x.py", "fill")}
    assert _sites(good, "x.py") == set()


def test_no_new_row_by_row_fill_with_cell_widgets():
    new = _scan() - BASELINE
    assert not new, (
        "insertRow() inside a loop that also calls setCellWidget() is O(n²) on a "
        "visible table (RULE-PERF1). Call setRowCount(len(rows)) once, then fill "
        f"row by row. New sites: {sorted(new)}"
    )


def test_baseline_only_shrinks():
    gone = BASELINE - _scan()
    assert not gone, (
        f"These sites no longer insert row by row — remove them from BASELINE: {sorted(gone)}"
    )
