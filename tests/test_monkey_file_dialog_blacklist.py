"""
Guards tools/monkey_test.py's _BLACKLIST against file-dialog openers.

WHY THIS EXISTS
---------------
The v2.7.4 chaos run (2026-12-14, run_20261214_115854) was not clean under
RULE-CHAOS2 because of a harness gap, not an app death: Geo Map's
"Import a .mmdb file…" button (added in v2.7.1) opens QFileDialog.getOpenFileName,
was missing from _BLACKLIST, and the monkey drove the native dialog through UIA.
faulthandler logged +169,820 b of 0x8001010e dumps (crash log growth = dirty run).

A file picker is an OS-modal flow the harness cannot dismiss, which is the
app-lifecycle reason RULE-CHAOS2 allows for excluding a control. Every control
that opens one must be blacklisted, and the next new import/export button must
not be able to slip past silently again.

HOW
---
1. Find every function under ui/ that calls QFileDialog.get*() or builds a
   QFileDialog(...).
2. Find what triggers it: `<button>.clicked.connect(self.<fn>)` (or a lambda
   calling it), `menu.addAction("text", self.<fn>)`, or a ("text", "<fn>")
   tuple. Resolve the button's text from its construction
   (QPushButton("…"), _btn("…"), EmptyStateCard(btn_label="…")).
3. Assert the text, as UIA names it, is blacklisted.

A function whose trigger cannot be resolved statically must be listed in
_INDIRECT with a reason and the visible texts that lead to it — so a new
unresolvable opener fails here instead of being skipped.

These tests are plain-import (no UIA session), like test_monkey_chrome_coverage.py.
"""
import ast
import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
UI = REPO / "ui"

_DIALOG_FUNCS = {"getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory"}

# (path relative to repo, function name) -> (reason, visible texts that must be blacklisted)
_INDIRECT = {
    ("ui/export_mixin.py", "_export_report"): (
        "Dashboard mixin. Triggers: the header's hidden, textless _btn_export; the "
        "Overview page's '⬇  Export…' button via its export_requested signal; and the "
        "command-palette 'Export Report' action (the monkey types only _SAFE_PAGES names).",
        ["⬇  Export…"],
    ),
    ("ui/pages/log_source_panel.py", "_do_export"): (
        "Runs from the date-range dialog's OK button ('Export CSV'), which the "
        "'↓ Export' button opens.",
        ["Export CSV", "↓ Export"],
    ),
    ("ui/tabs_logger.py", "_load_log_file"): (
        "Called by _on_log_analyse_clicked, the slot of the Network Logger button, which "
        "goes back to the live log instead while one is running and a file is shown.",
        ["⊕  Load && Analyse"],
    ),
    ("ui/pages/network_map_page.py", "_on_export_data"): (
        "Slot for the web bridge's export_ready signal, fired by the 'Export PNG' button.",
        ["Export PNG"],
    ),
}

# Nav labels that were already blacklisted before this guard existed. The patterns
# that match them ("port scan") target the scan buttons; any NEW nav label matched
# by a pattern would hide that page's flyout item from chaos coverage.
_BASELINE_BLACKLISTED_NAV_LABELS = {"Port Scanner", "Port Scan (TCP)", "Port Scan (UDP)"}


@pytest.fixture(scope="module")
def monkey():
    """Import tools/monkey_test.py without running its CLI."""
    spec = importlib.util.spec_from_file_location(
        "monkey_test_fd_mod", REPO / "tools" / "monkey_test.py"
    )
    mod = importlib.util.module_from_spec(spec)
    argv = sys.argv
    sys.argv = ["monkey_test.py"]
    try:
        spec.loader.exec_module(mod)
    except ImportError:
        pytest.skip("pywinauto/psutil not installed (dev-only dependency)")
    except SystemExit:
        pass  # argparse ran; module object is still populated
    finally:
        sys.argv = argv
    return mod


def _uia_name(text: str) -> str:
    """Qt strips mnemonic ampersands from a button's accessible name."""
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def _is_dialog_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr in _DIALOG_FUNCS:
        return isinstance(f.value, ast.Name) and f.value.id == "QFileDialog"
    return isinstance(f, ast.Name) and f.id == "QFileDialog"


def _dialog_functions(tree: ast.AST):
    """Innermost function defs that contain a QFileDialog call."""
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        has = any(_is_dialog_call(n) for n in ast.walk(fn))
        nested = any(
            isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)) and c is not fn
            and any(_is_dialog_call(n) for n in ast.walk(c))
            for c in ast.walk(fn)
        )
        if has and not nested:
            out.append(fn.name)
    return out


def _target_key(node: ast.AST):
    """'self._btn' or 'btn' for an assignment target / connect receiver."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def _refers_to(node: ast.AST, fn: str) -> bool:
    """self.fn, fn, or a lambda whose body calls self.fn(...)."""
    for n in ast.walk(node):
        if isinstance(n, ast.Attribute) and n.attr == fn:
            return True
        if isinstance(n, ast.Name) and n.id == fn:
            return True
    return False


def _button_texts(tree: ast.AST):
    """Map 'self._btn' / 'btn' -> constructor text."""
    texts = {}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)):
            continue
        call = n.value
        text = None
        if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
            text = call.args[0].value
        for kw in call.keywords:
            if kw.arg in ("btn_label", "text") and isinstance(kw.value, ast.Constant):
                text = kw.value.value
        if text is None:
            continue
        for t in n.targets:
            key = _target_key(t)
            if key:
                texts[key] = text
    return texts


def _triggers(tree: ast.AST, fn: str):
    """Return (resolved_texts, unresolved_count) for triggers of fn in one file."""
    texts = _button_texts(tree)
    resolved, unresolved = [], 0
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Attribute):
            continue
        # <x>.clicked.connect(<ref to fn>)
        if (n.func.attr == "connect" and isinstance(n.func.value, ast.Attribute)
                and n.func.value.attr == "clicked" and n.args and _refers_to(n.args[0], fn)):
            key = _target_key(n.func.value.value)
            if key in texts:
                resolved.append(texts[key])
            else:
                unresolved += 1
        # menu.addAction("text", <ref to fn>)
        elif (n.func.attr == "addAction" and len(n.args) >= 2
              and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)
              and _refers_to(n.args[1], fn)):
            resolved.append(n.args[0].value)
    # ("Text", "fn") tuples — data-driven button rows
    for n in ast.walk(tree):
        if (isinstance(n, ast.Tuple) and len(n.elts) == 2
                and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in n.elts)
                and n.elts[1].value == fn):
            resolved.append(n.elts[0].value)
    return resolved, unresolved


def _parse(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def _collect_sites():
    """[(rel_path, fn, [texts], unresolved)] for every file-dialog function in ui/."""
    files = {p: _parse(p) for p in sorted(UI.rglob("*.py"))}
    # Dashboard mixins (ui/*.py, ui/nav/) share one `self`, so a slot defined in
    # one file is connected in another. Pages are separate widgets.
    mixin_files = [p for p in files if "pages" not in p.relative_to(UI).parts
                   and "widgets" not in p.relative_to(UI).parts]
    sites = []
    for path, tree in files.items():
        for fn in _dialog_functions(tree):
            texts, unresolved = _triggers(tree, fn)
            if path in mixin_files:
                for other in mixin_files:
                    if other is path:
                        continue
                    t2, u2 = _triggers(files[other], fn)
                    texts += t2
                    unresolved += u2
            rel = path.relative_to(REPO).as_posix()
            sites.append((rel, fn, texts, unresolved))
    return sites


def test_finds_the_geo_map_import_button():
    """Self-test: the resolver sees the button that caused the 2026-12-14 dirty run."""
    sites = {(rel, fn): texts for rel, fn, texts, _ in _collect_sites()}
    assert "Import a .mmdb file…" in sites[("ui/pages/geo_map_page.py", "_on_import_db")]


def test_every_file_dialog_trigger_is_blacklisted(monkey):
    missing, unresolvable = [], []
    for rel, fn, texts, unresolved in _collect_sites():
        indirect = _INDIRECT.get((rel, fn))
        if indirect:
            texts = texts + indirect[1]
        elif not texts or unresolved:
            unresolvable.append(f"{rel}::{fn} (resolved={texts}, unresolved triggers={unresolved})")
        for text in texts:
            if not monkey._is_blacklisted(_uia_name(text), ""):
                missing.append(f"{text!r}  ->  {rel}::{fn}")
    assert not unresolvable, (
        "These functions open a QFileDialog but the guard could not resolve the visible "
        "control that triggers them. Add an _INDIRECT entry naming the reason and the "
        "visible text(s) that lead to it:\n  " + "\n  ".join(unresolvable)
    )
    assert not missing, (
        "These controls open a native file dialog but are not in _BLACKLIST "
        "(tools/monkey_test.py). The monkey will drive the OS dialog through UIA "
        "(0x8001010e crash-log dumps, RULE-CHAOS2). Add a narrow pattern to the "
        "'File open/save dialogs' block:\n  " + "\n  ".join(missing)
    )


def test_indirect_entries_are_not_stale():
    sites = {(rel, fn) for rel, fn, _, _ in _collect_sites()}
    stale = [k for k in _INDIRECT if k not in sites]
    assert not stale, f"_INDIRECT entries no longer open a file dialog — remove them: {stale}"


def test_no_new_nav_label_is_blacklisted(monkey):
    tree = _parse(UI / "nav" / "labels.py")
    labels = {n.value.value for n in ast.walk(tree)
              if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
              and isinstance(n.value.value, str)}
    hit = {lbl for lbl in labels if monkey._is_blacklisted(lbl, "")}
    new = hit - _BASELINE_BLACKLISTED_NAV_LABELS
    assert not new, (
        f"_BLACKLIST now matches nav page label(s) {sorted(new)}: the monkey could no "
        "longer click their flyout items. Narrow the pattern (e.g. include the button's "
        "leading glyph)."
    )
