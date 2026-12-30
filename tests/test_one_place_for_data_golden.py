"""One database for one user, however the app is started (trust work, session 27).

An installed app chose its place by "can I write next to the program?". A start as administrator
can, a normal start cannot: v2.8.0 made a second, empty database and settings file in Program
Files, and whoever switched saw two histories. In a macOS app they went away at every update.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from modules import app_paths
from modules.app_paths import beside_the_program

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A PC whose folders can all be written to, the way an administrator sees it."""
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(app_paths, "_LINUX_PACKAGES", (str(tmp_path / "usr"),))
    for name in ("APPIMAGE", "APPDIR"):
        monkeypatch.delenv(name, raising=False)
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


def test_an_installed_linux_package_keeps_everything_with_the_user(pc, monkeypatch):
    """One start of the .deb with sudo put a second, empty history into /usr/lib/netsentinel."""
    monkeypatch.setattr(sys, "platform", "linux")
    home, installed_in = pc
    folder = installed_in("usr", "lib", "netsentinel")
    assert all(home in place.parents for place in _places())
    assert not list(folder.iterdir())


_FILE_WINDOW = """
import sys
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QFileDialog
from ui import app_settings
app = QApplication(["netsentinel"])
if sys.argv[1] == "snap":
    paths = app_settings.app_paths
    paths.snap, paths.user_home = lambda: Path("/snap/netsentinel/1"), lambda: Path(sys.argv[2])
for _ in range(2):
    app_settings.places_in_file_windows()
    window = QFileDialog(options=QFileDialog.Option.DontUseNativeDialog)
    print([url.toLocalFile() for url in window.sidebarUrls()][-1])
    window.setSidebarUrls(window.sidebarUrls()[:1] + [window.sidebarUrls()[0].fromLocalFile("/mnt/mine")])
    window.show()
    window.reject()
    del window
"""


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="about snaps")
@pytest.mark.parametrize("kind, first", [("snap", "real"), ("deb", "home")])
def test_home_in_a_file_window_is_the_home_of_the_user(tmp_path, kind, first):
    """In a snap it was ~/snap/netsentinel/1: reports saved there were gone two updates later."""
    for name in ("home", "real"):
        (tmp_path / name).mkdir()
    env = {**os.environ, "HOME": str(tmp_path / "home"), "XDG_CONFIG_HOME": str(tmp_path / "home" / "config"), "QT_QPA_PLATFORM": "offscreen"}
    done = subprocess.run([sys.executable, "-c", _FILE_WINDOW, kind, str(tmp_path / "real")], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.splitlines() == [str(tmp_path / first), "/mnt/mine"], done.stderr[-800:]


@pytest.mark.parametrize("line, there, expected", [
    ('XDG_DOCUMENTS_DIR="$HOME/Dokument"', False, "home/Dokument"),
    ('XDG_DOCUMENTS_DIR="$HOME/Dokument"', True, "home/Documents"),       # it saved there before: that stays in use
    ('XDG_DOCUMENTS_DIR="/mnt/big/docs"', False, "/mnt/big/docs"),
    ('XDG_DOCUMENTS_DIR="$HOME/"', False, "home/Documents"),              # how a folder is switched off there
    ('# XDG_DOCUMENTS_DIR="$HOME/Dokument"', False, "home/Documents"), (None, False, "home/Documents")])
def test_linux_has_the_documents_folder_in_the_language_of_the_user(pc, monkeypatch, tmp_path, line, there, expected):
    """A Swedish Ubuntu has "Dokument". The app put a second one, "Documents", beside it."""
    from modules.app_paths import user_folder
    home = tmp_path / "home"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("modules.app_paths.user_home", lambda: home)
    (home / ".config").mkdir(parents=True)
    if line is not None:
        (home / ".config" / "user-dirs.dirs").write_text(f'XDG_DESKTOP_DIR="$HOME/Skrivbord"\n{line}\n', encoding="utf-8")
        assert user_folder("Desktop") == home / "Skrivbord"
    if there:
        (home / "Documents" / "NetSentinel").mkdir(parents=True)
    assert user_folder("Documents").as_posix() == (expected if expected[0] == "/" else (tmp_path / expected).as_posix())
    monkeypatch.setattr(sys, "platform", "win32")
    assert user_folder("Documents") == home / "Documents"


@pytest.fixture
def appimage(pc, monkeypatch, tmp_path):
    """The program inside the folder that an AppImage mounts; the file itself lies in Downloads."""
    home, installed_in = pc
    inside = installed_in("tmp", ".mount_NetSen12", "usr", "lib", "netsentinel")
    downloads = tmp_path / "Downloads"
    (downloads / "plugins").mkdir(parents=True)
    (downloads / "plugins" / "of_something_else.py").write_text("raise SystemExit\n", encoding="utf-8")
    monkeypatch.setenv("APPDIR", str(tmp_path / "tmp" / ".mount_NetSen12"))
    monkeypatch.setenv("APPIMAGE", str(downloads / "NetSentinel-2.9.5-x86_64.AppImage"))
    return home, downloads, inside


def test_an_appimage_keeps_everything_with_the_user(appimage):
    """Its own folder cannot be written to, and what lies beside the file in Downloads is not ours."""
    home, downloads, inside = appimage
    assert all(home in place.parents for place in _places())
    assert [p.name for p in downloads.iterdir()] == ["plugins"] and not list(inside.iterdir())


def test_an_appimage_beside_an_older_download_goes_on_with_its_history(appimage):
    """Up to v2.9.4 the Linux program was one file that kept its data beside itself."""
    _home, downloads, _inside = appimage
    for name in ("NetSentinel.db", "NetSentinel.ini"):
        (downloads / name).write_text("history", encoding="utf-8")
    assert _places() == (downloads / "NetSentinel.db", downloads / "NetSentinel.ini", downloads / "plugins")


def test_a_program_started_from_another_appimage_is_not_that_one(pc, monkeypatch, tmp_path):
    """A terminal that is an AppImage hands its own $APPIMAGE to everything started in it."""
    _home, installed_in = pc
    folder = installed_in("tools", "NetSentinel")
    monkeypatch.setenv("APPDIR", str(tmp_path / ".mount_Terminal"))
    monkeypatch.setenv("APPIMAGE", str(tmp_path / "Terminal.AppImage"))
    assert app_paths.appimage() is None
    assert _places()[0] == folder / "NetSentinel.db"


@pytest.fixture
def snap(monkeypatch, tmp_path):
    """The program inside its own snap. The home folder that it gets there is one of this version of it, and hidden
    from the user. (the user's own folder, the snap's folders in it)"""
    ann, inside = tmp_path / "home" / "ann", tmp_path / "snap" / "netsentinel" / "x2"
    own = ann / "snap" / "netsentinel"
    for folder in (own / "x2", own / "common", inside / "usr/lib/netsentinel"):
        folder.mkdir(parents=True)
    for name, value in (("SNAP", inside), ("SNAP_USER_COMMON", own / "common"), ("SNAP_REAL_HOME", ann)):
        monkeypatch.setenv(name, str(value))
    for name in ("APPIMAGE", "APPDIR", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(app_paths.platform, "system", lambda: "Linux")
    monkeypatch.setattr(app_paths, "_LINUX_PACKAGES", (str(tmp_path / "snap"),))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(inside / "usr/lib/netsentinel/NetSentinel"))
    monkeypatch.setattr("modules.plugin_system._plugins_dir_cache", None)
    monkeypatch.setattr(Path, "home", lambda: own / "x2")
    return ann, own


def test_a_snap_keeps_its_history_out_of_the_folder_of_one_version(snap):
    """snapd copies that folder at every update and keeps the old ones, and a history can be large."""
    _ann, own = snap
    assert all(own / "common" in place.parents for place in _places())
    assert app_paths.get_app_data_dir() == own / "common" / "NetSentinel"


def test_what_the_user_should_find_is_in_the_users_own_folder(snap, monkeypatch):
    """Reports and logs lay in ~/snap/netsentinel/x2/Documents, where nobody looks, and went away with old versions."""
    from modules.network_log_writer import _default_log_dir
    from modules.report_scheduler import ReportConfig
    ann, _own = snap
    assert app_paths.user_home() == ann
    assert _default_log_dir() == ann / "Documents" / "NetSentinel" / "logs"
    assert ReportConfig().output_dir == ann / "NetSentinel-Reports"
    monkeypatch.delenv("SNAP")
    assert app_paths.user_home() == Path.home()


def test_a_program_started_from_another_snap_is_not_one(snap, monkeypatch, tmp_path):
    """The terminal of an editor that is a snap hands its own $SNAP to everything started in it."""
    ann, _own = snap
    for name, value in (("SNAP", "/snap/code/201"), ("SNAP_USER_COMMON", str(ann / "snap/code/common"))):
        monkeypatch.setenv(name, value)
    assert app_paths.snap() is None
    monkeypatch.setenv("SNAP", str(tmp_path / "snap/netsentinel/x2"))
    assert app_paths.snap() == tmp_path / "snap/netsentinel/x2"
    monkeypatch.setattr(sys, "frozen", False)
    assert app_paths.snap() is None, "from source, whoever started it"


def test_the_window_belongs_to_the_menu_entry_that_snapd_makes(snap):
    """Otherwise Wayland shows a second, nameless icon in the dock."""
    assert app_paths.menu_entry() == "netsentinel_netsentinel"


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


def test_what_starts_the_program_once_more(appimage, monkeypatch):
    """For the start at login and a restart. The folder of an AppImage is gone as soon as the program ends."""
    _home, downloads, inside = appimage
    assert app_paths.start_command() == [str(downloads / "NetSentinel-2.9.5-x86_64.AppImage")]
    monkeypatch.delenv("APPIMAGE")
    assert app_paths.start_command() == [sys.executable] and Path(sys.executable).parent == inside
    monkeypatch.setattr(sys, "frozen", False)
    python, app = app_paths.start_command()
    assert python == sys.executable and Path(app).name == "app.py" and Path(app).is_file()
