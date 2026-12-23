"""The per-user data directory (RULE 23). A leaf module: no first-party imports.

Kept apart from ``modules/utils.py`` (which re-exports it) so that modules utils itself
imports, such as ``probe_settings``, can find their files without an import cycle
(RULE-LINT5: CodeQL counts function-level imports).
"""
from __future__ import annotations

import os
import platform
from pathlib import Path

__all__ = ["get_app_data_dir", "write_whole"]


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
