"""What the two ways to a network adapter have in common: link_linux.py and link_pcap.py."""
from __future__ import annotations

import ipaddress
import socket
from typing import List, NamedTuple, Protocol, Tuple

#: What can be listened for, in the words of pcap-filter(7). "frames" is everything there is.
FILTERS = {
    "arp": "arp",
    "stp": "ether dst 01:80:c2:00:00:00",
    "lldp": "ether proto 0x88cc",
    "dns": "udp port 53",
    "dhcp": "udp port 68",
    "flows": "ip or ip6",
    "frames": "",
}
#: For these only the first bytes of a frame are read, and its length.
COUNTED = ("flows", "frames")
FIRST_BYTES = 192


class CaptureError(Exception):
    """The adapter could not be opened. code: "no_permission", "no_driver" (Npcap or libpcap is missing)
    or "network" (no adapter, or it does not let anybody listen). detail is for the log."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


class Adapter(NamedTuple):
    name: str                # by which the system opens it
    mac: str
    address: str = ""        # its IPv4 address
    prefix: int = 0
    default: bool = False    # the way to the internet

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.address}/{self.prefix}", strict=False)


class FrameLink(Protocol):
    def read(self, wait_s: float) -> List[Tuple[bytes, int]]:
        """Frames and their length on the wire. Empty when none came within wait_s."""

    def send(self, frame: bytes) -> None:
        """Send one whole frame, as it is."""

    def lost(self) -> int:
        """How many frames came in too fast to be read, since the last call."""

    def close(self) -> None:
        """Let go of the adapter."""


class ProbeLink(Protocol):
    """Sends IPv4 packets and reads what comes back to our own port, or as a refusal (ICMP)."""

    def send(self, dst: str, proto: int, data: bytes) -> None:
        """Send data to dst as the content of an IPv4 packet of that protocol."""

    def read(self, wait_s: float) -> List[bytes]:
        """Packets that came back. Empty when none came within wait_s."""

    def close(self) -> None:
        """Let go of what it listens with."""


class EchoLink(Protocol):
    """Pings to one address, and (number, milliseconds, TTL) of the answers."""

    def send(self, number: int, data: bytes) -> None:
        """Send the ping of that number."""

    def read(self, wait_s: float) -> List[Tuple[int, float, int]]:
        """Answers. Empty when none came within wait_s."""

    def close(self) -> None:
        """Let go of what it listens with."""


def choose(found: List[Adapter], name: str = "") -> Adapter:
    """The adapter of that name, or the best one: the way to the internet, else one that has an address."""
    if name:
        match = [a for a in found if a.name == name]
    else:
        match = sorted((a for a in found if a.address), key=lambda a: not a.default)
    if not match:
        raise CaptureError("network", f"no such adapter: {name}" if name else "no Ethernet or Wi-Fi adapter with an address")
    return match[0]


def my_address(towards: str) -> str:
    """The address this PC uses to reach another one. Sends nothing."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((towards, 9))
            return str(s.getsockname()[0])
    except OSError as exc:
        raise CaptureError("network", f"no way to {towards}: {exc}") from exc
