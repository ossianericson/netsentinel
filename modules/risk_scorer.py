"""
Automatic per-finding risk scorer.

Takes the combined output of Module 1 (device fingerprint), the port scanner,
OS fingerprint, and device-type classifier, and returns a structured
RiskAssessment for each device — with a numeric score, severity label,
plain-English impact statement, and prioritised remediation steps.

No network calls are made here; purely analytical.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


# ── Score constants ────────────────────────────────────────────────────────────

# Severity bands  (score out of 100)
CRITICAL = "CRITICAL"   # 80–100  — immediate action required
HIGH     = "HIGH"       # 60–79   — action required
MEDIUM   = "MEDIUM"     # 35–59   — review recommended
LOW      = "LOW"        # 10–34   — informational
INFO     = "INFO"       # 0–9     — no concern


def _band(score: int) -> str:
    if score >= 80: return CRITICAL
    if score >= 60: return HIGH
    if score >= 35: return MEDIUM
    if score >= 10: return LOW
    return INFO


# Per-port risk contributions
_PORT_SCORES: dict[int, tuple[int, str, str]] = {
    # port: (score_contribution, short_label, impact)
    23:    (25, "Telnet",        "Credentials transmitted in plaintext — trivially interceptable on any LAN."),
    445:   (25, "SMB",          "Windows file sharing exposed — primary vector for ransomware lateral movement (EternalBlue, WannaCry)."),
    3389:  (25, "RDP",          "Remote Desktop exposed — brute-force and BlueKeep-class exploits actively used in the wild."),
    5900:  (20, "VNC",          "Remote control port open — often unauthenticated or weakly authenticated on IoT/embedded devices."),
    7547:  (30, "CWMP/TR-069",  "ISP remote management port exposed on LAN — allows ISP (or attacker) to reconfigure device remotely."),
    1883:  (15, "MQTT",         "IoT message broker without TLS — device commands and sensor data readable by anyone on the network."),
    21:    (10, "FTP",          "File transfer in plaintext — credentials and data visible on the network."),
    5000:  ( 8, "UPnP/DevSrv",  "UPnP or development server port open — may expose internal APIs without authentication."),
    8888:  ( 8, "Jupyter/Dev",  "Jupyter or developer service — often runs without authentication; full code execution risk."),
    2375:  (30, "Docker API",   "Docker remote control without encryption or login — anyone on the network can take over the host."),
    6379:  (20, "Redis",        "Database that ships without a password — its data can often be read and changed by anyone on the network."),
    27017: (20, "MongoDB",      "Database that is often set up without a password — its data may be readable by anyone on the network."),
    4444:  (20, "Remote shell?", "Port used by remote-control and attack tools. Selenium test servers use it too, so check what is listening."),
    11211: (15, "Memcached",    "Cache without a login — its contents can be read by anyone on the network."),
    5985:  (10, "WinRM",        "Windows remote management — whoever has an account can run commands on that PC."),
    5986:  (10, "WinRM (TLS)",  "Windows remote management — whoever has an account can run commands on that PC."),
    3306:  (10, "MySQL",        "Database reachable from the whole network — only its password protects it."),
    5432:  (10, "PostgreSQL",   "Database reachable from the whole network — only its password protects it."),
    1521:  (10, "Oracle DB",    "Database reachable from the whole network — only its password protects it."),
    7001:  (10, "WebLogic",     "Application server console port — unpatched versions have been attacked in the wild."),
}

# Device type risk modifiers
_DTYPE_SCORES: dict[str, tuple[int, str]] = {
    "IP Camera":             (15, "IP cameras frequently run outdated firmware with known CVEs and default credentials."),
    "Industrial / ICS Device": (20, "ICS/OT devices are high-value targets; many have no authentication or patching mechanism."),
    "Domain Controller":      (15, "Domain Controllers are prime targets; compromise grants control of all domain-joined systems."),
    "IoT Device":             (10, "IoT devices commonly ship with default credentials and receive infrequent security updates."),
    "Smart Home Hub":          (8, "Smart home hubs aggregate control of physical devices; compromise has real-world consequences."),
}
# The router that everything goes through, whatever kind of device it is. A second router, or a
# device that is only taken for one, does not carry the traffic of the network.
_GATEWAY_SCORE = (5, "Gateway device — any misconfiguration affects all network traffic.")


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class RiskFinding:
    """A single scored risk finding for one device."""
    title: str
    score_contribution: int
    impact: str
    remediation: str


@dataclass
class RiskAssessment:
    """Complete risk profile for one device."""
    ip: str
    mac: str
    hostname: str
    vendor: str
    device_type: str
    os_family: str
    total_score: int                          # 0–100
    severity: str                             # CRITICAL / HIGH / MEDIUM / LOW / INFO
    findings: List[RiskFinding] = field(default_factory=list)
    plain_summary: str = ""
    top_remediation: str = ""
    not_testable_inputs: List[str] = field(default_factory=list)
    insufficient_data: bool = False           # True iff plain_summary is the "Insufficient data" verdict


# ── Scorer ────────────────────────────────────────────────────────────────────

def score_device(
    ip: str,
    mac: str = "",
    hostname: str = "",
    vendor: str = "",
    device_type: str = "",
    os_family: str = "",
    open_ports: Optional[List[int]] = None,
    m1_risk_level: str = "",
    known_issues: Optional[List[str]] = None,
    credential_access: bool = False,
    port_scan_not_testable: bool = False,
    os_detect_not_testable: bool = False,
    is_gateway: bool = False,
) -> RiskAssessment:
    """
    Produce a RiskAssessment for a single device.

    Parameters mirror the DeviceInfo fields from Module 1 plus the port scanner.
    credential_access: True when Login Test signed in with a *password*, which shows
        that the device accepts password logins over the network. A login with the
        user's own SSH key is how it should be, so callers leave that out.
    is_gateway: True for the router of this network, and only for it.
    """
    open_ports   = sorted({int(p) for p in open_ports or []})
    known_issues = known_issues or []
    findings: List[RiskFinding] = []
    total = 0

    # ── 1. Dangerous open ports ───────────────────────────────────────────
    for port in open_ports:
        if port in _PORT_SCORES:
            pts, label, impact = _PORT_SCORES[port]
            findings.append(RiskFinding(
                title=f"Port {port} open ({label})",
                score_contribution=pts,
                impact=impact,
                remediation=_port_remediation(port),
            ))
            total += pts

    # ── 2. Device-type modifier ───────────────────────────────────────────
    modifier = _GATEWAY_SCORE if is_gateway else _DTYPE_SCORES.get(device_type)
    if modifier:
        pts, impact = modifier
        findings.append(RiskFinding(
            title=f"Device type: {device_type or 'Router / Gateway'}",
            score_contribution=pts,
            impact=impact,
            remediation="Ensure firmware is current and default credentials are changed.",
        ))
        total += pts

    # ── 3. Module 1 OUI risk level ────────────────────────────────────────
    # UNKNOWN is "not in the list", the normal case: it is no finding. It used to score 3
    # points with the text "Vendor flagged in OUI risk database", which was not true.
    level_pts = {"HIGH": 20, "MEDIUM": 10, "LOW": 5}
    if m1_risk_level in level_pts:
        pts = level_pts[m1_risk_level]
        issue_text = "; ".join(known_issues[:2]) if known_issues else "Vendor flagged in OUI risk database."
        findings.append(RiskFinding(
            title=f"Vendor risk ({m1_risk_level}): {vendor}",
            score_contribution=pts,
            impact=issue_text,
            remediation="Review known issues for this vendor and apply recommended network segmentation.",
        ))
        total += pts

    # ── 4. Link-local address ─────────────────────────────────────────────
    if ip.startswith("169.254."):
        findings.append(RiskFinding(
            title="Link-local address (DHCP failure or rogue host)",
            score_contribution=15,
            impact="Device has no valid DHCP lease. May indicate a rogue device or DHCP exhaustion attack.",
            remediation="Investigate device identity. Check DHCP server logs for exhaustion.",
        ))
        total += 15

    # ── 5. Confirmed working login credentials (Login Test) ──────────────
    if credential_access:
        findings.append(RiskFinding(
            title="Accepts password logins over the network (Login Test credentials)",
            score_contribution=10,
            impact="Login Test signed in with a password. Anyone on the network can try passwords "
                   "against this device, so a short or reused one can be guessed.",
            remediation="Sign in with an SSH key and turn password login off on the device.",
        ))
        total += 10

    # Cap at 100
    total = min(total, 100)
    severity = _band(total)

    not_testable_inputs: List[str] = []
    if port_scan_not_testable:
        not_testable_inputs.append("Port Scan")
    if os_detect_not_testable:
        not_testable_inputs.append("OS Detection")

    # Largest first: the page's "Primary Finding" is findings[0], next to the fix for the
    # largest one.
    findings.sort(key=lambda f: f.score_contribution, reverse=True)

    # Plain summary
    insufficient_data = not findings and bool(not_testable_inputs)
    if insufficient_data:
        plain_summary = (
            f"{ip} — Insufficient data — {' and '.join(not_testable_inputs)} could not reach "
            "this device, so this is not a confirmed clean result."
        )
        top_remediation = "Re-run the scan from a network path that can reach this device."
    elif not findings:
        plain_summary = f"{ip} — No significant risks detected."
        top_remediation = "No action required."
    else:
        top = findings[0]
        plain_summary = (
            f"{ip} ({device_type or vendor}) — {severity} risk (score {total}/100). "
            f"Primary concern: {top.title}."
        )
        top_remediation = top.remediation

    return RiskAssessment(
        ip=ip, mac=mac, hostname=hostname, vendor=vendor,
        device_type=device_type, os_family=os_family,
        total_score=total, severity=severity,
        findings=findings,
        plain_summary=plain_summary,
        top_remediation=top_remediation,
        not_testable_inputs=not_testable_inputs,
        insufficient_data=insufficient_data,
    )


def score_devices(
    devices: list,
    credential_hosts: Optional[set] = None,
    port_scan_not_testable_hosts: Optional[set] = None,
    os_detect_not_testable_hosts: Optional[set] = None,
    scanned_ports: Optional[dict] = None,
) -> List[RiskAssessment]:
    """
    Score a list of DeviceInfo objects (or dicts) from Module 1.

    credential_hosts: IPs where Login Test confirmed working credentials
        (see score_device's credential_access parameter).
    port_scan_not_testable_hosts / os_detect_not_testable_hosts: IPs where the
        respective scan could not reach the device (see score_device's
        port_scan_not_testable / os_detect_not_testable parameters).
    scanned_ports: {ip: open TCP ports} from the port scans of this session. Device
        discovery itself opens no ports, so without it no port is ever scored.
    Returns assessments sorted by total_score descending.
    """
    scanned_ports = scanned_ports or {}
    credential_hosts = credential_hosts or set()
    port_scan_not_testable_hosts = port_scan_not_testable_hosts or set()
    os_detect_not_testable_hosts = os_detect_not_testable_hosts or set()
    assessments = []
    for d in devices:
        if isinstance(d, dict):
            ip = d.get("ip", "")
            assessments.append(score_device(
                ip=ip,
                mac=d.get("mac", ""),
                hostname=d.get("hostname", ""),
                vendor=d.get("vendor", ""),
                device_type=d.get("device_type", ""),
                os_family=d.get("os_family", ""),
                open_ports=[*(d.get("open_ports") or []), *scanned_ports.get(ip, ())],
                m1_risk_level=d.get("risk_level", ""),
                known_issues=d.get("known_issues", []),
                credential_access=ip in credential_hosts,
                port_scan_not_testable=ip in port_scan_not_testable_hosts,
                os_detect_not_testable=ip in os_detect_not_testable_hosts,
                is_gateway=bool(d.get("is_gateway")) or d.get("inferred_role") == "gateway",
            ))
        else:
            ip = getattr(d, "ip", "")
            assessments.append(score_device(
                ip=ip,
                mac=getattr(d, "mac", ""),
                hostname=getattr(d, "hostname", ""),
                vendor=getattr(d, "vendor", ""),
                device_type=getattr(d, "device_type", ""),
                os_family=getattr(d, "os_family", ""),
                open_ports=[*(getattr(d, "open_ports", None) or []), *scanned_ports.get(ip, ())],
                m1_risk_level=getattr(d, "risk_level", ""),
                known_issues=getattr(d, "known_issues", []) or [],
                credential_access=ip in credential_hosts,
                port_scan_not_testable=ip in port_scan_not_testable_hosts,
                os_detect_not_testable=ip in os_detect_not_testable_hosts,
                is_gateway=bool(getattr(d, "is_gateway", False)),
            ))
    return sorted(assessments, key=lambda a: a.total_score, reverse=True)


# ── Per-port remediation text ─────────────────────────────────────────────────

def _port_remediation(port: int) -> str:
    _REM = {
        23:    "Disable Telnet on the device admin panel. Use SSH instead.",
        445:   "Block TCP 445 at the network perimeter. Disable SMBv1 on all Windows hosts. Ensure patching is current.",
        3389:  "Restrict RDP access using firewall rules or VPN. Enable Network Level Authentication. Apply all Windows updates.",
        5900:  "Disable VNC if not actively used. If required, set a strong password and restrict to trusted IPs.",
        7547:  "Contact your ISP to confirm TR-069 is needed. If not, disable CWMP in your router settings.",
        1883:  "Enable TLS on the MQTT broker (port 8883). Add client authentication. Restrict broker access by IP.",
        21:    "Replace FTP with SFTP or FTPS. Disable FTP if not required.",
        5000:  "Identify the service on port 5000. Disable UPnP if not required. Restrict development servers to loopback.",
        8888:  "Add authentication to any Jupyter/dev server. Never expose notebook servers on a shared network.",
        2375:  "Close port 2375. Manage Docker over SSH, or over TLS on port 2376 with client certificates.",
        6379:  "Set a password (requirepass) and bind Redis to 127.0.0.1 unless other devices need it.",
        27017: "Turn on access control in MongoDB and bind it to 127.0.0.1 unless other devices need it.",
        4444:  "Find out which program listens on port 4444. If nobody installed it, take the device offline and scan it for malware.",
        11211: "Bind Memcached to 127.0.0.1, or block port 11211 in the device's firewall.",
        5985:  "Turn off WinRM if you don't manage that PC remotely, or limit it to the PCs that do.",
        5986:  "Turn off WinRM if you don't manage that PC remotely, or limit it to the PCs that do.",
        3306:  "Bind MySQL to 127.0.0.1 unless other devices need it, and use a strong password.",
        5432:  "Limit PostgreSQL to the devices that need it (pg_hba.conf), and use a strong password.",
        1521:  "Limit the database listener to the devices that need it, and use a strong password.",
        7001:  "Install the latest updates and limit the console to the PCs that manage it.",
    }
    return _REM.get(port, "Review whether this service needs to be accessible on the LAN. Restrict with firewall rules if not.")
