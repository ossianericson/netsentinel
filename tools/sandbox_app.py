"""Start the real app on a throwaway profile, with a script inside its event loop.

Shared by the developer tools that walk through or time the app (first_run_walk.py,
startup_profile.py). The settings, the database, the passwords and the registry of the person
who runs them are never read or changed, and a NetSentinel that is already open is left alone.
Not part of any build.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
_HOME_VARIABLES = ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME",
                   "XDG_DATA_HOME", "XDG_CACHE_HOME")


def environment(profile: Path, screen: str = "", scale: str = "") -> dict:
    """The environment for a child process that calls `run()`.

    ``screen`` ("1366x728", in physical pixels) opens the app on a simulated screen of that size,
    on any system and without showing anything; without it the app opens on the real screen.
    ``scale`` is the display scaling ("1.25").
    """
    env = {**os.environ, **{name: str(profile) for name in _HOME_VARIABLES},
           "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8",
           "PYTHON_KEYRING_BACKEND": "tests._hermetic_keyring.MemoryKeyring"}
    drive, rest = os.path.splitdrive(str(profile))
    env.update(HOMEDRIVE=drive, HOMEPATH=rest)
    if scale:
        env["QT_SCALE_FACTOR"] = scale
    if screen:
        width, height = (int(n) for n in screen.lower().split("x"))
        config = profile / "screen.json"
        config.write_text(json.dumps({
            "synchronousWindowSystemEvents": False, "windowFrameMargins": False,
            "screens": [{"name": "simulated", "x": 0, "y": 0, "width": width, "height": height,
                         "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1.0}]}), encoding="utf-8")
        # A path with a colon ("C:\\...") would end the option; the child runs in the profile.
        env["QT_QPA_PLATFORM"] = f"offscreen:configfile={config.name}"
    return env


def install(profile: Path) -> None:
    """Point everything that is stored at ``profile``. Before any `modules` or `ui` import."""
    if Path.home() != profile:
        raise SystemExit("start this through environment(): the home folder is still the real one")
    sys.path.insert(0, str(ROOT))
    from tests._hermetic_qsettings import install as _qsettings
    from tests._hermetic_keyring import install as _keyring
    _qsettings(profile / "settings")
    _keyring()
    from modules import app_paths, single_instance
    # Run from source, the app keeps its database and settings beside the program: in the clone.
    app_paths.beside_the_program = lambda *_a, **_k: None
    # An open NetSentinel would answer "already running", and this start would end at once.
    single_instance.acquire_instance_mutex = lambda _name: (True, None)


def run(script: Callable, arguments: tuple = ()) -> None:
    """Start `app.main()`; call ``script(window)`` as soon as its event loop turns.

    Does not return: the app ends the process itself when the script closes the window.
    """
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    real_exec = QApplication.exec

    def _exec(*_args) -> int:
        from ui.dashboard import Dashboard
        window = next(w for w in QApplication.topLevelWidgets() if isinstance(w, Dashboard))
        start = QTimer(window)
        start.setSingleShot(True)
        start.timeout.connect(lambda: script(window))
        start.start(0)
        return real_exec()

    QApplication.exec = staticmethod(_exec)
    sys.argv = [str(ROOT / "app.py"), *arguments]
    import app
    app.main()
