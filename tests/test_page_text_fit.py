"""First-run plan, Phase 4: every page at the default window size, as the user sees it.

No cut-off or squashed text, every "&" shown, no colour emoji. The Dashboard is built in a
child process (tests/_page_text_fit_child.py, RULE-TP4-DASH) with Segoe UI loaded, so text
is measured in the app's real font. On Linux that is Selawik, which the app brings along.

Qt reads a single "&" in a button, check box, tab or menu label as a keyboard-shortcut marker
and hides it ("DNS & Stability" shows as "DNS  Stability"); "&&" shows one "&". The child
catches it on every page; the source check below also catches labels shown only in some
states.
"""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

ROOT = Path(__file__).resolve().parent.parent
_CHILD = Path(__file__).with_name("_page_text_fit_child.py")
_NAMES = re.findall(r"^def (test_\w+)", _CHILD.read_text(encoding="utf-8"), re.M)
_FONT = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "segoeui.ttf"


@pytest.mark.slow
@pytest.mark.skipif(not _FONT.exists() and not sys.platform.startswith("linux"),
                    reason="needs the app's font: Segoe UI (Windows) or Selawik (Linux)")
@pytest.mark.parametrize("name", _NAMES)
def test_page_text_fit(name):
    proc = subprocess.run(
        [sys.executable, str(_CHILD), name], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=300,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-6000:]


# Calls whose text Qt reads for a shortcut marker, and which argument holds the text.
_MNEMONIC_CALLS = {
    "QPushButton": 0, "QToolButton": 0, "QCheckBox": 0, "QRadioButton": 0, "QAction": 0,
    "QGroupBox": 0, "_FlyoutItem": 0, "addAction": 0, "addTab": 1, "insertTab": 2,
    "setTabText": 1,
}
_LONE_AMP = re.compile(r"(?<!&)&(?!&)")


def _literal_text(node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value for v in node.values
                       if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return ""


def test_no_button_menu_or_tab_label_in_the_source_has_a_single_ampersand():
    found = []
    for path in sorted((ROOT / "ui").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            pos = _MNEMONIC_CALLS.get(name)
            if pos is None or len(node.args) <= pos:
                continue
            text = _literal_text(node.args[pos])
            if _LONE_AMP.search(text):
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}: {text!r}")
    assert not found, "write '&&' to show '&':\n" + "\n".join(found)
