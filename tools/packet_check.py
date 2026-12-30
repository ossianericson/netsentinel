#!/usr/bin/env python3
"""
Does the packet code (nethelper/) work on this PC? For a real PC with a real network card, which no test machine has.

    python tools/packet_check.py        Windows: in a terminal opened as administrator, with Npcap installed
    sudo python tools/packet_check.py   macOS and Linux

Each question that NetSentinel asks the network is asked once, and the answer is compared with somebody who knows
it another way: the system's own ARP table and counters, an ordinary connection, a ping, and scapy where it is
installed (requirements-dev.txt). It takes about a minute, changes nothing, and asks the router and who is there. No
address and no name is printed, so what it says can be sent to anybody.
"""
from __future__ import annotations

import ipaddress
import platform
import random
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules import capture, os_fingerprint, utils_net  # noqa: E402
from nethelper import ops  # noqa: E402
from nethelper.adapter import Adapter, CaptureError, choose  # noqa: E402

OK, DIFFERENT, OPEN = "ok", "DIFFERENT", "not decided"
Answer = Tuple[str, str]

_PORTS = "1-1024,1883,3389,5000,7547,8000-8100,8443,9000"
_DATAGRAMS, _SIZE = 2000, 1200


class Here(NamedTuple):
    me: Adapter
    router: str
    net: str                 # what is searched: /24 at most
    open_ports: List[int]    # of the router, once "ports" has run


def _agree(same: bool, said: str) -> Answer:
    return (OK if same else DIFFERENT), said


def _connects(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), 1).close()
        return True
    except OSError:
        return False


def _send(host: str, port: int, data: bytes = b"x") -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.sendto(data, (host, port))


def _until(there: Callable[[], bool], seconds: float) -> bool:
    end = time.monotonic() + seconds
    while not there() and time.monotonic() < end:
        time.sleep(0.05)
    return there()


class _Listening:
    """Facts of one kind, as long as the `with` lasts."""

    def __init__(self, what: str, **how: bool) -> None:
        self.facts: List[list] = []
        self.capture = capture.Capture(what, self.facts.append, **how)

    def __enter__(self) -> "_Listening":
        self.capture.start()
        time.sleep(0.5)                    # until the adapter is open
        return self

    def __exit__(self, *_exc: object) -> None:
        self.capture.stop()
        if self.capture.exception is not None:
            raise self.capture.exception


# ── The questions ─────────────────────────────────────────────────────────────

def adapters(here: Here) -> Answer:
    found, own = ops.link.adapters(), utils_net._primary_ipv4()
    if own not in [a.address for a in found]:
        return OPEN, "a VPN leads to the internet; turn it off and start this again"
    return _agree(here.me.address == own, f"{len(found)} with an address; the one that leads to the internet was "
                  + "not " * (here.me.address != own) + "chosen")


def _by_scapy(net: str) -> Dict[str, str]:
    try:
        from scapy.all import ARP, Ether, conf, srp
    except ImportError:
        return {}
    conf.verb = 0
    answered, _ = srp(Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=net), timeout=2, retry=1)
    return {reply[ARP].psrc: reply[ARP].hwsrc.lower() for _asked, reply in answered}


def devices(here: Here) -> Answer:
    begin = time.monotonic()
    found = dict(capture.ask("arp_sweep", net=here.net, timeout_s=2)["devices"])
    took = time.monotonic() - begin
    for host in found:
        _send(host, 9)                     # the system asks for its address too
    time.sleep(2)
    table = utils_net.get_arp_snapshot()
    others = [ip for ip, mac in found.items() if table.get(ip, mac) != mac]
    said = f"{len(found)} answered in {took:.1f} s; the system's own table has {sum(ip in table for ip in found)} of them"
    referee = _by_scapy(here.net)
    if referee:
        missed = set(referee) - set(found) - {here.me.address}
        said += f"; scapy found {len(referee)}" + (f", {len(missed)} of which are missing here" if missed else "")
        # A phone may sleep just then. One or two differ from one time to the next.
        if len(missed) > max(2, len(referee) // 5):
            return DIFFERENT, said
    return _agree(bool(found) and not others, said + (f"; {len(others)} with another MAC" if others else ""))


def ports(here: Here) -> Answer:
    facts: List[list] = []
    begin = time.monotonic()
    done = capture.ask("tcp_syn", hosts=[here.router], ports=_PORTS, pps=1000, on_fact=facts.append)
    took = time.monotonic() - begin
    if done.get("how"):
        return OPEN, "ordinary connections were made, so nothing was compared"
    here.open_ports[:] = sorted(f[2] for f in facts if f[0] == "answer" and f[3] & 0x12 == 0x12)
    closed = sorted({p for p in ops.ports_from(_PORTS)} - set(here.open_ports))
    wrong = [p for p in here.open_ports + random.sample(closed, 25) if _connects(here.router, p) != (p in here.open_ports)]
    return _agree(not wrong, f"{done['probed']} asked in {took:.1f} s, {len(here.open_ports)} open; connections to all of these and "
                  f"25 others " + (f"say otherwise for {wrong}" if wrong else "say the same"))


def udp_ports(here: Here) -> Answer:
    facts: List[list] = []
    capture.ask("udp_probe", host=here.router, ports="53,123,161,1900,49999", timeout_s=2, on_fact=facts.append)
    answers = {f[2]: f[0] for f in facts}
    question = b"\x12\x34\x01\x00\x00\x01" + bytes(6) + b"\x07example\x03com\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3)
        s.sendto(question, (here.router, 53))
        try:
            dns = bool(s.recv(2048))
        except OSError:
            dns = False
    said = f"{sum(a == 'answer' for a in answers.values())} answered, {sum(a == 'refused' for a in answers.values())} refused"
    if not dns and answers.get(53) != "answer":
        return OPEN, said + "; this router answers no DNS question, so nothing was compared"
    if dns and 53 not in answers:
        return OPEN, said + "; this router answers a DNS question but no empty datagram, so nothing was compared"
    return _agree(dns == (answers.get(53) == "answer"), said + "; an ordinary DNS question says the same" * (dns == (answers.get(53) == "answer")))


def kind_of_system(here: Here) -> Answer:
    port = next((p for p in here.open_ports if p != 53), None)    # some routers pass 53 on, and another system answers
    if port is None:
        return OPEN, "the router has no open port to ask, or only the one for DNS"
    facts: List[list] = []
    capture.ask("tcp_syn", hosts=[here.router], ports=str(port), os_probe=True, on_fact=facts.append)
    if not facts or len(facts[0]) < 8:
        return DIFFERENT, "no answer to the question that tells systems apart"
    _kind, _host, _port, _flags, window, ttl, _df, options = facts[0]
    ping = os_fingerprint._ping_ttl(here.router)
    return (OPEN if not ping else OK if abs(ping - ttl) <= 1 else DIFFERENT), (
        f"window {window}, TTL {ttl} (ping says {ping or 'nothing'}), {len(options)} options")


def dhcp(here: Here) -> Answer:
    with _Listening("dhcp", ask=True) as heard:
        _until(lambda: any(f[2] == 2 for f in heard.facts), 8)
    offers = {f[1] for f in heard.facts if f[2] == 2}
    known = utils_net.get_dhcp_info().get("dhcp_server") or here.router
    if not offers:
        return OPEN, "no server made an offer; some give a PC that has an address no second one"
    return _agree(known in offers, f"{len(offers)} server(s) made an offer" + (", the one of this PC among them" if known in offers else ""))


def traffic(here: Here) -> Answer:
    import psutil
    nic = next(name for name, own in psutil.net_if_addrs().items() if here.me.address in [a.address for a in own])
    with _Listening("frames") as frames, _Listening("flows") as flows:
        before = psutil.net_io_counters(pernic=True)[nic].bytes_sent
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for n in range(_DATAGRAMS):
                s.sendto(bytes(_SIZE), (here.router, 9))
                if n % 20 == 19:
                    time.sleep(0.02)
        time.sleep(1.5)
        system = psutil.net_io_counters(pernic=True)[nic].bytes_sent - before
        time.sleep(1)
    sent = sum(f[3] for f in frames.facts if f[0] == here.me.mac)
    mine = [f for f in flows.facts if f[4] == "udp" and f[3] == here.router and f[6] == 9]
    packets, size = sum(f[7] for f in mine), sum(f[8] for f in mine)
    right = packets == _DATAGRAMS and size == _DATAGRAMS * (_SIZE + 42) and abs(sent / max(system, 1) - 1) < 0.1
    return _agree(right, f"counted {packets} of {_DATAGRAMS} packets of one flow, and {sent / max(system, 1):.0%} of the bytes that the "
                  f"system counted; {frames.capture.missed + flows.capture.missed} came too fast")


def _look_up(name: str) -> None:
    try:
        socket.getaddrinfo(name, 80)
    except OSError:
        pass  # there is no such name; the question is what counts


def names(here: Here) -> Answer:
    name = f"packet-check-{random.randrange(10**9)}.example.com"
    with _Listening("dns") as heard:
        threading.Thread(target=_look_up, args=(name,), daemon=True).start()       # without an answer it takes half a minute
        seen = _until(lambda: any(name in f[4].lower() for f in heard.facts), 4)
    return (OK, "the question of this PC was seen") if seen else (
        OPEN, "the question of this PC was not seen; it may ask in secret (DNS over HTTPS)")


def who_has(here: Here) -> Answer:
    table = utils_net.get_arp_snapshot()
    free = next(str(ip) for ip in reversed(list(ipaddress.ip_network(here.net).hosts())) if str(ip) not in {*table, here.me.address})
    with _Listening("arp") as heard:
        _send(free, 9)
        seen = _until(lambda: any(f[0] == 1 and f[1] == here.me.mac and f[3] == free for f in heard.facts), 3)
    return _agree(seen, "the system's own question for an unused address was " + ("seen" if seen else "not seen"))


def switches(here: Here) -> Answer:
    with _Listening("stp") as stp, _Listening("lldp") as lldp:
        time.sleep(4)
    return OK, f"{len(stp.facts)} STP and {len(lldp.facts)} LLDP announcements in 4 s; most homes have none"


def end(here: Here) -> Answer:
    heard = capture.Capture("frames", lambda _fact: None)
    heard.start()
    time.sleep(1)
    begin = time.monotonic()
    heard.stop()
    took = time.monotonic() - begin
    return _agree(took < 1 and not heard.running, f"{took:.2f} s after the stop")


CHECKS: List[Tuple[str, Callable[[Here], Answer]]] = [
    ("Network adapters", adapters), ("Devices", devices), ("Ports (TCP)", ports), ("Ports (UDP)", udp_ports),
    ("Kind of system", kind_of_system), ("DHCP servers", dhcp), ("Traffic", traffic), ("Names looked up", names),
    ("Who has this address", who_has), ("Switches", switches), ("A capture ends", end)]


def where_i_am() -> Here:
    me = choose(ops.link.adapters())
    router = utils_net.get_network_info().get("gateway") or ""
    if not router:
        raise CaptureError("network", "this PC has no router")
    net = me.network if me.prefix >= 24 else ipaddress.ip_network(f"{me.address}/24", strict=False)
    return Here(me, router, str(net), [])


def run(tell: Callable[[str], None] = print) -> Dict[str, str]:
    """{question: ok, DIFFERENT or not decided}"""
    here, results = where_i_am(), {}
    for title, check in CHECKS:
        try:
            verdict, said = check(here)
        except (CaptureError, OSError, KeyError, StopIteration) as exc:
            verdict, said = DIFFERENT, f"could not be asked: {getattr(exc, 'code', type(exc).__name__)}: {exc}"
        results[title] = verdict
        tell(f"{verdict:<12} {title}: {said}")
    return results


def main() -> int:
    missing = capture.missing()
    if missing:
        print({"no_driver": "Npcap is not installed: https://npcap.com",
               "no_rights": "Start it as administrator (Windows), or with sudo."}.get(missing, missing))
        return 2
    version = ""
    if not sys.platform.startswith("linux"):
        import ctypes

        from nethelper import link_pcap
        library = link_pcap._pcap()
        library.pcap_lib_version.restype = ctypes.c_char_p
        version = f", {library.pcap_lib_version().decode()}"
    print(f"{platform.platform()}, Python {platform.python_version()}{version}", flush=True)
    results = list(run(lambda line: print(line, flush=True)).values())
    print(f"\n{results.count(OK)} ok, {results.count(OPEN)} not decided, {results.count(DIFFERENT)} different")
    return int(DIFFERENT in results)


if __name__ == "__main__":
    sys.exit(main())
