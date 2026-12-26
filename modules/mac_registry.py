"""
MAC OUI Registry — who made the device behind an address, for the makers that people have at home.

A range of addresses belongs to a company, not to a product (RULE-ID5). TP-Link builds Deco
mesh points, Archer routers, Kasa plugs and Tapo cameras, and no range tells them apart. So an
entry names the maker, and what the device is only where the maker builds one kind of thing: a
Sonos is a speaker, a PlayStation a games console. Until v2.9.2 each range named one product,
which outranked everything the device said about itself: a PC with an ASUS board was the
"Router / Gateway", an Amazon Echo too.

Usage::

    from modules.mac_registry import lookup

    lookup("48:a6:b8:ab:cd:ef")
    # {"vendor": "Sonos", "model": "", "device_type": "Smart Speaker / Audio", "product_line": ""}
    lookup("f4:f5:d8:ab:cd:ef")
    # {"vendor": "Google", "model": "", "device_type": "", "product_line": ""}

Returns an empty dict when the OUI is not in the registry (caller should fall
back to the offenders.json vendor string or raw OUI lookup).
"""

from __future__ import annotations

import re as _re
from typing import Dict

# maker, product line, what all of them are ("" when the maker builds many things), ranges
_RANGES: tuple = (
    # ── Many kinds of things ─────────────────────────────────────────────────
    ("Google", "", "",
     "54:60:09 a4:77:33 b0:87:c1 f4:f5:d8 48:d6:d5 f0:ef:86 54:f5:55 3c:5a:b4 e8:aa:7a "
     "94:eb:2c 30:fd:38 00:1a:11 9c:28:b4 1c:f2:9a 20:df:b9 d4:f5:47 08:9e:08 e4:f0:42 "
     "7c:2e:bd f8:8f:ca b8:7b:d4 88:3d:24 dc:28:a8"),
    ("Google", "Google Nest", "",
     "f0:72:ea"),
    ("Google / Nest Labs", "Google Nest", "",
     "64:16:66 18:b4:30"),
    ("TP-Link", "", "",
     "50:c7:bf 60:32:b1 c0:4a:00 3c:64:cf 60:83:e7 d8:0d:17 ec:08:6b 10:27:f5 b0:be:76 "
     "90:f6:52 80:8f:1d 00:27:19 14:cc:20 b0:4e:26 54:af:97 50:3e:aa ac:84:c6 f8:d1:11 "
     "30:de:4b 9c:a2:f4 18:d6:c7 f4:ec:38"),
    ("Ubiquiti", "", "",
     "fc:ec:da"),
    ("Apple", "", "",
     "00:17:f2 00:1f:f3 00:25:bc 00:26:08 00:23:12 68:9c:70 2c:f0:a2 ac:3c:0b f0:d1:a9 "
     "28:6a:b8 04:f7:e4 7c:6d:62 a8:66:7f 8c:85:90 a4:5e:60 18:9e:fc dc:2b:61 f0:b4:79 "
     "38:f9:d3 14:98:77 a8:20:66"),
    ("Amazon", "", "",
     "00:fc:8b 34:d2:70 4c:ef:c0 68:37:e9 b4:7c:9c f0:27:2d 74:c2:46 44:65:0d f0:81:73 "
     "fc:65:de fc:a6:67 40:b4:cd"),
    ("Samsung", "", "",
     "8c:77:12 18:89:5b f4:7b:5e 00:12:fb 78:1f:db 50:85:69 8c:c8:f4 b0:c4:e7 78:bd:bc "
     "8c:f5:a3 48:44:f7 e8:03:9a 40:0e:85 08:08:c2 a0:b4:c8 cc:07:ab f0:25:b7 f8:04:2e "
     "34:14:5f 4c:c9:5e 7c:64:56 00:26:37 84:25:db 50:32:75"),
    ("Netgear", "", "",
     "00:1e:2a 28:c6:8e 84:1b:5e a0:04:60 20:0c:c8 4c:60:de 9c:3d:cf 00:14:6c 00:26:f2 "
     "44:94:fc"),
    ("Asus", "", "",
     "04:d9:f5 08:60:6e 10:7b:44 2c:4d:54 50:46:5d 70:4d:7b ac:9e:17 f8:32:e4"),
    ("LG", "", "",
     "00:1e:75 64:99:5d c4:36:6c 10:68:3f bc:f5:ac 78:5d:c8 a8:23:fe 00:1f:6b 00:26:e2 "
     "e8:92:a4"),
    ("Sony", "", "",
     "10:4f:a8 28:3f:69 58:48:22 ac:9b:0a d8:d4:3c 00:01:4a f0:bf:97"),
    ("Microsoft", "", "",
     "00:09:fa 00:17:fa 00:1d:d8 00:25:ae 28:18:78 7c:ed:8d 98:5f:d3"),
    ("HP", "", "",
     "7c:4d:8f 3c:d9:2b 00:1e:0b 34:64:a9 70:5a:0f d4:c9:ef a0:b3:cc f4:ce:46 10:60:4b"),
    ("Roku", "", "",
     "cc:6d:a0 b8:3e:59 d4:e2:2e 08:05:81 ac:3a:7a fc:9b:09"),
    # ── One kind of thing ────────────────────────────────────────────────────
    ("Sony Interactive Entertainment", "PlayStation", "Games Console",
     "00:04:1f 00:13:15 00:1d:0d 00:15:c1 70:9e:29 a8:e3:ee bc:60:a7 c8:63:f1 0c:fe:45 "
     "d4:4c:d6 78:c8:81 f8:46:1c 00:1f:a7 f8:d0:ac fc:0f:e6"),
    ("Nintendo", "", "Games Console",
     "00:17:ab 00:1b:ea 00:1f:32 00:24:44 98:b6:e9 40:d2:8a 7c:bb:8a b8:ae:6e 78:a2:a0 "
     "58:2f:40 e0:f6:b5"),
    ("Sonos", "", "Smart Speaker / Audio",
     "b8:e9:37 5c:aa:fd 78:28:ca 94:9f:3e 48:a6:b8 34:7e:a8 54:2a:1b"),
    ("Raspberry Pi", "", "Single Board Computer",
     "b8:27:eb dc:a6:32 e4:5f:01 28:cd:c1 d8:3a:dd 2c:cf:67"),
)

# NOTE: there is deliberately no Lenovo entry. All eight ranges it used to
# carry were ODM OUIs registered to LCFC, Wistron, Intel, Dell and Sony — the
# companies that actually build or supply the hardware — not to Lenovo. An ODM
# OUI appears across many unrelated brands, so it cannot identify a maker;
# the IEEE fallback in mac_lookup.py answers those honestly instead.

# Key  : lowercase 8-char OUI  "xx:xx:xx"
# Value: dict with vendor / model / device_type / product_line
_OUI_REGISTRY: Dict[str, Dict[str, str]] = {
    oui: {"vendor": vendor, "model": line if device_type else "",
          "device_type": device_type, "product_line": line}
    for vendor, line, device_type, ouis in _RANGES for oui in ouis.split()
}


# ─────────────────────────────────────────────────────────────────────────────
# IEEE CONSISTENCY
# ─────────────────────────────────────────────────────────────────────────────
# This table is consulted BEFORE the IEEE database (classify_registry_first(),
# rogue_device.scan()) and its device_type is sticky — _apply_resolution() only
# reclassifies a device whose type is empty or "Unknown Device". So a wrong
# vendor here silently decides the device type too, and no later evidence can
# dislodge it. The table gives IEEE's company its everyday name, and a type to
# the makers of one kind of thing; it never overrides IEEE.
#
# tests/test_mac_registry.py::test_no_entry_contradicts_ieee is the real gate
# and keeps the data itself correct. The runtime pass below is a safety net for
# the case CI cannot see: a machine whose scapy DB records an assignment this
# table disagrees with. It fails open — no scapy, no validation, table as-is.

# Words that carry no identity — dropped before comparing two vendor names.
_CORP_NOISE = frozenset({
    "inc", "corp", "corporation", "co", "ltd", "limited", "llc", "gmbh",
    "sas", "ab", "plc", "bv", "nv", "sa", "kg", "ag", "pte", "pty",
    "company", "holdings", "group", "the",
})

# Where IEEE and this table use different trade names for ONE company. Only
# real corporate identity belongs here — an ODM or chip vendor whose module
# ships inside another brand's product (AzureWave, Murata, Liteon, LCFC,
# Wistron) is a different company and must never be aliased away.
_VENDOR_ALIASES = {
    "hewlett": "hp",
    "hp": "hp",
    "asustek": "asus",
    "asus": "asus",
    "lge": "lg",          # IEEE registers LG Electronics as "Lge"
}

# A dict rather than a bare bool flag: CodeQL's py/unused-global-variable is a
# per-definition result, so a `_validated = True` store inside the run-once
# guard is reported as never-read -- it cannot model the NEXT call reading it.
# Mutating a container keeps every access a load, which is true of the code's
# intent anyway (RULE-LINT6).
_validation_state: dict[str, bool] = {"done": False}


def vendor_key(name: str) -> str:
    """The single token a vendor name is identified by, alias-resolved.

    Shared by the runtime check and its test so the two cannot drift.
    """
    cleaned = _re.sub(r"[^a-z0-9]+", " ", name.lower())
    tokens = [t for t in cleaned.split() if t and t not in _CORP_NOISE]
    if not tokens:
        return ""
    return _VENDOR_ALIASES.get(tokens[0], tokens[0])


def vendors_agree(curated: str, ieee: str) -> bool:
    """True when a curated vendor is consistent with the IEEE assignment.

    An entry may name several trade names for one OUI ("Google / Nest Labs",
    "TP-Link / Ubiquiti"); agreement on any one counts, since it is not
    asserting the others exclusively. An empty IEEE name means IEEE has no
    record, which is an absence of evidence, not a contradiction.
    """
    key = vendor_key(ieee)
    if not key:
        return True
    return any(vendor_key(part) == key for part in curated.split("/"))


def _validate_against_ieee() -> None:
    """Drop any entry whose vendor contradicts scapy's bundled IEEE manuf DB.

    Runs at most once, lazily. A wrong vendor makes the entry's device_type
    wrong too — "Nintendo" -> "Games Console" is one causal chain, not two
    independent facts — so a conflicting entry is dropped whole rather than
    partially trusted.
    """
    if _validation_state["done"]:
        return
    _validation_state["done"] = True  # set first: a failed attempt must not retry on every lookup

    try:
        from scapy.all import conf as _scapy_conf   # noqa: PLC0415 — RULE-AH4 lazy
        manufdb = _scapy_conf.manufdb
    except Exception:
        return  # fail open — no IEEE data available, keep the table as authored

    for oui in list(_OUI_REGISTRY):
        query = f"{oui}:00:00:00"
        try:
            ieee = manufdb._get_manuf(query)
        except Exception:
            continue  # non-fatal — one unresolvable OUI must not void the table
        if not ieee or ieee in (query, oui):
            continue  # IEEE has no assignment on record
        if not vendors_agree(_OUI_REGISTRY[oui]["vendor"], ieee):
            del _OUI_REGISTRY[oui]


# ─────────────────────────────────────────────────────────────────────────────
# PUBLIC API
# ─────────────────────────────────────────────────────────────────────────────

def lookup(mac: str) -> Dict[str, str]:
    """
    Look up a MAC address in the registry.

    Parameters
    ----------
    mac : str
        Any common MAC format: "aa:bb:cc:dd:ee:ff", "AA-BB-CC-DD-EE-FF", etc.

    Returns
    -------
    dict with keys vendor / model / device_type / product_line,
    or empty dict if the OUI is not found.
    """
    _validate_against_ieee()
    normalised = mac.lower().replace("-", ":").replace(".", ":")
    # Handle condensed formats (aabbccddeeff)
    if ":" not in normalised and len(normalised) == 12:
        normalised = ":".join(normalised[i:i+2] for i in range(0, 12, 2))
    oui = normalised[:8]  # "xx:xx:xx"
    return dict(_OUI_REGISTRY.get(oui, {}))


def vendor_from_mac(mac: str) -> str:
    """Shortcut — return just the vendor string, or empty string."""
    return lookup(mac).get("vendor", "")


def model_from_mac(mac: str) -> str:
    """Shortcut — return just the model string, or empty string."""
    return lookup(mac).get("model", "")


def all_ouis() -> Dict[str, Dict[str, str]]:
    """Return the full registry (read-only copy)."""
    _validate_against_ieee()
    return dict(_OUI_REGISTRY)
