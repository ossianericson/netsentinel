"""
Root Cause Correlator — links Storm Analyser, Diagnostics (MTR/trace),
STP Detector, and the Risk Scorer to produce a single prioritised list of
root causes with plain-English remediations.

Logic
─────
  ISP vs Local split
    Nothing on the internet answers (ping, HTTP, traceroute) but the router does
    → suppress local alerts and flag "External ISP Issue."
    The router does not answer either → flag "Local Network / Router Problem."
    The internet answers → neither, whichever hops stayed silent.

  IoT traffic anomaly
    If a device classified as IoT in the fingerprinter appears in the
    Storm Analyser's top_sources above threshold → mark it "Degraded"
    in the risk assessment and emit a finding.

  STP rogue bridge
    Any rogue BPDU finding elevates to CRITICAL and produces a specific
    cable-disconnect remediation.

  Per-finding Plain English remediation
    Every correlated finding includes a one-sentence user-facing fix
    written for a non-technical audience.
"""

from __future__ import annotations

from typing import List, Optional

# Data types live in modules/root_cause_types.py (breaks the import cycle with
# modules/root_cause_correlator_alerts.py, which also needs these types) and
# are re-exported here for backwards compatibility.
from modules.root_cause_types import (  # noqa: F401
    CRITICAL, HIGH, MEDIUM, LOW, INFO,
    CorrelatedFinding, CorrelationResult,
)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _severity_rank(s: str) -> int:
    return {CRITICAL: 4, HIGH: 3, MEDIUM: 2, LOW: 1, INFO: 0}.get(s, 0)


def _highest(severities: List[str]) -> str:
    if not severities:
        return INFO
    return max(severities, key=_severity_rank)


# ── ISP vs Local split ────────────────────────────────────────────────────────

def _router_down_finding(router_checked: bool) -> CorrelatedFinding:
    if not router_checked:
        return CorrelatedFinding(
            source="Network Diagnostics",
            category="Local Network / Router Unreachable",
            severity=CRITICAL,
            headline="No internet connection, and no router was found",
            detail=(
                "Nothing on the internet answered, and this device does not know a router "
                "(default gateway) to check. It is most likely not connected to your network."
            ),
            remediation=(
                "Connect this device to your Wi-Fi or plug in the network cable. If it is "
                "connected, restart your router by unplugging it for 30 seconds."
            ),
            verify_step="Run What's Wrong? again in NetSentinel once the device is connected.",
        )
    return CorrelatedFinding(
        source="Path Tracer (MTR)",
        category="Local Network / Router Unreachable",
        severity=CRITICAL,
        headline="Your router is not responding",
        detail=(
            "The very first network hop (your home router / gateway) is "
            "not responding to probes, and nothing on the internet answers either. "
            "All internet traffic must pass through it, so this is the most likely "
            "cause of your connectivity problems."
        ),
        remediation=(
            "Check that this device is connected to your Wi-Fi or network cable. Then "
            "restart your router by unplugging it for 30 seconds. "
            "If that does not help, connect directly to it with an Ethernet "
            "cable and check its admin page."
        ),
        verify_step=(
            "After restarting your router, run What's Wrong? again in "
            "NetSentinel to confirm the gateway is responding."
        ),
    )


def _isp_finding() -> CorrelatedFinding:
    return CorrelatedFinding(
        source="Path Tracer (MTR)",
        category="External ISP Issue",
        severity=HIGH,
        headline="Problem is outside your home — likely your ISP",
        detail=(
            "Your router responded fine, but nothing on the internet behind it "
            "answered. This pattern means the fault is beyond your home network: the "
            "modem, the line to your home, or your ISP's network."
        ),
        remediation=(
            "Restart your modem (the box that connects to the street, not the Wi-Fi "
            "router). If that does not help, contact your ISP and quote this result."
        ),
        verify_step=(
            "Run this check again. NetSentinel also keeps checking by itself: Home and the "
            "status bar say when your internet is back."
        ),
    )


def _answered(row) -> bool:
    return getattr(row, "rtt_ms", -1.0) >= 0


def _correlate_isp(
    diag_result,
    findings: List[CorrelatedFinding],
    gateway_ip: Optional[str] = None,
    trace_unanswered: frozenset = frozenset(),
) -> bool:
    """
    Decide from one diagnostics run whether the router or the line behind it is down.
    Returns True if the issue is clearly external (ISP-side).

    What answered decides, never what stayed silent: many routers, at home and at ISPs,
    ignore ping or traceroute while they pass traffic normally. So silent hops only count
    when nothing on the internet answered.

    ``trace_unanswered`` (probe_reachability.trace_target_unanswered): the trace
    target did not answer in this run while the internet worked, so the route test
    could not finish — an Info "inconclusive" finding says so.
    """
    hops  = list(getattr(diag_result, "trace_hops", None) or [])
    pings = list(getattr(diag_result, "ping_results", None) or [])
    https = list(getattr(diag_result, "http_results", None) or [])
    if not (hops or pings or https):
        return False

    def _is_gateway(p) -> bool:
        return getattr(p, "host", "") == "Gateway" or (
            bool(gateway_ip) and getattr(p, "ip", "") == gateway_ip)

    outside = [p for p in pings if not _is_gateway(p)]
    silent  = sum(1 for h in hops[1:] if not _answered(h))
    onward  = max(len(hops) - 1, 1)

    if trace_unanswered:
        if silent / onward >= 0.5:
            from modules.probe_reachability import trace_inconclusive_finding
            findings.append(trace_inconclusive_finding(
                getattr(diag_result, "trace_target", ""), trace_unanswered, silent, onward))
        return False

    if outside or https:
        internet_down = not any(_answered(p) for p in outside) and not any(
            getattr(h, "status", "") == "OK" for h in https)
    else:                       # only a route test to go by: did it get to the end?
        internet_down = not _answered(hops[-1]) and silent / onward >= 0.5
    if not internet_down:
        return False

    gateway_pings = [p for p in pings if _is_gateway(p)]
    if any(_answered(row) for row in hops + gateway_pings):
        findings.append(_isp_finding())
        return True
    findings.append(_router_down_finding(router_checked=bool(hops or gateway_pings)))
    return False


# ── Storm + IoT correlation ───────────────────────────────────────────────────

def _correlate_storm(
    storm_result,
    fingerprint_devices: list,
    findings: List[CorrelatedFinding],
) -> None:
    """
    If a device typed as IoT is in the storm top_sources, emit a Degraded-IoT
    finding and suggest network isolation.
    """
    if storm_result is None:
        return

    iot_types = {
        "IoT Device", "IP Camera", "Smart Speaker", "Smart Speaker / Display",
        "Smart Display", "Smart Home Hub", "Smart TV", "Streaming Stick",
        "Video Doorbell", "Smart Thermostat",
    }

    # Build mac→device_type map from fingerprint results
    mac_to_type: dict = {}
    mac_to_label: dict = {}
    for dev in fingerprint_devices:
        mac = getattr(dev, "mac", "")
        dtype = getattr(dev, "device_type", "")
        vendor = getattr(dev, "vendor", "")
        ip = getattr(dev, "ip", "")
        if mac:
            mac_to_type[mac] = dtype
            mac_to_label[mac] = f"{vendor or dtype} ({ip})" if ip else mac

    storm_level = getattr(storm_result, "storm_level", "CLEAN")
    top_sources = getattr(storm_result, "top_sources", [])    # [(mac, count)]
    bcast_pps   = getattr(storm_result, "bcast_per_sec", 0.0)

    if storm_level in ("WARNING", "STORM"):
        for mac, count in top_sources[:5]:
            dtype = mac_to_type.get(mac, "")
            label = mac_to_label.get(mac, mac)
            if dtype in iot_types:
                sev = HIGH if storm_level == "STORM" else MEDIUM
                findings.append(CorrelatedFinding(
                    source="Broadcast Storm Analyser",
                    category="Degraded IoT Device — Excessive Broadcasting",
                    severity=sev,
                    headline=f"IoT device {label} is flooding the network",
                    detail=(
                        f"{label} (type: {dtype}) sent {count} broadcast packets "
                        f"during the scan window ({bcast_pps:.0f} pkt/s total). "
                        "Excessive broadcasting from IoT devices slows down every "
                        "other device on the same network segment and is often a sign "
                        "of a software bug or compromised firmware."
                    ),
                    remediation=(
                        f"Restart {label}. If the flooding continues, move it to a "
                        "separate guest Wi-Fi network so it cannot affect your main "
                        "devices. Check the manufacturer's website for a firmware update."
                    ),
                    verify_step=(
                        "Go to Broadcast Storm in NetSentinel — the storm level "
                        "should return to CLEAN after isolating or restarting the device."
                    ),
                ))

        if not any(f.category.startswith("Degraded IoT") for f in findings):
            # Storm from non-IoT sources
            findings.append(CorrelatedFinding(
                source="Broadcast Storm Analyser",
                category="Broadcast Storm",
                severity=HIGH if storm_level == "STORM" else MEDIUM,
                headline=f"Broadcast storm detected ({bcast_pps:.0f} pkt/s)",
                detail=(
                    "An abnormally high rate of broadcast/multicast packets is "
                    "saturating your local network. This causes slowdowns for all "
                    "connected devices and is often caused by a misconfigured device "
                    "or a network loop."
                ),
                remediation=(
                    "Check which device is sending the most broadcasts (see Storm "
                    "Analyser tab). Disconnect it temporarily to confirm. Look for "
                    "any Ethernet cables plugged into two ports on the same switch "
                    "(network loop)."
                ),
                verify_step=(
                    "Go to Broadcast Storm in NetSentinel — the storm level "
                    "should return to CLEAN after disconnecting the culprit device."
                ),
            ))


# ── STP rogue bridge ──────────────────────────────────────────────────────────

def _correlate_stp(
    stp_bpdus: list,
    gateway_mac: Optional[str],
    findings: List[CorrelatedFinding],
) -> None:
    """Promote any rogue BPDU finding to a root-cause entry."""
    for bpdu in stp_bpdus:
        is_rogue = getattr(bpdu, "is_rogue", False)
        src_mac  = getattr(bpdu, "src_mac", "")
        verdict  = getattr(bpdu, "verdict", "")
        if is_rogue:
            findings.append(CorrelatedFinding(
                source="Rogue Bridge Detector (STP)",
                category="Rogue Network Bridge",
                severity=CRITICAL,
                headline=f"Rogue bridge detected: {src_mac}",
                detail=(
                    verdict or
                    f"Device {src_mac} is injecting Spanning Tree Protocol (STP) "
                    "frames and may have taken over as the Root Bridge. This forces "
                    "your real router into a backup role and causes 15–45 second "
                    "internet outage cycles."
                ),
                remediation=(
                    f"Unplug the Ethernet cable from {src_mac}. "
                    "If it is a mesh Wi-Fi node, switch it to wireless backhaul mode "
                    "only. If it is a switch or hub, enable Rapid STP (RSTP) and "
                    "set a lower bridge priority on your main router."
                ),
                verify_step=(
                    "Go to Rogue Bridge (STP) in NetSentinel — the device "
                    "should no longer appear in the list after disconnecting it."
                ),
            ))


# ── Logger stability ──────────────────────────────────────────────────────────

def _correlate_logger(
    log_summary,
    findings: List[CorrelatedFinding],
    reachability_hint: bool = True,
) -> None:
    """Translate long-term logger metrics into root-cause findings.

    With ``reachability_hint`` (``experimental/probe_reachability_hint``), a target that
    never answered while the internet worked is reported once as blocked on this
    network and left out of the uptime figures (modules/probe_reachability.py).
    """
    if log_summary is None:
        return

    uptime = getattr(log_summary, "uptime_pct", 100.0)
    jitter = getattr(log_summary, "avg_jitter_ms", 0.0)
    outages = getattr(log_summary, "outages", [])
    total_pings = getattr(log_summary, "total_pings", 0)

    if reachability_hint:
        from modules.probe_reachability import (
            blocked_targets_finding, uptime_excluding_blocked,
        )
        view = uptime_excluding_blocked(log_summary)
        if view.blocked:
            findings.append(blocked_targets_finding(view.blocked, "Connection Stability Monitor"))
            uptime, total_pings, outages = view.uptime_pct, view.total_pings, view.outages

    if total_pings == 0:
        return

    if uptime < 95.0:
        sev = CRITICAL if uptime < 80 else HIGH
        findings.append(CorrelatedFinding(
            source="Connection Stability Monitor",
            category="Chronic Connectivity Loss",
            severity=sev,
            headline=f"Network uptime only {uptime:.1f}% — frequent drops detected",
            detail=(
                f"Over the monitored period, {100 - uptime:.1f}% of pings failed "
                f"({len(outages)} outage(s) recorded). "
                "This level of packet loss causes video calls to freeze, buffering "
                "on streaming services, and VPN disconnections."
            ),
            remediation=(
                "Check all Ethernet cables for damage (bend them gently — a cracked "
                "cable will drop packets intermittently). Restart your router and "
                "modem. If the drops happen on Wi-Fi, try a wired connection to "
                "confirm whether the fault is in your router or ISP line."
            ),
            verify_step=(
                "NetSentinel checks your connection every minute: open Availability "
                "History to see whether the drops have stopped."
            ),
        ))

    if jitter > 20.0:
        sev = HIGH if jitter > 50 else MEDIUM
        findings.append(CorrelatedFinding(
            source="Connection Stability Monitor",
            category="High Jitter — Unstable Latency",
            severity=sev,
            headline=f"High jitter detected ({jitter:.0f} ms) — video calls will suffer",
            detail=(
                f"Average response-time variation (jitter) is {jitter:.0f} ms. "
                "Jitter above 20 ms causes poor voice and video call quality even "
                "when average speed seems fine. Common causes: Wi-Fi interference, "
                "ISP congestion, or a router that cannot handle your traffic load."
            ),
            remediation=(
                "Switch to a 5 GHz Wi-Fi channel or use a wired Ethernet cable. "
                "On your router admin page, enable QoS (Quality of Service) to "
                "prioritise video-call traffic. If jitter is only high at peak "
                "times, your ISP line may be congested — contact them."
            ),
            verify_step=(
                "Open DNS & Stability after the change to see whether the jitter is "
                "lower. Then run this check again."
            ),
        ))


# ── Diagnostics: per-check plain-English ──────────────────────────────────────

def _correlate_diagnostics(
    diag_result,
    findings: List[CorrelatedFinding],
    gateway_ip: Optional[str] = None,
) -> None:
    """Translate raw DiagnosticsResult checks into plain-English findings."""
    if diag_result is None:
        return

    # DNS failures
    dns_results = getattr(diag_result, "dns_results", [])
    dns_fails = [d for d in dns_results if getattr(d, "status", "") == "FAIL"]
    # The resolver this device uses decides. Some networks block direct queries to public
    # ones (8.8.8.8); that breaks nothing.
    own_dns = [d for d in dns_results if getattr(d, "server", "") == "System DNS"]
    if dns_fails and not any(getattr(d, "status", "") != "FAIL" for d in own_dns):
        servers = ", ".join(getattr(d, "server", "?") for d in dns_fails[:3])
        others_answer = any(getattr(d, "status", "") != "FAIL" for d in dns_results)
        findings.append(CorrelatedFinding(
            source="Network Diagnostics",
            category="DNS Resolution Failure",
            severity=HIGH,
            headline=("Website names are not found: your DNS server does not answer" if others_answer
                      else "Website names are not found: no DNS server answers"),
            detail=(
                "A DNS server turns the name of a website (google.com) into the address your "
                "device connects to. Without one every website and app looks broken, even "
                "though the internet itself works. Did not answer: " + servers + "."
            ),
            remediation=(
                "Restart your router: it usually answers these lookups for every device. If that "
                "does not help, open your router settings"
                + (f" at http://{gateway_ip}" if gateway_ip else "")
                + " and set another DNS server; the DNS Benchmark (DNS & Stability) finds the "
                "fastest on your network. This fixes every device on your network at once."
                + ("" if others_answer else " If no DNS server answers at all, test once without "
                   "your VPN or security program.")
            ),
            verify_step=(
                "Run this check again after the change. DNS & Stability also shows "
                "whether names are found again."
            ),
        ))

    # Download speed very low
    dl = getattr(diag_result, "download_mbps", -1.0)
    if 0 < dl < 5.0:
        findings.append(CorrelatedFinding(
            source="Network Diagnostics",
            category="Very Low Download Speed",
            severity=HIGH,
            headline=f"Download speed only {dl:.1f} Mbps — severely degraded",
            detail=(
                f"Measured download speed is {dl:.1f} Mbps. Streaming HD video "
                "requires at least 5 Mbps; video calls need 3–8 Mbps. "
                "This will cause severe buffering and call quality issues."
            ),
            remediation=(
                f"NetSentinel measured {dl:.1f} Mbps download on this device. "
                "Open Live Bandwidth in NetSentinel to check if other "
                "devices are using all the bandwidth. If the problem persists "
                "after a router restart, call your ISP and quote this measurement."
            ),
            verify_step=(
                "Run a new Speed Test after the change to see whether the speed is "
                "better. Then run this check again."
            ),
        ))

    # DNS leak
    leak = getattr(diag_result, "dns_leak", None)
    if leak and getattr(leak, "leak_detected", False):
        findings.append(CorrelatedFinding(
            source="Network Diagnostics",
            category="DNS Leak Detected",
            severity=MEDIUM,
            headline="DNS requests may be leaking outside your VPN",
            detail=(
                "A VPN is active, but more than one company answers your DNS "
                "queries. If one of them is your ISP, it can see every website "
                "you visit even while you are connected to the VPN."
            ),
            remediation=(
                "In your VPN client settings, enable 'DNS Leak Protection' or "
                "'Block DNS outside VPN'. Alternatively, configure your router"
                + (f" at http://{gateway_ip}" if gateway_ip else "")
                + " to use only your VPN provider's DNS servers."
            ),
            verify_step=(
                "Go to DNS & Stability in NetSentinel and run a fresh DNS leak "
                "test to confirm the leak is gone."
            ),
        ))


def _build_metrics(diag_result, log_summary) -> dict:
    """
    Surface real ping/jitter/loss/dns/download numbers for share/export
    features. Prefers log_summary (already-averaged, longer sample window);
    falls back to a one-shot average from diag_result's raw probe lists.
    """
    metrics: dict = {}

    if log_summary is not None:
        rtt = getattr(log_summary, "avg_rtt_ms", None)
        if rtt is not None:
            metrics["ping_ms"] = rtt
        jitter = getattr(log_summary, "avg_jitter_ms", None)
        if jitter is not None:
            metrics["jitter_ms"] = jitter
        dns = getattr(log_summary, "avg_dns_ms", None)
        if dns is not None:
            metrics["dns_ms"] = dns
        uptime = getattr(log_summary, "uptime_pct", None)
        if uptime is not None:
            metrics["loss_pct"] = 100.0 - uptime
    elif diag_result is not None:
        pings = [
            getattr(p, "rtt_ms", -1.0)
            for p in getattr(diag_result, "ping_results", []) or []
        ]
        if pings:
            ok = [v for v in pings if v >= 0]
            if ok:
                metrics["ping_ms"] = sum(ok) / len(ok)
            metrics["loss_pct"] = 100.0 * (len(pings) - len(ok)) / len(pings)
        dns_lat = [
            getattr(d, "latency_ms", -1.0)
            for d in getattr(diag_result, "dns_results", []) or []
            if getattr(d, "latency_ms", -1.0) >= 0
        ]
        if dns_lat:
            metrics["dns_ms"] = sum(dns_lat) / len(dns_lat)

    if diag_result is not None:
        dl = getattr(diag_result, "download_mbps", -1.0)
        if dl and dl > 0:
            metrics["download_mbps"] = dl

    return metrics


# ── Public API ────────────────────────────────────────────────────────────────

def correlate(
    diag_result=None,
    storm_result=None,
    stp_bpdus: Optional[list] = None,
    fingerprint_devices: Optional[list] = None,
    log_summary=None,
    gateway_mac: Optional[str] = None,
    gateway_ip: Optional[str] = None,
    recent_alerts: Optional[List[dict]] = None,
    layer_watch=None,
    ipv6_check=None,
    path_mtu=None,
    reachability_hint: bool = True,
) -> CorrelationResult:
    """
    Run all correlation passes and return a CorrelationResult.

    Parameters (all optional — pass whatever is available)
    ──────────────────────────────────────────────────────
    diag_result         : DiagnosticsResult from network_diagnostics.run_all()
    storm_result        : StormResult from storm_analyser.scan()
    stp_bpdus           : List[BPDUInfo] from stp_detector.scan()
    fingerprint_devices : List[DeviceInfo] from rogue_device.scan()
    log_summary         : LogSummary from network_logger
    gateway_mac         : MAC of the default gateway (str)
    recent_alerts       : List[dict] from store.get_recent_alerts() — folds in
                           already-fired MESH_DEGRADED / MODEM_SIGNAL_DROP /
                           IOT_BEHAVIOR / BASELINE_DROP alerts (V6 Sprint 5.1)
    layer_watch         : WatchResult from layer_watch.run_watch() — the
                           "keeps dropping" connection watch
    ipv6_check          : Ipv6Check from ipv6_health.check() — IPv6 fallback delay
    path_mtu            : MtuResult from path_mtu.find_path_mtu()
    reachability_hint   : ``experimental/probe_reachability_hint`` (default on): a
                           probe target that never answered while the internet
                           worked reads as blocked here, not as an outage

    Returns
    ──────
    CorrelationResult with prioritised findings and a plain-text summary.
    """
    findings: List[CorrelatedFinding] = []

    gateway_ip = gateway_ip or getattr(diag_result, "gateway_ip", None)
    trace_unanswered: frozenset = frozenset()
    if reachability_hint and diag_result is not None:
        from modules.probe_reachability import trace_target_unanswered
        trace_unanswered = trace_target_unanswered(diag_result)

    # Run each correlator pass
    isp_to_blame = _correlate_isp(diag_result, findings, gateway_ip, trace_unanswered)
    no_internet = bool(findings) and findings[0].severity != INFO
    _correlate_storm(storm_result, fingerprint_devices or [], findings)
    _correlate_stp(stp_bpdus or [], gateway_mac, findings)
    _correlate_logger(log_summary, findings, reachability_hint)
    if not no_internet:         # DNS and speed cannot be judged without a connection
        _correlate_diagnostics(diag_result, findings, gateway_ip)

    from modules.root_cause_correlator_alerts import correlate_recent_alerts
    correlate_recent_alerts(recent_alerts or [], findings)

    watch_timeline = ""
    watch_modem: List[str] = []
    if layer_watch is not None:
        from modules.layer_watch_findings import format_timeline, modem_lines, watch_findings
        findings.extend(_not_said_twice(watch_findings(layer_watch), findings, layer_watch, no_internet))
        watch_timeline = format_timeline(layer_watch)
        watch_modem = modem_lines(layer_watch)

    if ipv6_check is not None:
        from modules.ipv6_health import ipv6_findings
        findings.extend(ipv6_findings(ipv6_check))

    if path_mtu is not None:
        from modules.path_mtu import mtu_findings
        findings.extend(mtu_findings(path_mtu))

    # Sort by severity (highest first)
    findings.sort(key=lambda f: _severity_rank(f.severity), reverse=True)

    global_sev = _highest([f.severity for f in findings]) if findings else INFO

    # Build plain summary
    if not findings:
        watched = layer_watch is not None and getattr(layer_watch, "rounds", None)
        summary = (
            (f"No drops in {int(layer_watch.duration_s)} s of watching, and no other fault was found."
             if watched else "No fault was found just now.")
            + " If the problem comes and goes, run this check again while it is happening."
        )
    elif isp_to_blame and findings[0].category == "External ISP Issue":
        # The words of the "Internet Down" alert: it is the same fault.
        summary = (
            "Your internet connection is down. Your router answers, but nothing beyond it does, "
            "so the problem is between your router and your provider. Restart your modem; if that "
            "does not help, contact your provider."
        )
    else:
        more = len(findings) - 1
        summary = f"{findings[0].headline}." + (
            f" {more} other finding{'s' if more != 1 else ''} below." if more else "")

    metrics = _build_metrics(diag_result, log_summary)
    lost_syn = layer_watch.lost_syn_pct() if layer_watch is not None else None
    if lost_syn is not None:
        metrics["lost_syn_pct"] = lost_syn
    if path_mtu is not None and getattr(path_mtu, "mtu", None):
        metrics["path_mtu"] = path_mtu.mtu

    return CorrelationResult(
        findings=findings,
        global_severity=global_sev,
        plain_summary=summary,
        isp_issue_detected=isp_to_blame,
        local_issue_detected=not isp_to_blame and bool(findings),
        suppress_local_alerts=isp_to_blame,
        metrics=metrics,
        watch_timeline=watch_timeline,
        watch_modem=watch_modem,
        checked=_found_in_order(diag_result, gateway_ip, layer_watch, storm_result, stp_bpdus),
    )


def _not_said_twice(watched: List[CorrelatedFinding], findings: List[CorrelatedFinding],
                    layer_watch, no_internet: bool) -> List[CorrelatedFinding]:
    """The watch sees the same outage as the checks before it. While the internet, or DNS, was gone
    for the whole watch, its "keeps dropping" and "is sometimes slow" only blur the one answer."""
    from modules.layer_watch import CAT_DNS, CAT_SETUP_DNS
    if no_internet and layer_watch.rounds and layer_watch.failed_rounds == len(layer_watch.rounds):
        return []
    if any(f.category == "DNS Resolution Failure" for f in findings):
        return [f for f in watched if f.category not in (CAT_DNS, CAT_SETUP_DNS)]
    return watched


def _found_in_order(diag_result, gateway_ip, layer_watch, storm_result, stp_bpdus) -> List[str]:
    """What this run measured and found in order, in words."""
    pings = list(getattr(diag_result, "ping_results", None) or [])
    router = [p for p in pings if getattr(p, "host", "") == "Gateway"
              or gateway_ip and getattr(p, "ip", "") == gateway_ip]
    web_ok = any(getattr(h, "status", "") == "OK" for h in getattr(diag_result, "http_results", None) or [])
    dns_ok = any(getattr(d, "status", "") in ("OK", "SLOW")
                 for d in getattr(diag_result, "dns_results", None) or [])
    found = [
        ("your router answers", any(_answered(p) for p in router)),
        ("the internet answers", web_ok or any(_answered(p) for p in pings if p not in router)),
        ("website names are found (DNS)", dns_ok),
    ]
    # None = the check did not run, or could not listen: that says nothing about storms or loops.
    found.append(("no broadcast storm", getattr(storm_result, "storm_level", "UNKNOWN") == "CLEAN"))
    found.append(("no network loop", stp_bpdus is not None and not any(
        getattr(b, "is_rogue", False) for b in stp_bpdus)))
    return [words for words, ok in found if ok]
