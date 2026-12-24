"""tools/startup_profile.py: the names it times are the names the app has.

It had been broken since ``Dashboard._init_pages`` was split up, and nobody could tell.
"""
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "startup_profile.py"
sys.path.insert(0, str(_TOOL.parent))
import startup_profile as profile  # noqa: E402


def test_the_report_names_the_longest_pause_first():
    start = {"stages": {"Python runs": 0.1, "the window can be used": 4.2},
             "still": [{"at": 5.0, "seconds": 0.2, "during": "Home"},
                       {"at": 6.0, "seconds": 0.9, "during": ""}]}
    lines = profile.report("Start 1", start).splitlines()
    assert lines[0] == "Start 1" and "4.20 s  the window can be used" in lines[2]
    assert "stood still 2 times, 1.1 s together" in lines[3]
    assert lines[4].strip() == "0.90 s  at 6.0 s"
    assert lines[5].strip() == "0.20 s  at 5.0 s  (building Home)"
    assert "every page is built" in profile.missing(start)


def test_a_real_start_reaches_every_stage():
    done = subprocess.run([sys.executable, str(_TOOL), "--starts", "1", "--offline", "--theme-change",
                           "--screen", "1366x728"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=280)
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-3000:]
    for stage in profile.STAGES:
        assert stage in done.stdout, done.stdout
    assert "a theme change takes" in done.stdout, done.stdout
