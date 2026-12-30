"""
The packed Linux program: two things that PyInstaller's starter leaves to us, and one that a snap does.

1. What NetSentinel starts gets the system's own libraries, not ours. The starter names our folder in LD_LIBRARY_PATH,
   and its hook for Qt our plug-ins in QT_PLUGIN_PATH. Every program that NetSentinel starts inherits both: the browser
   behind a link, nmcli, notify-send, ssh. It then gets a library of another age than the system it belongs to, or Qt
   plug-ins of another version, and ends with an error. This process loses nothing: the loader reads LD_LIBRARY_PATH
   once, at the start, and PyQt6 knows its own folder. Only the web engine's program needs ours too, and Chromium
   starts that one itself. So the build puts a small starter in its place (packaging/linux/web-process).

2. An update puts the new program in the place of the running one. NetSentinel stays in the tray for days, so that is
   the usual case. PyInstaller opens the program's file anew for every page that is opened later, and would read the
   new file at the places of the old one. /proc/self/exe is the running one for as long as it runs.

3. A snap has a runtime folder of its own, one below the user's. The desktop's window system is in the user's.
"""
from __future__ import annotations

import os
import posixpath
import sys

from modules.app_paths import snap

__all__ = ["find_the_desktop", "give_others_their_own_libraries", "go_on_after_an_update", "was_replaced"]

_RUNNING = "/proc/self/exe"


def _is_packed() -> bool:
    return sys.platform.startswith("linux") and bool(getattr(sys, "frozen", False))


def give_others_their_own_libraries() -> None:
    """Once, at the start, before anything else is started. Nothing to do from source and elsewhere."""
    if not _is_packed():
        return
    folder = os.path.abspath(sys._MEIPASS)  # type: ignore[attr-defined]
    before = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)        # there only when the user had one
    if before is None:
        os.environ.pop("LD_LIBRARY_PATH", None)
    else:
        os.environ["LD_LIBRARY_PATH"] = before
    for name, value in list(os.environ.items()):                 # PyInstaller's hooks: Qt, OpenSSL, Tcl
        if value.startswith(folder + os.sep):
            del os.environ[name]


def find_the_desktop() -> None:
    """Once, before the first window. Without it a snap finds only X11, which a desktop may no longer have."""
    name, folder = os.environ.get("WAYLAND_DISPLAY", ""), os.environ.get("XDG_RUNTIME_DIR", "")
    if snap() is not None and name and folder:
        os.environ["WAYLAND_DISPLAY"] = posixpath.join(posixpath.dirname(folder), name)


def go_on_after_an_update() -> bool:
    """Once, at the start. True when modules are read from the running program from now on; `--smoke` asks for that,
    because it depends on the inside of PyInstaller."""
    if not _is_packed():
        return False
    try:
        import pyimod02_importers  # type: ignore[import-not-found]
        pyimod02_importers.pyz_archive._filename = _RUNNING
    except (ImportError, AttributeError):
        return False
    return True


def was_replaced() -> bool:
    """An update has put another program in the place of this one, or it was removed."""
    try:
        return _is_packed() and os.readlink(_RUNNING).endswith(" (deleted)")
    except OSError:
        return False
