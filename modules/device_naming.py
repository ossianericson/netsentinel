"""
modules/device_naming.py — what a device is called: smart suggestions for newly discovered
devices (S5-1), the name it gives itself, and one spelling per brand.

Pure functions, no PyQt imports, no DB writes. Callers persist an accepted
name via modules.device_tracker.save_annotations(mac, store, user_label=...).
"""

from __future__ import annotations

import re

_UNHELPFUL_HOSTNAMES = {"", "?", "unknown", "localhost"}
_UNKNOWN_TYPES = {"", "unknown device", "unknown"}

# Behind a FRITZ!Box every name ends in ".fritz.box"; only AVM's own devices are called this.
_AVM_NAME = re.compile(r"fritz\.(?:repeater|powerline|box$)")


def own_name(hostname: str) -> str:
    """The name a device gives itself, to compare with: lower case, "-" between the words, and
    without the domain, which the router adds. "TV_Anna.fritz.box" is "tv-anna"."""
    name = (hostname or "").strip().lower()
    avm = _AVM_NAME.match(name)
    if avm:
        return avm.group(0)
    if " " not in name:                     # "HP LaserJet M15w (2.0)" is a title, not an address
        name = name.split(".", 1)[0]
    return re.sub(r"[\s_]+", "-", name)


# The brand on the box, for the makers that register their ranges under several names.
_BRANDS = tuple((re.compile(pattern, re.IGNORECASE), brand) for pattern, brand in (
    (r"^tp-?link", "TP-Link"), (r"^apple\b", "Apple"), (r"^amazon\b", "Amazon"), (r"^(google|nest labs)\b", "Google"),
    (r"^sony\b", "Sony"), (r"^samsung\b", "Samsung"), (r"^lge?\b", "LG"), (r"^asus", "ASUS"),
    (r"^(hp( inc\.?)?|hewlett.packard)$", "HP"), (r"^microsoft\b", "Microsoft"), (r"^intel\b", "Intel"), (r"^dell\b", "Dell"),
    (r"^lenovo\b", "Lenovo"), (r"^netgear\b", "Netgear"), (r"^ubiquiti\b", "Ubiquiti"), (r"^avm\b", "AVM"),
    (r"^raspberry pi\b", "Raspberry Pi"), (r"^huawei\b", "Huawei"), (r"\bxiaomi\b", "Xiaomi"), (r"\bhikvision\b", "Hikvision"),
    (r"\bdahua\b", "Dahua"), (r"^reolink\b", "Reolink"), (r"^espressif\b", "Espressif"), (r"^synology\b", "Synology"),
    (r"^qnap\b", "QNAP"), (r"^seiko epson\b", "Epson"), (r"^brother\b", "Brother"), (r"^lexmark\b", "Lexmark"),
    (r"^zte\b", "ZTE"), (r"^cisco systems\b", "Cisco"), (r"linksys\b", "Linksys"), (r"^d-?link\b", "D-Link"),
    (r"^belkin\b", "Belkin"), (r"^motorola mobility\b", "Motorola"), (r"^oneplus\b", "OnePlus"), (r"^tcl\b", "TCL"),
    (r"^hisense\b", "Hisense"), (r"^panasonic\b", "Panasonic"),
))
# "Co., Ltd.", "Inc.", "GmbH" and the like, at the end
_LEGAL_FORM = re.compile(
    r"[\s,.]+(co|company|corp|corporation|inc|incorporated|incorporation|ltd|limited|llc|gmbh|ag|kg|ab|a/s|oy|b\.?v|n\.?v|s\.?a|s\.?p\.?a"
    r"|s\.?r\.?l|plc|pte|pty|srl|sas)(?=[\s,.]|$)[\s,.]*$", re.IGNORECASE)


def brand_name(vendor: str) -> str:
    """The maker as people know it. The official list has "TP-LINK TECHNOLOGIES CO.,LTD." and
    "TP-Link Corporation Limited", so one brand looked like several. Only for showing: what is
    stored, and what rules compare, keeps the full text."""
    name = re.split(r" / | \((?!trading\))", (vendor or "").strip(), maxsplit=1, flags=re.IGNORECASE)[0].strip()
    for pattern, brand in _BRANDS:
        if pattern.search(name):
            return brand
    while True:
        shorter = _LEGAL_FORM.sub("", name)
        if shorter == name or not shorter:
            return name
        name = shorter


def suggest_device_name(hostname: str, vendor: str, device_type: str) -> str:
    """Return the best-effort human-readable name for a newly seen device.

    Priority: real hostname > "vendor type" > vendor > type > generic fallback.
    """
    hostname = (hostname or "").strip()
    vendor = (vendor or "").strip()
    device_type = (device_type or "").strip()

    if hostname and hostname.lower() not in _UNHELPFUL_HOSTNAMES:
        return hostname
    if vendor and device_type and device_type.lower() not in _UNKNOWN_TYPES:
        return f"{vendor} {device_type}"
    if vendor:
        return vendor
    if device_type and device_type.lower() not in _UNKNOWN_TYPES:
        return device_type
    return "Unnamed Device"
