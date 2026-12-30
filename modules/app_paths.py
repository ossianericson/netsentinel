"""The per-user data directory (RULE 23). A leaf module: no first-party imports.

Kept apart from ``modules/utils.py`` (which re-exports it) so that modules utils itself
imports, such as ``probe_settings``, can find their files without an import cycle
(RULE-LINT5: CodeQL counts function-level imports).
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Callable, List, Optional

__all__ = ["OUTSIDE_THE_SNAP", "appimage", "beside_the_program", "get_app_data_dir", "menu_entry", "program_files_roots",
           "remove_abandoned_copies", "snap", "unpacked_folder", "user_folder", "user_home", "write_whole"]

#: For the few things that the sandbox of a snap does not let work.
OUTSIDE_THE_SNAP = "NetSentinel as .deb or AppImage, from its GitHub page, can."

#: Where Linux packages put programs. Only root can write there.
_LINUX_PACKAGES = ("/usr", "/opt", "/snap")


def get_app_data_dir() -> Path:
    """
    Return the per-user application data directory for NetSentinel.

    Platform mapping
    ────────────────
    Windows  → %LOCALAPPDATA%\\NetSentinel
    macOS    → ~/Library/Application Support/NetSentinel
    Linux    → $XDG_CONFIG_HOME/NetSentinel  (default: ~/.config/NetSentinel)
    Snap     → ~/snap/netsentinel/common/NetSentinel: snapd copies the other folder at every update

    The directory is created with exist_ok=True before returning.
    """
    system = platform.system()
    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        app_dir = Path(local) / "NetSentinel"
    elif system == "Darwin":
        app_dir = Path.home() / "Library" / "Application Support" / "NetSentinel"
    elif snap() is not None:
        app_dir = Path(os.environ["SNAP_USER_COMMON"]) / "NetSentinel"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "")
        base = Path(xdg) if xdg else Path.home() / ".config"
        app_dir = base / "NetSentinel"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def program_files_roots() -> List[str]:
    """Every folder for installed programs that this process can see.

    On Windows read from `%ProgramFiles%` and friends rather than matched as text: the
    literal string is not something to depend on across locales or WOW64, and
    hard-coding it would be RULE-WIN23's defect in a new place.
    """
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
    values = [os.environ.get(name) for name in names]
    if sys.platform.startswith("linux"):
        values += _LINUX_PACKAGES
    return [os.path.normcase(os.path.abspath(value)) for value in values if value]


def appimage() -> Optional[Path]:
    """The AppImage file that this program runs out of, or None.

    Everything started from an AppImage inherits its variables, a terminal's too. They count only when
    this program lies in the folder that was mounted for it.
    """
    mounted, file = os.environ.get("APPDIR"), os.environ.get("APPIMAGE")
    if not (mounted and file and getattr(sys, "frozen", False)):
        return None
    program = Path(os.path.realpath(sys.executable))
    return Path(file) if program.is_relative_to(os.path.realpath(mounted)) else None


def snap() -> Optional[Path]:
    """The folder of NetSentinel's own snap, or None.

    As above: an editor that is a snap hands its variables to everything that is started in its terminal.
    """
    folder = os.environ.get("SNAP")
    if not (folder and getattr(sys, "frozen", False)):
        return None
    program = Path(os.path.realpath(sys.executable))
    return Path(folder) if program.is_relative_to(os.path.realpath(folder)) else None


def user_home() -> Path:
    """The user's own folder, for what the user should find. In a snap ``Path.home()`` is a folder that
    belongs to one version of it."""
    real = os.environ.get("SNAP_REAL_HOME") if snap() is not None else None
    return Path(real) if real else Path.home()


def user_folder(name: str) -> Path:
    """The user's "Documents" or "Desktop". Linux names them in the user's language, such as "Dokument"."""
    folder = user_home() / name
    if not sys.platform.startswith("linux") or folder.is_dir():
        return folder
    try:
        names = (user_home() / ".config" / "user-dirs.dirs").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return folder
    found = re.search(rf'^XDG_{name.upper()}_DIR="(\$HOME)?/([^"]+)"', names, re.MULTILINE)
    if not found:
        return folder
    return (user_home() if found.group(1) else Path("/")) / found.group(2)


def menu_entry() -> str:
    """The name of the menu entry that the window belongs to: its icon and name on Wayland. snapd names it itself."""
    return "netsentinel_netsentinel" if snap() is not None else "io.github.ossianericson.netsentinel"


def start_command() -> List[str]:
    """What starts this program once more: the AppImage's file, the packed program, or Python with app.py.

    Never the program inside an AppImage: its folder is gone as soon as the last one ends.
    """
    image = appimage()
    if image is not None:
        return [str(image)]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "app.py")]


def beside_the_program(name: str, in_use: Callable[[Path], bool] = Path.exists) -> Optional[Path]:
    """``name`` next to the program, where a portable copy keeps its files, or None.

    None for an installed copy that does not use one there yet. Only an administrator can write
    to Program Files, so one start as administrator made a second, empty database there, and
    whoever switched between the two saw two histories. Inside a macOS app the database went
    away with the old app at every update. A file already in use stays in use.

    An AppImage counts as installed. Only when it lies beside an older download, which kept its history
    there, does it go on with that; any other neighbour of the file is not ours.
    """
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent.parent / name
    image = appimage()
    if image is not None:
        path = image.parent / name
        return path if (image.parent / "NetSentinel.db").exists() and in_use(path) else None
    path = Path(sys.executable).parent / name
    folder = os.path.normcase(os.path.abspath(path.parent))
    installed = (path.parent.parts[-2:] == ("Contents", "MacOS")
                 or any(folder.startswith(root + os.sep) for root in program_files_roots()))
    return None if installed and not in_use(path) else path


def unpacked_folder() -> Optional[Path]:
    """The folder in the temp directory that a one-file build unpacked itself into, or None.

    Only this one may be deleted when the app ends. In a folder build ``sys._MEIPASS`` is the
    installed app's own library folder, and deleting it would delete the installation.
    """
    if not getattr(sys, "frozen", False) or not getattr(sys, "_MEIPASS", ""):
        return None
    folder = Path(sys._MEIPASS).resolve()  # type: ignore[attr-defined]
    in_temp = folder.parent == Path(tempfile.gettempdir()).resolve()
    return folder if in_temp and folder.name.startswith("_MEI") else None


#: What tells an unpacked copy of our window from every other program's _MEI folder.
_OURS = Path("assets", "icons", "NetSentinel.ico")


def remove_abandoned_copies() -> int:
    """Delete what versions before 2.9.2 left in the temp folder; return how many copies.

    The Windows and macOS app was one packed file that unpacked 763 MB there at every start. The
    copy stayed whenever Windows, Setup or a crash ended the app. A one-file build does nothing,
    because another one may be running.
    """
    if not getattr(sys, "frozen", False) or unpacked_folder() is not None:
        return 0
    removed = 0
    for copy in Path(tempfile.gettempdir()).glob("_MEI*"):
        if not (copy / _OURS).is_file():
            continue
        with suppress(OSError):                 # another copy of the app may be cleaning up too
            for part in copy.iterdir():
                if part.name != _OURS.parts[0]:     # goes last: a clean-up that is cut off can go on
                    shutil.rmtree(part, ignore_errors=True)
        shutil.rmtree(copy, ignore_errors=True)
        removed += not copy.exists()
    return removed


def write_whole(path: Path, text: str) -> None:
    """Replace a file in one step: afterwards it holds the new text, or still the old one.

    A plain write empties the file first. With a full disk, or when the PC loses power, what the
    user made (triggers, hooks, map positions, surveys) was cut in half, and no start could read it.
    """
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
