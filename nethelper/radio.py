"""
Wi-Fi frames as an adapter in monitor mode hears them: who sends what kind of frame, and the network's name.

Windows and macOS only, inside the app. On Linux an adapter is switched to monitor mode by a right that
the helper gives up (cap_net_admin), so there is no such question for it.
"""
from __future__ import annotations

import struct
from typing import List, Optional

_MANAGEMENT, _CONTROL, _DATA = 0, 1, 2
_NAMES = {(0, 0): "Association Req", (0, 1): "Association Resp", (0, 4): "Probe Request", (0, 5): "Probe Response",
          (0, 8): "Beacon", (0, 11): "Auth", (0, 12): "Deauth"}
#: Management frames that carry the network's name: how many bytes come before the list it is in.
_BEFORE_THE_LIST = {0: 4, 2: 10, 4: 0, 5: 12, 8: 12}
_CONTROL_WITHOUT_SENDER = (0, 1, 2, 3, 7, 12, 13)      # 12 is "clear to send", 13 "received"; the others are rare
_BOTH_WAYS, _PROTECTED = 0x03, 0x40             # of the second byte
_KEY_EXCHANGE = bytes.fromhex("aaaa03000000888e")


def _mac(raw: bytes) -> str:
    return raw.hex(":") if len(raw) == 6 else "—"


def _network_name(listed: bytes) -> str:
    """The first entry with the number 0. A hidden network sends it empty, or full of zeros."""
    at = 0
    while at + 2 <= len(listed):
        number, length = listed[at], listed[at + 1]
        if number == 0:
            return listed[at + 2:at + 2 + min(length, 32)].decode("utf-8", "replace").strip("\0")
        at += 2 + length
    return ""


def read(frame: bytes) -> Optional[List[str]]:
    """[kind of frame, sender, receiver, network's name], or None for something else. "—" where a frame has
    no sender. The frame begins with a radiotap header, as from Npcap and libpcap."""
    if len(frame) < 8 or frame[0] != 0:
        return None
    air = frame[struct.unpack_from("<H", frame, 2)[0]:]
    if len(air) < 10 or air[0] & 3:
        return None
    kind, subtype, flags = air[0] >> 2 & 3, air[0] >> 4, air[1]
    named = _NAMES.get((kind, subtype), f"Type {kind}/{subtype}")
    sender = "—" if kind == _CONTROL and subtype in _CONTROL_WITHOUT_SENDER else _mac(air[10:16])
    name = ""
    if kind == _MANAGEMENT and subtype in _BEFORE_THE_LIST:
        name = _network_name(air[24 + _BEFORE_THE_LIST[subtype]:])
    elif kind == _DATA and not flags & _PROTECTED:
        # A fourth address between two access points, and two more bytes with priorities (QoS)
        at = 24 + (6 if flags & _BOTH_WAYS == _BOTH_WAYS else 0) + (2 if subtype & 8 else 0)
        if air[at:at + 8] == _KEY_EXCHANGE:
            named = "EAPOL"
    return [named, sender, _mac(air[4:10]), name]
