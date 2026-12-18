"""First-run plan, Phase 1: the same question has the same answer on every screen.

The Dashboard is built in a child process (tests/_one_truth_child.py, RULE-TP4-DASH).
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

_CHILD = Path(__file__).with_name("_one_truth_child.py")


@pytest.mark.parametrize("name", [
    "test_every_screen_agrees_after_a_first_scan_and_two_ping_cycles",
    "test_a_real_problem_shows_everywhere_and_clears_everywhere",
    "test_home_and_status_bar_give_the_same_scan_age",
    "test_a_restart_remembers_the_last_scan",
])
def test_one_truth(name):
    proc = subprocess.run(
        [sys.executable, str(_CHILD), name], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-5000:]
