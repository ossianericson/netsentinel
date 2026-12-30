"""snap/snapcraft.yaml: what the snap may do, and that it fits what the app expects. GitHub's machines build it, and try
it inside its real sandbox (tools/try_snap.sh)."""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "packaging" / "linux"), str(ROOT / "packaging")]
import build_packages as build  # noqa: E402

RECIPE = (ROOT / "snap" / "snapcraft.yaml").read_text(encoding="utf-8")


def _part(*names: str) -> str:
    """What stands below these keys. Enough of YAML for a file of our own."""
    text = "\n".join(re.sub(r"(^|\s+)#.*", "", line) for line in RECIPE.splitlines())
    for name in names:
        head = re.search(rf"^( *){re.escape(name)}:(.*)$", text, re.MULTILINE)
        assert head, names
        lines = [head.group(2)]
        for line in text[head.end():].splitlines()[1:]:
            if line.strip() and len(line) - len(line.lstrip()) <= len(head.group(1)):
                break
            lines.append(line)
        text = "\n".join(lines).strip("\n")
    return text


def _list(*names: str) -> list:
    return [line.strip()[2:].strip() for line in _part(*names).splitlines() if line.strip().startswith("- ")]


def test_the_window_has_only_what_the_store_gives_by_itself():
    """Each further plug is a question to the store, and one more command for the user."""
    assert _part("confinement").strip() == "strict"
    assert _list("apps", "netsentinel", "plugs") == [
        "network", "network-bind", "home", "desktop", "desktop-legacy", "wayland", "x11", "opengl", "browser-support"]
    assert "allow-sandbox" not in _part() and 'QTWEBENGINE_DISABLE_SANDBOX: "1"' in _part("apps", "netsentinel", "environment")


def test_only_the_helper_may_ever_listen_to_the_network():
    assert _list("apps", "net-helper", "plugs") == ["network-bind", "network-control"]
    assert _part().count("- network-control") == 1 and "network-observe" not in _part()
    assert _part("apps", "net-helper", "command").strip() == "usr/lib/netsentinel/netsentinel-net --socket"
    assert _part("apps", "net-helper", "restart-condition").strip() == "never", "it ended 33 times a minute"
    assert _part("system-usernames").strip() == "_daemon_: shared", "whom it becomes (nethelper/service.py)"


def test_the_window_finds_the_helper(monkeypatch):
    from modules import net_helper
    monkeypatch.setattr(net_helper, "snap", lambda: "/snap/netsentinel/1")
    monkeypatch.setenv("SNAP_COMMON", "/var/snap/netsentinel/common")
    there = _part("apps", "net-helper", "sockets", "net", "listen-stream").strip()
    assert there.replace("$SNAP_COMMON", "/var/snap/netsentinel/common") == net_helper._socket_path().replace("\\", "/")
    assert _part("apps", "net-helper", "sockets", "net", "socket-mode").strip() == "0666", "the helper asks who it is"


def test_the_names_that_others_know_it_by(monkeypatch):
    from modules import app_paths, autostart_linux
    assert _part("apps", "netsentinel", "autostart").strip() == autostart_linux._NAME
    assert _part("apps", "netsentinel", "common-id").strip() == build.ID
    monkeypatch.setattr(app_paths, "snap", lambda: "/snap/netsentinel/1")
    assert app_paths.menu_entry() == f"{_part('name').strip()}_netsentinel", "how snapd names the menu entry"


def test_the_store_text_and_the_window_name_the_same_command():
    pytest.importorskip("PyQt6")
    from ui import npcap_banner
    text = _part("description")
    assert f"\n      {npcap_banner._CONNECT}\n" in text and len(text) < 4096, "the store takes 4,096 characters"


def test_the_store_text_promises_nothing_that_the_sandbox_closes():
    """The .deb lists Wi-Fi networks, and which program uses the line. A snap may do neither."""
    theirs = [" ".join((li.text or "").split()) for li in
              ET.parse(ROOT / "packaging" / "linux" / f"{build.ID}.metainfo.xml").getroot().iter("li")]
    ours = _list("description")
    assert len(ours) == 5 and not re.search("(?i)wi-?fi|program uses", " ".join(ours))
    assert len(set(ours) & set(theirs)) >= 3, "the two texts say the same thing in the same words"


def test_the_deb_is_unpacked_and_brings_the_name_and_the_version():
    """One program for both, and one place for what the stores say about it."""
    assert _part("adopt-info").strip() == "netsentinel"
    assert _list("parts", "netsentinel", "parse-info") == [] and f"{build.ID}.metainfo.xml" in _part("parts", "netsentinel", "parse-info")
    assert 'dist/netsentinel_*_amd64.deb "$CRAFT_PART_INSTALL"' in _part("parts", "netsentinel", "override-build")
    for key in ("version", "title", "summary", "icon", "license"):
        assert not re.search(rf"^{key}:", RECIPE, re.MULTILINE), key


def test_letters_are_drawn_as_everywhere_on_ubuntu():
    """The folder has to be named: with the file alone fontconfig looks for the rest in /etc/fonts, whose links lead
    nowhere in a snap. Every letter was then as wide as whole pixels, and a colon in an address hard to see."""
    environment = _part("apps", "netsentinel", "environment")
    assert "FONTCONFIG_PATH: $SNAP/etc/fonts" in environment and "FONTCONFIG_FILE" not in environment
    assert {"etc/fonts", "usr/share/fontconfig"} <= set(_list("parts", "netsentinel", "prime"))


def test_the_libraries_are_those_of_the_deb():
    known = {name.split(" | ")[0] for name in build.SYSTEM_PACKAGES.values()} | set(build.COMMANDS)
    assert set(_list("parts", "netsentinel", "stage-packages")) - known == {"libnotify-bin", "traceroute"}
