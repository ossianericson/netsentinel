"""
Ultra-fast Combined Device Discovery

Runs passive and active discovery methods in parallel and merges the results
into a single deduplicated device list, much faster than any single method:

  Passive (no packets sent):
    - ARP cache read (instant)
    - mDNS/DNS-SD cache read via socket (zero-RTT if already populated)

  Active (probes sent):
    - ARP broadcast sweep (fastest — Layer 2, sub-second for /24)
    - ICMP ping sweep (works through NAT, reveals devices that ignore ARP)
    - TCP SYN probe to port 80/443 (finds devices that block ICMP) — only when the
      ARP sweep found nothing, i.e. on a routed network or without Npcap
    - mDNS query broadcast (discovers zero-conf devices: printers, Chromecast, etc.)

ARP, ICMP and mDNS run simultaneously in a thread pool.
Devices discovered by ANY method are included; duplicate IPs are merged
(later methods can add hostname / additional detail to entries first found
by ARP).

Requires: Scapy for ARP sweep + SYN probe (admin/root + Npcap on Windows).
Graceful fallback: if Scapy is unavailable, only ARP cache + ICMP ping are used.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import logging
import platform
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

_log = logging.getLogger(__name__)

SCAPY_AVAILABLE = False
try:
    from scapy.all import ARP, Ether, IP, TCP, srp, sr  # type: ignore
    SCAPY_AVAILABLE = True
except ImportError:
    pass  # non-fatal

ProgressCB = Optional[Callable[[str], None]]


# ── Data classes ─────────────────────────────────────────────────────────────

@dataclass
class DiscoveredDevice:
    ip: str
    mac: str = ""
    hostname: str = ""
    discovery_methods: List[str] = field(default_factory=list)  # how it was found
    response_ms: float = 0.0     # latency to first response
    mdns_services: List[str] = field(default_factory=list)


@dataclass
class DiscoveryResult:
    devices: List[DiscoveredDevice] = field(default_factory=list)
    cidr: str = ""
    duration_s: float = 0.0
    methods_used: List[str] = field(default_factory=list)
    error: str = ""
    not_testable:        bool = False
    not_testable_reason: str  = ""
    # Active methods that raised before they could probe (no Npcap / not elevated) — the
    # devices listed are real, but these methods did not contribute to them.
    methods_failed: List[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.devices)

    @property
    def plain_verdict(self) -> str:
        if self.not_testable:
            return f"⚠ Could not test {self.cidr or 'this network'} — {self.not_testable_reason}{self._failed_note()}"
        if self.error:
            return f"⚠ Discovery failed: {self.error}"
        return (
            f"Found {self.count} device(s) on {self.cidr or 'network'} "
            f"in {self.duration_s:.1f} s "
            f"using: {', '.join(self.methods_used) or 'ARP cache only'}"
            f"{self._failed_note()}"
        )

    def _failed_note(self) -> str:
        """Fixed text naming the methods that could not run — never the exception (RULE-A2)."""
        names = [_METHOD_NAMES.get(m, m) for m in self.methods_failed]
        if not names:
            return ""
        need = "Npcap and administrator rights" if platform.system() == "Windows" else "administrator (root) rights"
        if len(names) == 1:
            return f" — {names[0]} could not run: it needs {need}."
        return f" — {', '.join(names[:-1])} and {names[-1]} could not run: they need {need}."


_METHOD_NAMES = {"arp-sweep": "ARP sweep", "tcp-syn": "TCP SYN"}


def missing_from_device_list(
    devices: List[DiscoveredDevice], listed_macs: set, listed_ips: set,
) -> set:
    """IPs of discovered devices the Devices list does not show (trust week, D4).

    Full Device Discovery keeps its own results; it never writes the device
    inventory, whose single writer is DeviceTracker.process_scan(). So the two
    counts can differ, and the user is told which devices only this scan found.
    A device counts as listed when its MAC or its IP is on the list (randomised
    MACs and plugin-only rows can carry either one).
    """
    macs = {m.replace("-", ":").lower().strip() for m in listed_macs if m}
    ips = {i.strip() for i in listed_ips if i}
    return {
        d.ip for d in devices
        if d.ip and d.ip not in ips
        and (not d.mac or d.mac.replace("-", ":").lower().strip() not in macs)
    }


class _MethodUnavailable(Exception):
    """An active discovery method raised before it could probe (scapy without Npcap or elevation)."""


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_local_cidr() -> str:
    """Best-effort local /24 CIDR from the default route."""
    from modules.probe_settings import load_probe_settings
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((load_probe_settings().route_reference, 80))
            ip = s.getsockname()[0]
        # Assume /24 for discovery
        parts = ip.split(".")
        return f"{parts[0]}.{parts[1]}.{parts[2]}.0/24"
    except Exception:
        return "192.168.1.0/24"


def _resolve_hostname(ip: str, timeout: float = 0.5) -> str:
    from modules.name_resolver import rdns
    return rdns(ip, timeout)


# ── Method 1: ARP cache (passive, instant) ────────────────────────────────────

def _arp_cache_scan() -> Dict[str, DiscoveredDevice]:
    from modules.utils_net import get_arp_snapshot
    devices: Dict[str, DiscoveredDevice] = {}
    for ip, mac in get_arp_snapshot().items():
        devices[ip] = DiscoveredDevice(ip=ip, mac=mac, discovery_methods=["arp-cache"])
    return devices


# ── Method 2: ARP broadcast sweep (active, requires Scapy + admin) ────────────

def _arp_sweep(cidr: str, timeout: float = 2.0) -> Dict[str, DiscoveredDevice]:
    if not SCAPY_AVAILABLE:
        return {}
    devices: Dict[str, DiscoveredDevice] = {}
    try:
        ans, _ = srp(
            Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=cidr),
            timeout=timeout, verbose=False,
        )
        for sent, rcv in ans:
            ip  = rcv[ARP].psrc
            mac = rcv[ARP].hwsrc.lower()
            if ip not in devices:
                devices[ip] = DiscoveredDevice(ip=ip, mac=mac, discovery_methods=["arp-sweep"])
            else:
                devices[ip].mac = devices[ip].mac or mac
                if "arp-sweep" not in devices[ip].discovery_methods:
                    devices[ip].discovery_methods.append("arp-sweep")
    except Exception as exc:
        _log.debug("ARP sweep of %s failed", cidr, exc_info=True)
        if not devices:
            raise _MethodUnavailable("arp-sweep") from exc
    return devices


# ── Method 3: ICMP ping sweep (active, no admin on most systems) ─────────────

def _ping_single(ip: str, timeout: float) -> Optional[DiscoveredDevice]:
    from modules.utils_net import icmp_ping
    ms = icmp_ping(ip, timeout=timeout)
    if ms >= 0:
        return DiscoveredDevice(ip=ip, response_ms=ms, discovery_methods=["icmp-ping"])
    return None


def _icmp_sweep(hosts: List[str], timeout: float = 1.0, max_workers: int = 64) -> Dict[str, DiscoveredDevice]:
    from modules.utils_net import parallel_map
    devices: Dict[str, DiscoveredDevice] = {}
    for dev in parallel_map(lambda ip: _ping_single(ip, timeout), hosts, workers=max_workers):
        if dev:
            devices[dev.ip] = dev
    return devices


# ── Method 4: TCP SYN probe (active, requires Scapy + admin) ─────────────────

def _tcp_probe_host(ip: str, ports: List[int], timeout: float) -> Optional[DiscoveredDevice]:
    if not SCAPY_AVAILABLE:
        return None
    try:
        pkt = IP(dst=ip) / TCP(dport=ports, flags="S")
        ans, _ = sr(pkt, timeout=timeout, verbose=False)
        for sent, rcv in ans:
            if rcv.haslayer(TCP) and rcv[TCP].flags in (0x12, 0x14):  # SYN-ACK or RST
                return DiscoveredDevice(ip=ip, discovery_methods=["tcp-syn"])
    except Exception as exc:
        raise _MethodUnavailable("tcp-syn") from exc   # _tcp_sweep logs and decides
    return None


def _tcp_sweep(hosts: List[str], ports: List[int] = None, timeout: float = 1.0, max_workers: int = 32) -> Dict[str, DiscoveredDevice]:
    """Raises ``_MethodUnavailable`` only when the probe raised for every host — the method
    could not run at all. Some hosts failing is a partial sweep: logged, results kept."""
    if not SCAPY_AVAILABLE:
        return {}
    if ports is None:
        ports = [80, 443, 22, 8080]
    from modules.utils_net import parallel_map
    failures: List[_MethodUnavailable] = []

    def _probe(ip: str) -> Optional[DiscoveredDevice]:
        try:
            return _tcp_probe_host(ip, ports, timeout)
        except _MethodUnavailable as exc:
            failures.append(exc)
            return None

    devices: Dict[str, DiscoveredDevice] = {}
    for dev in parallel_map(_probe, hosts, workers=max_workers):
        if dev:
            devices[dev.ip] = dev
    if failures:
        _log.debug("TCP SYN probe failed for %d of %d host(s)", len(failures), len(hosts), exc_info=failures[0])
        if len(failures) == len(hosts):
            raise _MethodUnavailable("tcp-syn")
    return devices


# ── Method 5: mDNS query (active, no admin) ───────────────────────────────────

_MDNS_ADDR = "224.0.0.251"
_MDNS_PORT = 5353

def _mdns_query(timeout: float = 2.0) -> Dict[str, DiscoveredDevice]:
    """Send mDNS PTR query for _services._dns-sd._udp.local and collect replies."""
    devices: Dict[str, DiscoveredDevice] = {}
    try:
        # Build a minimal mDNS query packet for PTR record
        # Transaction ID: 0, Flags: 0 (standard query), Questions: 1
        qname = b"\x09_services\x07_dns-sd\x04_udp\x05local\x00"
        query = (
            b"\x00\x00"  # Transaction ID
            b"\x00\x00"  # Flags: standard query
            b"\x00\x01"  # Questions: 1
            b"\x00\x00"  # Answer RRs: 0
            b"\x00\x00"  # Authority RRs: 0
            b"\x00\x00"  # Additional RRs: 0
            + qname
            + b"\x00\x0c"  # QTYPE: PTR (12)
            + b"\x80\x01"  # QCLASS: IN (unicast)
        )
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.settimeout(timeout)
            sock.sendto(query, (_MDNS_ADDR, _MDNS_PORT))
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    data, addr = sock.recvfrom(4096)
                    ip = addr[0]
                    if ip not in devices:
                        devices[ip] = DiscoveredDevice(ip=ip, discovery_methods=["mdns"])
                    else:
                        if "mdns" not in devices[ip].discovery_methods:
                            devices[ip].discovery_methods.append("mdns")
                except socket.timeout:
                    break
                except Exception:
                    _log.debug("mDNS discovery receive failed; ending the listen early", exc_info=True)
                    break
    except Exception:
        _log.debug("mDNS discovery query could not be sent", exc_info=True)  # non-fatal
    return devices


# ── not_testable helper ────────────────────────────────────────────────────────

def _zero_device_not_testable_reason(cidr: str) -> str:
    """Zero devices from EVERY method (passive ARP cache read + all active
    probes) is a near-impossible outcome for a genuinely connected network —
    even an empty /24 should see its own gateway respond to ARP. This is not
    a confirmed empty subnet; something is blocking discovery entirely."""
    return (
        f"No devices were found on {cidr or 'this network'} by any discovery method — "
        "not even the gateway responded to ARP. This network interface may be "
        "disconnected, isolated, or blocked from all forms of local discovery, so "
        "this scan cannot confirm the network actually has no devices."
    )


# ── Merge helper ──────────────────────────────────────────────────────────────

def _merge(base: Dict[str, DiscoveredDevice], additions: Dict[str, DiscoveredDevice]) -> None:
    for ip, dev in additions.items():
        if ip not in base:
            base[ip] = dev
        else:
            # Enrich existing entry with new data
            if not base[ip].mac and dev.mac:
                base[ip].mac = dev.mac
            if not base[ip].hostname and dev.hostname:
                base[ip].hostname = dev.hostname
            for method in dev.discovery_methods:
                if method not in base[ip].discovery_methods:
                    base[ip].discovery_methods.append(method)
            if dev.response_ms and not base[ip].response_ms:
                base[ip].response_ms = dev.response_ms


# ── Public API ────────────────────────────────────────────────────────────────

def discover(
    cidr: Optional[str] = None,
    *,
    passive_only: bool = False,
    resolve_hostnames: bool = True,
    timeout: float = 2.0,
    progress_cb: ProgressCB = None,
    stop_event: Optional[threading.Event] = None,
) -> DiscoveryResult:
    """
    Run all discovery methods in parallel and return a merged DiscoveryResult.

    cidr: e.g. "192.168.1.0/24". If None, auto-detected from local interface.
    passive_only: if True, skip all active probes (ARP cache + mDNS cache only).
    """
    stop = stop_event or threading.Event()
    t0   = time.monotonic()

    if cidr is None:
        cidr = _get_local_cidr()

    try:
        net   = ipaddress.IPv4Network(cidr, strict=False)
        hosts = [str(h) for h in net.hosts()]
    except ValueError as exc:
        return DiscoveryResult(cidr=cidr, error=str(exc))

    devices: Dict[str, DiscoveredDevice] = {}
    methods_used: List[str] = []
    methods_failed: List[str] = []

    # ── Stage 1: Passive (instant) ────────────────────────────────────────────
    if progress_cb:
        progress_cb("Reading ARP cache…")
    arp_cache = _arp_cache_scan()
    _merge(devices, arp_cache)
    if arp_cache:
        methods_used.append("arp-cache")

    if passive_only or stop.is_set():
        duration = time.monotonic() - t0
        result = DiscoveryResult(
            devices=sorted(devices.values(), key=lambda d: ipaddress.ip_address(d.ip)),
            cidr=cidr, duration_s=duration, methods_used=methods_used,
        )
        if not devices and not stop.is_set():
            result.not_testable = True
            result.not_testable_reason = _zero_device_not_testable_reason(cidr)
        return result

    # ── Stage 2: Active (parallel) ────────────────────────────────────────────
    if progress_cb:
        progress_cb(f"Running parallel active discovery on {cidr} ({len(hosts)} hosts)…")

    futures_map: dict = {}
    arp_answered = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures_map["arp-sweep"] = pool.submit(_arp_sweep, cidr, timeout)
        futures_map["icmp-ping"] = pool.submit(_icmp_sweep, hosts, timeout * 0.5)
        futures_map["mdns"]      = pool.submit(_mdns_query, timeout)

        for name, fut in futures_map.items():
            if stop.is_set():
                break
            try:
                result_map = fut.result(timeout=timeout + 5)
                if result_map:
                    arp_answered = arp_answered or name == "arp-sweep"
                    _merge(devices, result_map)
                    methods_used.append(name)
                    if progress_cb:
                        progress_cb(f"{name}: +{len(result_map)} host(s)")
            except _MethodUnavailable:
                methods_failed.append(name)   # already logged at debug where it raised
                if progress_cb:
                    progress_cb(f"{name}: could not run")
            except Exception as exc:
                if progress_cb:
                    progress_cb(f"{name}: skipped ({exc})")

    # ── Stage 2b: TCP SYN, only where ARP found nothing ───────────────────────
    # An ARP answer means the network is directly attached, where a device that ARP cannot find
    # cannot be sent a SYN either. Scapy still spends four 2 s ARP look-ups on every such
    # address: 76 s on a /24 with 22 devices.
    if not arp_answered and not stop.is_set():
        if progress_cb:
            progress_cb(f"Probing TCP ports on {len(hosts)} address(es)…")
        try:
            tcp_found = _tcp_sweep(hosts, [80, 443, 22, 8080], timeout * 0.5)
            if tcp_found:
                _merge(devices, tcp_found)
                methods_used.append("tcp-syn")
                if progress_cb:
                    progress_cb(f"tcp-syn: +{len(tcp_found)} host(s)")
        except _MethodUnavailable:
            methods_failed.append("tcp-syn")   # already logged at debug where it raised
            if progress_cb:
                progress_cb("tcp-syn: could not run")
        except Exception:
            _log.debug("TCP SYN sweep failed; keeping what the other methods found", exc_info=True)
            if progress_cb:
                progress_cb("tcp-syn: skipped")

    # ── Stage 3: Multi-method name resolution ─────────────────────────────────
    if resolve_hostnames and not stop.is_set():
        if progress_cb:
            progress_cb(f"Resolving names for {len(devices)} device(s)…")
        try:
            from modules.name_resolver import resolve_batch
            name_results = resolve_batch(
                list(devices.values()),
                use_netbios=True, use_mdns=True, use_snmp=False, use_dhcp=True,
            )
            for ip, nr in name_results.items():
                if ip in devices:
                    if nr.hostname and not devices[ip].hostname:
                        devices[ip].hostname = nr.hostname
                    # Attach registry model as display hint via mdns_services list
                    if nr.model:
                        hint = f"model:{nr.model}"
                        if hint not in devices[ip].mdns_services:
                            devices[ip].mdns_services.insert(0, hint)
        except Exception:
            # Fallback to basic rDNS
            with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                rf = {pool.submit(_resolve_hostname, ip, 0.5): ip
                      for ip, dev in devices.items() if not dev.hostname}
                for fut in concurrent.futures.as_completed(rf):
                    ip = rf[fut]
                    if stop.is_set():
                        break
                    try:
                        name = fut.result()
                        if name and ip in devices:
                            devices[ip].hostname = name
                    except Exception:
                        _log.debug("fallback reverse DNS for %s failed", ip, exc_info=True)  # non-fatal

    duration = time.monotonic() - t0
    sorted_devs = sorted(devices.values(), key=lambda d: ipaddress.ip_address(d.ip))

    if progress_cb:
        progress_cb(f"Discovery complete — {len(sorted_devs)} device(s) in {duration:.1f} s")

    result = DiscoveryResult(
        devices=sorted_devs,
        cidr=cidr,
        duration_s=duration,
        methods_used=methods_used,
        methods_failed=methods_failed,
    )
    if not sorted_devs and not stop.is_set():
        result.not_testable = True
        result.not_testable_reason = _zero_device_not_testable_reason(cidr)
    return result
