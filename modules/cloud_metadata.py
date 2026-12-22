"""
Cloud Metadata Detection

Two complementary checks:

1. check_local_imds()
   Probes the well-known link-local metadata address (169.254.169.254) to detect
   whether THIS machine is running inside a cloud VM:
   - AWS IMDSv1  — plain GET /latest/meta-data/instance-id
   - AWS IMDSv2  — PUT /latest/api/token, then GET with X-aws-ec2-metadata-token header
   - Azure IMDS  — GET /metadata/instance?api-version=2021-02-01 (Metadata: true header)
   - GCP         — GET http://metadata.google.internal/computeMetadata/v1/instance/id
                   (Metadata-Flavor: Google header)

2. check_network_imds_exposure(devices)
   Checks once whether TCP port 80 on 169.254.169.254 answers on this network although
   this PC is not a cloud VM, and names the device that answered.

Both functions are safe to call offline — they use short timeouts and catch all
connection errors gracefully.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.request
from dataclasses import dataclass, field
from typing import List, Optional

from modules.utils_net import get_arp_snapshot, get_network_info, tcp_probe

_IMDS_IP   = "169.254.169.254"
_IMDS_TIMEOUT = 1.0   # seconds — fast fail if not in cloud

_log = logging.getLogger(__name__)

# Never through a proxy: the proxy server would answer from its own cloud, not this PC's.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ── Data classes ───────────────────────────────────────────────────────────────

@dataclass
class CloudMetadataResult:
    """Result of a local IMDS probe."""
    provider:    Optional[str] = None   # "AWS" / "Azure" / "GCP" / None
    instance_id: Optional[str] = None
    region:      Optional[str] = None
    account_id:  Optional[str] = None
    public_ip:   Optional[str] = None
    ami_id:      Optional[str] = None   # AWS only
    project_id:  Optional[str] = None   # GCP only
    imdsv2_enforced: Optional[bool] = None   # AWS only — True = safe
    findings: List[str] = field(default_factory=list)
    risk_level: str = "NONE"          # NONE / INFO / HIGH
    plain_verdict: str = ""


@dataclass
class NetworkExposureResult:
    """SSRF-risk result for a single device on the network."""
    device_ip:   str = ""
    device_mac:  str = ""
    hostname:    str = ""
    exposed:     bool = False
    findings: List[str] = field(default_factory=list)
    risk_level: str = "NONE"


# ── Internal helpers ───────────────────────────────────────────────────────────

def _http_get(url: str, headers: dict = None, timeout: float = _IMDS_TIMEOUT) -> Optional[str]:
    """GET url, return response body text or None on any error."""
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with _DIRECT.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def _http_put(url: str, headers: dict = None, timeout: float = _IMDS_TIMEOUT) -> Optional[str]:
    """PUT url with an empty body (used for IMDSv2 token request), return body or None."""
    try:
        req = urllib.request.Request(url, data=b"", headers=headers or {}, method="PUT")
        with _DIRECT.open(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def _tcp_connect(ip: str, port: int, timeout: float = 0.8) -> bool:
    """Return True if a TCP connection to ip:port succeeds within timeout."""
    ok, _, _ = tcp_probe(ip, port, timeout)
    return ok


# ── Local IMDS probe ───────────────────────────────────────────────────────────

def check_local_imds() -> CloudMetadataResult:
    """
    Probe all known cloud metadata endpoints to determine whether this machine
    is running inside a cloud VM.  Returns a CloudMetadataResult.

    Safe to call on bare-metal / home networks — all probes timeout in < 1 s.
    """
    result = CloudMetadataResult()

    # ── AWS IMDSv1 ─────────────────────────────────────────────────────────
    v1_url     = f"http://{_IMDS_IP}/latest/meta-data/instance-id"
    v1_body    = _http_get(v1_url)
    aws_v1_ok  = v1_body is not None and v1_body.startswith("i-")

    # ── AWS IMDSv2 ─────────────────────────────────────────────────────────
    token_url  = f"http://{_IMDS_IP}/latest/api/token"
    token      = _http_put(token_url, headers={"X-aws-ec2-metadata-token-ttl-seconds": "21600"})
    # A token is one line of base64. A captive portal or proxy that answers with a page is no AWS.
    aws_v2_ok  = bool(token and re.fullmatch(r"[A-Za-z0-9+/=_-]{20,}", token.strip()))

    if aws_v2_ok:
        v2_instance_id = _http_get(
            f"http://{_IMDS_IP}/latest/meta-data/instance-id",
            headers={"X-aws-ec2-metadata-token": token},
        )
        v2_region = _http_get(
            f"http://{_IMDS_IP}/latest/meta-data/placement/region",
            headers={"X-aws-ec2-metadata-token": token},
        )
        v2_account = _http_get(
            f"http://{_IMDS_IP}/latest/meta-data/identity-credentials/ec2/info",
            headers={"X-aws-ec2-metadata-token": token},
        )
        v2_public_ip = _http_get(
            f"http://{_IMDS_IP}/latest/meta-data/public-ipv4",
            headers={"X-aws-ec2-metadata-token": token},
        )
        v2_ami = _http_get(
            f"http://{_IMDS_IP}/latest/meta-data/ami-id",
            headers={"X-aws-ec2-metadata-token": token},
        )
        result.provider    = "AWS"
        result.instance_id = v2_instance_id
        result.region      = v2_region
        result.ami_id      = v2_ami
        result.public_ip   = v2_public_ip if (v2_public_ip and "." in v2_public_ip) else None
        # Having a token does not mean one is needed: "enforced" is the plain request failing.
        result.imdsv2_enforced = not aws_v1_ok
        if v2_account:
            try:
                acct_data = json.loads(v2_account)
                result.account_id = acct_data.get("AccountId")
            except Exception:
                pass  # non-fatal
        if not aws_v1_ok:
            result.findings.append("Requests without a session token are refused — IMDSv2 is enforced (secure).")
            result.risk_level = "INFO"

    elif aws_v1_ok:
        result.provider       = "AWS"
        result.instance_id    = v1_body.strip() if v1_body else None
        result.imdsv2_enforced = False

    if aws_v1_ok:
        result.findings.append(
            "AWS IMDSv1 accessible without a session token. "
            "IMDSv2 is NOT enforced — any application on this host can query instance metadata, "
            "including IAM role credentials. Enable IMDSv2 in EC2 instance settings."
        )
        result.risk_level = "HIGH"

    # ── Azure IMDS ─────────────────────────────────────────────────────────
    if result.provider is None:
        az_url  = (f"http://{_IMDS_IP}/metadata/instance"
                   "?api-version=2021-02-01&format=json")
        az_body = _http_get(az_url, headers={"Metadata": "true"})
        if az_body:
            try:
                az_data    = json.loads(az_body)
                compute    = az_data["compute"]
                network    = az_data.get("network", {})
                result.provider    = "Azure"
                result.instance_id = compute.get("vmId")
                result.region      = compute.get("location")
                result.account_id  = compute.get("subscriptionId")
                ifaces = network.get("interface", [])
                if ifaces:
                    public_ips = ifaces[0].get("ipv4", {}).get("ipAddress", [])
                    if public_ips:
                        result.public_ip = public_ips[0].get("publicIpAddress") or None
                result.findings.append(
                    "Azure IMDS accessible. "
                    "Managed Identity credentials may be reachable via "
                    f"http://{_IMDS_IP}/metadata/identity/oauth2/token."
                )
                result.risk_level = "INFO"
            except Exception:
                # Something answered, but not Azure: a login page, a proxy.
                _log.debug("169.254.169.254 answered with something else than Azure IMDS", exc_info=True)
                result = CloudMetadataResult()

    # ── GCP ────────────────────────────────────────────────────────────────
    if result.provider is None:
        gcp_host  = "metadata.google.internal"
        gcp_url   = f"http://{gcp_host}/computeMetadata/v1/instance/id"
        gcp_body  = _http_get(gcp_url, headers={"Metadata-Flavor": "Google"})
        if gcp_body and gcp_body.strip().isdigit():
            result.provider    = "GCP"
            result.instance_id = gcp_body.strip()
            gcp_zone = _http_get(
                f"http://{gcp_host}/computeMetadata/v1/instance/zone",
                headers={"Metadata-Flavor": "Google"},
            )
            if gcp_zone:
                result.region = gcp_zone.split("/")[-1] if "/" in gcp_zone else gcp_zone
            gcp_project = _http_get(
                f"http://{gcp_host}/computeMetadata/v1/project/project-id",
                headers={"Metadata-Flavor": "Google"},
            )
            if gcp_project:
                result.project_id = gcp_project.strip()
            result.findings.append(
                "GCP Compute Metadata accessible. "
                "Service account tokens are available at "
                f"http://{gcp_host}/computeMetadata/v1/instance/service-accounts/default/token."
            )
            result.risk_level = "INFO"

    # ── Not in cloud ────────────────────────────────────────────────────────
    if result.provider is None:
        result.plain_verdict = (
            "No cloud metadata service detected. "
            "This machine does not appear to be running inside a cloud VM."
        )
        result.risk_level = "NONE"
    else:
        if result.risk_level == "HIGH":
            result.plain_verdict = (
                f"Running on {result.provider}. "
                "WARNING: IMDSv1 (unauthenticated) is accessible — "
                "any process on this host can read IAM credentials. "
                "Enforce IMDSv2 immediately."
            )
        else:
            parts = [f"Running on {result.provider}."]
            if result.instance_id:
                parts.append(f"Instance: {result.instance_id}.")
            if result.region:
                parts.append(f"Region: {result.region}.")
            result.plain_verdict = " ".join(parts)

    return result


# ── Network IMDS exposure scan ─────────────────────────────────────────────────

def check_network_imds_exposure(devices: list) -> List[NetworkExposureResult]:
    """
    Probe 169.254.169.254:80 once from this PC and say which device answered.

    One probe is one answer, so at most one device is named: the one whose MAC the ARP
    cache holds for that address, else the gateway that passed the packet on. On a cloud
    VM the answer comes from the VM's own provider, so no device is.

    Returns a list of NetworkExposureResult — one per device given.
    """
    if not devices:
        return []
    answered = _tcp_connect(_IMDS_IP, 80, timeout=1.0)
    culprit = _imds_responder(devices) if answered and check_local_imds().provider is None else ""

    results: List[NetworkExposureResult] = []
    for device in devices:
        ip  = getattr(device, "ip", "")
        mac = getattr(device, "mac", "")
        r   = NetworkExposureResult(device_ip=ip, device_mac=mac, hostname=getattr(device, "hostname", ""))
        if culprit and ip == culprit:
            r.exposed    = True
            r.risk_level = "HIGH"
            r.findings.append(
                f"Something answers on the cloud metadata address {_IMDS_IP} through {ip} ({mac}), "
                "although this PC is not a cloud VM. A proxy or firewall can cause that; if this "
                "device is not one, find out what runs on it."
            )
        results.append(r)
    return results


def _imds_responder(devices: list) -> str:
    """IP of the listed device that answers for the metadata address, or "" when unknown."""
    try:
        mac = get_arp_snapshot().get(_IMDS_IP, "")
        for device in devices:
            if mac and (getattr(device, "mac", "") or "").lower() == mac:
                return getattr(device, "ip", "")
        return get_network_info().get("gateway") or ""
    except Exception:
        _log.debug("could not tell who answers for %s", _IMDS_IP, exc_info=True)
        return ""
