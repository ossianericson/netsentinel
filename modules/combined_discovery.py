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

The ARP sweep and the SYN probe need administrator rights and Npcap on Windows. Where they cannot run,
the ARP cache, ping and mDNS still do, and the verdict names what is missing. On Linux they also work
without any right (modules/plain_probes.py).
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

from modules.capture import ask
from nethelper.ops import LARGEST_NET, MOST_HOSTS, Refused, ports_as_text

_log = logging.getLogger(__name__)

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
    # The search ran, but the network is larger than it could see: more devices may be there.
    partial: bool = False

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
            + (" — this network is large, and without the right to listen to it only about 1,000 devices "
               "can be found." if self.partial else "")
        )

    def _failed_note(self) -> str:
        """Fixed text naming the methods that could not run — never the exception (RULE-A2)."""
        names = [_METHOD_NAMES.get(m, m) for m in self.methods_failed]
        if not names:
            return ""
        need = _NEEDS.get(platform.system(), "administrator (root) rights")
        if len(names) == 1:
            return f" — {names[0]} could not run: it needs {need}."
        return f" — {', '.join(names[:-1])} and {names[-1]} could not run: they need {need}."


_METHOD_NAMES = {"arp-sweep": "ARP sweep", "tcp-syn": "TCP SYN"}
_NEEDS = {"Windows": "Npcap and administrator rights", "Linux": "the right to listen to the network"}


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
    """An active discovery method raised before it could probe (no Npcap, or no rights)."""


class _Found(Dict[str, DiscoveredDevice]):
    """What a method found. partial: it could not see all of the network."""
    partial = False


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


# ── Method 2: ARP broadcast sweep (active) ────────────────────────────────────

def _attached(cidr: str) -> List[ipaddress.IPv4Network]:
    """The part of it that this PC is in: ARP does not leave its own network. [] when it is another one."""
    asked = ipaddress.IPv4Network(cidr, strict=False)
    found: List[ipaddress.IPv4Network] = []
    import psutil
    up = psutil.net_if_stats()
    for name, addresses in psutil.net_if_addrs().items():
        for a in addresses:
            if a.family != socket.AF_INET or not a.netmask or name in up and not up[name].isup:
                continue
            own = ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False)
            if own.overlaps(asked) and not own.is_loopback:
                found.append(asked if asked.prefixlen >= own.prefixlen else own)
    return list(dict.fromkeys(found))


def _arp_sweep(cidr: str, timeout: float = 2.0) -> Dict[str, DiscoveredDevice]:
    devices = _Found()
    try:
        for net in _attached(cidr):
            for part in [net] if net.prefixlen >= LARGEST_NET else net.subnets(new_prefix=LARGEST_NET):
                try:
                    said = ask("arp_sweep", net=str(part), timeout_s=max(0.2, timeout))
                except Refused:
                    _log.debug("ARP sweep of %s: no Ethernet or Wi-Fi adapter is in it", part)
                    continue
                devices.partial = devices.partial or bool(said.get("partial"))
                for ip, mac in said["devices"]:
                    devices[ip] = DiscoveredDevice(ip=ip, mac=mac, discovery_methods=["arp-sweep"])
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


# ── Method 4: TCP SYN probe (active) ─────────────────────────────────────────

def _tcp_sweep(hosts: List[str], ports: Optional[List[int]] = None, timeout: float = 1.0) -> Dict[str, DiscoveredDevice]:
    """Raises ``_MethodUnavailable`` only when no address at all could be asked — the method could
    not run. Some failing is a partial sweep: logged, results kept."""
    devices: Dict[str, DiscoveredDevice] = {}
    failures: List[Exception] = []

    def _note(fact: list) -> None:
        kind, ip, _port, flags = fact[:4]
        if kind == "answer" and flags in (0x12, 0x14):      # open or closed: somebody is there
            devices[ip] = DiscoveredDevice(ip=ip, discovery_methods=["tcp-syn"])

    groups = [hosts[at:at + MOST_HOSTS] for at in range(0, len(hosts), MOST_HOSTS)]
    for group in groups:
        try:
            ask("tcp_syn", on_fact=_note, hosts=group, ports=ports_as_text(ports or [80, 443, 22, 8080]),
                timeout_s=max(0.1, timeout))
        except Exception as exc:
            failures.append(exc)
    if failures:
        _log.debug("TCP SYN probe failed for %d of %d group(s) of addresses", len(failures), len(groups), exc_info=failures[0])
        if len(failures) == len(groups):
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
    arp_answered = partial = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures_map["arp-sweep"] = pool.submit(_arp_sweep, cidr, timeout)
        futures_map["icmp-ping"] = pool.submit(_icmp_sweep, hosts, timeout * 0.5)
        futures_map["mdns"]      = pool.submit(_mdns_query, timeout)

        for name, fut in futures_map.items():
            if stop.is_set():
                break
            try:
                # The ARP sweep asks 3,000 addresses a second, twice: a large network takes longer.
                result_map = fut.result(timeout=timeout + 5 + (len(hosts) / 800 if name == "arp-sweep" else 0))
                partial = partial or getattr(result_map, "partial", False)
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
    # cannot be sent a SYN either.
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
        partial=partial,
    )
    if not sorted_devs and not stop.is_set():
        result.not_testable = True
        result.not_testable_reason = _zero_device_not_testable_reason(cidr)
    return result
