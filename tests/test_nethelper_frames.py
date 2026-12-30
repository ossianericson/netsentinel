"""nethelper/frames.py against scapy, which wrote these bytes for years and stays the referee here.

Every frame is built or taken apart by both, and both have to say the same.
"""
from __future__ import annotations

import random

import pytest

from nethelper import frames as f

scapy = pytest.importorskip("scapy.all")

ME, YOU, ROUTER = "02:00:00:00:00:10", "02:00:00:00:00:20", "a0:b1:c2:d3:e4:10"


def _raw(packet) -> bytes:
    """scapy looks for an address that nobody named on this PC and in its network, and fails where it finds none."""
    if packet.haslayer(scapy.Ether):
        for side, address in (("src", ME), ("dst", YOU)):
            if side not in packet[scapy.Ether].fields:
                setattr(packet[scapy.Ether], side, address)
    if packet.haslayer(scapy.ARP) and "hwsrc" not in packet[scapy.ARP].fields:
        packet[scapy.ARP].hwsrc, packet[scapy.ARP].psrc = ME, "192.168.1.5"
    return bytes(packet)


# ── Taking frames apart ───────────────────────────────────────────────────────

@pytest.mark.parametrize("op, sender, asked", [(1, "192.168.1.5", "192.168.1.1"), (2, "192.168.1.5", "192.168.1.9"),
                                               (1, "192.168.1.5", "192.168.1.5")])
@pytest.mark.parametrize("tagged", [False, True])
def test_arp(op, sender, asked, tagged):
    ether = scapy.Ether(src=ME, dst="ff:ff:ff:ff:ff:ff")
    arp = scapy.ARP(op=op, hwsrc=YOU, psrc=sender, pdst=asked)
    raw = _raw(ether / scapy.Dot1Q(vlan=7) / arp if tagged else ether / arp)
    assert f.arp(raw) == [op, YOU, sender, asked, ME]
    assert f.arp(raw[:-1]) is None, "cut off"


def test_what_is_no_arp_for_ipv4_is_nothing():
    assert f.arp(_raw(scapy.Ether() / scapy.IP() / scapy.TCP())) is None
    odd = bytearray(_raw(scapy.Ether() / scapy.ARP()))
    odd[18] = 8                                  # addresses of eight bytes
    assert f.arp(bytes(odd)) is None


@pytest.mark.parametrize("reply", [False, True])
@pytest.mark.parametrize("name", ["example.com", "a.b.c.d.e.example.org", "xn--rksmrgs-5wao1o.se"])
def test_dns(reply, name):
    dns = scapy.DNS(qr=int(reply), qd=scapy.DNSQR(qname=name), an=scapy.DNSRR(rrname=name, rdata="1.2.3.4") if reply else None)
    ports = {"sport": 53, "dport": 40000} if reply else {"sport": 40000, "dport": 53}
    raw = _raw(scapy.Ether(src=ME, dst=YOU) / scapy.IP(src="10.0.0.2", dst="10.0.0.1") / scapy.UDP(**ports) / dns)
    assert f.dns(raw) == ["10.0.0.2", ME, "10.0.0.1", reply, name]


def test_dns_without_a_question_and_with_odd_bytes():
    head = scapy.Ether(src=ME, dst=YOU) / scapy.IP(src="10.0.0.2", dst="10.0.0.1") / scapy.UDP(sport=53, dport=4000)
    assert f.dns(_raw(head / scapy.DNS(qr=1, qdcount=0, qd=None)))[3:] == [True, ""]
    broken = b"\x00\x01\x01\x00\x00\x01" + bytes(6) + b"\x03\xff\xfe\xfd\xc0\x0c" + b"\x3f" + b"x" * 10
    assert f.dns(_raw(head / scapy.Raw(broken)))[4] == "\ufffd\ufffd\ufffd", "a pointer in a question ends it"
    long = b"\x00\x01\x01\x00\x00\x01" + bytes(6) + (b"\x3f" + b"y" * 63) * 20 + b"\x00"
    assert len(f.dns(_raw(head / scapy.Raw(long)))[4]) <= 253


def test_dhcp():
    options = [("message-type", "offer"), ("server_id", "192.168.1.1"), ("router", "192.168.1.1", "192.168.1.2"),
               ("name_server", "192.168.1.2", "9.9.9.9"), ("lease_time", 3600), ("hostname", b"box"), "end"]
    raw = _raw(scapy.Ether(src=ROUTER, dst="ff:ff:ff:ff:ff:ff") / scapy.IP(src="192.168.1.254", dst="255.255.255.255")
               / scapy.UDP(sport=67, dport=68) / scapy.BOOTP(op=2, yiaddr="192.168.1.77") / scapy.DHCP(options=options))
    assert f.dhcp(raw) == [ROUTER, "192.168.1.254", 2, "192.168.1.77", {
        "53": "02", "54": "c0a80101", "3": "c0a80101c0a80102", "6": "c0a8010209090909", "51": "00000e10", "12": "626f78"}]


def test_dhcp_cut_off_in_an_option_keeps_what_was_whole():
    raw = _raw(scapy.Ether(src=ME) / scapy.IP(src="0.0.0.0", dst="255.255.255.255") / scapy.UDP(sport=68, dport=67)
               / scapy.BOOTP() / scapy.DHCP(options=[("message-type", "request"), ("hostname", b"abcdef")]))
    cut = raw[:raw.index(b"abcdef") + 3]
    assert f.dhcp(cut)[2] == 3 and "12" not in f.dhcp(cut)[4]
    assert f.dhcp(_raw(scapy.Ether() / scapy.IP() / scapy.UDP(sport=67, dport=68) / scapy.Raw(b"x" * 300))) is None


def _flow(packet):
    return f.flow(_raw(packet))


@pytest.mark.parametrize("flags, opens", [("S", 1), ("SA", 0), ("A", 0), ("SEC", 1), ("R", 0)])
def test_a_tcp_connection_and_who_opens_it(flags, opens):
    packet = scapy.Ether(src=ME, dst=YOU) / scapy.IP(src="10.0.0.2", dst="1.1.1.1") / scapy.TCP(sport=5000, dport=443, flags=flags)
    assert _flow(packet) == ((ME, YOU, "10.0.0.2", "1.1.1.1", "tcp", 5000, 443), opens)


def test_other_flows():
    ether = scapy.Ether(src=ME, dst=YOU)
    v4, v6 = scapy.IP(src="10.0.0.2", dst="1.1.1.1"), scapy.IPv6(src="2001:db8::1", dst="fe80::2")
    assert _flow(ether / v4 / scapy.UDP(sport=1, dport=2)) == ((ME, YOU, "10.0.0.2", "1.1.1.1", "udp", 1, 2), 0)
    assert _flow(ether / v4 / scapy.ICMP()) == ((ME, YOU, "10.0.0.2", "1.1.1.1", "other", 0, 0), 0)
    assert _flow(ether / v6 / scapy.TCP(sport=3, dport=4)) == ((ME, YOU, "2001:db8::1", "fe80::2", "tcp", 3, 4), 1)
    behind = v6 / scapy.IPv6ExtHdrHopByHop() / scapy.IPv6ExtHdrDestOpt() / scapy.UDP(sport=5, dport=6)
    assert _flow(ether / behind) == ((ME, YOU, "2001:db8::1", "fe80::2", "udp", 5, 6), 0)
    later = scapy.IP(src="10.0.0.2", dst="1.1.1.1", frag=100, proto=6) / scapy.Raw(b"\x13\x88\x01\xbb" + bytes(20))
    assert _flow(ether / later)[0][4:] == ("other", 0, 0), "a later fragment has no ports"
    assert _flow(ether / scapy.ARP()) is None


def test_a_bridge_frame_keeps_its_bytes():
    frame = _raw(scapy.Dot3(dst="01:80:c2:00:00:00", src=ME) / scapy.LLC(dsap=0x42, ssap=0x42, ctrl=3) / scapy.STP(rootmac=ROUTER))
    src, payload = f.bridge(frame)
    assert src == ME and bytes.fromhex(payload) == frame[14:]


# ── Answers to a probe ────────────────────────────────────────────────────────

def test_the_answer_to_a_syn():
    options = [("MSS", 1460), ("SAckOK", b""), ("Timestamp", (1, 2)), ("NOP", None), ("WScale", 7)]
    ip = scapy.IP(src="10.0.0.9", dst="10.0.0.2", ttl=63, flags="DF")
    raw = _raw(ip / scapy.TCP(sport=443, dport=50001, flags="SA", window=65160, options=options))
    assert f.tcp_answer(raw) == ("10.0.0.9", 443, 50001, 0x12, 65160, 63, True,
                                 ["MSS", "SAckOK", "Timestamp", "NOP", "WScale"])
    assert [o[0] for o in scapy.IP(raw)[scapy.TCP].options] == f.tcp_answer(raw)[7]
    assert f.tcp_answer(raw[:30]) is None and f.tcp_answer(_raw(ip / scapy.UDP())) is None


def test_the_answer_to_a_datagram():
    raw = _raw(scapy.IP(src="10.0.0.9", dst="10.0.0.2") / scapy.UDP(sport=161, dport=50001) / b"hi")
    assert f.udp_answer(raw) == ("10.0.0.9", 161, 50001)
    assert f.udp_answer(raw[:27]) is None and f.udp_answer(_raw(scapy.IP() / scapy.TCP())) is None


@pytest.mark.parametrize("probe, proto", [(scapy.TCP(sport=50001, dport=80), 6), (scapy.UDP(sport=50001, dport=161), 17)])
@pytest.mark.parametrize("code", [3, 13])
def test_a_router_that_refuses_a_probe(probe, proto, code):
    sent = scapy.IP(src="10.0.0.2", dst="10.0.0.9") / probe
    raw = _raw(scapy.IP(src="10.0.0.1", dst="10.0.0.2") / scapy.ICMP(type=3, code=code) / scapy.Raw(_raw(sent)[:28]))
    assert f.refusal(raw) == ("10.0.0.9", proto, 50001, probe.dport, 3, code)
    assert f.refusal(raw[:40]) is None
    assert f.refusal(_raw(scapy.IP() / scapy.ICMP(type=0))) is None, "an answer to a ping is no refusal"
    own = _raw(scapy.IP(src="10.0.0.2", dst="10.0.0.2") / scapy.ICMP(type=3, code=1) / scapy.IP(raw[28:]))
    assert f.refusal(own) is None, "this PC tells itself that nobody is there"


# ── Building frames ───────────────────────────────────────────────────────────

def test_the_question_who_has_this_address():
    theirs = _raw(scapy.Ether(dst="ff:ff:ff:ff:ff:ff", src=ME) / scapy.ARP(hwsrc=ME, psrc="10.0.0.2", pdst="10.0.0.9"))
    mine = f.arp_request(ME, "10.0.0.2", "10.0.0.9")
    assert mine[:42] == theirs[:42] and mine[42:] == bytes(18) and len(mine) == 60


@pytest.mark.parametrize("os_probe", [False, True])
def test_a_syn_like_the_one_that_scapy_sent(os_probe):
    options = [("MSS", 1460), ("SAckOK", b""), ("Timestamp", (0, 0)), ("NOP", None), ("WScale", 8)] if os_probe else []
    theirs = scapy.IP(src="10.0.0.2", dst="10.0.0.9") / scapy.TCP(sport=50001, dport=443, seq=77, flags="S", options=options)
    segment = f.tcp_syn("10.0.0.2", "10.0.0.9", 50001, 443, 77, os_probe)
    assert f.ipv4("10.0.0.2", "10.0.0.9", f.TCP, segment) == _raw(theirs)


@pytest.mark.parametrize("data", [b"", b"abc"])
def test_a_datagram_like_the_one_that_scapy_sent(data):
    theirs = scapy.IP(src="10.0.0.2", dst="10.0.0.9") / scapy.UDP(sport=50001, dport=161) / data
    assert f.ipv4("10.0.0.2", "10.0.0.9", f.UDP, f.udp("10.0.0.2", "10.0.0.9", 50001, 161, data)) == _raw(theirs)


def test_the_dhcp_question_is_the_one_we_always_sent():
    probe = "de:ad:be:ef:ca:fe"
    theirs = _raw(
        scapy.Ether(dst="ff:ff:ff:ff:ff:ff", src=probe) / scapy.IP(src="0.0.0.0", dst="255.255.255.255")
        / scapy.UDP(sport=68, dport=67) / scapy.BOOTP(chaddr=bytes.fromhex("deadbeefcafe"), xid=0xDEADBEEF, flags=0x8000)
        / scapy.DHCP(options=[("message-type", "discover"), ("param_req_list", [1, 3, 6, 28, 51]), "end"]))
    assert f.dhcp_discover(probe, 0xDEADBEEF) == theirs


def test_an_echo_and_its_answer():
    data = bytes(range(56))
    asked = scapy.ICMP(type=8, id=0x1234, seq=7) / scapy.Raw(data)
    assert f.echo(False, 0x1234, 7, data) == bytes(asked)
    answer = scapy.IP(src="10.0.0.1", dst="10.0.0.2", ttl=57) / scapy.ICMP(type=0, id=0x1234, seq=7) / scapy.Raw(data)
    assert f.echo_answer(bytes(answer)) == (0x1234, 7, 57)
    assert f.echo_answer(bytes(answer)[:27]) is None, "cut off"
    for other in (scapy.ICMP(type=8, id=1, seq=1), scapy.ICMP(type=3, code=1)):
        assert f.echo_answer(bytes(scapy.IP(src="10.0.0.1", dst="10.0.0.2") / other)) is None


def test_an_echo_and_its_answer_by_ipv6():
    """There the kernel fills in the checksum, and tells the limit of hops beside the packet."""
    from scapy.layers.inet6 import ICMPv6DestUnreach, ICMPv6EchoReply, ICMPv6EchoRequest
    assert f.echo(True, 9, 2, b"abc") == bytes(ICMPv6EchoRequest(id=9, seq=2, data=b"abc", cksum=0))
    assert f.echo_answer(bytes(ICMPv6EchoReply(id=9, seq=2, data=b"abc", cksum=0)), hops=61) == (9, 2, 61)
    assert f.echo_answer(bytes(ICMPv6DestUnreach(cksum=0)), hops=61) is None
    assert f.echo_answer(b"\x81\0\0", hops=61) is None


# ── Hostile input ─────────────────────────────────────────────────────────────

def test_no_bytes_can_break_a_reader():
    """What comes in from the network is not ours: cut frames, wrong lengths and noise are no crash."""
    rng = random.Random(20261228)
    seeds = [_raw(p) for p in (
        scapy.Ether() / scapy.ARP(), scapy.Ether() / scapy.IP() / scapy.TCP(options=[("MSS", 1)]),
        scapy.Ether() / scapy.IP() / scapy.UDP(sport=68, dport=67) / scapy.BOOTP() / scapy.DHCP(options=[("message-type", 1), "end"]),
        scapy.Ether() / scapy.IP() / scapy.UDP(dport=53) / scapy.DNS(qd=scapy.DNSQR(qname="a.b")),
        scapy.Ether() / scapy.IPv6() / scapy.IPv6ExtHdrHopByHop() / scapy.TCP(),
        scapy.IP() / scapy.ICMP(type=3) / scapy.IP() / scapy.TCP())]
    readers = (f.arp, f.dns, f.dhcp, f.flow, f.bridge, f.tcp_answer, f.udp_answer, f.refusal, f.echo_answer,
               lambda raw: f.echo_answer(raw, hops=64))
    for n in range(20_000):
        raw = bytearray(rng.choice(seeds)) if n % 4 else bytearray(rng.randbytes(rng.randrange(120)))
        for _ in range(rng.randrange(4)):
            if raw:
                raw[rng.randrange(len(raw))] = rng.randrange(256)
        raw = bytes(raw[:rng.randrange(len(raw) + 1)] if n % 3 == 0 else raw)
        for read in readers:
            read(raw)
