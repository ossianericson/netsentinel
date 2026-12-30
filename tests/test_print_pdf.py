"""ui/print_pdf.py: a stock Ubuntu has Firefox only, and "Export PDF" asked for Chrome there. A snap may start neither."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent

CHILD = """
import sys, time
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QWidget
QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication(["netsentinel"])
from ui import print_pdf
ends, parent = [], QWidget()
rows = "".join(f"<tr><td>192.168.1.{n % 250}</td><td>{'x' * 2000}</td></tr>" for n in range(1500))
print_pdf.print_html(f"<html><body><h1>Bl\\u00e5b\\u00e4r</h1><table style='width:50%;table-layout:fixed;overflow:hidden'>{rows}</table></body></html>",
                     sys.argv[1], ends.append, parent)
until = time.monotonic() + 100
while not ends and time.monotonic() < until:
    app.processEvents()
    time.sleep(0.01)
print("ends", ends)
sys.stdout.flush()
import os; os._exit(0)
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Windows has Edge for it")
def test_the_engine_of_the_maps_prints_a_large_report(tmp_path):
    pdf, env = tmp_path / "report.pdf", {**os.environ, "QT_QPA_PLATFORM": "offscreen", "TMPDIR": str(tmp_path / "tmp"),
                                         "QTWEBENGINE_DISABLE_SANDBOX": "1"}
    (tmp_path / "tmp").mkdir()
    done = subprocess.run([sys.executable, "-c", CHILD, str(pdf)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=150)
    assert "ends [True]" in done.stdout, done.stderr[-1500:]
    data = pdf.read_bytes()
    assert data.startswith(b"%PDF-") and len(data) > 10_000
    assert not list((tmp_path / "tmp").rglob("*.html")), "the report names every device: no copy may stay behind"


@pytest.mark.parametrize("system, root, expected", [
    ("linux", False, True), ("linux", True, False), ("win32", False, False), ("darwin", False, False)])
def test_where_it_is_used(monkeypatch, system, root, expected):
    """On Windows Edge does it, as before. As root the engine would end the whole program."""
    from ui import print_pdf
    monkeypatch.setitem(sys.modules, "PyQt6.QtWebEngineCore", SimpleNamespace(QWebEnginePage=object))     # a test process has windows already
    monkeypatch.setattr(print_pdf.sys, "platform", system)
    monkeypatch.setattr(print_pdf, "web_engine_refuses_root", lambda: root)
    assert print_pdf.can_print() is expected
