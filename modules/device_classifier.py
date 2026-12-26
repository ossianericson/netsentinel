"""
Device-type classifier.

Takes the data already available after a Module 1 scan — vendor string,
hostname, open ports, OS guess — and returns a concise human-readable
device-type label such as "IP Camera", "NAS", "Smart TV", or
"Domain Controller".

No network calls are made here; this is purely a classification step
over data that has already been collected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from modules.device_classifier_rules import MESH_NAME, _RULES
from modules.device_naming import own_name


# ── Classification result type ────────────────────────────────────────────────

@dataclass
class ClassificationResult:
    """
    Rich return type from classify_with_evidence().

    device_type   : Human-readable label e.g. "Smart TV", "Games Console".
    vendor        : Vendor string passed in (may be empty).
    confidence    : 0.0–1.0 estimate of classification quality.
    evidence      : Which discriminators fired e.g. ["vendor", "hostname:bravia"].
    mac_randomized: True when the U/L bit indicates a locally administered MAC.
    """
    device_type: str
    vendor: str = ""
    confidence: float = 0.0
    evidence: list[str] = field(default_factory=list)
    mac_randomized: bool = False


def is_randomized_mac(mac: str) -> bool:
    """
    Return True when the MAC's U/L bit (second-least-significant bit of the
    first octet) is set, indicating a locally administered / OS-randomised
    address rather than a genuine burnt-in OUI.

    Accepts any common MAC format: XX:XX:XX:XX:XX:XX, XX-XX-XX-XX-XX-XX,
    XXXXXXXXXXXX, or mixed case.
    """
    normalized = mac.replace(":", "").replace("-", "").replace(".", "")
    if len(normalized) < 2:
        return False
    try:
        return bool(int(normalized[:2], 16) & 0x02)
    except ValueError:
        return False


# ── Public API ────────────────────────────────────────────────────────────────

# How much each kind of evidence is worth (RULE-ID5). A range of addresses that belongs to one
# kind of product counts 0.90 (device_classification.claim_from_registry); what the device
# announces 0.85 when it is clear and 0.40 when it is not (classify_from_observation).
OWN_NAME = 0.86         # "Annas-MacBook" shares a printer and is a Mac all the same
_PLATFORM_NAME = 0.60   # "android-1a2b3c" can be a phone or a TV: its answers count for more
_BRAND = 0.40
_BRAND_AGREES = 0.03    # beside the name, the maker only confirms it

_MESH_NAME_RE = re.compile(MESH_NAME)


def _maker(vendor: str) -> str:
    """The maker in a vendor text, without the list of products that some carry:
    "Amazon / Echo / Ring / Eero" is Amazon, and says nothing about a doorbell."""
    return re.split(r" / | \(", vendor.lower(), maxsplit=1)[0]


def classify(
    vendor: str = "",
    hostname: str = "",
    open_ports: Optional[set[int]] = None,
    os_family: str = "",
    is_gateway: bool = False,
) -> str:
    """
    Return a human-readable device-type label.

    Parameters
    ----------
    vendor      Vendor / manufacturer string (from OUI or banner).
    hostname    Reverse-DNS hostname or NetBIOS name.
    open_ports  Set of open TCP port numbers.
    os_family   OS guess string, e.g. "Windows", "Linux/macOS".
    is_gateway  When True the device is known to be the network gateway —
                bypass OUI/hostname heuristics and return the router label
                directly.  Hostname is still checked for mesh-node patterns
                so a Deco/Eero gateway gets "Mesh Network Node" rather than
                the generic "Router / Gateway".

    Returns
    -------
    A label such as "IP Camera", "NAS Server", "Windows PC", or
    "Unknown Device" if no rule matches.
    """
    return classify_with_evidence(
        vendor=vendor, hostname=hostname, open_ports=open_ports,
        os_family=os_family, is_gateway=is_gateway,
    ).device_type


def classify_with_evidence(
    vendor: str = "",
    hostname: str = "",
    open_ports: Optional[set[int]] = None,
    os_family: str = "",
    mac: str = "",
    is_gateway: bool = False,
) -> ClassificationResult:
    """
    Like classify() but returns a ClassificationResult with a confidence
    score and a list of which discriminators fired.

    Parameters
    ----------
    vendor      Vendor / manufacturer string (from OUI or banner).
    hostname    Reverse-DNS hostname or NetBIOS name.
    open_ports  Set of open TCP port numbers.
    os_family   OS guess string, e.g. "Windows", "Linux/macOS".
    mac         Raw MAC address; used to detect locally administered MACs.
    is_gateway  When True the device is known to be the network gateway —
                returns confidence=1.0 with evidence ["is_gateway"].

    Returns
    -------
    ClassificationResult — never None; falls back to device_type="Unknown Device".
    The first rule in _RULES that matches decides: they are in the order of evidence.
    """
    open_ports = set(open_ports or ())
    mac_rand = is_randomized_mac(mac) if mac else False
    name = own_name(hostname)

    if is_gateway:
        # Definitively a router, whatever chip maker (Liteon) its address belongs to.
        return ClassificationResult(
            device_type="Mesh Network Node" if _MESH_NAME_RE.search(name) else "Router / Gateway",
            vendor=vendor,
            confidence=1.0,
            evidence=["is_gateway"],
            mac_randomized=mac_rand,
        )
    v = _maker(vendor)
    o = os_family.lower()

    for rule in _RULES:
        v_re = rule.get("vendor_gate") or rule.get("vendor_re")
        v_match = bool(v and v_re and re.search(v_re, v))
        h_match = bool(name and "hostname_re" in rule and re.search(rule["hostname_re"], name))
        o_match = bool(o and "os_re" in rule and re.search(rule["os_re"], o))
        p_match = bool("ports" in rule and rule["ports"].issubset(open_ports))
        ap_match = bool("any_ports" in rule and rule["any_ports"].intersection(open_ports))

        # vendor_re is corroboration, not a hard gate, when the rule also carries
        # hostname_re/os_re: those are strong enough discriminators to stand on their own.
        # iOS/Android randomise the MAC by default, so vendor lookup returns "" on exactly the
        # device classes whose hostname rules exist -- a hostname that literally reads "iPhone"
        # must still classify correctly. any_ports-only rules stay vendor-gated: ports alone are
        # too broad a signal (80/443 open says nothing about being a router without the vendor).
        if v_re and not v_match and (
                "vendor_gate" in rule or not ("hostname_re" in rule or "os_re" in rule)):
            continue
        if "hostname_re" in rule and not h_match:
            continue
        if "os_re" in rule and not o_match:
            continue
        if "ports" in rule and not p_match:
            continue
        if "any_ports" in rule and not ap_match:
            continue
        if "any_ports_b" in rule and not rule["any_ports_b"].intersection(open_ports):
            continue

        # Rule matched — build evidence list and compute confidence
        evidence: list[str] = []
        confidence = 0.0

        if v_match:
            # The maker of a private address can only have been guessed from the name.
            evidence.append("vendor(randomized-mac-penalty)" if mac_rand else "vendor")
            if h_match:
                confidence += 0.0 if mac_rand else _BRAND_AGREES
            else:
                confidence += _BRAND / 2 if mac_rand else _BRAND
        if h_match:
            evidence.append(f"hostname:{hostname[:40]}")
            confidence += _PLATFORM_NAME if rule.get("platform") else OWN_NAME
        if o_match:
            evidence.append(f"os:{os_family}")
            confidence += 0.15
        if p_match:
            evidence.append(f"ports:{sorted(rule['ports'])}")
            confidence += 0.20
        if ap_match:
            matched_p = rule["any_ports"].intersection(open_ports)
            evidence.append(f"any-ports:{sorted(matched_p)}")
            confidence += 0.15
        if mac_rand:
            evidence.append("randomized-mac")

        return ClassificationResult(
            device_type=rule["label"],
            vendor=vendor,
            confidence=round(min(1.0, confidence), 2),
            evidence=evidence,
            mac_randomized=mac_rand,
        )

    fallback_evidence: list[str] = ["no-rule-matched"]
    if mac_rand:
        fallback_evidence.append("randomized-mac")
    return ClassificationResult(
        device_type="Unknown Device",
        vendor=vendor,
        confidence=0.0,
        evidence=fallback_evidence,
        mac_randomized=mac_rand,
    )


def classify_from_observation(obs: object) -> ClassificationResult:
    """
    Return a ClassificationResult derived directly from a PassiveObservation.

    The observation's device_hint is already a resolved label (produced by the
    SSDP/mDNS classification tables), so we wrap it without further heuristics.
    Confidence is mapped from the string flag: "high" → 0.85, "low" → 0.40.
    """
    hint = getattr(obs, "device_hint", "") or ""
    confidence_str = getattr(obs, "confidence", "low")
    protocol = getattr(obs, "protocol", "")
    service_type = getattr(obs, "service_type", "")

    if not hint:
        return ClassificationResult(
            device_type="Unknown Device",
            confidence=0.0,
            evidence=[f"passive-{protocol}:no-hint"],
        )

    confidence = 0.85 if confidence_str == "high" else 0.40
    evidence = [f"passive-{protocol}:{service_type}"]
    return ClassificationResult(
        device_type=hint,
        confidence=confidence,
        evidence=evidence,
    )


def get_all_device_types() -> list:
    """Return sorted list of all valid device type labels for the UI dropdown."""
    types: set = {rule["label"] for rule in _RULES}
    types.update(["Router / Gateway", "Mesh Network Node", "Unknown Device"])
    return sorted(types)


def classify_registry_first(
    mac: str = "",
    vendor: str = "",
    hostname: str = "",
    open_ports: Optional[set[int]] = None,
    os_family: str = "",
    is_gateway: bool = False,
) -> str:
    """
    Unified registry-first classification entry point.

    Consults modules.mac_registry.lookup(mac) first — it names a type only for
    makers of one kind of thing (a Sonos is a speaker whatever it is called) —
    and falls back to classify() otherwise. The same order as
    device_classification.arbitrate(claims_from_scan()), which decides again
    whenever the device says something (RULE-ID4).
    """
    if mac:
        from modules.mac_registry import lookup as _mac_lookup
        device_type = _mac_lookup(mac).get("device_type", "")
        if device_type:
            return device_type
    return classify(
        vendor=vendor, hostname=hostname, open_ports=open_ports,
        os_family=os_family, is_gateway=is_gateway,
    )


def classify_device(device, is_gateway: bool = False) -> str:
    """
    Convenience wrapper that accepts a DeviceInfo dataclass instance or a
    plain dict (as returned by Module 1) and calls classify().
    """
    if isinstance(device, dict):
        vendor    = device.get("vendor", "")
        hostname  = device.get("hostname", "")
        os_family = device.get("os_family", "")
        ports     = set(device.get("open_ports", []))
    else:
        vendor    = getattr(device, "vendor",    "")
        hostname  = getattr(device, "hostname",  "")
        os_family = getattr(device, "os_family", "")
        ports     = set(getattr(device, "open_ports", []) or [])

    return classify(vendor=vendor, hostname=hostname,
                    open_ports=ports, os_family=os_family,
                    is_gateway=is_gateway)
