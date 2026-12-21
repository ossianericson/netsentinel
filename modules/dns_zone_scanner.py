"""
dns_zone_scanner.py — DNS zone mapping (item 18).

Two discovery modes:
  1. AXFR zone transfer — attempts a full zone transfer from a specified
     DNS server for a given domain.  Most external/ISP resolvers block this;
     it works on internal BIND/PowerDNS/Unbound servers that allow AXFR.
  2. mDNS service enumeration — queries _services._dns-sd._udp.local on the
     LAN to enumerate Bonjour/Avahi service types, then resolves each type
     to get concrete PTR/SRV/A records.

Returns a DnsZoneResult with:
  records    — list of DnsRecord (name, rtype, value, ttl)
  services   — list of MdnsService (service_type, instance, host, ip, port)
  verdict    — plain-English summary
  level      — "CLEAN" | "LOW" | "HIGH" | "UNKNOWN" (the AXFR server could not be reached)
  axfr_error — "" or a fixed, locale-free reason the transfer did not complete:
               "timeout" | "refused" | "unreachable" | "failed". With no records it means the
               server was never reached; with records, the zone is partial.

Not a name_resolver duplicate: this enumerates zone/service *records*
(AXFR transfer, mDNS service-type discovery) rather than resolving a
single IP's best-effort display name.
"""

from __future__ import annotations

import errno
import logging
import socket
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

_log = logging.getLogger(__name__)


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class DnsRecord:
    name:  str = ""
    rtype: str = ""    # A, AAAA, CNAME, MX, PTR, SRV, TXT, NS, SOA, …
    value: str = ""
    ttl:   int = 0


@dataclass
class MdnsService:
    service_type: str = ""
    instance:     str = ""
    host:         str = ""
    ip:           str = ""
    port:         int = 0
    txt:          str = ""


@dataclass
class DnsZoneResult:
    records:  List[DnsRecord]   = field(default_factory=list)
    services: List[MdnsService] = field(default_factory=list)
    verdict:  str               = ""
    level:    str               = "CLEAN"
    axfr_ok:  bool              = False
    axfr_error: str             = ""


# ── Minimal DNS message parser ────────────────────────────────────────────────

_QTYPE_NAMES = {
    1: "A", 2: "NS", 5: "CNAME", 6: "SOA", 12: "PTR",
    15: "MX", 16: "TXT", 28: "AAAA", 33: "SRV",
}


def _decode_name(data: bytes, offset: int) -> tuple[str, int]:
    """Decode a DNS name with pointer compression support."""
    labels: list[str] = []
    visited: set[int] = set()
    while offset < len(data):
        if offset in visited:
            break
        visited.add(offset)
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if (length & 0xC0) == 0xC0:
            if offset + 1 >= len(data):
                break
            ptr = ((length & 0x3F) << 8) | data[offset + 1]
            sub, _ = _decode_name(data, ptr)
            labels.append(sub)
            offset += 2
            break
        labels.append(data[offset + 1: offset + 1 + length].decode(errors="replace"))
        offset += 1 + length
    return ".".join(labels), offset


def _parse_rdata(rtype: int, data: bytes, offset: int, rdlen: int) -> str:
    end = offset + rdlen
    try:
        if rtype == 1:   # A
            if rdlen == 4:
                return socket.inet_ntoa(data[offset:end])
        elif rtype == 28:  # AAAA
            if rdlen == 16:
                return socket.inet_ntop(socket.AF_INET6, data[offset:end])
        elif rtype in (2, 5, 12):  # NS, CNAME, PTR
            name, _ = _decode_name(data, offset)
            return name
        elif rtype == 15:  # MX
            pref = struct.unpack_from(">H", data, offset)[0]
            name, _ = _decode_name(data, offset + 2)
            return f"{pref} {name}"
        elif rtype == 16:  # TXT
            txts = []
            pos = offset
            while pos < end:
                slen = data[pos]; pos += 1
                txts.append(data[pos:pos + slen].decode(errors="replace"))
                pos += slen
            return " | ".join(txts)
        elif rtype == 33:  # SRV
            priority, weight, port = struct.unpack_from(">HHH", data, offset)
            target, _ = _decode_name(data, offset + 6)
            return f"{priority} {weight} {port} {target}"
        elif rtype == 6:   # SOA
            mname, pos2 = _decode_name(data, offset)
            rname, _    = _decode_name(data, pos2)
            return f"{mname} {rname}"
    except Exception:
        _log.debug("DNS rdata of type %s could not be decoded; keeping the raw bytes", rtype, exc_info=True)  # non-fatal
    return data[offset:end].hex()


def _parse_dns_response(data: bytes) -> List[DnsRecord]:
    """Parse all Answer/Authority/Additional RRs from a raw DNS message."""
    records: List[DnsRecord] = []
    if len(data) < 12:
        return records
    try:
        _, flags, qdcount, ancount, nscount, arcount = struct.unpack_from(">HHHHHH", data, 0)
        offset = 12
        # Skip questions
        for _ in range(qdcount):
            _, offset = _decode_name(data, offset)
            offset += 4   # QTYPE + QCLASS
        # Parse RR sections
        for _ in range(ancount + nscount + arcount):
            if offset >= len(data):
                break
            name, offset = _decode_name(data, offset)
            if offset + 10 > len(data):
                break
            rtype, rclass, ttl, rdlen = struct.unpack_from(">HHIH", data, offset)
            offset += 10
            if rclass not in (1, 32769):   # IN or cache-flush
                offset += rdlen
                continue
            rdata = _parse_rdata(rtype, data, offset, rdlen)
            offset += rdlen
            records.append(DnsRecord(
                name=name,
                rtype=_QTYPE_NAMES.get(rtype, str(rtype)),
                value=rdata,
                ttl=ttl,
            ))
    except Exception:
        _log.debug("DNS message could not be fully parsed; keeping the records read so far", exc_info=True)  # non-fatal
    return records


# ── AXFR zone transfer ────────────────────────────────────────────────────────

# Why a transfer did not complete — fixed, locale-free text chosen by exception type, never
# str(exc): Windows localizes socket error messages (RULE-A2, RULE-WIN23).
_AXFR_ERROR_TEXT = {
    "timeout":     "it did not answer in time",
    "refused":     "it refused the connection on TCP port 53",
    "unreachable": "there is no network route to it",
    "failed":      "the connection failed",
}
_UNREACHABLE_ERRNOS = frozenset({errno.EHOSTUNREACH, errno.ENETUNREACH})


def _axfr_error_reason(exc: BaseException) -> str:
    """The ``_AXFR_ERROR_TEXT`` key for *exc*."""
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, socket.gaierror) or (isinstance(exc, OSError) and exc.errno in _UNREACHABLE_ERRNOS):
        return "unreachable"
    return "failed"


def _read_axfr_stream(sock: socket.socket, records: List[DnsRecord]) -> None:
    """Append each record to *records* as its message arrives, until the closing SOA, a
    response that carries no zone (REFUSED, NOTAUTH, or no answers), or EOF.

    Never reads to EOF by design: a server may keep the TCP connection open after the
    transfer (RFC 7766), and waiting for it to close timed out and lost a complete zone.
    """
    buf = b""
    soa_count = 0
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return
        buf += chunk
        while len(buf) >= 2:
            msg_len = struct.unpack_from(">H", buf, 0)[0]
            if len(buf) < 2 + msg_len:
                break   # the rest of this message is still in flight
            message, buf = buf[2:2 + msg_len], buf[2 + msg_len:]
            if len(message) < 12:
                return
            flags, ancount = struct.unpack_from(">H", message, 2)[0], struct.unpack_from(">H", message, 6)[0]
            if flags & 0x000F or ancount == 0:
                return   # the server answered without a zone: its refusal, not a failure
            for r in _parse_dns_response(message):
                if r.rtype == "SOA":
                    soa_count += 1
                    if soa_count == 2:
                        return   # AXFR ends at the second SOA
                records.append(r)


def axfr_transfer(
    server: str,
    domain: str,
    timeout: float = 10.0,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[List[DnsRecord], str]:
    """
    Attempt a DNS zone transfer (AXFR) for *domain* from *server* -> (records, error).

    Uses raw TCP DNS (port 53) so no external library is needed. *error* is "" or an
    ``_AXFR_ERROR_TEXT`` key: an empty list with no error means the server answered without a
    zone (it refused). The records that arrived before an error are kept, so a transfer cut off
    mid-zone returns a partial zone rather than nothing.
    """
    records: List[DnsRecord] = []
    error = ""
    if progress_cb:
        progress_cb(f"Attempting AXFR for {domain} from {server}…")
    try:
        # Build AXFR query
        qname = b"".join(
            bytes([len(part)]) + part.encode()
            for part in domain.rstrip(".").split(".")
        ) + b"\x00"
        query_body = (
            b"\x00\x01"   # ID
            b"\x00\x00"   # Flags: standard query
            b"\x00\x01"   # QDCOUNT: 1
            b"\x00\x00"   # ANCOUNT
            b"\x00\x00"   # NSCOUNT
            b"\x00\x00"   # ARCOUNT
            + qname
            + b"\x00\xfc"  # QTYPE: AXFR (252)
            + b"\x00\x01"  # QCLASS: IN
        )
        # TCP: 2-byte length prefix
        msg = struct.pack(">H", len(query_body)) + query_body

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            sock.connect((server, 53))
            sock.sendall(msg)
            _read_axfr_stream(sock, records)
        finally:
            sock.close()
    except Exception as exc:
        _log.debug("AXFR of %s from %s did not complete", domain, server, exc_info=True)
        error = _axfr_error_reason(exc)

    if progress_cb:
        if error:
            progress_cb(f"AXFR from {server} stopped: {_AXFR_ERROR_TEXT[error]}.")
        else:
            progress_cb(f"AXFR complete: {len(records)} record(s) received.")
    return records, error


# ── mDNS service enumeration ──────────────────────────────────────────────────

_MDNS_ADDR = "224.0.0.251"
_MDNS_PORT = 5353


def _build_mdns_query(qname_encoded: bytes, qtype: int = 12) -> bytes:
    return (
        b"\x00\x00"   # ID
        b"\x00\x00"   # Flags
        b"\x00\x01"   # Questions: 1
        # One literal, not `b"\x00\x00" * 3`: adjacent literals join before `*` applies,
        # which repeated the whole header three times, so no device ever answered.
        b"\x00\x00\x00\x00\x00\x00"   # Answers, Authorities, Additionals: 0
        + qname_encoded
        + struct.pack(">HH", qtype, 0x8001)   # QTYPE, QCLASS unicast
    )


def _encode_qname(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        encoded = label.encode()
        out += bytes([len(encoded)]) + encoded
    return out + b"\x00"


def _encode_instance(instance: str, service_type: str) -> bytes:
    """Encode "<instance>.<type>", where the instance is ONE label even if it has dots.

    "Kitchen v1.2._http._tcp.local" is the label "Kitchen v1.2", not "Kitchen v1" + "2".
    """
    suffix = "." + service_type
    if not instance.endswith(suffix):
        return _encode_qname(instance)
    label = instance[: -len(suffix)].encode()[:63]
    return bytes([len(label)]) + label + _encode_qname(service_type)


def _mdns_exchange(queries: List[bytes], window: float) -> List[Tuple[DnsRecord, str]]:
    """Multicast *queries* and return every (record, responder IP) heard within *window* s."""
    heard: List[Tuple[DnsRecord, str]] = []
    if not queries:
        return heard
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        for query in queries:
            sock.sendto(query, (_MDNS_ADDR, _MDNS_PORT))
        deadline = time.monotonic() + window
        while (left := deadline - time.monotonic()) > 0:
            sock.settimeout(left)
            try:
                data, addr = sock.recvfrom(9000)   # RFC 6762: messages up to 9000 bytes
            except socket.timeout:
                break
            except Exception:
                _log.debug("mDNS receive failed; ending the listen early", exc_info=True)
                break
            heard.extend((rec, addr[0]) for rec in _parse_dns_response(data))
    return heard


def mdns_enumerate(
    timeout: float = 3.0,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> List[MdnsService]:
    """
    Query _services._dns-sd._udp.local for the service types on the LAN, then every type
    for its instances, then every instance for its SRV/TXT/A records. Each step asks all
    its questions at once, so the scan takes about 3 x *timeout* however many there are.
    """
    if timeout <= 0:   # the AXFR button runs with mDNS off
        return []
    if progress_cb:
        progress_cb("Enumerating mDNS services…")

    services: List[MdnsService] = []
    window = min(timeout, 2.0)
    try:
        root = "_services._dns-sd._udp.local"
        types = {
            rec.value for rec, _ip in _mdns_exchange([_build_mdns_query(_encode_qname(root))], timeout)
            if rec.rtype == "PTR" and rec.name.lower() == root and rec.value
        }
        if progress_cb:
            progress_cb(f"Found {len(types)} service type(s), resolving instances…")

        by_type = {t.lower(): t for t in types}
        instances: dict[str, str] = {}
        heard = _mdns_exchange([_build_mdns_query(_encode_qname(t)) for t in sorted(types)], window)
        for rec, _ip in heard:
            if rec.rtype == "PTR" and rec.value and rec.name.lower() in by_type:
                instances[rec.value] = by_type[rec.name.lower()]

        heard += _mdns_exchange(
            [_build_mdns_query(_encode_instance(i, t), qtype=255) for i, t in sorted(instances.items())],
            window,
        )
        # Match every record to its owner by name: one packet can describe several services.
        srv: dict[str, Tuple[str, int]] = {}
        txt: dict[str, str] = {}
        addresses: dict[str, str] = {}
        responder: dict[str, str] = {}
        for rec, ip in heard:
            name = rec.name.lower()
            if rec.rtype == "SRV":
                parts = rec.value.split(None, 3)
                if len(parts) == 4 and parts[2].isdigit():
                    srv[name] = (parts[3], int(parts[2]))
                    responder[name] = ip
            elif rec.rtype == "TXT":
                txt[name] = rec.value
            elif rec.rtype == "A":
                addresses[name] = rec.value

        for instance, stype in instances.items():
            key = instance.lower()
            host, port = srv.get(key, ("", 0))
            services.append(MdnsService(
                service_type=stype,
                instance=instance,
                host=host,
                ip=addresses.get(host.lower(), "") or responder.get(key, ""),
                port=port,
                txt=txt.get(key, ""),
            ))
    except Exception:
        _log.debug("mDNS enumeration failed", exc_info=True)  # non-fatal

    if progress_cb:
        progress_cb(f"mDNS enumeration complete: {len(services)} service(s).")
    return services


# ── Public entry point ────────────────────────────────────────────────────────

def scan(
    axfr_server: str = "",
    axfr_domain: str = "",
    axfr_timeout: float = 10.0,
    mdns_timeout: float = 3.0,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> DnsZoneResult:
    """
    Run AXFR (if server + domain provided) and mDNS enumeration in sequence.
    Returns a DnsZoneResult.  Never raises.
    """
    result = DnsZoneResult()
    axfr_requested = bool(axfr_server and axfr_domain)

    # AXFR
    if axfr_requested:
        try:
            result.records, result.axfr_error = axfr_transfer(axfr_server, axfr_domain, axfr_timeout, progress_cb)
            result.axfr_ok = len(result.records) > 0
        except Exception:
            _log.debug("AXFR of %s from %s raised", axfr_domain, axfr_server, exc_info=True)
            result.axfr_error = "failed"

    # mDNS
    try:
        result.services = mdns_enumerate(mdns_timeout, progress_cb)
    except Exception:
        pass  # non-fatal

    # Verdict
    n_rec  = len(result.records)
    n_svc  = len(result.services)
    # The AXFR button runs with mDNS off; only report an mDNS count that was measured.
    mdns_note = f" {n_svc} mDNS service(s) discovered on the LAN." if mdns_timeout > 0 else ""
    why = _AXFR_ERROR_TEXT.get(result.axfr_error, "")
    if axfr_requested and result.axfr_error and not result.records:
        result.verdict = f"Could not reach {axfr_server} for AXFR — {why}. Check the address, then try again.{mdns_note}"
        result.level   = "UNKNOWN"
    elif axfr_requested and not result.axfr_ok:
        result.verdict = f"AXFR refused by {axfr_server}.{mdns_note}"
        result.level   = "LOW"
    elif n_rec == 0 and n_svc == 0:
        result.verdict = "No DNS zone data found. Try providing a DNS server for AXFR."
        result.level   = "LOW"
    elif result.axfr_error:
        result.verdict = (
            f"{n_rec} DNS record(s) via AXFR, but the transfer stopped early — {why} — "
            f"so the zone is partial.{mdns_note}"
        )
        result.level = "CLEAN"
    else:
        result.verdict = (
            f"{n_rec} DNS record(s) via AXFR, "
            f"{n_svc} mDNS service(s) on LAN."
        )
        result.level = "CLEAN"

    return result
