"""packaging/linux/: the .deb and the AppImage. Built here from a small stand-in for the program; the real ones are built
and tried on GitHub's machines (tools/try_linux_packages.sh)."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "packaging" / "linux"
sys.path[:0] = [str(HERE), str(ROOT / "packaging")]
import build_packages as build  # noqa: E402
import libraries  # noqa: E402

A_MOMENT = 1_767_000_000                          # 2025-12-29


def _needs(*tools: str):
    missing = [tool for tool in tools if not shutil.which(tool)]
    return pytest.mark.skipif(bool(missing) or not sys.platform.startswith("linux"), reason=f"not here: {missing or 'Linux'}")


@pytest.fixture
def program(tmp_path):
    """dist/NetSentinel, as small as it can be. "true" is a real program that needs glibc."""
    folder = tmp_path / "dist" / "NetSentinel"
    web = folder / "_internal" / f"{libraries.WEB_PROCESS}.bin"
    web.parent.mkdir(parents=True)
    for file in (folder / "NetSentinel", folder / "netsentinel-net", web):
        shutil.copyfile(shutil.which("true") or sys.executable, file)
    shutil.copyfile(HERE / "web-process", web.with_suffix(""))
    (folder / "_internal" / "notes.txt").write_text("x", encoding="utf-8")
    (folder / "_internal" / "libQt6Core.so.6").symlink_to("PyQt6/Qt6/lib/libQt6Core.so.6")
    return folder


# ── What a desktop and a software centre show ─────────────────────────────────

def _menu() -> dict:
    head, *lines = (HERE / f"{build.ID}.desktop").read_text(encoding="utf-8").splitlines()
    assert head == "[Desktop Entry]"
    return dict(line.split("=", 1) for line in lines)


def test_the_menu_entry_belongs_to_the_window():
    """Else the running app has another, nameless icon beside the one in the menu."""
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    menu = _menu()
    assert "app.setDesktopFileName(menu_entry())" in app, "Wayland"
    assert f'app.setApplicationName("{menu["StartupWMClass"]}")' in app, "X11"
    assert menu["Icon"] == build.ID and menu["Exec"] == "netsentinel"
    from modules import app_paths, autostart_linux
    assert autostart_linux._NAME == f"{build.ID}.desktop" and app_paths.menu_entry() == build.ID


def test_the_store_data_name_the_same_app():
    tree = ET.parse(HERE / f"{build.ID}.metainfo.xml").getroot()
    assert tree.findtext("id") == build.ID and tree.findtext("launchable") == f"{build.ID}.desktop"
    assert tree.findtext("summary") == _menu()["Comment"]
    pictures = [image.text or "" for image in tree.iter("image")]
    assert len(pictures) >= 3
    for picture in pictures:
        tag, path = re.fullmatch(r"https://raw\.githubusercontent\.com/ossianericson/netsentinel/(v[\d.]+)/(.+)", picture).groups()
        assert tag in path and (ROOT / path).is_file(), "a picture that is in the repo, at a release that is out"


@_needs("desktop-file-validate", "appstreamcli")
def test_both_files_are_right_in_the_eyes_of_the_tools(tmp_path):
    subprocess.run(["desktop-file-validate", str(HERE / f"{build.ID}.desktop")], check=True)
    text = (HERE / f"{build.ID}.metainfo.xml").read_text(encoding="utf-8")
    file = tmp_path / f"{build.ID}.metainfo.xml"
    file.write_text(text.replace("@VERSION@", "2.9.5").replace("@DATE@", "2026-01-02"), encoding="utf-8")
    said = subprocess.run(["appstreamcli", "validate", "--no-net", "--pedantic", str(file)], capture_output=True, text=True)
    assert said.returncode == 0, said.stdout


# ── What belongs together ─────────────────────────────────────────────────────

def test_the_service_starts_what_the_package_installs_and_the_app_asks():
    from modules import net_helper
    from nethelper.service import GROUPS
    service = (HERE / "netsentinel-net.service").read_text(encoding="utf-8")
    socket = (HERE / "netsentinel-net.socket").read_text(encoding="utf-8")
    assert f"ExecStart=/{build.PROGRAM}/netsentinel-net --socket\n" in service
    assert f"ListenStream={net_helper._SYSTEM_SOCKET}\n" in socket
    assert service.count("CAP_") == 2 and "User=" not in service.replace("DynamicUser=yes", ""), "one right, and never root"
    assert "groupadd --system netsentinel" in (HERE / "postinst").read_text(encoding="utf-8") and "netsentinel" in GROUPS


def test_apparmor_knows_both_programs_by_their_real_place():
    profile = (HERE / "apparmor").read_text(encoding="utf-8")
    assert re.findall(r"^profile \S+ (\S+) flags=\(unconfined\) \{\n  userns,", profile, re.M) == [
        f"/{build.PROGRAM}/NetSentinel", f"/{build.PROGRAM}/_internal/{libraries.WEB_PROCESS}.bin"]


def test_a_library_that_nobody_provides_stops_the_build():
    with pytest.raises(SystemExit, match="libnew.so.9"):
        build.dependencies({"libc.so.6", "libnew.so.9"}, "2.35")
    found = build.dependencies({"libc.so.6", "libasound.so.2", "libgio-2.0.so.0", "libglib-2.0.so.0"}, "2.35")
    assert found[0] == "libc6 (>= 2.35)" and "iputils-ping" in found
    assert found.count("libglib2.0-0t64 | libglib2.0-0") == 1, "the new name first: Ubuntu 24.04 has two that offer the old one"


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script")
@pytest.mark.parametrize("words, said", [((), "window"), (("--startup-logger", "two words"), "window --startup-logger|two words|"),
                                         (("--net-helper", "--stdio"), "helper --stdio|")])
def test_the_appimage_starts_the_window_or_the_helper(tmp_path, words, said):
    """pkexec starts the AppImage's file as root. Then only the helper may run."""
    folder = tmp_path / "a folder" / build.PROGRAM
    folder.mkdir(parents=True)
    for name, what in (("NetSentinel", "window"), ("netsentinel-net", "helper")):
        (folder / name).write_text(f'#!/bin/sh\nprintf "{what} "\n[ $# = 0 ] || printf "%s|" "$@"\n')
        (folder / name).chmod(0o755)
    start = tmp_path / "a folder" / "AppRun"
    shutil.copyfile(HERE / "AppRun", start)
    start.chmod(0o755)
    assert subprocess.run([str(start), *words], capture_output=True, text=True, check=True).stdout.strip() == said


# ── The packages ──────────────────────────────────────────────────────────────

@_needs("dpkg-deb", "objdump")
def test_the_deb(program):
    package = build.build_deb(program, program.parent, "9.9.9", A_MOMENT)
    assert package.name == "netsentinel_9.9.9_amd64.deb"

    def field(name):
        return subprocess.run(["dpkg-deb", "-f", str(package), name], capture_output=True, text=True, check=True).stdout.strip()
    assert (field("Package"), field("Version"), field("Architecture")) == ("netsentinel", "9.9.9", "amd64")
    assert re.match(r"libc6 \(>= 2\.\d+\), ", field("Depends"))
    listed = subprocess.run(["dpkg-deb", "-c", str(package)], capture_output=True, text=True, check=True).stdout
    rights = {line.split(maxsplit=5)[5].removeprefix("./"): line.split()[:2] for line in listed.splitlines()}
    assert {owner for _rights, owner in rights.values()} == {"root/root"}
    assert "usr/bin/netsentinel -> ../lib/netsentinel/NetSentinel" in rights
    may_run = {name for name, (how, _owner) in rights.items() if how.startswith("-") and "x" in how}
    inside = f"usr/lib/netsentinel/_internal/{libraries.WEB_PROCESS}"
    assert may_run == {"usr/lib/netsentinel/NetSentinel", "usr/lib/netsentinel/netsentinel-net", inside, f"{inside}.bin"}
    assert not [name for name, (how, _owner) in rights.items() if how[0] in "-d" and how[5] == "w" or how[8] == "w" and how[0] != "l"]
    for name in ("usr/lib/systemd/system/netsentinel-net.socket", "usr/lib/systemd/system/netsentinel-net.service",
                 "usr/share/doc/netsentinel/copyright", "usr/share/netsentinel/apparmor", f"usr/share/applications/{build.ID}.desktop",
                 f"usr/share/icons/hicolor/256x256/apps/{build.ID}.png", f"usr/share/icons/hicolor/scalable/apps/{build.ID}.svg"):
        assert name in rights, name

    unpacked = program.parent / "unpacked"
    subprocess.run(["dpkg-deb", "-R", str(package), str(unpacked)], check=True)
    store = (unpacked / f"usr/share/metainfo/{build.ID}.metainfo.xml").read_text(encoding="utf-8")
    assert '<release version="9.9.9" date="2025-12-29">' in store and "@" not in store
    for script in ("postinst", "prerm", "postrm"):
        assert (unpacked / "DEBIAN" / script).stat().st_mode & 0o777 == 0o755
        subprocess.run(["sh", "-n", str(unpacked / "DEBIAN" / script)], check=True)


@_needs("mksquashfs", "unsquashfs", "objdump")
def test_the_appimage(program, monkeypatch, tmp_path):
    import hashlib
    first = tmp_path / "runtime"
    first.write_bytes(b"\x7fELF, the part that mounts the rest")
    with pytest.raises(SystemExit, match="not the one"):
        build.build_appimage(program, program.parent, "9.9.9", A_MOMENT, first)
    monkeypatch.setattr(build, "RUNTIME_SHA256", hashlib.sha256(first.read_bytes()).hexdigest())
    package = build.build_appimage(program, program.parent, "9.9.9", A_MOMENT, first)
    assert package.name == "NetSentinel-9.9.9-x86_64.AppImage" and package.stat().st_mode & 0o777 == 0o755
    data = package.read_bytes()
    assert data.startswith(first.read_bytes() + b"hsqs"), "the file system follows at once: the runtime looks for it there"
    rest = tmp_path / "rest"
    rest.write_bytes(data[first.stat().st_size:])
    inside = subprocess.run(["unsquashfs", "-l", "-d", "", str(rest)], capture_output=True, text=True, check=True).stdout.split()
    for name in ("/AppRun", "/.DirIcon", f"/{build.ID}.desktop", f"/{build.ID}.png", "/usr/lib/netsentinel/netsentinel-net"):
        assert name in inside, name
    menu = subprocess.run(["unsquashfs", "-cat", str(rest), f"{build.ID}.desktop"], capture_output=True, text=True).stdout
    assert "X-AppImage-Version=9.9.9" in menu


def test_every_icon_has_the_size_that_its_folder_says():
    import struct
    for size, picture in build._icons_of(ROOT / "assets/icons/NetSentinel.ico").items():
        assert struct.unpack(">II", picture[16:24]) == (size, size)
