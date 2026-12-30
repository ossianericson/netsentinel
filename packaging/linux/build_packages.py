"""
Make the Linux packages out of the finished folder dist/NetSentinel (pyinstaller NetSentinel.spec), beside it:

    netsentinel_<version>_amd64.deb            Debian, Ubuntu and what is built on them
    NetSentinel-<version>-x86_64.AppImage      every other Linux: one file, nothing to install

    python packaging/linux/build_packages.py [--only deb | --only appimage] [--runtime FILE] [FOLDER]

Needs dpkg-deb, objdump (binutils) and mksquashfs (squashfs-tools). Only the standard library of Python.
What the packages do on a system: docs/spikes/linux-network-helper.md, section 8.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Optional, Set, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from version_info import read_version  # noqa: E402

ID = "io.github.ossianericson.netsentinel"
PROGRAM = PurePosixPath("usr/lib/netsentinel")
_ICONS = ROOT / "assets" / "icons"

#: What the program finds on the system (libraries.py says why), and the Debian package that has it. "t64": a new name
#: since Ubuntu 24.04 and Debian 13. The build stops at a library that is neither here nor in the folder.
SYSTEM_PACKAGES: Dict[str, str] = {
    **dict.fromkeys(("libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libresolv.so.2",
                     "libutil.so.1", "ld-linux-x86-64.so.2"), "libc6"),
    **dict.fromkeys(("libglib-2.0.so.0", "libgobject-2.0.so.0", "libgio-2.0.so.0", "libgthread-2.0.so.0",
                     "libgmodule-2.0.so.0"), "libglib2.0-0t64 | libglib2.0-0"),
    "libasound.so.2": "libasound2t64 | libasound2",
    "libstdc++.so.6": "libstdc++6", "libgcc_s.so.1": "libgcc-s1",
    "libGL.so.1": "libgl1", "libEGL.so.1": "libegl1", "libgbm.so.1": "libgbm1", "libdrm.so.2": "libdrm2",
    "libX11.so.6": "libx11-6", "libX11-xcb.so.1": "libx11-xcb1", "libxcb.so.1": "libxcb1", "libxcb-dri3.so.0": "libxcb-dri3-0",
    "libwayland-client.so.0": "libwayland-client0", "libwayland-cursor.so.0": "libwayland-cursor0",
    "libwayland-egl.so.1": "libwayland-egl1", "libfontconfig.so.1": "libfontconfig1", "libfreetype.so.6": "libfreetype6",
    "libdbus-1.so.3": "libdbus-1-3", "libudev.so.1": "libudev1", "libexpat.so.1": "libexpat1", "libz.so.1": "zlib1g",
    "libzstd.so.1": "libzstd1", "liblzma.so.5": "liblzma5", "libuuid.so.1": "libuuid1", "libcom_err.so.2": "libcom-err2",
    # Not asked for today. PyInstaller or libraries.py leave them out, so another build machine may ask for them.
    "libcrypt.so.1": "libcrypt1", "libGLESv2.so.2": "libgles2", "libOpenGL.so.0": "libopengl0", "libGLX.so.0": "libglx0",
    "libGLdispatch.so.0": "libglvnd0", "libxcb-dri2.so.0": "libxcb-dri2-0", "libharfbuzz.so.0": "libharfbuzz0b",
    "libfribidi.so.0": "libfribidi0", "libICE.so.6": "libice6", "libSM.so.6": "libsm6", "libsystemd.so.0": "libsystemd0",
    "libXau.so.6": "libxau6", "libXdmcp.so.6": "libxdmcp6", "libbsd.so.0": "libbsd0", "libmd.so.0": "libmd0",
}
#: Programs that the app runs, what postinst needs, and the list of keyboards. Without ping most pages stay empty.
COMMANDS = ["iproute2", "iputils-ping", "passwd", "xkb-data"]
#: Without these a page or two do not work, or an emoji is an empty box. apt brings them along.
RECOMMENDED = ["fonts-noto-color-emoji", "libnotify-bin", "traceroute", "xdg-utils"]
#: The first is behind Wi-Fi Networks, the second keeps passwords. Every desktop has them or its own kind, and a computer
#: that has none must not get another program for its network or its passwords because of us.
SUGGESTED = ["network-manager", "gnome-keyring | org.freedesktop.secrets"]

#: The part in front of the AppImage's file system that mounts it. A fixed version, compared before it is used.
RUNTIME_URL = "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64"
RUNTIME_SHA256 = "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d"


def made_at() -> int:
    """The moment that every file in the packages carries: the commit's, so that the same code gives the same package."""
    said = os.environ.get("SOURCE_DATE_EPOCH", "")
    if not said:
        said = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%ct"], capture_output=True, text=True).stdout
    return int(said.strip() or time.time())


# ── What the program needs ────────────────────────────────────────────────────

def _is_elf(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(4) == b"\x7fELF"


def needs(folder: Path) -> Tuple[Set[str], str]:
    """The libraries that the folder asks for and does not have, and the glibc that it was built for."""
    files = [path for path in folder.rglob("*") if path.is_file()]
    there = {path.name for path in files}
    asked: Set[str] = set()
    glibc = (2, 0)
    for path in files:
        if path.is_symlink() or not _is_elf(path):
            continue
        said = subprocess.run(["objdump", "-p", str(path)], capture_output=True, text=True, check=True).stdout
        asked.update(re.findall(r"^\s+NEEDED\s+(\S+)", said, re.M))
        glibc = max([glibc, *((int(a), int(b)) for a, b in re.findall(r"\bGLIBC_(\d+)\.(\d+)", said))])
    return asked - there, f"{glibc[0]}.{glibc[1]}"


def dependencies(asked: Iterable[str], glibc: str) -> List[str]:
    unknown = sorted(set(asked) - set(SYSTEM_PACKAGES))
    if unknown:
        raise SystemExit("The program asks for libraries that nobody provides: " + ", ".join(unknown)
                         + "\nPut them into the build (libraries.py) or name their package (SYSTEM_PACKAGES).")
    packages = {SYSTEM_PACKAGES[name] for name in asked} - {"libc6"}
    return [f"libc6 (>= {glibc})", *sorted(packages), *COMMANDS]


# ── What both packages hold ───────────────────────────────────────────────────

def _icons_of(ico: Path) -> Dict[int, bytes]:
    """size -> PNG, out of a Windows icon."""
    data = ico.read_bytes()
    found = {}
    for number in range(struct.unpack_from("<HHH", data)[2]):
        width, *_, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * number)
        picture = data[offset:offset + size]
        if not picture.startswith(b"\x89PNG"):
            raise SystemExit(f"{ico}: the picture of {width} is no PNG")
        found[width or 256] = picture
    return found


def lay_out(program: Path, tree: Path, version: str, day: str) -> None:
    """The files of both packages, under usr/."""
    shutil.copytree(program, tree / PROGRAM, symlinks=True)
    share = tree / "usr/share"
    texts = {f"applications/{ID}.desktop": (HERE / f"{ID}.desktop").read_text(encoding="utf-8"),
             f"metainfo/{ID}.metainfo.xml": (HERE / f"{ID}.metainfo.xml").read_text(encoding="utf-8")
             .replace("@VERSION@", version).replace("@DATE@", day)}
    for name, text in texts.items():
        (share / name).parent.mkdir(parents=True, exist_ok=True)
        (share / name).write_text(text, encoding="utf-8")
    pictures = {**_icons_of(_ICONS / "NetSentinel.ico"), 512: (_ICONS / "netsentinel.png").read_bytes()}
    for size, picture in pictures.items():
        folder = share / f"icons/hicolor/{size}x{size}/apps"
        folder.mkdir(parents=True)
        (folder / f"{ID}.png").write_bytes(picture)
    drawn = share / "icons/hicolor/scalable/apps"
    drawn.mkdir(parents=True)
    shutil.copyfile(_ICONS / "netsentinel-icon.svg", drawn / f"{ID}.svg")


def finish(tree: Path, runnable: Iterable[str], moment: int) -> None:
    """Rights and times. Programs may be started, everything else may be read."""
    may_run = {tree / name for name in (PROGRAM / "NetSentinel", PROGRAM / "netsentinel-net", *runnable)}
    may_run |= set((tree / PROGRAM).rglob("QtWebEngineProcess*"))
    for path in [tree, *tree.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path in may_run else 0o644)
        os.utime(path, (moment, moment), follow_symlinks=False)


# ── .deb ──────────────────────────────────────────────────────────────────────

_CONTROL = """\
Package: netsentinel
Version: {version}
Architecture: amd64
Maintainer: Ossian Ericson <ossianericson@github.com>
Installed-Size: {size}
Depends: {depends}
Recommends: {recommends}
Suggests: {suggests}
Section: net
Priority: optional
Homepage: https://github.com/ossianericson/netsentinel
Description: See every device on your network and find what is wrong
 NetSentinel finds what is on your network, explains in plain words what is
 going wrong, and records evidence that you can hand to your internet provider.
 Everything runs on your computer: no account, no cloud, no telemetry.
 .
 The window never needs root. The pages that listen to the network ask a small
 helper, which systemd starts when it is needed and which can do nothing else.
"""


def build_deb(program: Path, out: Path, version: str, moment: int) -> Path:
    asked, glibc = needs(program)
    depends = dependencies(asked, glibc)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        tree = Path(temp) / "tree"
        lay_out(program, tree, version, time.strftime("%Y-%m-%d", time.gmtime(moment)))
        (tree / "usr/bin").mkdir()
        (tree / "usr/bin/netsentinel").symlink_to("../lib/netsentinel/NetSentinel")
        units, own, doc = tree / "usr/lib/systemd/system", tree / "usr/share/netsentinel", tree / "usr/share/doc/netsentinel"
        for folder in (units, own, doc):
            folder.mkdir(parents=True)
        for name in ("netsentinel-net.service", "netsentinel-net.socket"):
            shutil.copyfile(HERE / name, units / name)
        shutil.copyfile(HERE / "apparmor", own / "apparmor")
        shutil.copyfile(HERE / "copyright", doc / "copyright")
        (doc / "changelog.gz").write_bytes(gzip.compress((ROOT / "CHANGELOG.md").read_bytes(), mtime=0))

        files = sorted(path for path in tree.rglob("*") if path.is_file() and not path.is_symlink())
        size = sum(path.stat().st_size + 1023 >> 10 for path in files)
        debian = tree / "DEBIAN"
        debian.mkdir()
        (debian / "control").write_text(_CONTROL.format(
            version=version, size=size, depends=", ".join(depends),
            recommends=", ".join(RECOMMENDED), suggests=", ".join(SUGGESTED)), encoding="utf-8")
        (debian / "md5sums").write_text("".join(
            f"{hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()}  {path.relative_to(tree)}\n" for path in files), encoding="utf-8")
        scripts = ("postinst", "prerm", "postrm")
        for name in scripts:
            shutil.copyfile(HERE / name, debian / name)
        finish(tree, [f"DEBIAN/{name}" for name in scripts], moment)
        package = out / f"netsentinel_{version}_amd64.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", str(tree), str(package)], check=True,
                       env={**os.environ, "SOURCE_DATE_EPOCH": str(moment)}, stdout=subprocess.DEVNULL)
    return package


# ── AppImage ──────────────────────────────────────────────────────────────────

def runtime(file: Optional[Path]) -> bytes:
    if file is not None:
        data = file.read_bytes()
    else:
        with urllib.request.urlopen(RUNTIME_URL, timeout=120) as answer:
            data = answer.read()
    if hashlib.sha256(data).hexdigest() != RUNTIME_SHA256:
        raise SystemExit("The AppImage runtime is not the one that this script knows. Nothing was built with it.")
    return data


def build_appimage(program: Path, out: Path, version: str, moment: int, runtime_file: Optional[Path] = None) -> Path:
    first = runtime(runtime_file)
    asked, glibc = needs(program)
    dependencies(asked, glibc)                                   # stops at a library that nobody provides
    print(f"The AppImage needs glibc {glibc} or newer, and takes from the system:", ", ".join(sorted(asked)))
    with tempfile.TemporaryDirectory(dir=out) as temp:
        tree, packed = Path(temp) / "NetSentinel.AppDir", Path(temp) / "packed"
        lay_out(program, tree, version, time.strftime("%Y-%m-%d", time.gmtime(moment)))
        shutil.copyfile(HERE / "AppRun", tree / "AppRun")
        menu = (HERE / f"{ID}.desktop").read_text(encoding="utf-8")
        (tree / f"{ID}.desktop").write_text(f"{menu.rstrip()}\nX-AppImage-Version={version}\n", encoding="utf-8")
        for name in (f"{ID}.png", ".DirIcon"):
            shutil.copyfile(tree / f"usr/share/icons/hicolor/256x256/apps/{ID}.png", tree / name)
        finish(tree, ["AppRun"], moment)
        subprocess.run(["mksquashfs", str(tree), str(packed), "-root-owned", "-noappend", "-no-xattrs", "-no-progress",
                        "-comp", "zstd", "-Xcompression-level", "19", "-b", "1M"], check=True, stdout=subprocess.DEVNULL,
                       env={**os.environ, "SOURCE_DATE_EPOCH": str(moment)})
        package = out / f"NetSentinel-{version}-x86_64.AppImage"
        with package.open("wb") as file:
            file.write(first)
            with packed.open("rb") as rest:
                shutil.copyfileobj(rest, file)
        package.chmod(0o755)
    return package


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Make the .deb and the AppImage out of dist/NetSentinel.")
    parser.add_argument("folder", nargs="?", type=Path, default=ROOT / "dist" / "NetSentinel")
    parser.add_argument("--only", choices=("deb", "appimage"))
    parser.add_argument("--runtime", type=Path, help="the AppImage runtime, instead of downloading it")
    asked = parser.parse_args(argv)
    program = asked.folder.resolve()
    for name in ("NetSentinel", "netsentinel-net", "_internal"):
        if not (program / name).exists():
            raise SystemExit(f"{program / name} is missing: run pyinstaller NetSentinel.spec first")
    version, moment = read_version(), made_at()
    made = []
    if asked.only != "appimage":
        made.append(build_deb(program, program.parent, version, moment))
    if asked.only != "deb":
        made.append(build_appimage(program, program.parent, version, moment, asked.runtime))
    for package in made:
        print(f"{package}  {package.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
