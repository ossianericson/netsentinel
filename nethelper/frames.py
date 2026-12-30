"""
The bytes of a frame: read into plain facts, and built for the few that NetSentinel sends.

Nothing here touches the network. A reader returns None for a frame that is not its kind, is cut off
or makes no sense, and never raises: what comes in is whatever somebody sent.
"""
from __future__ import annotations

import socket
import struct
from typing import Dict, List, NamedTuple, Optional, Tuple

ARP, IPV4, IPV6 = 0x0806, 0x0800, 0x86DD                     # kinds of Ethernet frame
ICMP, TCP, UDP = 1, 6, 17                                    # kinds of IP packet
SYN, RST, ACK = 0x02, 0x04, 0x10
EVERYBODY = "ff:ff:ff:ff:ff:ff"

_VLAN_TAGS = (0x8100, 0x88A8)
_DHCP_COOKIE = bytes.fromhex("63825363")
_IPV6_HEADERS_BEFORE_THE_DATA = (0, 43, 60)
_OPTION_NAMES = {2: "MSS", 3: "WScale", 4: "SAckOK", 5: "SAck", 8: "Timestamp"}
_OS_PROBE_OPTIONS = bytes.fromhex("020405b4 0402 080a0000000000000000 01 030308")


class Flow(NamedTuple):
    """One direction between two addresses and ports. proto is "tcp", "udp" or "other"."""
    src_mac: str
    dst_mac: str
    src: str
    dst: str
    proto: str
    sport: int
    dport: int


class TcpAnswer(NamedTuple):
    src: str
    sport: int
    dport: int
    flags: int
    window: int
    ttl: int
    dont_fragment: bool
    options: List[str]


class Refusal(NamedTuple):
    """An ICMP "unreachable" that quotes a packet of ours: dst, proto, sport and dport are its."""
    dst: str
    proto: int
    sport: int
    dport: int
    type: int
    code: int


def mac(raw: bytes) -> str:
    return raw.hex(":")


def raw_mac(text: str) -> bytes:
    return bytes.fromhex(text.replace(":", "").replace("-", ""))


def checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


# ── Reading ───────────────────────────────────────────────────────────────────

def _carries(frame: bytes) -> Tuple[int, int]:
    """(kind, where its data begins), past the VLAN tags. (0, 0) when the frame is too short."""
    at = 12
    while len(frame) >= at + 2:
        kind = frame[at] << 8 | frame[at + 1]
        if kind not in _VLAN_TAGS or at > 16:
            return kind, at + 2
        at += 4
    return 0, 0


def arp(frame: bytes) -> Optional[list]:
    """[kind (1 asks, 2 answers), sender MAC, sender address, asked address, MAC that sent the frame]"""
    kind, at = _carries(frame)
    if kind != ARP or len(frame) < at + 28:
        return None
    _hardware, protocol, mac_length, address_length, op = struct.unpack_from("!HHBBH", frame, at)
    if (protocol, mac_length, address_length) != (IPV4, 6, 4):
        return None
    return [op, mac(frame[at + 8:at + 14]), socket.inet_ntoa(frame[at + 14:at + 18]),
            socket.inet_ntoa(frame[at + 24:at + 28]), mac(frame[6:12])]


def _datagram(frame: bytes) -> Optional[Tuple[int, int, int, bytes]]:
    """(where the IPv4 header begins, sending port, receiving port, data) of a UDP datagram."""
    kind, ip = _carries(frame)
    if kind != IPV4 or len(frame) < ip + 20 or frame[ip + 9] != UDP:
        return None
    at = ip + (frame[ip] & 15) * 4
    if (frame[ip + 6] << 8 | frame[ip + 7]) & 0x1FFF or len(frame) < at + 8:
        return None      # a later fragment, or cut off
    sport, dport = struct.unpack_from("!HH", frame, at)
    return ip, sport, dport, frame[at + 8:]


def dns(frame: bytes) -> Optional[list]:
    """[sender, its MAC, receiver, True for an answer, the name that was asked for]"""
    found = _datagram(frame)
    if found is None or 53 not in found[1:3] or len(found[3]) < 12:
        return None
    ip, data = found[0], found[3]
    labels: List[str] = []
    at = 12
    # A name in a question is spelled out. A pointer there (0xC0) is odd, so it ends the name.
    while (data[4] or data[5]) and at < len(data) and 0 < data[at] < 64 and len(labels) < 128:
        labels.append(data[at + 1:at + 1 + data[at]].decode("utf-8", "replace"))
        at += 1 + data[at]
    return [socket.inet_ntoa(frame[ip + 12:ip + 16]), mac(frame[6:12]), socket.inet_ntoa(frame[ip + 16:ip + 20]),
            bool(data[2] & 0x80), ".".join(labels)[:253]]


def dhcp(frame: bytes) -> Optional[list]:
    """[sender MAC, sender address, message (2 is an offer), offered address, {option: its bytes in hex}]"""
    found = _datagram(frame)
    if found is None or not {67, 68} & set(found[1:3]):
        return None
    ip, data = found[0], found[3]
    if len(data) < 240 or data[236:240] != _DHCP_COOKIE:
        return None
    options: Dict[str, str] = {}
    at = 240
    while at + 1 < len(data) and data[at] != 255:
        if data[at] == 0:
            at += 1
            continue
        length = data[at + 1]
        value = data[at + 2:at + 2 + length]
        if len(value) < length:
            break
        options.setdefault(str(data[at]), value.hex())
        at += 2 + length
    message = int(options.get("53") or "0", 16)
    return [mac(frame[6:12]), socket.inet_ntoa(frame[ip + 12:ip + 16]), message,
            socket.inet_ntoa(data[16:20]), options]


def bridge(frame: bytes) -> Optional[list]:
    """[sender MAC, all that follows the Ethernet header in hex]: STP and LLDP are read by their own modules."""
    return [mac(frame[6:12]), frame[14:1514].hex()] if len(frame) >= 14 else None


def flow(frame: bytes) -> Optional[Tuple[Flow, int]]:
    """(who talks to whom, 1 when this packet opens a TCP connection)"""
    kind, at = _carries(frame)
    if kind == IPV4 and len(frame) >= at + 20:
        proto = frame[at + 9]
        src, dst = socket.inet_ntoa(frame[at + 12:at + 16]), socket.inet_ntoa(frame[at + 16:at + 20])
        ports = 0 if (frame[at + 6] << 8 | frame[at + 7]) & 0x1FFF else at + (frame[at] & 15) * 4
    elif kind == IPV6 and len(frame) >= at + 40:
        proto, ports = frame[at + 6], at + 40
        src = socket.inet_ntop(socket.AF_INET6, frame[at + 8:at + 24])
        dst = socket.inet_ntop(socket.AF_INET6, frame[at + 24:at + 40])
        for _ in range(4):
            if proto not in _IPV6_HEADERS_BEFORE_THE_DATA or len(frame) < ports + 8:
                break
            proto, ports = frame[ports], ports + 8 + frame[ports + 1] * 8
    else:
        return None
    name, sport, dport, opens = "other", 0, 0, 0
    if ports and proto in (TCP, UDP) and len(frame) >= ports + (14 if proto == TCP else 4):
        name = "tcp" if proto == TCP else "udp"
        sport, dport = struct.unpack_from("!HH", frame, ports)
        opens = int(proto == TCP and frame[ports + 13] & (SYN | ACK) == SYN)
    return Flow(mac(frame[6:12]), mac(frame[:6]), src, dst, name, sport, dport), opens


def tcp_answer(packet: bytes) -> Optional[TcpAnswer]:
    """What came back for a SYN. The packet begins with its IPv4 header."""
    if len(packet) < 20 or packet[0] >> 4 != 4 or packet[9] != TCP:
        return None
    at = (packet[0] & 15) * 4
    if (packet[6] << 8 | packet[7]) & 0x1FFF or len(packet) < at + 20:
        return None
    sport, dport, _seq, _ack, offset, flags, window = struct.unpack_from("!HHIIBBH", packet, at)
    return TcpAnswer(socket.inet_ntoa(packet[12:16]), sport, dport, flags, window, packet[8],
                     bool(packet[6] & 0x40), _option_names(packet[at + 20:at + (offset >> 4) * 4]))


def udp_answer(packet: bytes) -> Optional[Tuple[str, int, int]]:
    """(sender, its port, our port) of a UDP datagram. The packet begins with its IPv4 header."""
    if len(packet) < 20 or packet[0] >> 4 != 4 or packet[9] != UDP:
        return None
    at = (packet[0] & 15) * 4
    if (packet[6] << 8 | packet[7]) & 0x1FFF or len(packet) < at + 8:
        return None
    sport, dport = struct.unpack_from("!HH", packet, at)
    return socket.inet_ntoa(packet[12:16]), sport, dport


def _option_names(options: bytes) -> List[str]:
    names: List[str] = []
    at = 0
    while at < len(options):
        kind = options[at]
        if kind == 0:
            names.append("EOL")
            break
        if kind == 1:
            names.append("NOP")
            at += 1
            continue
        if at + 1 >= len(options) or options[at + 1] < 2:
            break
        names.append(_OPTION_NAMES.get(kind, str(kind)))
        at += options[at + 1]
    return names


def refusal(packet: bytes) -> Optional[Refusal]:
    """The ICMP message that says a probe was turned away. The packet begins with its IPv4 header. "Host
    unreachable" from this PC to itself is none: Linux sends it when nobody answers to the address."""
    if len(packet) < 20 or packet[0] >> 4 != 4 or packet[9] != ICMP:
        return None
    at = (packet[0] & 15) * 4
    quoted = packet[at + 8:]
    if len(quoted) < 24 or packet[at] != 3 or quoted[0] >> 4 != 4 or quoted[9] not in (TCP, UDP):
        return None
    if packet[at + 1] == 1 and packet[12:16] == quoted[12:16]:
        return None
    ports = (quoted[0] & 15) * 4
    if len(quoted) < ports + 4:
        return None
    sport, dport = struct.unpack_from("!HH", quoted, ports)
    return Refusal(socket.inet_ntoa(quoted[16:20]), quoted[9], sport, dport, packet[at], packet[at + 1])


def echo_answer(packet: bytes, hops: int = -1) -> Optional[Tuple[int, int, int]]:
    """(id, number, TTL) of the answer to a ping. The packet begins with its IPv4 header; with `hops` it is what IPv6
    carried, because the kernel keeps that header back and tells its hop limit."""
    at, answer, ttl = 0, 129, hops
    if hops < 0:
        if len(packet) < 20 or packet[0] >> 4 != 4 or packet[9] != ICMP:
            return None
        at, answer, ttl = (packet[0] & 15) * 4, 0, packet[8]
    if len(packet) < at + 8 or packet[at] != answer:
        return None
    ident, number = struct.unpack_from("!HH", packet, at + 4)
    return ident, number, ttl


# ── Building ──────────────────────────────────────────────────────────────────

def ethernet(dst: str, src: str, kind: int, data: bytes) -> bytes:
    """A frame, filled up to the 60 bytes that Ethernet asks for."""
    return (raw_mac(dst) + raw_mac(src) + struct.pack("!H", kind) + data).ljust(60, b"\0")


def ipv4(src: str, dst: str, proto: int, data: bytes) -> bytes:
    head = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(data), 1, 0, 64, proto, 0,
                       socket.inet_aton(src), socket.inet_aton(dst))
    return head[:10] + struct.pack("!H", checksum(head)) + head[12:] + data


def _summed(src: str, dst: str, proto: int, data: bytes, at: int) -> bytes:
    """data with its TCP or UDP checksum, which also covers the two addresses, written at `at`."""
    pseudo = socket.inet_aton(src) + socket.inet_aton(dst) + struct.pack("!BBH", 0, proto, len(data))
    value = checksum(pseudo + data)
    if proto == UDP and value == 0:
        value = 0xFFFF       # 0 would say "no checksum"
    return data[:at] + struct.pack("!H", value) + data[at + 2:]


def tcp_syn(src: str, dst: str, sport: int, dport: int, seq: int, os_probe: bool = False) -> bytes:
    """A TCP segment that asks for a connection. With os_probe it carries the options whose order in the
    answer tells one system from another."""
    options = _OS_PROBE_OPTIONS if os_probe else b""
    segment = struct.pack("!HHIIBBHHH", sport, dport, seq, 0, (5 + len(options) // 4) << 4, SYN, 8192, 0, 0) + options
    return _summed(src, dst, TCP, segment, 16)


def udp(src: str, dst: str, sport: int, dport: int, data: bytes = b"") -> bytes:
    return _summed(src, dst, UDP, struct.pack("!HHHH", sport, dport, 8 + len(data), 0) + data, 6)


def echo(by_ipv6: bool, ident: int, number: int, data: bytes) -> bytes:
    """A ping. By IPv6 the kernel fills in the checksum."""
    raw = struct.pack("!BBHHH", 128 if by_ipv6 else 8, 0, 0, ident, number) + data
    return raw if by_ipv6 else raw[:2] + struct.pack("!H", checksum(raw)) + raw[4:]


def arp_request(my_mac: str, my_address: str, asked: str) -> bytes:
    """"Who has this address?", to everybody."""
    question = (struct.pack("!HHBBH", 1, IPV4, 6, 4, 1) + raw_mac(my_mac) + socket.inet_aton(my_address)
                + bytes(6) + socket.inet_aton(asked))
    return ethernet(EVERYBODY, my_mac, ARP, question)


def dhcp_discover(client_mac: str, number: int, sender_mac: str = "") -> bytes:
    """"Who hands out addresses?", for a device that does not exist, so that no lease of a real one changes.

    A Wi-Fi access point drops a frame whose sender it does not know, so there the frame comes from
    sender_mac, this PC, and only the question inside is for the other device."""
    boot = (struct.pack("!BBBBIHH", 1, 1, 6, 0, number, 0, 0x8000) + bytes(16) + raw_mac(client_mac) + bytes(10 + 192)
            + _DHCP_COOKIE + bytes([53, 1, 1, 55, 5, 1, 3, 6, 28, 51, 255]))
    packet = ipv4("0.0.0.0", "255.255.255.255", UDP, udp("0.0.0.0", "255.255.255.255", 68, 67, boot))
    return ethernet(EVERYBODY, sender_mac or client_mac, IPV4, packet)
