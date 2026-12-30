"""
What the Linux build brings along, and what it leaves to the system. NetSentinel.spec asks.

PyInstaller packs every library of the build machine that something needs. A program loads each library once,
so ours, two years old, is then the one that the system's graphics driver and fonts get as well. With
libstdc++ that ended the whole app on newer systems (v2.9.4, docs/spikes/linux-network-helper.md section 2),
and an old libgbm does not know a new driver.
"""
from __future__ import annotations

import subprocess
from pathlib import PurePosixPath
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

#: The AppImage project's list (github.com/AppImage/AppImages, excludelist), and what GLib, D-Bus, libxcb and the
#: graphics drivers use besides. Every desktop has them, and the .deb names their packages (build_packages.py).
SYSTEM = frozenset("""
    libstdc++.so.6 libgcc_s.so.1 libGL.so.1 libEGL.so.1 libGLdispatch.so.0 libGLX.so.0 libOpenGL.so.0 libdrm.so.2
    libglapi.so.0 libgbm.so.1 libxcb.so.1 libxcb-dri2.so.0 libxcb-dri3.so.0 libX11.so.6 libX11-xcb.so.1
    libwayland-client.so.0 libwayland-cursor.so.0 libwayland-egl.so.1 libasound.so.2 libfontconfig.so.1
    libfreetype.so.6 libharfbuzz.so.0 libfribidi.so.0 libexpat.so.1 libz.so.1 libuuid.so.1 libcom_err.so.2
    libgpg-error.so.0 libgmp.so.10 libICE.so.6 libSM.so.6 libusb-1.0.so.0 libjack.so.0 libpipewire-0.3.so.0
    libglib-2.0.so.0 libgobject-2.0.so.0 libgio-2.0.so.0 libgmodule-2.0.so.0 libgthread-2.0.so.0
    libdbus-1.so.3 libsystemd.so.0 libudev.so.1 libXau.so.6 libXdmcp.so.6 libbsd.so.0 libmd.so.0
    libzstd.so.1 liblzma.so.5
""".split())

#: Two plug-ins of Qt that bring all of GTK and all of CUPS. A GTK of the build machine does not fit the themes and
#: icon loaders of a newer desktop, where opening a file dialog can end the app; Qt has dialogs of its own. Nothing prints.
NOT_USED = ("platformthemes/libqgtk3.so", "printsupport/libcupsprintersupport.so")

Entry = Tuple[str, str, str]           # as PyInstaller has them: name in the build, file on this machine, kind

#: Chromium starts it, by this name. It is the one program besides our own that needs our libraries.
WEB_PROCESS = "PyQt6/Qt6/libexec/QtWebEngineProcess"


def needed_libraries(path: str) -> Set[str]:
    """The names a library or program asks the loader for."""
    said = subprocess.run(["objdump", "-p", path], capture_output=True, text=True, check=True).stdout
    return {line.split()[1] for line in said.splitlines() if line.strip().startswith("NEEDED")}


def to_bring_along(binaries: Iterable[Entry], needs: Optional[Callable[[str], Set[str]]] = None) -> List[Entry]:
    """The entries without the system's libraries, without the plug-ins of NOT_USED, and without what only
    those needed. A library that nothing asks for by name was put there on purpose, so it stays."""
    binaries, needs = list(binaries), needs or needed_libraries
    entries = [entry for entry in binaries if not entry[0].endswith(NOT_USED)]
    asked_for: Dict[str, Set[str]] = {}
    for name, file, kind in binaries:
        if kind != "SYMLINK":
            asked_for.setdefault(PurePosixPath(name).name, set()).update(needs(file))
    by_somebody = set().union(*asked_for.values()) if asked_for else set()

    def is_ours(name: str) -> bool:                  # in a folder of its package, or asked for by nobody
        return "/" in name or name not in by_somebody

    wanted = {PurePosixPath(name).name for name, _file, _kind in entries if is_ours(name)} - SYSTEM
    todo = list(wanted)
    while todo:
        for library in asked_for.get(todo.pop(), set()) - SYSTEM - wanted:
            wanted.add(library)
            todo.append(library)
    return [entry for entry in entries if PurePosixPath(entry[0]).name in wanted]


def with_a_starter_for_the_web(entries: Iterable[Entry], starter: str) -> List[Entry]:
    """The web engine's program as "….bin", and in its place our starter, which gives it our libraries. So no
    variable has to say where they are, which the browser behind a link would inherit (modules/packed_linux.py)."""
    changed = [(name + ".bin", file, kind) if name == WEB_PROCESS else (name, file, kind) for name, file, kind in entries]
    if not any(name == WEB_PROCESS + ".bin" for name, _file, _kind in changed):
        raise SystemExit(f"{WEB_PROCESS} is not in the build: Network Map would stay empty")
    return changed + [(WEB_PROCESS, starter, "DATA")]
