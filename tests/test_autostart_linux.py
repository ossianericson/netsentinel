"""modules/autostart_linux.py: NetSentinel starts when somebody logs in, through a file that every desktop reads."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from modules import app_paths, autostart, autostart_linux as linux

_NAME = "io.github.ossianericson.netsentinel.desktop"


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    """An account of its own, and a program that is there."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    program = tmp_path / "NetSentinel"
    program.touch()
    monkeypatch.setattr(app_paths, "start_command", lambda: [str(program)])
    return tmp_path


def _entry(home: Path) -> Path:
    return home / "config" / "autostart" / _NAME


def _lines(home: Path) -> dict:
    head, *rest = _entry(home).read_text(encoding="utf-8").splitlines()
    assert head == "[Desktop Entry]"
    return dict(line.split("=", 1) for line in rest)


def _words(line: str) -> list:
    """An Exec line as a desktop reads it: first the escapes of every value, then the quotes, then the "%"."""
    line = line.replace("\\\\", "\\")
    words, word, quoted, i = [], "", False, 0
    while i < len(line):
        if line[i] == '"':
            quoted = not quoted
        elif line[i] == "\\" and quoted:
            i += 1
            word += line[i]
        elif line[i] == " " and not quoted:
            words.append(word)
            word = ""
        else:
            word += line[i]
        i += 1
    return [w.replace("%%", "%") for w in [*words, word]]


def test_on_writes_the_entry_and_off_takes_it_away(home):
    assert not linux.is_on()
    linux.switch(True)
    assert linux.is_on()
    lines = _lines(home)
    assert _words(lines["Exec"]) == [str(home / "NetSentinel"), "--startup-logger"], "in the tray, with the logger, as on Windows"
    assert lines["TryExec"].replace("\\\\", "\\") == str(home / "NetSentinel"), "a desktop stays silent when the program is gone"
    assert lines["Type"] == "Application" and lines["Name"] == "NetSentinel"
    linux.switch(False)
    assert not linux.is_on() and not _entry(home).exists()
    linux.switch(False)          # nothing to take away is no error


def test_without_xdg_config_home_it_is_the_usual_folder(home, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setattr(Path, "home", lambda: home)
    linux.switch(True)
    assert (home / ".config" / "autostart" / _NAME).exists()


@pytest.mark.parametrize("line", ["Hidden=true", "X-GNOME-Autostart-enabled=false", "Hidden = True"])
def test_switched_off_in_the_desktops_own_settings_is_off(home, line):
    linux.switch(True)
    with _entry(home).open("a", encoding="utf-8") as file:
        file.write(line + "\n")
    assert not linux.is_on()
    linux.switch(True)
    assert linux.is_on() and line not in _entry(home).read_text(encoding="utf-8"), "switched on in NetSentinel, it is on"


@pytest.mark.parametrize("folder", ["with a space", "100% mine", 'quo"te', "back\\slash", "dollar$HOME", "tick`date`", "åäö"])
def test_a_program_in_an_odd_folder_is_found_again(home, monkeypatch, folder):
    if sys.platform == "win32" or os.name == "nt":
        pytest.skip("Windows allows no such names")
    program = home / folder / "NetSentinel"
    program.parent.mkdir()
    program.touch()
    monkeypatch.setattr(app_paths, "start_command", lambda: [str(program), "app.py"])
    linux.switch(True)
    first = ["env"] if "%" in folder else []         # else GLib finds no such program, and GNOME starts nothing
    assert _words(_lines(home)["Exec"]) == [*first, str(program), "app.py", "--startup-logger"]
    if shutil.which("desktop-file-validate"):
        said = subprocess.run(["desktop-file-validate", str(_entry(home))], capture_output=True, text=True)
        assert said.returncode == 0, said.stdout


def test_a_new_appimage_takes_over_from_the_one_that_is_gone(home, monkeypatch):
    """The version is in the file's name. Who downloads the new one and deletes the old one would never see
    NetSentinel start by itself again."""
    linux.switch(True)
    new = home / "NetSentinel-new"
    new.touch()
    monkeypatch.setattr(app_paths, "start_command", lambda: [str(new)])
    linux.follow_the_program()
    assert _words(_lines(home)["Exec"])[0] == str(home / "NetSentinel"), "the old one is still there: leave it"
    (home / "NetSentinel").unlink()
    linux.follow_the_program()
    assert _words(_lines(home)["Exec"])[0] == str(new)


def test_what_is_switched_off_stays_off(home):
    linux.follow_the_program()
    assert not _entry(home).exists()
    linux.switch(True)
    with _entry(home).open("a", encoding="utf-8") as file:
        file.write("Hidden=true\n")
    (home / "NetSentinel").unlink()
    linux.follow_the_program()
    assert not linux.is_on()


def test_a_file_that_is_no_entry_is_no_autostart(home):
    _entry(home).parent.mkdir(parents=True)
    for rubbish in (b"", b"\xff\xfe\x00", b"Exec=NetSentinel\n", b"[Other]\nExec=x\n"):
        _entry(home).write_bytes(rubbish)
        assert not linux.is_on()


def test_the_one_door_for_settings_and_tray(home):
    assert autostart.autostart_backend() == "xdg"
    before = autostart.autostart_state()
    assert (before.enabled, before.can_change, before.reason) == (False, True, "")
    assert autostart.set_autostart(True).enabled and autostart.autostart_state().enabled
    assert not autostart.set_autostart(False).enabled


def test_a_folder_that_cannot_be_written_is_said(home, monkeypatch):
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(linux, "switch", full)
    state = autostart.set_autostart(True)
    assert not state.enabled and state.can_change
    assert "No space left on device" in state.reason


def test_on_a_mac_it_is_still_not_there(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    state = autostart.autostart_state()
    assert state.backend == "none" and not state.can_change and "Linux" in state.reason
