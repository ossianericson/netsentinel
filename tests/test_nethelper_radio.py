"""nethelper/radio.py: Wi-Fi management frames, read from bytes. scapy builds them and says what is right."""
from __future__ import annotations

import random

import pytest

from nethelper import radio

pytest.importorskip("scapy.all")
from scapy.all import LLC, SNAP, Raw  # noqa: E402
from scapy.layers.dot11 import (  # noqa: E402
    Dot11, Dot11AssoReq, Dot11AssoResp, Dot11Auth, Dot11Beacon, Dot11Deauth, Dot11Elt, Dot11ProbeReq,
    Dot11ProbeResp, Dot11QoS, RadioTap)
from scapy.layers.eap import EAPOL  # noqa: E402

AP, PHONE, ALL = "a4:91:b1:00:00:01", "02:00:00:00:00:77", "ff:ff:ff:ff:ff:ff"


def _air(*layers, tap=None):
    p = tap or RadioTap()
    for layer in layers:
        p = p / layer
    return bytes(p)


def _management(subtype, *body, src=AP, dst=ALL):
    return _air(Dot11(type=0, subtype=subtype, addr1=dst, addr2=src, addr3=AP), *body)


@pytest.mark.parametrize("subtype, body, kind, name", [
    (8, [Dot11Beacon(), Dot11Elt(ID=0, info=b"Home"), Dot11Elt(ID=1, info=b"\x82\x84")], "Beacon", "Home"),
    (8, [Dot11Beacon(), Dot11Elt(ID=0, info=b"")], "Beacon", ""),                      # a hidden network
    (8, [Dot11Beacon(), Dot11Elt(ID=0, info=b"\x00" * 8)], "Beacon", ""),               # hidden in the other way
    (8, [Dot11Beacon(), Dot11Elt(ID=1, info=b"\x82"), Dot11Elt(ID=0, info="Sovrum Ö".encode())], "Beacon", "Sovrum Ö"),
    (4, [Dot11ProbeReq(), Dot11Elt(ID=0, info=b"Work")], "Probe Request", "Work"),
    (5, [Dot11ProbeResp(), Dot11Elt(ID=0, info=b"Home")], "Probe Response", "Home"),
    (11, [Dot11Auth()], "Auth", ""),
    (0, [Dot11AssoReq(), Dot11Elt(ID=0, info=b"Home")], "Association Req", "Home"),
    (1, [Dot11AssoResp()], "Association Resp", ""),
    (12, [Dot11Deauth()], "Deauth", ""),
])
def test_management_frames(subtype, body, kind, name):
    assert radio.read(_management(subtype, *body)) == [kind, AP, ALL, name]


@pytest.mark.parametrize("header", [
    [Dot11(type=2, subtype=0, FCfield=1, addr1=AP, addr2=PHONE, addr3=AP)],
    [Dot11(type=2, subtype=8, FCfield=2, addr1=PHONE, addr2=AP, addr3=AP), Dot11QoS()],
    [Dot11(type=2, subtype=0, FCfield=3, addr1=AP, addr2=PHONE, addr3=AP, addr4=PHONE)],
])
def test_the_key_exchange_of_a_phone_that_joins(header):
    frame = _air(*header, LLC(dsap=0xAA, ssap=0xAA, ctrl=3), SNAP(code=0x888E), EAPOL(version=2, type=3))
    assert radio.read(frame)[0] == "EAPOL"


def test_encrypted_data_is_never_taken_for_a_key_exchange():
    inside = bytes(LLC(dsap=0xAA, ssap=0xAA, ctrl=3) / SNAP(code=0x888E) / EAPOL())
    frame = _air(Dot11(type=2, subtype=0, FCfield=0x41, addr1=AP, addr2=PHONE, addr3=AP), Raw(inside))
    assert radio.read(frame) == ["Type 2/0", PHONE, AP, ""]


def _referee(raw):
    """What the page showed until now, from scapy's own layers."""
    d = RadioTap(raw).getlayer(Dot11)
    names = {(0, 8): "Beacon", (0, 4): "Probe Request", (0, 5): "Probe Response", (0, 11): "Auth", (0, 0): "Association Req",
             (0, 1): "Association Resp", (0, 12): "Deauth"}
    return [names.get((d.type, d.subtype), f"Type {d.type}/{d.subtype}"), d.addr2 or "—", d.addr1 or "—"]


@pytest.mark.parametrize("kind", range(3))
@pytest.mark.parametrize("subtype", range(16))
def test_every_other_kind_is_named_by_its_numbers(kind, subtype):
    """An acknowledgement has no sender."""
    raw = _air(Dot11(type=kind, subtype=subtype, addr1=AP, addr2=PHONE, addr3=AP), Raw(b"\x00" * 40))
    assert radio.read(raw)[:3] == _referee(raw)


def test_a_header_with_more_in_it_is_skipped_as_a_whole():
    tap = RadioTap(present="Rate+Channel+dBm_AntSignal", Rate=6, ChannelFrequency=2412, ChannelFlags="2GHz+OFDM", dBm_AntSignal=-42)
    frame = _air(Dot11(type=0, subtype=8, addr1=ALL, addr2=AP, addr3=AP), Dot11Beacon(), Dot11Elt(ID=0, info=b"Home"), tap=tap)
    assert radio.read(frame) == ["Beacon", AP, ALL, "Home"]


def test_no_bytes_can_break_the_reader():
    rng = random.Random(20261228)
    seeds = [_management(8, Dot11Beacon(), Dot11Elt(ID=0, info=b"Home")), _management(4, Dot11ProbeReq(), Dot11Elt(ID=0, info=b"x")),
             _air(Dot11(type=2, subtype=8, addr1=AP, addr2=PHONE, addr3=AP), Dot11QoS(), LLC(), SNAP(), EAPOL())]
    for n in range(20_000):
        raw = bytearray(rng.choice(seeds))
        for _ in range(rng.randrange(4)):
            raw[rng.randrange(len(raw))] = rng.randrange(256)
        raw = raw[:rng.randrange(len(raw) + 1)]
        said = radio.read(bytes(raw))
        assert said is None or (len(said) == 4 and all(isinstance(part, str) for part in said) and len(said[3]) <= 32), raw.hex()
