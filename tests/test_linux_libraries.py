"""packaging/linux/libraries.py: which libraries of the build machine go into the Linux build."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging" / "linux"))
import libraries  # noqa: E402

_QT = "PyQt6/Qt6/plugins"
_NEEDS = {
    f"{_QT}/platforms/libqxcb.so": {"libX11.so.6", "libxcb-cursor.so.0", "libQt6Core.so.6", "libc.so.6"},
    f"{_QT}/platformthemes/libqgtk3.so": {"libgtk-3.so.0", "libQt6Core.so.6"},
    f"{_QT}/printsupport/libcupsprintersupport.so": {"libcups.so.2"},
    "PyQt6/Qt6/lib/libQt6Core.so.6": {"libglib-2.0.so.0", "libbz2.so.1.0", "libstdc++.so.6"},
    "lib-dynload/_ssl.so": {"libssl.so.3"},
    "libssl.so.3": {"libcrypto.so.3"}, "libcrypto.so.3": set(),
    "libX11.so.6": {"libX11-more.so.1"}, "libX11-more.so.1": set(), "libxcb-cursor.so.0": {"libxcb-util.so.1"}, "libxcb-util.so.1": set(),
    "libglib-2.0.so.0": {"libpcre2-8.so.0"}, "libpcre2-8.so.0": set(), "libbz2.so.1.0": set(), "libstdc++.so.6": set(),
    "libgtk-3.so.0": {"libcairo.so.2", "libglib-2.0.so.0"}, "libcairo.so.2": {"libbz2.so.1.0"},
    "libcups.so.2": {"libgnutls.so.30"}, "libgnutls.so.30": set(),
    "libpython3.11.so.1.0": set(),          # the starter opens it, nothing names it
    "libsoftokn3.so": {"libsqlite3.so.0"}, "libsqlite3.so.0": set(),
}


def _built() -> list:
    entries = [(name, f"/usr/lib/{name}", "BINARY") for name in _NEEDS]
    return entries + [("libQt6Core.so.6", "PyQt6/Qt6/lib/libQt6Core.so.6", "SYMLINK")]


def _kept() -> set:
    return {name for name, _file, _kind in
            libraries.to_bring_along(_built(), lambda file: _NEEDS[file.removeprefix("/usr/lib/")])}


def test_what_the_graphics_driver_uses_too_is_the_systems():
    assert not _kept() & {"libstdc++.so.6", "libX11.so.6", "libglib-2.0.so.0"}


def test_what_only_the_systems_libraries_needed_goes_with_them():
    assert not _kept() & {"libX11-more.so.1", "libpcre2-8.so.0"}


def test_nor_does_the_need_of_one_that_pyinstaller_left_out():
    """It never packs libxcb.so.1, but does pack libXau.so.6, which only libxcb asks for."""
    built = [("libXau.so.6", "", "BINARY"), ("libpython3.11.so.1.0", "", "BINARY")]
    assert [name for name, _file, _kind in libraries.to_bring_along(built, lambda _file: set())] == ["libpython3.11.so.1.0"]


def test_neither_gtk_nor_cups_is_brought_along():
    assert not [name for name in _kept() if any(part in name for part in ("gtk", "cairo", "cups", "gnutls"))]


def test_everything_that_the_app_needs_is_there():
    assert _kept() == {f"{_QT}/platforms/libqxcb.so", "libxcb-cursor.so.0", "libxcb-util.so.1", "PyQt6/Qt6/lib/libQt6Core.so.6",
                       "libQt6Core.so.6", "libbz2.so.1.0", "lib-dynload/_ssl.so", "libssl.so.3", "libcrypto.so.3",
                       "libpython3.11.so.1.0", "libsoftokn3.so", "libsqlite3.so.0"}


def test_the_web_engines_program_has_a_starter_in_its_place():
    """It is the one program besides our own that gets our libraries (modules/packed_linux.py)."""
    web = libraries.WEB_PROCESS
    changed = libraries.with_a_starter_for_the_web([(web, "/qt/web", "BINARY"), ("libssl.so.3", "/lib/ssl", "BINARY")], "starter")
    assert changed == [(web + ".bin", "/qt/web", "BINARY"), ("libssl.so.3", "/lib/ssl", "BINARY"), (web, "starter", "DATA")]
    assert f'exec "$here/{Path(web).name}.bin" "$@"' in (ROOT / "packaging/linux/web-process").read_text(encoding="utf-8")
    with pytest.raises(SystemExit):
        libraries.with_a_starter_for_the_web([("libssl.so.3", "/lib/ssl", "BINARY")], "starter")


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("objdump"), reason="Linux with binutils")
def test_the_real_question_to_a_real_library():
    import _ctypes
    if not getattr(_ctypes, "__file__", None):
        pytest.skip("built into this Python")
    asked = libraries.needed_libraries(_ctypes.__file__)
    assert "libc.so.6" in asked and any(name.startswith("libffi") for name in asked)
