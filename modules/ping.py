"""
`ping` on Linux and macOS, for every module that reads its words.

Outside a snap this is the program of that name. Inside one it cannot work: on a stock Ubuntu a ping takes a right that
only the system's own copy has. There the helper asks (nethelper/). Until the user has connected the snap, an ordinary
connection tells how long the way is. Either way the answer is written as `ping` writes it, because its readers know that.
"""
from __future__ import annotations

import platform
import socket
import statistics
import subprocess
import threading
from typing import List, Tuple

from modules import net_helper, plain_probes
from modules.app_paths import snap
from nethelper.adapter import CaptureError

_BETWEEN_S = 0.2             # ordinary connections, one after the other


def run(words: List[str], timeout: float, program: str = "ping") -> "subprocess.CompletedProcess[str]":
    """As subprocess.run() does it. program: "ping", or "ping6" for IPv6."""
    if snap() is None or platform.system() != "Linux":
        return subprocess.run([program, *words], capture_output=True, text=True, timeout=timeout)
    count, wait_s, size, whole, host = _read(words)
    try:
        address = _address(host, socket.AF_INET6 if program == "ping6" else socket.AF_UNSPEC)
    except (OSError, UnicodeError) as exc:
        return subprocess.CompletedProcess([program, *words], 2, "", f"ping: {host}: {exc}")
    answers: List[Tuple[int, float, int]] = []
    try:
        net_helper.ask("ping", {"host": address, "count": count, "timeout_s": wait_s, "size": size, "whole": whole},
                       threading.Event(), lambda facts, **_more: answers.extend(facts))
        lines = [f"{size + 8} bytes from {address}: icmp_seq={n} ttl={ttl} time={ms} ms" for n, ms, ttl in answers]
    except CaptureError as exc:
        # "bad_request": an address of this PC itself, which the helper does not ask
        if whole or exc.code not in ("no_permission", "bad_request"):
            return subprocess.CompletedProcess([program, *words], 2, "", f"ping: {exc}")
        for n in range(1, count + 1):
            ms = plain_probes.round_trip(address, wait_s)
            if ms >= 0:
                answers.append((n, ms, 0))
            if n < count:
                threading.Event().wait(_BETWEEN_S)
        lines = [f"answer from {address}: seq={n} time={ms:.3f} ms" for n, ms, _ttl in answers]
    times = [ms for _n, ms, _ttl in answers]
    lines += ["", f"--- {host} ping statistics ---",
              f"{count} packets transmitted, {len(times)} received, {100 * (count - len(times)) / count:g}% packet loss"]
    if times:
        lines.append(f"rtt min/avg/max/mdev = {min(times):.3f}/{statistics.fmean(times):.3f}/{max(times):.3f}/"
                     f"{statistics.pstdev(times):.3f} ms")
    return subprocess.CompletedProcess([program, *words], 0 if times else 1, "\n".join(lines) + "\n", "")


def _read(words: List[str]) -> Tuple[int, float, int, bool, str]:
    """(count, seconds to wait, size, never in parts, host) of the words that this app uses."""
    given = dict(zip(words[:-1:2], words[1:-1:2]))
    return (int(given.get("-c", 1)), float(given.get("-W", 1)), int(given.get("-s", 56)), given.get("-M") == "do", words[-1])


def _address(host: str, family: int) -> str:
    address, *rest = socket.getaddrinfo(host, None, family, socket.SOCK_DGRAM)[0][4]
    if len(rest) == 3 and rest[2] and "%" not in str(address):       # Python leaves it out for ff02::1
        return f"{address}%{socket.if_indextoname(int(rest[2]))}"
    return str(address)
