"""
Start NetSentinel when somebody logs in, on Linux: one small file in the account's autostart folder.

Every desktop reads that folder (freedesktop.org, "Desktop Application Autostart Specification"). A desktop's own
settings switch an entry off with "Hidden=true", or on GNOME with "X-GNOME-Autostart-enabled=false". Both count here,
so that the box in NetSentinel says what really happens at the next login.
"""
from __future__ import annotations

import configparser
import os
from pathlib import Path

from modules import app_paths

_NAME = "io.github.ossianericson.netsentinel.desktop"


def entry_file() -> Path:
    folder = os.environ.get("XDG_CONFIG_HOME", "")
    return (Path(folder) if folder else Path.home() / ".config") / "autostart" / _NAME


def _read() -> dict:
    """The lines of the entry, {} when there is none or it is none."""
    parser = configparser.RawConfigParser(delimiters=("=",), comment_prefixes=("#",), strict=False)
    parser.optionxform = str                                 # type: ignore[assignment,method-assign]
    try:
        parser.read_string(entry_file().read_text(encoding="utf-8"))
        return dict(parser["Desktop Entry"])
    except (OSError, ValueError, KeyError, configparser.Error):
        return {}


def is_on() -> bool:
    entry = _read()
    return ("Exec" in entry and entry.get("Hidden", "").lower() != "true"
            and entry.get("X-GNOME-Autostart-enabled", "").lower() != "false")


def _word(text: str) -> str:
    """One word of an Exec line. The specification wants both: quotes with escapes inside, and then every
    backslash of the whole value written twice. A "%" alone would stand for a file."""
    for special in '\\"`$':
        text = text.replace(special, "\\" + special)
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def switch(on: bool) -> None:
    """Raises OSError when the file cannot be written or taken away."""
    file = entry_file()
    if not on:
        file.unlink(missing_ok=True)
        return
    command = app_paths.start_command()
    program = command[0]
    if "%" in program:
        command = ["env", *command]      # GLib looks for the first word on the disk before it undoes the "%%"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("\n".join([
        "[Desktop Entry]", "Type=Application", "Name=NetSentinel",
        "Comment=Watches the network from the tray",
        "Exec=" + " ".join(_word(word) for word in [*command, "--startup-logger"]),
        "TryExec=" + program.replace("\\", "\\\\"),       # when the program is gone, nothing is started
        "Icon=io.github.ossianericson.netsentinel", "Terminal=false", ""]), encoding="utf-8")


def follow_the_program() -> None:
    """At each start. An AppImage has its version in its name: the entry of one that is gone goes on with the
    one that runs now. Raises OSError as switch() does."""
    program = _read().get("TryExec", "").replace("\\\\", "\\")
    if program and is_on() and not os.path.exists(program):
        switch(True)
