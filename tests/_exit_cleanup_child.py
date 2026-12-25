"""Child process for test_exit_cleanup_golden.py: a real window, closed like a packed app.

Not collected by pytest. ``Dashboard.closeEvent()`` ends the process, so it cannot run in the
test session itself (RULE-TP4-DASH). Argument: the folder that stands for ``sys._MEIPASS``.
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests import _lazy_pages_child as _base  # noqa: E402  (isolates settings, keyring, network)


def main(folder: str) -> None:
    app = _base._ensure_app()
    from ui.dashboard import Dashboard
    dash = Dashboard(store=None)
    app.processEvents()
    # Only now: the window above needed the files of the source tree.
    sys.frozen = True
    sys._MEIPASS = folder
    dash._quit_app()


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except BaseException:
        traceback.print_exc()
    os._exit(1)     # closeEvent() ends the process with 0, so arriving here is a failure
