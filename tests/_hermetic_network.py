"""Keep subprocess Dashboard children off the internet (trust week S9).

Building a Dashboard builds Speed Test, which asks Ookla for its server list
(www.speedtest.net, then ip-api.com for a location). Run inside pytest that is
harmless, but every child in tests/_*_child.py made those calls for real, so the
suite depended on live third-party servers. `install()` replaces the one public
entry point, `modules.speed_tester.fetch_servers`, with an empty list.

Tests that exercise fetch_servers itself mock its backends and never install this.
Imported by the subprocess children, next to the hermetic QSettings and keyring.
"""
from __future__ import annotations


def install() -> None:
    from modules import speed_tester

    def _no_servers(*_a, **_k):
        return []

    speed_tester.fetch_servers = _no_servers
