"""The end of a run deletes the temp folder of a one-file build, never the installed app (2.9.2).

``Dashboard.closeEvent()`` deleted ``sys._MEIPASS``. In a one-file build that is the folder in the
temp directory the app unpacked itself into. In a folder build it is the app's own library folder:
the first exit would have deleted the installation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from modules import app_paths

_ROOT = Path(__file__).resolve().parent.parent


def _close_the_app(folder: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(_ROOT / "tests" / "_exit_cleanup_child.py"), str(folder)],
        cwd=_ROOT, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    assert done.returncode == 0, done.stderr[-3000:]


def _program_in(folder: Path) -> Path:
    folder.mkdir(parents=True)
    (folder / "python311.dll").write_bytes(b"library")
    return folder


def test_the_installed_app_is_still_there_after_the_first_exit(tmp_path):
    libraries = _program_in(tmp_path / "NetSentinel" / "app-2.9.2")
    _close_the_app(libraries)
    assert (libraries / "python311.dll").exists(), "closing the app deleted the installed app"


def test_what_a_one_file_build_unpacked_is_removed():
    unpacked = Path(tempfile.mkdtemp(prefix="_MEI"))
    (unpacked / "libpython3.11.so").write_bytes(b"library")
    try:
        _close_the_app(unpacked)
        assert not unpacked.exists(), "763 MB stay in the temp folder after every run"
    finally:
        shutil.rmtree(unpacked, ignore_errors=True)


@pytest.mark.parametrize(("parts", "ours"), [
    (("_MEI123456",), True),
    (("NetSentinel", "_internal"), False),          # a copy that was unpacked into the temp folder
    (("NetSentinel", "app-2.9.2"), False),
])
def test_only_a_folder_that_the_bootloader_made_may_be_deleted(parts, ours, monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    folder = _program_in(tmp_path.joinpath(*parts))
    monkeypatch.setattr(sys, "_MEIPASS", str(folder), raising=False)
    assert app_paths.unpacked_folder() == (folder.resolve() if ours else None)


def test_a_folder_outside_the_temp_directory_is_never_deleted(monkeypatch, tmp_path):
    (tmp_path / "temp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(_program_in(tmp_path / "_MEI123456")), raising=False)
    assert app_paths.unpacked_folder() is None


def test_from_source_there_is_nothing_to_delete():
    assert app_paths.unpacked_folder() is None


# ── What older versions left behind ──────────────────────────────────────────

@pytest.fixture
def temp_folder(monkeypatch, tmp_path):
    """A temp folder with two copies that v2.9.1 left there, and three things that are not ours."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "Program Files" / "app-2.9.2"), raising=False)
    for name, files in {
        "_MEI111111": ("PyQt6/Qt6Core.dll", "assets/icons/NetSentinel.ico", "offenders.json"),
        "_MEI222222": ("assets/icons/NetSentinel.ico",),              # a clean-up that was cut off
        "_MEI333333": ("PyQt6/Qt6Core.dll", "assets/icons/other.ico"),       # another program
        "_MEI444444": ("offenders.json", "base_library.zip"),                # our CLI, maybe running
        "NetSentinel": ("assets/icons/NetSentinel.ico",),                    # somebody's own copy
    }.items():
        for file in files:
            (tmp_path / name / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name / file).write_bytes(b"x")
    return tmp_path


def test_the_copies_that_older_versions_left_behind_are_removed(temp_folder):
    """763 MB each. Windows ended the packed app at every shutdown, and Setup ends it at the update."""
    assert app_paths.remove_abandoned_copies() == 2
    assert sorted(p.name for p in temp_folder.iterdir()) == ["NetSentinel", "_MEI333333", "_MEI444444"]


def test_a_copy_that_disappears_meanwhile_does_not_stop_the_clean_up(temp_folder, monkeypatch):
    real = Path.iterdir

    def iterdir(folder):
        if folder.name == "_MEI111111":
            raise FileNotFoundError(folder)
        return real(folder)
    monkeypatch.setattr(Path, "iterdir", iterdir)
    app_paths.remove_abandoned_copies()
    assert not (temp_folder / "_MEI222222").exists()


def test_a_one_file_build_removes_nothing_because_another_one_may_be_running(temp_folder, monkeypatch):
    monkeypatch.setattr(sys, "_MEIPASS", str(temp_folder / "_MEI111111"))
    assert app_paths.remove_abandoned_copies() == 0
    assert (temp_folder / "_MEI222222").exists()


def test_from_source_nothing_is_removed(temp_folder, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False)
    assert app_paths.remove_abandoned_copies() == 0
