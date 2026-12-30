"""S12-3: CI gate — every modules/*.py file must appear in NetSentinel.spec hiddenimports.

A module missing from hiddenimports passes all source-run tests but raises
ModuleNotFoundError in production (PyInstaller build). This test
catches the gap before the build step.

Also: what the build consists of on each system (docs/spikes/one-folder-build.md).
"""
from __future__ import annotations

import re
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
    for path in sorted([*(ROOT / "modules").glob("*.py"), *(ROOT / "nethelper").glob("*.py")]):
        if path.stem in _SKIP or path.stem.startswith("_"):
            continue
        key = f'"{path.parent.name}.{path.stem}"'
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
    asked = SimpleNamespace(whole=[], options=None, helper=None, exe=None, helper_exe=None, folder=None, app=None)

    def collect_all(name, **_):
        asked.whole.append(name)
        return [], [], []

    def analysis(scripts, **options):
        if scripts != ["app.py"]:
            asked.helper = SimpleNamespace(scripts=scripts, pure=[], datas=[], binaries=[
                (name, f"/usr/lib/{name}", "BINARY") for name in ("helper's libraries", "libz.so.1")], **options)
            return asked.helper
        asked.datas = [(name, name, "DATA") for name in _FILES]
        asked.options = options
        return SimpleNamespace(scripts=scripts, pure=[], datas=asked.datas, binaries=[
            (name, f"/usr/lib/{name}", "BINARY") for name in ("libraries", _WEB, *_SYSTEM_LIBRARIES)])

    def exe(*contents, **options):
        made = SimpleNamespace(contents=contents, **options)
        setattr(asked, "exe" if options["name"] == "NetSentinel" else "helper_exe", made)
        return made

    def folder(*contents, **options):
        asked.folder = SimpleNamespace(contents=contents, **options)
        return asked.folder

    def app(*contents, **_):
        asked.app = contents

    monkeypatch.setattr(hooks, "collect_all", collect_all)
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.syspath_prepend(str(ROOT / "packaging"))
    monkeypatch.syspath_prepend(str(ROOT / "packaging" / "linux"))
    import libraries
    import version_info
    monkeypatch.setattr(version_info, "build_version_info", lambda **_: None)
    monkeypatch.setattr(libraries, "needed_libraries", lambda _file: set())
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
_WEB = "PyQt6/Qt6/libexec/QtWebEngineProcess"
_SYSTEM_LIBRARIES = ("libstdc++.so.6", "libpython3.11.so.1.0", "libgfortran-040039e1-0352e75f.so.5.0.0")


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


def test_linux_is_a_folder_with_the_helper_as_a_program_of_its_own(monkeypatch):
    """Up to v2.9.4 it was one file, which unpacked itself into the temp folder at every start. The .deb and the
    AppImage are made from the folder. What systemd or pkexec starts holds nothing of the window."""
    built = _built_on("linux", monkeypatch)
    assert built.exe.exclude_binaries and "libraries" not in _names_in(built.exe)
    assert built.folder.name == "NetSentinel" and built.app is None
    assert built.exe in built.folder.contents and {"libraries", "helper's libraries"} <= set(_names_in(built.folder))
    assert built.helper_exe in built.folder.contents and built.helper_exe.name == "netsentinel-net"
    assert f"{_WEB}.bin" in _names_in(built.folder), "the web engine finds our libraries through a starter in its place"
    assert built.helper_exe.exclude_binaries and built.helper.scripts == ["nethelper/__main__.py"]
    assert "PyQt6" in built.helper.excludes and not getattr(built.helper, "hiddenimports", [])


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_only_linux_has_the_helper(platform, monkeypatch):
    built = _built_on(platform, monkeypatch)
    assert built.helper is None and built.helper_exe is None


def test_linux_leaves_the_c_plus_plus_library_to_the_system(monkeypatch):
    """The build machine's libstdc++ came before the system's own, and the graphics driver of an updated
    Ubuntu 24.04 or 26.04 needs a newer one. The driver could not load, and Network Map ended the
    whole app without a word (v2.9.4, docs/spikes/linux-network-helper.md section 2). The helper lies in
    the same folder, so its libraries are looked at too. The list itself: test_linux_libraries.py."""
    shipped = _names_in(_built_on("linux", monkeypatch).folder)
    assert not {"libstdc++.so.6", "libz.so.1"} & set(shipped)
    assert set(_SYSTEM_LIBRARIES) - {"libstdc++.so.6"} <= set(shipped)


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_only_linux_gets_fonts(platform, monkeypatch):
    """ui/linux_fonts.py. Windows has Segoe UI, and Windows and macOS have fonts with all signs."""
    folders = [folder for _file, folder in _built_on(platform, monkeypatch).options["datas"]]
    assert ("assets/fonts" in folders) == (platform == "linux")


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_other_systems_keep_every_library(platform, monkeypatch):
    built = _built_on(platform, monkeypatch)
    assert set(_SYSTEM_LIBRARIES) <= set(_names_in(built.folder))


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_no_build_holds_scapy(platform, monkeypatch):
    """scapy may be passed on under version 2 of the GPL only, PyQt6 under version 3 only. No program may
    hold both. nethelper/ does its work since v2.9.5; the tests keep it as their referee."""
    built = _built_on(platform, monkeypatch)
    assert "scapy" in built.options["excludes"]
    assert not [name for name in built.whole + built.options["hiddenimports"] if name.split(".")[0] == "scapy"]
    assert not re.search(r"^scapy\b", (ROOT / "requirements.txt").read_text(encoding="utf-8"), re.M)
    assert re.search(r"^scapy\b", (ROOT / "requirements-dev.txt").read_text(encoding="utf-8"), re.M)


def test_no_build_packs_the_capture_library():
    """Windows and macOS have their own, and Linux needs none. PyInstaller packs a library that it finds by
    its name in the code: the build machine's libpcap, and InfiniBand and netlink libraries behind it."""
    scan = pytest.importorskip("PyInstaller.depend.utils").scan_code_for_ctypes
    code = compile((ROOT / "nethelper" / "link_pcap.py").read_text(encoding="utf-8"), "link_pcap.py", "exec")
    assert not [entry for entry in scan(code) if "pcap" in str(entry)]


def test_no_part_of_the_app_asks_for_scapy():
    asks = re.compile(r"^\s*(from|import)\s+scapy\b|[\"']scapy\.", re.M)
    sources = [path for folder in ("modules", "nethelper", "workers", "ui", "plugins") for path in (ROOT / folder).rglob("*.py")]
    sources += [ROOT / name for name in ("app.py", "cli.py", "svc.py")]
    assert not [str(path) for path in sources if asks.search(path.read_text(encoding="utf-8"))]


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_qt_and_pyqt_ship_with_their_licences(platform, monkeypatch):
    """The GPL and the LGPL ask for their text beside the program. No release up to v2.9.4 had them."""
    folders = {Path(src).name.lower().split("-")[0]: Path(src)
               for src, _dest in _built_on(platform, monkeypatch).options["datas"] if src.endswith(".dist-info")}
    for name in ("pyqt6", "pyqt6_qt6", "pyqt6_webengine", "pyqt6_webengine_qt6", "pyqt6_sip"):
        assert [f for f in folders[name].rglob("*") if f.name.upper().startswith("LICENSE")], name


@pytest.mark.parametrize("spec", ["NetSentinel.spec", "NetSentinelCLI.spec"])
def test_the_list_of_makers_is_in_each_program_that_names_makers(spec):
    assert '("data/ieee_oui.tsv.gz", "data")' in re.sub(r"\s+", " ", (ROOT / spec).read_text(encoding="utf-8"))


@pytest.mark.parametrize("platform", ["win32", "darwin", "linux"])
def test_only_the_parts_of_qt_that_the_app_uses(platform, monkeypatch):
    """Everything of Qt was 190 MB more: Designer, video, 3D, all languages. The files inside a
    macOS framework stay as they are, because its signature covers them."""
    built = _built_on(platform, monkeypatch)
    assert not [name for name in built.whole if name.startswith("PyQt6")]
    shipped = _names_in(built.folder)
    assert [name for name in _FILES if name not in shipped] == [
        f"{_LOCALES}/de.pak", "PyQt6\\Qt6\\translations\\qtbase_de.qm",
        "PyQt6/Qt6/resources/qtwebengine_devtools_resources.pak"]
