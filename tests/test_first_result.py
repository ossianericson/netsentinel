"""First-run plan, Phase 3: from launch to the device list, and pages that say how to fill them.

The Dashboard is built in a child process (tests/_first_result_child.py, RULE-TP4-DASH).
"""
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytest.importorskip("PyQt6")

_CHILD = Path(__file__).with_name("_first_result_child.py")
_NAMES = re.findall(r"^def (test_\w+)", _CHILD.read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("name", _NAMES)
def test_first_result(name):
    proc = subprocess.run(
        [sys.executable, str(_CHILD), name], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-5000:]


def test_a_host_just_added_is_checked_now_and_not_in_an_hour(monkeypatch):
    import app
    monkeypatch.setattr("PyQt6.QtCore.QTimer", MagicMock())
    window, cert_worker = MagicMock(), MagicMock()
    window._cert_page._load_targets.return_value = []
    window._service_page._load_targets.return_value = []
    app._wire_monitoring(window, MagicMock(), cert_worker, MagicMock(), MagicMock(),
                         MagicMock(), MagicMock())
    targets = [object()]
    for call in window._cert_page.certs_changed.connect.call_args_list:
        call.args[0](targets)
    cert_worker.set_targets.assert_called_once_with(targets)
    cert_worker.run_now.assert_called_once_with()
