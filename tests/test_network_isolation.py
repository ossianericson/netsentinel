"""Dashboard children (tests/_*_child.py) must not reach the network (trust week C1)."""
import subprocess
import sys
from pathlib import Path

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
_CHILDREN = sorted(_TESTS_DIR.glob("_*_child.py"))


@pytest.mark.parametrize("child", _CHILDREN, ids=lambda p: p.name)
def test_every_child_goes_offline_before_it_imports_the_app(child):
    lines = child.read_text(encoding="utf-8").splitlines()
    installed = next((i for i, ln in enumerate(lines)
                      if ln.startswith("_install_hermetic_network()")), None)
    assert installed is not None, f"{child.name} never calls _hermetic_network.install()"
    early = [ln for ln in lines[:installed]
             if ln.startswith(("from ui", "from modules", "from workers", "import ui", "import app"))]
    assert not early, f"{child.name} binds app code before going offline: {early}"


def test_an_installed_child_is_offline_and_starts_no_logger():
    code = """
import socket, urllib.request
from tests._hermetic_network import install
install()
from modules import availability_monitor, network_logger
assert network_logger._ping_once("127.0.0.1") == -1.0 and availability_monitor._ping("1.1.1.1") == -1.0
for call in (lambda: socket.getaddrinfo("example.com", 80),
             lambda: socket.create_connection(("1.1.1.1", 443), timeout=1),
             lambda: urllib.request.build_opener(urllib.request.ProxyHandler({})).open("https://1.1.1.1", timeout=1)):
    try:
        call()
    except OSError as exc:
        assert "offline test child" in str(exc), exc
    else:
        raise AssertionError("reached the network")
srv = socket.create_server(("127.0.0.1", 0))
socket.create_connection(srv.getsockname(), timeout=2).close()
from workers.scan_worker import LoggerWorker
w = LoggerWorker(); w.start(); assert not w.isRunning()
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=_TESTS_DIR.parent,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-1500:]
