"""Windows shuts down, or Setup updates the app: NetSentinel ends properly and at once (2.9.2).

The app lives in the tray, so a request to close only hid the window. When Windows ended the
session the app was killed, and the next start said "NetSentinel closed unexpectedly". Setup had to
wait 30 seconds before it could replace the files.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent


def test_the_app_in_the_tray_ends_with_the_session_and_the_next_start_reports_no_crash(tmp_path):
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen",
           "LOCALAPPDATA": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path), "HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, str(_ROOT / "tests" / "_session_end_child.py")],
                          cwd=_ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180)
    assert done.returncode == 0, done.stdout[-500:] + done.stderr[-3000:]
    records = [json.loads(path.read_text(encoding="utf-8"))
               for path in tmp_path.rglob("sessions/*.json")]
    assert [record["clean_exit"] for record in records] == [True]
