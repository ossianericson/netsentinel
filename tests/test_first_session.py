"""First-run plan, Phase 2: one voice, and a menu that matches the page.

The Dashboard is built in a child process (tests/_first_session_child.py, RULE-TP4-DASH).
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

_CHILD = Path(__file__).with_name("_first_session_child.py")
_NAMES = re.findall(r"^def (test_\w+)", _CHILD.read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("name", _NAMES)
def test_first_session(name):
    if name.endswith("_native") and sys.platform != "win32":
        pytest.skip("measures text with Windows fonts; offscreen ones are about twice as wide")
    proc = subprocess.run(
        [sys.executable, str(_CHILD), name], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-5000:]
