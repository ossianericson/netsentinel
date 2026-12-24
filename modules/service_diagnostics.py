"""
Service Connectivity Diagnostics — Sprint 3.

Determines whether a connectivity problem originates from:
  device | local_network | dns | isp | routing | remote_outage | filtered

Usage:
    from modules.service_diagnostics import DiagnosticEngine, SERVICE_CATALOG

    engine = DiagnosticEngine()
    result = engine.run("netflix")          # single service
    batch  = engine.run_batch(["steam", "psn"])  # multiple in parallel
"""
from __future__ import annotations

import ipaddress
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from modules.probe_settings import DEFAULTS, load_probe_settings
from modules.utils_net import parallel_map

from modules.service_diagnostics_probes import (
    DnsProbeResult,
    HttpsProbeResult,
    IcmpProbeResult,
    TcpProbeResult,
    TracerouteResult,
    dns_probe,
    https_probe,
    icmp_probe,
    tcp_probe,
    traceroute_probe,
)


# ── Service catalog ───────────────────────────────────────────────────────────

@dataclass
class ServiceEntry:
    id: str
    name: str
    category: str           # "streaming" | "gaming"
    probe_hosts: List[str]  # hostnames for DNS + latency probes
    tcp_ports: List[int]    # ports for TCP connectivity check (primary host)
    https_urls: List[str]   # full HTTPS URLs for reachability check


_STREAMING: List[ServiceEntry] = [
    ServiceEntry(
        id="netflix", name="Netflix", category="streaming",
        probe_hosts=["www.netflix.com", "api.netflix.com"],
        tcp_ports=[443],
        https_urls=["https://www.netflix.com"],
    ),
    ServiceEntry(
        id="hbomax", name="Max (HBO Max)", category="streaming",
        probe_hosts=["www.max.com"],
        tcp_ports=[443],
        https_urls=["https://www.max.com"],
    ),
    ServiceEntry(
        id="disneyplus", name="Disney+", category="streaming",
        probe_hosts=["www.disneyplus.com"],
        tcp_ports=[443],
        https_urls=["https://www.disneyplus.com"],
    ),
    ServiceEntry(
        id="appletv", name="Apple TV+", category="streaming",
        probe_hosts=["tv.apple.com"],
        tcp_ports=[443],
        https_urls=["https://tv.apple.com"],
    ),
    ServiceEntry(
        id="primevideo", name="Prime Video", category="streaming",
        probe_hosts=["www.primevideo.com"],
        tcp_ports=[443],
        https_urls=["https://www.primevideo.com"],
    ),
    ServiceEntry(
        id="youtube", name="YouTube", category="streaming",
        probe_hosts=["www.youtube.com"],
        tcp_ports=[443, 80],
        https_urls=["https://www.youtube.com"],
    ),
    ServiceEntry(
        id="spotify", name="Spotify", category="streaming",
        probe_hosts=["open.spotify.com"],
        tcp_ports=[443],
        https_urls=["https://open.spotify.com"],
    ),
    ServiceEntry(
        id="twitch", name="Twitch", category="streaming",
        probe_hosts=["www.twitch.tv"],
        tcp_ports=[443],
        https_urls=["https://www.twitch.tv"],
    ),
]

_GAMING: List[ServiceEntry] = [
    ServiceEntry(
        id="steam", name="Steam", category="gaming",
        probe_hosts=["store.steampowered.com", "api.steampowered.com"],
        tcp_ports=[443],
        https_urls=["https://store.steampowered.com"],
    ),
    ServiceEntry(
        id="epicgames", name="Epic Games", category="gaming",
        probe_hosts=["www.epicgames.com"],
        tcp_ports=[443],
        https_urls=["https://www.epicgames.com"],
    ),
    ServiceEntry(
        id="fortnite", name="Fortnite", category="gaming",
        probe_hosts=["www.epicgames.com"],
        tcp_ports=[443],
        https_urls=["https://www.epicgames.com/fortnite/en-US/home"],
    ),
    ServiceEntry(
        id="xboxlive", name="Xbox Live", category="gaming",
        probe_hosts=["login.live.com", "xsts.auth.xboxlive.com"],
        tcp_ports=[443],
        https_urls=["https://login.live.com"],
    ),
    ServiceEntry(
        id="psn", name="PlayStation Network", category="gaming",
        probe_hosts=["status.playstation.com", "auth.api.sonyentertainmentnetwork.com"],
        tcp_ports=[443, 80],
        https_urls=["https://status.playstation.com"],
    ),
    ServiceEntry(
        id="nintendo", name="Nintendo Online", category="gaming",
        probe_hosts=["eshop.nintendo.net", "accounts.nintendo.com"],
        tcp_ports=[443],
        https_urls=["https://accounts.nintendo.com"],
    ),
    ServiceEntry(
        id="riot", name="Riot Games", category="gaming",
        probe_hosts=["auth.riotgames.com"],
        tcp_ports=[443],
        https_urls=["https://auth.riotgames.com"],
    ),
    ServiceEntry(
        id="ea", name="EA", category="gaming",
        probe_hosts=["www.ea.com", "api.ea.com"],
        tcp_ports=[443],
        https_urls=["https://www.ea.com"],
    ),
    ServiceEntry(
        id="ubisoft", name="Ubisoft", category="gaming",
        probe_hosts=["www.ubisoft.com"],
        tcp_ports=[443],
        https_urls=["https://www.ubisoft.com"],
    ),
    ServiceEntry(
        id="battlenet", name="Battle.net", category="gaming",
        probe_hosts=["battle.net", "us.battle.net"],
        tcp_ports=[443, 1119],
        https_urls=["https://us.battle.net"],
    ),
]

SERVICE_CATALOG: Dict[str, ServiceEntry] = {
    s.id: s for s in _STREAMING + _GAMING
}


# ── Result types ──────────────────────────────────────────────────────────────

@dataclass
class LayerResult:
    passed: bool = True
    detail: str = ""


@dataclass
class ServiceDiagnosticResult:
    service_id: str
    service_name: str
    ts: int = field(default_factory=lambda: int(time.time()))

    dns: LayerResult = field(default_factory=LayerResult)
    reachability: LayerResult = field(default_factory=LayerResult)
    latency: LayerResult = field(default_factory=LayerResult)
    path: LayerResult = field(default_factory=LayerResult)

    dns_probes: List[DnsProbeResult] = field(default_factory=list)
    tcp_probes: List[TcpProbeResult] = field(default_factory=list)
    https_probes: List[HttpsProbeResult] = field(default_factory=list)
    icmp_result: Optional[IcmpProbeResult] = None
    trace: Optional[TracerouteResult] = None

    # device | local_network | dns | isp | routing | remote_outage | filtered | none
    failure_layer: str = "none"
    summary: str = ""
    confidence: int = 0    # 0–100


@dataclass
class BatchDiagnosticResult:
    results: List[ServiceDiagnosticResult] = field(default_factory=list)
    cross_summary: str = ""
    dns_failure_count: int = 0
    reachability_failure_count: int = 0
    total: int = 0


# ── Latency thresholds ────────────────────────────────────────────────────────

_RTT_WARN_MS = 200.0      # avg RTT above this → latency warning
_LOSS_WARN_PCT = 5.0      # packet loss above this → loss warning
_DNS_SLOW_MS = 500.0      # DNS RTT above this → DNS warning
_ICMP_HEALTHY_LOSS_PCT = 50.0  # ICMP loss below this while TCP/HTTPS fail → "filtered", not an outage

# Reference hosts used to separate service-specific failures from systemic ones


# ── Diagnostic engine ─────────────────────────────────────────────────────────

def _reference_endpoints() -> list[tuple[str, int]]:
    probes = load_probe_settings()
    port = 80 if probes == DEFAULTS else 443
    return [(host, port) for host in probes.internet_reference_hosts]


class DiagnosticEngine:
    """
    Orchestrates multi-layer probes for a service and classifies the failure layer.
    Thread-safe: each run() call creates independent probe objects.
    """

    def run(
        self, service_id: str, *, traceroute: bool = False
    ) -> ServiceDiagnosticResult:
        """
        Run full diagnostics for a single service.
        traceroute=True adds path analysis (adds ~30 s to runtime).
        """
        entry = SERVICE_CATALOG.get(service_id)
        if not entry:
            result = ServiceDiagnosticResult(
                service_id=service_id,
                service_name=service_id,
            )
            result.failure_layer = "none"
            result.summary = f"Unknown service ID '{service_id}'."
            result.confidence = 100
            return result

        result = ServiceDiagnosticResult(
            service_id=service_id,
            service_name=entry.name,
        )

        # 1 — DNS probes for all probe hosts
        for host in entry.probe_hosts:
            result.dns_probes.append(dns_probe(host))

        # 2 — TCP probes on primary host
        primary = entry.probe_hosts[0]
        for port in entry.tcp_ports:
            result.tcp_probes.append(tcp_probe(primary, port))

        # 3 — HTTPS reachability probes
        for url in entry.https_urls:
            result.https_probes.append(https_probe(url))

        # 4 — ICMP latency / packet-loss
        result.icmp_result = icmp_probe(primary, count=4)

        # 5 — Reference connectivity (distinguishes service outage from local failure)
        ref_results = [tcp_probe(h, port) for h, port in _reference_endpoints()]
        ref_reachable = any(r.up for r in ref_results)

        # 6 — Optional path analysis
        if traceroute:
            result.trace = traceroute_probe(primary)

        _classify(result, ref_reachable)
        return result

    def run_custom(
        self, host: str, *, port: int = 443, traceroute: bool = False
    ) -> ServiceDiagnosticResult:
        """
        Run full diagnostics for an arbitrary hostname not in SERVICE_CATALOG
        (e.g. a work VPN gateway or a site the user is having trouble reaching).
        Reuses the same probe pipeline and classifier as run().
        """
        host = host.strip()
        result = ServiceDiagnosticResult(
            service_id=f"custom:{host}",
            service_name=host,
        )

        result.dns_probes.append(dns_probe(host))
        result.tcp_probes.append(tcp_probe(host, port))
        result.https_probes.append(https_probe(f"https://{host}"))
        result.icmp_result = icmp_probe(host, count=4)

        ref_results = [tcp_probe(h, port) for h, port in _reference_endpoints()]
        ref_reachable = any(r.up for r in ref_results)

        if traceroute:
            result.trace = traceroute_probe(host)

        _classify(result, ref_reachable)
        return result

    def run_batch(
        self,
        service_ids: List[str],
        *,
        traceroute: bool = False,
        max_workers: int = 4,
    ) -> BatchDiagnosticResult:
        """Run diagnostics for multiple services concurrently."""
        batch = BatchDiagnosticResult(total=len(service_ids))

        def _run_safe(sid: str) -> ServiceDiagnosticResult:
            try:
                return self.run(sid, traceroute=traceroute)
            except Exception as exc:
                entry = SERVICE_CATALOG.get(sid)
                name = entry.name if entry else sid
                return ServiceDiagnosticResult(
                    service_id=sid,
                    service_name=name,
                    failure_layer="none",
                    summary=f"Diagnostic failed: {exc}",
                    confidence=0,
                )

        batch.results = parallel_map(_run_safe, service_ids, workers=max_workers)

        batch.dns_failure_count = sum(
            1 for r in batch.results if not r.dns.passed
        )
        batch.reachability_failure_count = sum(
            1 for r in batch.results if not r.reachability.passed
        )
        batch.cross_summary = _cross_diagnose(batch)
        return batch


# ── Per-service classification ────────────────────────────────────────────────

def _classify(result: ServiceDiagnosticResult, ref_reachable: bool) -> None:
    """Populate layer results, failure_layer, summary, and confidence."""
    dns_ok = any(p.ipv4 or p.ipv6 for p in result.dns_probes)
    tcp_ok = any(p.up for p in result.tcp_probes)
    https_ok = any(p.up for p in result.https_probes)
    reachable = tcp_ok or https_ok
    icmp = result.icmp_result

    # DNS layer
    if not dns_ok:
        result.dns = LayerResult(passed=False, detail="DNS resolution failed for all probe hosts")
    else:
        rtts = [p.rtt_ms for p in result.dns_probes if p.rtt_ms > 0]
        avg_dns = sum(rtts) / len(rtts) if rtts else -1.0
        if avg_dns > _DNS_SLOW_MS:
            result.dns = LayerResult(
                passed=False, detail=f"DNS slow ({avg_dns:.0f} ms)"
            )
        else:
            detail = f"DNS OK ({avg_dns:.0f} ms)" if avg_dns > 0 else "DNS resolved"
            result.dns = LayerResult(passed=True, detail=detail)

    # Reachability layer
    result.reachability = LayerResult(
        passed=reachable,
        detail="TCP/HTTPS connectivity confirmed" if reachable
        else "No TCP or HTTPS connections succeeded",
    )

    # Latency layer
    tcp_rtts = [p.rtt_ms for p in result.tcp_probes if p.up and p.rtt_ms >= 0]
    if icmp and icmp.avg_ms >= 0:
        if _is_lossy(icmp):
            result.latency = LayerResult(
                passed=False,
                detail=f"{icmp.loss_pct:.0f}% packet loss, avg {icmp.avg_ms:.0f} ms",
            )
        elif icmp.avg_ms > _RTT_WARN_MS:
            result.latency = LayerResult(
                passed=False,
                detail=f"High latency: avg {icmp.avg_ms:.0f} ms",
            )
        else:
            result.latency = LayerResult(
                passed=True,
                detail=f"Latency OK: {icmp.avg_ms:.0f} ms avg, {icmp.loss_pct:.0f}% loss",
            )
    elif tcp_rtts:
        # Many services ignore ping. The connection itself shows the latency.
        ms = min(tcp_rtts)
        result.latency = LayerResult(
            passed=ms <= _RTT_WARN_MS,
            detail=f"{ms:.0f} ms to connect (this host does not answer ping)",
        )
    else:
        result.latency = LayerResult(
            passed=False,
            detail="No answer to ping (host may block it)",
        )

    # Path layer
    if result.trace:
        if result.trace.silent_tail and reachable and len(result.trace.anomalies) == 1:
            result.path = LayerResult(
                passed=True, detail="The last hops do not answer traceroute, but the service does")
        elif result.trace.anomalies:
            result.path = LayerResult(
                passed=False, detail="; ".join(result.trace.anomalies)
            )
        else:
            result.path = LayerResult(
                passed=True,
                detail=f"{result.trace.hop_count} hops, reached={result.trace.reached}",
            )

    _assign_layer(result, ref_reachable)


def _is_lossy(icmp: IcmpProbeResult) -> bool:
    """Loss worth reporting: at least two pings lost, the same rule as an outage in the
    Network Logger. One lost ping of four reads as 25 % and means nothing."""
    if icmp.loss_pct < _LOSS_WARN_PCT:
        return False
    return not icmp.sent or round(icmp.loss_pct * icmp.sent / 100) >= 2


def _gateway_ip() -> str:
    from modules.utils_net import get_network_info
    return get_network_info().get("gateway") or ""


def _locate_loss() -> tuple[str, str]:
    """(layer, plain sentence): where packets get lost, by pinging the router and a
    reference host on the internet. One that answers nothing ignores ping: no evidence."""
    def _loses(host: str) -> bool:
        probe = icmp_probe(host, count=10)
        return probe.avg_ms >= 0 and _is_lossy(probe)

    gateway = _gateway_ip()
    if gateway and _loses(gateway):
        return "local_network", ("Your router loses packets too, so the fault is between this "
                                 "device and the router: weak Wi-Fi or a bad cable.")
    if _loses(_reference_endpoints()[0][0]):
        return "isp", ("The router answers cleanly but other internet hosts lose packets too. "
                       "ISP congestion or a degraded line is likely.")
    return "routing", ("Your router and other internet hosts answer cleanly, so the loss is on "
                       "the way to this service only.")


def _references_are_addresses() -> bool:
    """True when the reference hosts need no DNS, so their silence is not a DNS fault."""
    try:
        return all(ipaddress.ip_address(h) for h, _port in _reference_endpoints())
    except ValueError:
        return False


def _gateway_reachable() -> bool:
    """Ping the local default gateway to tell a device-level failure (this
    machine can't reach even its own LAN) apart from a local_network failure
    (the gateway responds; the fault is the router/LAN beyond it)."""
    gateway = _gateway_ip()
    if not gateway:
        return True  # unknown gateway — don't misclassify as device-level
    if icmp_probe(gateway, count=2).loss_pct < 100.0:
        return True
    from modules.utils_net import get_arp_snapshot
    return gateway in get_arp_snapshot()   # it ignores ping, but it is there


def _assign_no_internet(result: ServiceDiagnosticResult) -> None:
    """Neither the service nor the reference hosts answer: router side or this device?"""
    name = result.service_name
    if _gateway_reachable():
        result.failure_layer = "local_network"
        result.summary = (
            f"{name} is unreachable and reference hosts do not respond. "
            "This device can reach its own gateway, but nothing beyond it — "
            "check your router and internet connection."
        )
    else:
        result.failure_layer = "device"
        result.summary = (
            f"{name} is unreachable and reference hosts do not respond. "
            "This device cannot even reach its own network gateway — "
            "check the network adapter, Wi-Fi connection, or cable on this machine."
        )
    result.confidence = 80


def _assign_layer(result: ServiceDiagnosticResult, ref_reachable: bool) -> None:
    """Determine root cause layer and write the plain-English diagnosis summary."""
    name = result.service_name
    icmp = result.icmp_result

    # The server answers, but with an error page. Some also do that to automated checks.
    server_errors = [p.status_code for p in result.https_probes if p.status_code >= 500]
    if server_errors and result.reachability.passed and not any(p.up for p in result.https_probes):
        result.failure_layer = "none"
        result.summary = (
            f"{name} is reachable, but its web server answered with an error "
            f"(HTTP {server_errors[0]}). The service may be having problems, or it turns "
            "away automated checks. If it does not work for you, the cause is on its side."
        )
        result.confidence = 60
        return

    # All layers healthy
    if result.dns.passed and result.reachability.passed and result.latency.passed:
        result.failure_layer = "none"
        result.summary = f"{name} is reachable and responding normally."
        result.confidence = 90
        return

    # Names resolve, but slowly
    resolved = any(p.ipv4 or p.ipv6 for p in result.dns_probes)
    if not result.dns.passed and resolved and result.reachability.passed:
        result.failure_layer = "dns"
        result.summary = (
            f"{name} works, but looking up its address is slow ({result.dns.detail}). "
            "Every new connection waits for that. Run the DNS Benchmark (DNS & Stability) "
            "to find a faster resolver on your network."
        )
        result.confidence = 60
        return

    # DNS failure
    if not resolved:
        if ref_reachable:
            result.failure_layer = "dns"
            result.summary = (
                f"DNS resolution failed for {name}. "
                "Reference hosts are reachable, suggesting a DNS issue specific to this "
                "service or a partial DNS outage. "
                "Try flushing your DNS cache, or run the DNS Benchmark (DNS & Stability) "
                "to find a resolver that answers on your network."
            )
            result.confidence = 75
        elif _references_are_addresses():
            _assign_no_internet(result)
        else:
            result.failure_layer = "dns"
            result.summary = (
                f"DNS resolution failed for {name} and reference hosts. "
                "Local DNS configuration issue likely — check your router's DNS settings."
            )
            result.confidence = 85
        return

    # DNS resolved but service unreachable
    if not result.reachability.passed:
        if not ref_reachable:
            if icmp and icmp.loss_pct >= 99.0:
                _assign_no_internet(result)
            else:
                result.failure_layer = "isp"
                result.summary = (
                    f"{name} is unreachable and reference hosts also fail. "
                    "ISP-level outage or upstream routing problem likely."
                )
                result.confidence = 70
        elif icmp and icmp.avg_ms >= 0 and icmp.loss_pct < _ICMP_HEALTHY_LOSS_PCT:
            result.failure_layer = "filtered"
            path_note = (
                f" Path analysis found anomalies: {result.path.detail}."
                if result.trace and not result.path.passed else ""
            )
            result.summary = (
                f"{name} responds to ping (avg {icmp.avg_ms:.0f} ms, {icmp.loss_pct:.0f}% loss) "
                f"but every TCP/HTTPS connection attempt failed.{path_note} "
                "This is the signature of a firewall, VPN, or ISP silently blocking the "
                "connection rather than a real outage — routers along the path are still "
                "forwarding ICMP. Try a different network (mobile hotspot or VPN) to confirm, "
                "or check local/ISP firewall filtering."
            )
            result.confidence = 75
        elif result.trace and not result.path.passed:
            result.failure_layer = "routing"
            result.summary = (
                f"DNS resolution succeeded but {name} connectivity failed. "
                f"Path analysis found anomalies: {result.path.detail}. "
                "Likely a routing issue between your ISP and the service."
            )
            result.confidence = 70
        else:
            result.failure_layer = "remote_outage"
            result.summary = (
                f"DNS resolution succeeded but {name} connectivity failed. "
                "Other services remain reachable. "
                f"Likely a {name} outage or regional routing issue."
            )
            result.confidence = 75
        return

    # Reachable but degraded latency
    if not result.latency.passed and icmp:
        if icmp.avg_ms >= 0 and _is_lossy(icmp):
            result.failure_layer, where = _locate_loss()
            result.summary = (
                f"{name} is reachable but experiencing {icmp.loss_pct:.0f}% packet loss. {where}"
            )
            result.confidence = 65
        elif icmp.avg_ms > _RTT_WARN_MS:
            result.failure_layer = "routing"
            result.summary = (
                f"{name} is reachable but latency is high ({icmp.avg_ms:.0f} ms). "
                "A congested or suboptimal routing path is likely."
            )
            result.confidence = 60
        else:
            result.failure_layer = "routing"
            result.summary = (
                f"{name} is reachable but slow to connect ({result.latency.detail}). "
                "A congested or suboptimal routing path is likely."
            )
            result.confidence = 60
        return

    result.failure_layer = "none"
    result.summary = f"{name}: diagnostics complete with no critical failures detected."
    result.confidence = 50


# ── Cross-service analysis ────────────────────────────────────────────────────

def _cross_diagnose(batch: BatchDiagnosticResult) -> str:
    """Generate a plain-English summary across all services in a batch run."""
    results = batch.results
    total = len(results)
    if total == 0:
        return "No services tested."

    failed = [r for r in results if r.failure_layer != "none"]
    if not failed:
        return f"All {total} services are reachable and responding normally."

    dns_failed = [r for r in results if r.failure_layer == "dns"
                  and not any(p.ipv4 or p.ipv6 for p in r.dns_probes)]
    local_failed = [r for r in results if r.failure_layer in ("local_network", "device")]
    isp_failed = [r for r in results if r.failure_layer == "isp"]
    remote_failed = [r for r in results if r.failure_layer == "remote_outage"]

    if len(dns_failed) == total:
        return (
            "Multiple services fail DNS resolution. "
            "Local DNS configuration issue likely — check router DNS settings."
        )

    if len(local_failed) >= total // 2 + 1:
        return (
            f"{len(local_failed)} of {total} services unreachable with complete packet loss. "
            "Local network or device problem likely."
        )

    if len(isp_failed) >= total // 2 + 1:
        return (
            f"{len(isp_failed)} of {total} services show ISP-level degradation. "
            "Contact your ISP or check for a known outage."
        )

    if len(remote_failed) == 1:
        svc = remote_failed[0].service_name
        return (
            f"DNS resolution succeeded but {svc} connectivity failed. "
            f"Other services remain reachable. Likely {svc} outage or regional routing issue."
        )

    names = ", ".join(r.service_name for r in failed[:3])
    suffix = f" and {len(failed) - 3} more" if len(failed) > 3 else ""
    return (
        f"{len(failed)} of {total} services report problems ({names}{suffix}). "
        "See individual diagnostics for details."
    )
