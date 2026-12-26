"""Child process for test_session_end_golden.py: the real window, and Windows ends the session.

Not collected by pytest: a closing Dashboard ends the process (RULE-TP4-DASH).
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests._hermetic_qsettings import install as _install_hermetic_qsettings  # noqa: E402

_install_hermetic_qsettings()   # RULE-T8

from tests._hermetic_keyring import install as _install_hermetic_keyring  # noqa: E402

_install_hermetic_keyring()     # RULE-T8

from tests._hermetic_network import install as _install_hermetic_network  # noqa: E402

_install_hermetic_network()

from PyQt6.QtCore import QMetaObject, Qt  # noqa: E402

from tests import _lazy_pages_child as _base  # noqa: E402


def main() -> None:
    qt = _base._ensure_app()
    import app as program
    from modules.session_record import begin_session
    from ui.dashboard import Dashboard

    begin_session("2.9.2")
    dash = Dashboard(store=None)
    dash._tray_manager.is_available = lambda: True      # there is a tray, so closing only hides
    dash._tray_manager.show_notification = lambda *_: None
    dash.show()
    qt.processEvents()
    program._end_with_the_session(qt, dash)
    # What Qt does for WM_ENDSESSION, in this order (qwindowscontext.cpp).
    QMetaObject.invokeMethod(qt, "aboutToQuit", Qt.ConnectionType.DirectConnection)
    qt.quit()
    qt.processEvents()
    print("still running, window", "visible" if dash.isVisible() else "in the tray")


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        traceback.print_exc()
    os._exit(1)     # a clean end never arrives here
