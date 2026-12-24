"""The per-user data directory (RULE 23). A leaf module: no first-party imports.

Kept apart from ``modules/utils.py`` (which re-exports it) so that modules utils itself
imports, such as ``probe_settings``, can find their files without an import cycle
(RULE-LINT5: CodeQL counts function-level imports).
"""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Callable, List, Optional

__all__ = ["beside_the_program", "get_app_data_dir", "program_files_roots", "write_whole"]


def get_app_data_dir() -> Path:
    """
    Return the per-user application data directory for NetSentinel.

    Platform mapping
    ────────────────
    Windows  → %LOCALAPPDATA%\\NetSentinel
    macOS    → ~/Library/Application Support/NetSentinel
    Linux    → $XDG_CONFIG_HOME/NetSentinel  (default: ~/.config/NetSentinel)

    The directory is created with exist_ok=True before returning.
    """
    system = platform.system()
    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        app_dir = Path(local) / "NetSentinel"
    elif system == "Darwin":
        app_dir = Path.home() / "Library" / "Application Support" / "NetSentinel"
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "")
        base = Path(xdg) if xdg else Path.home() / ".config"
        app_dir = base / "NetSentinel"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def program_files_roots() -> List[str]:
    """Every Program Files root this process can see, from the environment.

    Read from `%ProgramFiles%` and friends rather than matched as text: the
    literal string is not something to depend on across locales or WOW64, and
    hard-coding it would be RULE-WIN23's defect in a new place.
    """
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
    values = (os.environ.get(name) for name in names)
    return [os.path.normcase(os.path.abspath(value)) for value in values if value]


def beside_the_program(name: str, in_use: Callable[[Path], bool] = Path.exists) -> Optional[Path]:
    """``name`` next to the program, where a portable copy keeps its files, or None.

    None for an installed copy that does not use one there yet. Only an administrator can write
    to Program Files, so one start as administrator made a second, empty database there, and
    whoever switched between the two saw two histories. Inside a macOS app the database went
    away with the old app at every update. A file already in use stays in use.
    """
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent.parent / name
    path = Path(sys.executable).parent / name
    folder = os.path.normcase(os.path.abspath(path.parent))
    installed = (path.parent.parts[-2:] == ("Contents", "MacOS")
                 or any(folder.startswith(root + os.sep) for root in program_files_roots()))
    return None if installed and not in_use(path) else path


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
