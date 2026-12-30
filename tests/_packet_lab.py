"""A network of two computers without any hardware: two network namespaces and a cable (veth) between them.

    unshare -Urn python tests/_packet_lab.py [linux|pcap|plain|check-linux|check-pcap]

Run by tests/test_nethelper_real.py. "near" is this PC and runs nethelper; "far" is a router at 192.168.77.1
that also answers as a printer at 192.168.77.20. Prints one JSON object with what each question found.
"plain" asks with ordinary sockets (modules/plain_probes.py), after giving up every right. "check-" runs
tools/packet_check.py here (tests/test_packet_check.py).
"""
from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

FAR_MAC, NEAR_MAC = "02:00:00:00:00:01", "02:00:00:00:00:10"
ROUTER, PRINTER, NEAR = "192.168.77.1", "192.168.77.20", "192.168.77.10"


def _ip(*words: str) -> None:
    subprocess.run(["ip", *words], check=True)


# ── The other computer ────────────────────────────────────────────────────────

def _offer(number: bytes) -> bytes:
    from nethelper import frames
    options = bytes([53, 1, 2, 54, 4, 192, 168, 77, 1, 3, 4, 192, 168, 77, 1, 51, 4, 0, 0, 14, 16, 255])
    boot = (b"\x02\x01\x06\x00" + number + b"\x00\x00\x80\x00" + bytes(4) + socket.inet_aton("192.168.77.99") + bytes(8)
            + bytes.fromhex("deadbeefcafe") + bytes(10 + 192) + bytes.fromhex("63825363") + options)
    data = frames.udp(ROUTER, "255.255.255.255", 67, 68, boot)
    return frames.ethernet(frames.EVERYBODY, FAR_MAC, frames.IPV4, frames.ipv4(ROUTER, "255.255.255.255", frames.UDP, data))


def far() -> None:
    sys.stdin.readline()                     # until the cable is in
    from nethelper import frames
    _ip("link", "set", "lo", "up")
    _ip("link", "set", "ve1", "address", FAR_MAC)
    for address in (ROUTER, PRINTER):
        _ip("addr", "add", f"{address}/24", "brd", "+", "dev", "ve1")
    _ip("link", "set", "ve1", "up")
    web = socket.socket()
    web.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    web.bind((ROUTER, 80))
    web.listen()
    snmp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    snmp.bind((PRINTER, 161))
    threading.Thread(target=lambda: [snmp.sendto(b"hi", snmp.recvfrom(99)[1]) for _ in iter(int, 1)], daemon=True).start()
    wire = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3))
    wire.bind(("ve1", 0))
    stp = bytes.fromhex("0180c2000000" + FAR_MAC.replace(":", "") + "0026" + "424203") + bytes(43)
    lldp = bytes.fromhex("0180c200000e" + FAR_MAC.replace(":", "") + "88cc" + "020704" + FAR_MAC.replace(":", "")
                         + "040c05" + b"NetSentinel".hex() + "0602001e0000").ljust(60, b"\0")

    def announce() -> None:
        while True:
            wire.send(stp)
            wire.send(lldp)
            time.sleep(0.2)
    threading.Thread(target=announce, daemon=True).start()
    print("ready", flush=True)
    while True:
        said = frames.dhcp(wire.recv(2048))
        if said and said[2] == 1:
            wire.send(_offer(b"\x01\x02\x03\x04"))


# ── This computer ─────────────────────────────────────────────────────────────

def pings(ask) -> dict:
    try:
        socket.socket(socket.AF_INET6, socket.SOCK_RAW, 58).close()
        by_ipv6 = {"no way": ask("ping", host="2001:db8::1", timeout_s=0.5), "by IPv6": ask("ping", host="fe80::ff:fe00:1%ve0")}
    except OSError:
        by_ipv6 = {}                         # a kernel without it
    return {
        **by_ipv6,
        "three": ask("ping", host=ROUTER, count=3),
        "nobody": ask("ping", host="192.168.77.96", timeout_s=0.5),
        "fits": ask("ping", host=ROUTER, size=1472, whole=True),
        "too large": ask("ping", host=ROUTER, size=1473, whole=True, timeout_s=0.5),
        "in parts": ask("ping", host=ROUTER, size=1473),
    }


def near(backend: str) -> dict:
    from nethelper import link_linux, link_pcap, ops
    ops.link = {"linux": link_linux, "pcap": link_pcap}[backend]

    def ask(op, meanwhile=None, **args):
        facts, missed, stop = [], [0], threading.Event()

        def report(new, missed=0, seconds=0.0):
            facts.extend(new)
            lost[0] += missed
        lost = missed
        job = ops.prepare(op, args)
        if meanwhile:
            threading.Thread(target=lambda: (time.sleep(0.3), meanwhile()), daemon=True).start()
        begin = time.monotonic()
        done = job(stop, report)
        return {"done": done, "facts": facts, "missed": missed[0], "seconds": round(time.monotonic() - begin, 2)}

    def visit():
        for port in (80, 81):
            try:
                socket.create_connection((ROUTER, port), 1).close()
            except OSError:
                pass  # port 81 is closed

    def look_up():
        question = b"\x12\x34\x01\x00\x00\x01" + bytes(6) + b"\x07example\x03com\x00\x00\x01\x00\x01"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(question, (ROUTER, 53))

    def broadcast():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for _ in range(20):
                s.sendto(b"x" * 100, ("192.168.77.255", 9))

    def forget():
        subprocess.run(["ip", "neigh", "flush", "dev", "ve0"], check=False)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"x", (ROUTER, 9))

    rush = 40_000

    def hurry():
        wire = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)
        wire.bind(("ve0", 0))
        frame = bytes.fromhex(FAR_MAC.replace(":", "") + NEAR_MAC.replace(":", "")) + b"\x88\xb5" + bytes(1000)
        begin = time.perf_counter()
        for n in range(rush):                # forty thousand frames in a second
            wire.send(frame)
            if n % 40 == 39:
                time.sleep(max(0.0, begin + n / 40_000 - time.perf_counter()))

    adapters = {a.name: list(a[1:]) for a in ops.link.adapters()}
    found = {
        "adapters": adapters,
        "sweep": ask("arp_sweep", net="192.168.77.0/24", timeout_s=1),
        "tcp": ask("tcp_syn", hosts=[ROUTER, "192.168.77.99"], ports="80-81", timeout_s=0.5),
        "system": ask("tcp_syn", hosts=[ROUTER], ports="80", os_probe=True),
        "fast": ask("tcp_syn", hosts=[ROUTER], ports="1000-10999", pps=5000),
        "udp": ask("udp_probe", host=PRINTER, ports="161,162", timeout_s=0.5),
        "nobody": ask("tcp_syn", hosts=["192.168.77.97"], ports="80", timeout_s=4),
        "ping": pings(ask) if backend == "linux" else {},
        "dhcp": ask("dhcp_discover", seconds=1),
        "arp": ask("listen", what="arp", seconds=1.2, meanwhile=forget),
        "stp": ask("listen", what="stp", seconds=1),
        "lldp": ask("listen", what="lldp", seconds=1),
        "dns": ask("listen", what="dns", seconds=1, meanwhile=look_up),
        "flows": ask("listen", what="flows", seconds=1.5, meanwhile=visit),
        "frames": ask("listen", what="frames", seconds=1.5, meanwhile=broadcast),
        "rush": ask("listen", what="frames", seconds=2.5, meanwhile=hurry),
        "bad adapter": "",
    }
    try:
        ops.link.FrameSocket(ops.link.adapters()[0]._replace(name="gone0"), "arp")
    except Exception as exc:
        found["bad adapter"] = getattr(exc, "code", repr(exc))
    return found


def without_rights() -> dict:
    """The same questions from a program that has no right left."""
    import ctypes
    from modules import plain_probes
    from nethelper import netlink, rights
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.capset(ctypes.byref(rights._Header(rights._CAPABILITY_VERSION_3, 0)), (rights._Data * 2)()) != 0:
        raise OSError(ctypes.get_errno(), "could not give up the rights")
    try:
        socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0).close()
        return {"rights": "still there"}
    except PermissionError:
        pass  # as it should be

    def ask(op, **args):
        facts: list = []
        begin = time.monotonic()
        done = plain_probes.ask(op, args, threading.Event(), lambda new, **_k: facts.extend(new))
        return {"done": done, "facts": facts, "seconds": round(time.monotonic() - begin, 2)}
    return {
        "rights": "none",
        "sweep": ask("arp_sweep", net="192.168.77.0/24", timeout_s=1.5),
        "tcp": ask("tcp_syn", hosts=[ROUTER, "192.168.77.99"], ports="80-81", timeout_s=0.5),
        "fast": ask("tcp_syn", hosts=[ROUTER], ports="1000-3999", pps=5000, timeout_s=1),
        "udp": ask("udp_probe", host=PRINTER, ports="161,162,163", timeout_s=0.5),
        "nobody": ask("udp_probe", host="192.168.77.98", ports="161", timeout_s=4),
        "gateway": list(netlink.default_route() or []),
        "neighbours": netlink.neighbours(),
    }


def checked(backend: str) -> dict:
    from nethelper import link_linux, link_pcap, ops
    ops.link = {"linux": link_linux, "pcap": link_pcap}[backend]
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import packet_check

    def look_up(name: str) -> None:
        """The system may ask a service of its own (127.0.0.53, as on GitHub's Ubuntu), which nobody hears in here."""
        words = b"".join(bytes([len(word)]) + word.encode() for word in name.split("."))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(bytes.fromhex("1234010000010000") + bytes(4) + words + b"\0\0\1\0\1", (ROUTER, 53))
    packet_check._look_up = look_up
    said: list = []
    return {"results": packet_check.run(said.append), "said": said}


def main(backend: str) -> None:
    other = subprocess.Popen(["unshare", "-n", sys.executable, __file__, "far"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        own = os.readlink("/proc/self/ns/net")
        until = time.monotonic() + 10
        while os.readlink(f"/proc/{other.pid}/ns/net") == own and time.monotonic() < until:
            time.sleep(0.02)                 # until it has its own network
        _ip("link", "set", "lo", "up")
        _ip("link", "add", "ve0", "type", "veth", "peer", "name", "ve1")
        _ip("link", "set", "ve1", "netns", str(other.pid))
        _ip("link", "set", "ve0", "address", NEAR_MAC)
        _ip("addr", "add", f"{NEAR}/24", "brd", "+", "dev", "ve0")
        _ip("link", "set", "ve0", "up")
        other.stdin.write("go\n")
        other.stdin.flush()
        assert other.stdout.readline() == "ready\n"
        _ip("route", "add", "default", "via", ROUTER)
        time.sleep(0.5)
        kind, _, on = backend.partition("-")
        print(json.dumps(checked(on) if kind == "check" else without_rights() if kind == "plain" else near(kind)))
    finally:
        other.kill()


if __name__ == "__main__":
    if sys.argv[1] == "far":
        far()
    else:
        assert struct.calcsize("L") == 8
        main(sys.argv[1])
