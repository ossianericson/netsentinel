"""modules/packed_linux.py: what the packed Linux program starts gets the system's libraries, not ours, and an update
does not break the one that runs.

v2.9.4 on Ubuntu 24.04 and 26.04: `gio open`, which opens links on GNOME, and notify-send ended with "undefined symbol", because
PyInstaller's starter had put our folder in front of the system's for every program that NetSentinel started."""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from modules import packed_linux

ROOT = Path(__file__).resolve().parent.parent
_OURS = ("LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "OPENSSL_MODULES")


@pytest.fixture
def packed(monkeypatch, tmp_path):
    """A packed program in tmp_path, as PyInstaller's starter leaves it."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    for name in _OURS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", str(tmp_path))
    monkeypatch.setenv("QT_PLUGIN_PATH", str(tmp_path / "PyQt6/Qt6/plugins"))
    monkeypatch.setenv("QML2_IMPORT_PATH", str(tmp_path / "PyQt6/Qt6/qml"))
    return tmp_path


@pytest.mark.skipif(sys.platform == "win32", reason="env is a command of Linux and macOS")
def test_a_program_that_we_start_sees_nothing_of_ours(packed):
    packed_linux.give_others_their_own_libraries()
    said = subprocess.run(["env"], capture_output=True, text=True, check=True).stdout
    assert str(packed) not in said and "LD_LIBRARY_PATH" not in said


def test_what_the_user_had_set_comes_back(packed, monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", f"{packed}:/opt/driver")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/opt/driver")
    packed_linux.give_others_their_own_libraries()
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/driver" and "LD_LIBRARY_PATH_ORIG" not in os.environ


def test_what_is_not_ours_stays(packed, monkeypatch):
    monkeypatch.setenv("QT_PLUGIN_PATH", "/usr/lib/qt6/plugins")
    packed_linux.give_others_their_own_libraries()
    assert os.environ["QT_PLUGIN_PATH"] == "/usr/lib/qt6/plugins"


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script")
def test_the_web_engines_program_gets_ours_and_every_word(tmp_path):
    """Chromium starts it itself, by its name, and it needs libraries that lie in our folder."""
    folder = tmp_path / "with a space" / "_internal"
    starter = folder / "PyQt6/Qt6/libexec/QtWebEngineProcess"
    real = starter.with_name("QtWebEngineProcess.bin")
    real.parent.mkdir(parents=True)
    real.write_text('#!/bin/sh\nprintf "%s|" "$LD_LIBRARY_PATH" "$@"\n')
    starter.write_bytes((ROOT / "packaging/linux/web-process").read_bytes())
    for file in (real, starter):
        file.chmod(0o755)
    without = {name: value for name, value in os.environ.items() if name != "LD_LIBRARY_PATH"}
    for env, words, wanted in ((without, ["--type=zygote", "two words"], f"{folder}|--type=zygote|two words|"),
                               ({**without, "LD_LIBRARY_PATH": "/opt/driver"}, [], f"{folder}:/opt/driver|")):
        said = subprocess.run([str(starter), *words], capture_output=True, text=True, check=True, env=env).stdout
        assert said == wanted


@pytest.mark.parametrize("platform, frozen", [("linux", False), ("darwin", True), ("win32", True)])
def test_elsewhere_nothing_changes(packed, monkeypatch, platform, frozen):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    before = dict(os.environ)
    packed_linux.give_others_their_own_libraries()
    assert dict(os.environ) == before


@pytest.mark.parametrize("program", ["app.py", "cli.py"])
def test_each_program_does_it_before_it_loads_the_rest(program):
    """Whatever is imported later may start a program at once."""
    lines = ast.parse((ROOT / program).read_text(encoding="utf-8-sig")).body
    calls = [i for i, node in enumerate(lines) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
             and "give_others" in ast.unparse(node.value.func)]
    ours = [i for i, node in enumerate(lines) if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in ("modules", "ui", "workers")
            and node.module not in ("modules.packed_linux", "modules.console_codec")]
    assert calls and (not ours or calls[0] < ours[0])


@pytest.mark.parametrize("spec", ["NetSentinel.spec", "NetSentinelCLI.spec"])
def test_it_is_in_the_build(spec):
    """The starter too: test_spec_hiddenimports.py, test_linux_is_a_folder_..."""
    assert '"modules.packed_linux"' in (ROOT / spec).read_text(encoding="utf-8")


# ── An update while it runs ───────────────────────────────────────────────────

def test_pages_opened_after_an_update_come_from_the_running_program(packed, monkeypatch):
    """PyInstaller opens the program's file for each module that is loaded later. After an update that is the new one, and
    the page ended with "Error -5 while decompressing data" (tried with a small program, 2026-12-29)."""
    from types import SimpleNamespace
    archive = SimpleNamespace(_filename="/usr/lib/netsentinel/NetSentinel")
    monkeypatch.setitem(sys.modules, "pyimod02_importers", SimpleNamespace(pyz_archive=archive))
    assert packed_linux.go_on_after_an_update()
    assert archive._filename == "/proc/self/exe"
    monkeypatch.setitem(sys.modules, "pyimod02_importers", SimpleNamespace())
    assert not packed_linux.go_on_after_an_update(), "--smoke then fails, in the build and not at the user's"


def test_from_source_nothing_is_read_in_another_way():
    assert not packed_linux.go_on_after_an_update() and not packed_linux.was_replaced()


@pytest.mark.parametrize("exe, replaced", [("/usr/lib/netsentinel/NetSentinel", False), ("/usr/lib/netsentinel/NetSentinel (deleted)", True)])
def test_it_knows_that_it_was_replaced(packed, monkeypatch, exe, replaced):
    monkeypatch.setattr(packed_linux.os, "readlink", lambda _path: exe)
    assert packed_linux.was_replaced() is replaced


def test_the_window_says_so_once(qt_app, monkeypatch):
    """Whoever starts it from the menu again gets the old window back, because closing only hides it."""
    from PyQt6.QtWidgets import QLabel, QWidget
    from ui import linux_notices as m
    window = QWidget()
    window._update_bar, window._update_bar_lbl = QLabel(window), QLabel(window)
    window._update_bar.hide()
    monkeypatch.setattr(m, "_EVERY_MS", 10)
    replaced = []
    monkeypatch.setattr(m, "was_replaced", lambda: bool(replaced))
    looking = m.watch_for_an_update(window)

    def wait():
        import time
        until = time.perf_counter() + 0.2
        while time.perf_counter() < until:
            qt_app.processEvents()
    wait()
    assert window._update_bar.isHidden() and looking.isActive()
    replaced.append(1)
    wait()
    assert not window._update_bar.isHidden() and "Quit" in window._update_bar_lbl.text() and not looking.isActive()
    m.no_need_for_root(window)
    assert "no longer needs sudo" in window._update_bar_lbl.text()
    anchor = m._HOW.partition("#")[2]
    headings = re.findall(r"^#+ (.+)$", (ROOT / "README.md").read_text(encoding="utf-8"), re.M)
    assert anchor in {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in headings}, "the link leads to a heading"
    window.deleteLater()
    qt_app.processEvents()


def test_nothing_that_a_hook_sets_leads_others_into_our_folder(packed, monkeypatch):
    """GitHub's Python has Tcl, so PyInstaller's hook for it named our folder too. A list of names missed that one."""
    monkeypatch.setenv("TCL_LIBRARY", str(packed / "_tcl_data"))
    packed_linux.give_others_their_own_libraries()
    assert not [name for name, value in os.environ.items() if value.startswith(str(packed))]


# ── In a snap ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("inside, display, found", [
    (True, "wayland-0", "/run/user/1000/wayland-0"), (True, "/run/user/1000/wayland-1", "/run/user/1000/wayland-1"),
    (True, None, None), (False, "wayland-0", "wayland-0")])
def test_wayland_is_found_from_inside_a_snap(monkeypatch, inside, display, found):
    """A snap gets a runtime folder of its own, one below the user's, and the desktop's socket is not in there."""
    monkeypatch.setattr(packed_linux, "snap", lambda: "/snap/netsentinel/1" if inside else None)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000/snap.netsentinel" if inside else "/run/user/1000")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    if display:
        monkeypatch.setenv("WAYLAND_DISPLAY", display)
    packed_linux.find_the_desktop()
    assert os.environ.get("WAYLAND_DISPLAY") == found
