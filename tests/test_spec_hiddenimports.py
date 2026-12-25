"""S12-3: CI gate — every modules/*.py file must appear in NetSentinel.spec hiddenimports.

A module missing from hiddenimports passes all source-run tests but raises
ModuleNotFoundError in production (PyInstaller build). This test
catches the gap before the build step.

Also: what the build consists of on each system (docs/spikes/one-folder-build.md).
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC_PATH = ROOT / "NetSentinel.spec"

# Modules intentionally omitted from the build (init files, etc.)
_SKIP = {"__init__"}


def test_all_modules_in_spec_hiddenimports() -> None:
    if not SPEC_PATH.exists():
        return  # spec not present in source-only CI environments
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    missing = []
    for path in sorted((ROOT / "modules").glob("*.py")):
        if path.stem in _SKIP or path.stem.startswith("_"):
            continue
        key = f'"modules.{path.stem}"'
        if key not in spec_text:
            missing.append(key)
    assert not missing, (
        f"Add these to hiddenimports in NetSentinel.spec (RULE-B1): {missing}"
    )


def test_no_duplicate_hiddenimports() -> None:
    if not SPEC_PATH.exists():
        return
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    seen: dict[str, int] = {}
    duplicates = []
    for line in spec_text.splitlines():
        stripped = line.strip().rstrip(",")
        if stripped.startswith('"') and stripped.endswith('"'):
            entry = stripped.strip('"')
            if entry:
                seen[entry] = seen.get(entry, 0) + 1
    duplicates = [k for k, v in seen.items() if v > 1]
    assert not duplicates, (
        f"Duplicate hiddenimports in NetSentinel.spec (remove extras): {duplicates}"
    )


def _built_on(platform: str, monkeypatch) -> SimpleNamespace:
    """Run the spec with stand-ins for PyInstaller's classes; return what it asked them for."""
    hooks = pytest.importorskip("PyInstaller.utils.hooks")
    asked = SimpleNamespace(whole=[], exe=None, folder=None, app=None)

    def collect_all(name, **_):
        asked.whole.append(name)
        return [], [], []

    def analysis(scripts, **options):
        asked.datas = [(name, name, "DATA") for name in _FILES]
        asked.options = options
        return SimpleNamespace(scripts=scripts, pure=[], binaries=["libraries"], datas=asked.datas)

    def exe(*contents, **options):
        asked.exe = SimpleNamespace(contents=contents, **options)
        return asked.exe

    def folder(*contents, **options):
        asked.folder = SimpleNamespace(contents=contents, **options)
        return asked.folder

    def app(*contents, **_):
        asked.app = contents

    monkeypatch.setattr(hooks, "collect_all", collect_all)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.syspath_prepend(str(ROOT / "packaging"))
    import version_info
    monkeypatch.setattr(version_info, "build_version_info", lambda **_: None)
    exec(compile(SPEC_PATH.read_text(encoding="utf-8"), str(SPEC_PATH), "exec"), {
        "SPEC": str(SPEC_PATH), "Analysis": analysis, "PYZ": lambda *_: "modules",
        "EXE": exe, "COLLECT": folder, "BUNDLE": app})
    asked.version = version_info.read_version()
    return asked


_LOCALES = "PyQt6/Qt6/translations/qtwebengine_locales"
_FILES = ("offenders.json", f"{_LOCALES}/en-US.pak", f"{_LOCALES}/de.pak",
          "PyQt6\\Qt6\\translations\\qtbase_de.qm", "PyQt6/Qt6/resources/icudtl.dat",
          "PyQt6/Qt6/resources/qtwebengine_devtools_resources.pak", "flask/translations/de.json",
          "PyQt6/Qt6/lib/QtWebEngineCore.framework/Resources/translations/de.pak")


def _names_in(target) -> list:
    """The files and libraries a stand-in was given, as names."""
    return [entry[0] if isinstance(entry, tuple) else entry
            for part in target.contents if isinstance(part, list) for entry in part]


def test_windows_gets_a_folder_named_after_the_version(monkeypatch):
    """One packed file unpacked 763 MB into the temp folder at every start. The folder has the
    version in its name, so an update never touches the libraries of the version in use."""
    built = _built_on("win32", monkeypatch)
    assert built.exe.exclude_binaries and "libraries" not in _names_in(built.exe)
    assert built.exe.contents_directory == f"app-{built.version}"
    assert built.folder.name == "NetSentinel"
    assert built.exe in built.folder.contents and "libraries" in _names_in(built.folder)


def test_the_mac_app_is_made_from_the_folder(monkeypatch):
    """A .app from one packed file is an error in PyInstaller 7."""
    built = _built_on("darwin", monkeypatch)
    assert built.exe.exclude_binaries
    assert built.app == (built.folder,)


def test_linux_stays_one_file(monkeypatch):
    built = _built_on("linux", monkeypatch)
    assert not getattr(built.exe, "exclude_binaries", False)
    assert {"libraries", "offenders.json"} <= set(_names_in(built.exe))
    assert built.folder is None and built.app is None


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_only_the_parts_of_qt_that_the_app_uses(platform, monkeypatch):
    """Everything of Qt was 190 MB more: Designer, video, 3D, all languages. The files inside a
    macOS framework stay as they are, because its signature covers them."""
    built = _built_on(platform, monkeypatch)
    assert not [name for name in built.whole if name.startswith("PyQt6")]
    shipped = _names_in(built.folder or built.exe)
    assert [name for name in _FILES if name not in shipped] == [
        f"{_LOCALES}/de.pak", "PyQt6\\Qt6\\translations\\qtbase_de.qm",
        "PyQt6/Qt6/resources/qtwebengine_devtools_resources.pak"]
