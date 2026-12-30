"""Tests for modules/utils_platform.py — get_ipv6_devices, ping_sweep_ipv6, web_engine_refuses_root."""
import pytest

from modules import utils_platform
from modules.utils_platform import get_ipv6_devices, ping_sweep_ipv6


def test_get_ipv6_devices_returns_list():
    devices = get_ipv6_devices()
    assert isinstance(devices, list)


def test_get_ipv6_devices_structure():
    devices = get_ipv6_devices()
    for d in devices:
        assert "ip6" in d
        assert "mac" in d
        assert "state" in d


def test_ping_sweep_ipv6_returns_list():
    results = ping_sweep_ipv6()
    assert isinstance(results, list)


def test_ping_sweep_ipv6_progress_cb_called():
    calls = []
    ping_sweep_ipv6(progress_cb=lambda msg: calls.append(msg))
    # At minimum the "reading neighbour cache" message should appear
    assert any("IPv6" in c for c in calls)


def test_get_ipv6_devices_importable_from_utils():
    from modules.utils import get_ipv6_devices as gid
    assert gid is get_ipv6_devices


@pytest.mark.parametrize("system, uid, sandbox, refused", [
    ("linux", 0, None, True),
    ("linux", 1000, None, False),
    ("linux", 0, "1", False),       # switched off on purpose: the one case Chromium accepts
    ("darwin", 0, None, False),
    ("win32", None, None, False),   # Windows has no geteuid()
])
def test_the_web_engine_refuses_root_on_linux_only(system, uid, sandbox, refused, monkeypatch):
    monkeypatch.setattr(utils_platform.sys, "platform", system)
    if uid is None:
        monkeypatch.delattr(utils_platform.os, "geteuid", raising=False)
    else:
        monkeypatch.setattr(utils_platform.os, "geteuid", lambda: uid, raising=False)
    monkeypatch.delenv("QTWEBENGINE_DISABLE_SANDBOX", raising=False)
    if sandbox:
        monkeypatch.setenv("QTWEBENGINE_DISABLE_SANDBOX", sandbox)
    assert utils_platform.web_engine_refuses_root() is refused
