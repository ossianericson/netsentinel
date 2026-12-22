"""Keep subprocess Dashboard children off the network (trust week S9, C1).

A Dashboard asks Ookla for its server list, GitHub for the latest version, two internet
hosts for a connection every 30 s, and starts the Network Logger, which pings and looks
names up. Run in tests/_*_child.py all of that was real, so the suite depended on live
servers and on the machine's own connection. `install()` makes the child see a PC that is
offline: pings go unanswered, names do not resolve, connections fail. This PC itself
(loopback) still works, and so do Unix sockets.

Call it before any `modules`/`ui` import: some modules bind the ping helper by name.
Tests that exercise these paths mock them and never install this.
Guarded by tests/test_network_isolation.py.
"""
from __future__ import annotations

import socket

_LOCAL = ("localhost", "127.", "::1", "0.0.0.0")


def _is_local(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return not host or str(host).startswith(_LOCAL)


def install() -> None:
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.create_connection

    def _getaddrinfo(host, *args, **kwargs):
        if _is_local(host):
            return real_getaddrinfo(host, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, "offline test child")

    def _create_connection(address, *args, **kwargs):
        if _is_local(address[0]):
            return real_connect(address, *args, **kwargs)
        raise OSError("offline test child")

    socket.getaddrinfo = _getaddrinfo
    socket.create_connection = _create_connection

    from modules import utils_net
    utils_net.icmp_ping = lambda host, timeout=2.0: -1.0

    from modules import speed_tester
    speed_tester.fetch_servers = lambda *_a, **_k: []

    from workers.scan_worker import LoggerWorker
    LoggerWorker.start = lambda self, *a: None
