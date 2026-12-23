"""One database for one user, however the app is started (trust work, session 27).

An installed app chose its place by "can I write next to the program?". A start as administrator
can, a normal start cannot: v2.8.0 made a second, empty database and settings file in Program
Files, and whoever switched saw two histories. In a macOS app they went away at every update.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from modules.app_paths import beside_the_program


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A PC whose folders can all be written to, the way an administrator sees it."""
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "Program Files"))
    for name in ("ProgramFiles(x86)", "ProgramW6432"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: home)
    monkeypatch.setattr("modules.plugin_system._get_app_data_dir", lambda: home)
    monkeypatch.setattr("modules.plugin_system._plugins_dir_cache", None)
    monkeypatch.setattr(Path, "home", lambda: home)

    def installed_in(*parts) -> Path:
        folder = tmp_path.joinpath(*parts)
        folder.mkdir(parents=True)
        monkeypatch.setattr(sys, "executable", str(folder / "NetSentinel.exe"))
        return folder

    return home, installed_in


def _places():
    from modules.metric_store_queries import _default_db_path
    from modules.plugin_system import plugins_dir
    from ui.app_settings import settings_path
    return _default_db_path(), settings_path(), plugins_dir()


INSTALLED = [("Program Files", "NetSentinel"), ("Applications", "NetSentinel.app", "Contents", "MacOS")]


@pytest.mark.parametrize("where", INSTALLED, ids=["windows", "macos"])
def test_an_installed_app_keeps_everything_with_the_user(where, pc):
    home, installed_in = pc
    folder = installed_in(*where)
    assert all(home in place.parents for place in _places())
    assert not list(folder.iterdir()), "nothing may appear next to the program"


@pytest.mark.parametrize("where", INSTALLED, ids=["windows", "macos"])
def test_a_database_that_is_there_already_stays_in_use(where, pc):
    """Someone who always starts v2.8.0 as administrator has the whole history there."""
    _home, installed_in = pc
    folder = installed_in(*where)
    for name in ("NetSentinel.db", "NetSentinel.ini"):
        (folder / name).write_text("history", encoding="utf-8")
    (folder / "plugins").mkdir()
    (folder / "plugins" / "my_check.py").write_text("# mine\n", encoding="utf-8")
    assert _places() == (folder / "NetSentinel.db", folder / "NetSentinel.ini", folder / "plugins")
    assert (folder / "NetSentinel.db").read_text(encoding="utf-8") == "history"


def test_a_plugins_folder_with_only_the_example_is_not_in_use(pc):
    """A start as administrator made it, and a normal start could not add a plugin to it."""
    from modules.plugin_system import _ensure_example_plugin
    home, installed_in = pc
    folder = installed_in("Program Files", "NetSentinel") / "plugins"
    folder.mkdir()
    _ensure_example_plugin(folder)
    assert _places()[2] == home / "plugins"


@pytest.mark.parametrize("where", [("USB", "NetSentinel"), ("Program Files 2", "NetSentinel")])
def test_a_portable_copy_keeps_its_files_next_to_it(where, pc):
    _home, installed_in = pc
    folder = installed_in(*where)
    assert _places() == (folder / "NetSentinel.db", folder / "NetSentinel.ini", folder / "plugins")


def test_a_portable_copy_in_a_folder_it_cannot_write_to_uses_the_users(pc, monkeypatch):
    home, installed_in = pc
    installed_in("USB", "NetSentinel")

    def only_at_home(real):
        def call(self, *a, **k):
            if home not in [self, *self.parents]:
                raise PermissionError(13, "Permission denied", str(self))
            return real(self, *a, **k)
        return call

    for name in ("touch", "mkdir"):
        monkeypatch.setattr(Path, name, only_at_home(getattr(Path, name)))
    assert all(home in place.parents for place in _places())


def test_run_from_source_it_is_the_repository(monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert beside_the_program("NetSentinel.db") == Path(__file__).resolve().parent.parent / "NetSentinel.db"


def test_settings_names_the_database_that_is_in_use():
    """"Moving to a new machine" named one Windows folder to everybody, and a running app's file is not complete."""
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication, QLabel
    from ui.pages.settings_page import SettingsPage
    app = QApplication.instance() or QApplication([])
    page = SettingsPage()
    page.set_database_path("/home/a<b/NetSentinel.db")
    (text,) = [w.text() for w in page.findChildren(QLabel) if "Moving to a new machine" in w.text()]
    assert "close NetSentinel, then copy <code>/home/a&lt;b/NetSentinel.db</code>" in text
    page.deleteLater()
    del app
