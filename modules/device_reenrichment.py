"""
device_reenrichment.py — heal existing known_device rows after an identity fix.

Every classifier, vendor-lookup and MAC-registry fix only affects what is
written NEXT. The rows a user already has keep whatever an earlier build
decided, so the install that most needed the fix is the one that does not get
it — a device mislabelled a year ago stays mislabelled until something happens
to rewrite that particular row.

Measured on the reference network at the time this was written: 8 of 34 rows
carried a vendor that disagreed with what `lookup_vendor()` answers today (one
stored "Sonos" for a device whose IEEE vendor is "Frontier Silicon Ltd", another
stored "Microsoft" for a Raspberry Pi), and 3 rows had a NULL device_type.

Two deliberate limits:

* **It blanks a label only if it knows where the label came from.** A row can
  carry a real label derived from a source this pass cannot see — a printer known
  only from an `_ipp._tcp` announcement, with no vendor and no hostname to
  re-derive it from. Replacing that with "Unknown Device" on upgrade would read
  as data loss. A label that v2.9.2 read out of the address range is no such
  thing: it said that a PC with an ASUS board is the router (RULE-ID5), and a
  scan that does not know the type never takes the old one away.
* **It never touches a user override.** A pinned classification is the user's
  answer, not a guess to be improved on.

Pure module: no PyQt import, no raw SQL — every write goes through a
MetricStore method (ARCH RULE 1).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from modules.device_classification import (
    ArbitratedClassification, arbitrate, claims_from_scan,
)
from modules.device_classifier import OWN_NAME
from modules.mac_registry import lookup as _registry_lookup
from modules.utils import get_offenders_path, lookup_vendor
from modules.vendor_hints import vendor_from_hostname

_log = logging.getLogger(__name__)

# Bumped when a change makes a re-run worthwhile. The marker stores the value
# that last ran, so an upgrade to a higher generation re-runs exactly once.
# 2 (v2.9.0): the vendor data had wrong entries, such as an iPhone or a MacBook listed as
# "Google Nest". A device that is away when the app is updated is not in the next scan.
# 3 (v2.9.3): an address range named one product, and a word inside a name was enough (RULE-ID5).
_REENRICH_GENERATION = 3
_META_KEY = "identity_reenrich_generation"

_UNINFORMATIVE = {"", "unknown device"}

# ── What v2.9.2 and earlier read out of an address, a maker or a word ─────────
# Only to recognise a stored label as one of those. Nothing is classified by these.

# type: the address ranges that were taken for it (modules/mac_registry.py of v2.9.2)
_BY_ADDRESS: Dict[str, str] = {
    "Android Device": (
        "1c:f2:9a 20:df:b9 78:bd:bc 8c:f5:a3 48:44:f7 e8:03:9a 40:0e:85 08:08:c2 a0:b4:c8 "
        "00:26:37 84:25:db 50:32:75 e8:92:a4"),
    "File / NAS Server": (
        "00:25:bc"),
    "Games Console": (
        "28:3f:69 58:48:22 10:4f:a8 00:09:fa 00:17:fa 00:1d:d8 00:25:ae 28:18:78 7c:ed:8d "
        "98:5f:d3"),
    "IP Camera": (
        "9c:28:b4 30:de:4b 74:c2:46"),
    "IoT Device": (
        "00:1a:11 08:9e:08 e4:f0:42 7c:2e:bd f8:8f:ca 9c:a2:f4 fc:ec:da"),
    "Mesh Network Node": (
        "50:c7:bf 60:32:b1 c0:4a:00 3c:64:cf 60:83:e7 d8:0d:17 f0:81:73 fc:65:de 84:1b:5e "
        "4c:60:de 10:7b:44"),
    "Network Switch": (
        "50:3e:aa ac:84:c6 f8:d1:11 9c:3d:cf 44:94:fc"),
    "Print Server": (
        "d4:c9:ef"),
    "Router / Gateway": (
        "ec:08:6b 10:27:f5 b0:be:76 90:f6:52 80:8f:1d 00:27:19 14:cc:20 b0:4e:26 54:af:97 "
        "00:17:f2 00:26:08 44:65:0d 00:1e:2a 28:c6:8e a0:04:60 20:0c:c8 00:14:6c 00:26:f2 "
        "04:d9:f5 08:60:6e 2c:4d:54 50:46:5d 70:4d:7b ac:9e:17 f8:32:e4"),
    "Security Device": (
        "f0:27:2d"),
    "Smart Display": (
        "3c:5a:b4 e8:aa:7a 94:eb:2c 34:d2:70"),
    "Smart Home Hub": (
        "d4:f5:47 f8:04:2e 34:14:5f"),
    "Smart Speaker": (
        "b0:87:c1 f4:f5:d8 48:d6:d5 f0:ef:86 54:f5:55 f0:d1:a9 28:6a:b8 04:f7:e4 00:fc:8b "
        "4c:ef:c0 fc:a6:67 40:b4:cd"),
    "Smart Speaker / Display": (
        "68:9c:70"),
    "Smart TV": (
        "8c:77:12 18:89:5b f4:7b:5e 00:12:fb 78:1f:db 50:85:69 8c:c8:f4 b0:c4:e7 4c:c9:5e "
        "7c:64:56 00:1e:75 64:99:5d c4:36:6c 10:68:3f bc:f5:ac 78:5d:c8 a8:23:fe 00:1f:6b "
        "00:26:e2 f8:d0:ac ac:9b:0a d8:d4:3c 00:01:4a f0:bf:97 fc:0f:e6 08:05:81"),
    "Smart Thermostat": (
        "18:b4:30"),
    "Streaming Stick": (
        "54:60:09 a4:77:33 b8:7b:d4 88:3d:24 dc:28:a8 2c:f0:a2 ac:3c:0b 68:37:e9 cc:6d:a0 "
        "b8:3e:59 d4:e2:2e ac:3a:7a fc:9b:09"),
    "Tablet": (
        "b4:7c:9c cc:07:ab f0:25:b7"),
    "Wearable": (
        "a8:20:66"),
    "Windows PC": (
        "7c:4d:8f 3c:d9:2b 00:1e:0b 34:64:a9 70:5a:0f a0:b3:cc f4:ce:46 10:60:4b"),
    "Wireless Access Point": (
        "64:16:66 30:fd:38 18:d6:c7 f4:ec:38 00:1f:f3 00:23:12"),
    "iPhone / iPad": (
        "7c:6d:62 a8:66:7f a4:5e:60 18:9e:fc dc:2b:61 f0:b4:79"),
    "macOS Device": (
        "8c:85:90 38:f9:d3 14:98:77"),
}

# type, part of the maker's name that was enough for it ("ring" is in "Engineering")
_BY_MAKER = (
    ("iPhone / iPad", r"apple"), ("Router / Firewall", r"ubiquiti"), ("File / NAS Server", r"buffalo|wd"),
    ("Print Server", r"sharp|canon"), ("IP Camera", r"bosch|axis"), ("Smart Home Hub", r"hub"),
    ("Video Doorbell / Intercom", r"ring|arlo|2n"), ("Industrial / ICS Device", r"abb"),
)
# type, part of the device's name that was enough for it ("nest" is in "Ernest")
_BY_WORD = (
    ("Mesh Network Node", r"eero|deco|orbi|velop|halo|nova|nest|mesh"), ("Smart Speaker", r"echo|alexa|nest|chromecast"),
    ("Smart Home Hub", r"hub"), ("Smart Home Hub / Display", r"nest"), ("Smart Plug", r"ep\d{2,3}|kp\d{2,3}"),
    ("Smart Bulb", r"shellyflood"), ("Smart Thermostat", r"th\d{4}"), ("Smart TV", r"roku|shield"),
    ("Android Device", r"android|galaxy|pixel"),
)


@dataclass
class ReenrichmentResult:
    """What the pass did, for logging and for the tests to assert on."""
    ran: bool = False
    rows_examined: int = 0
    vendors_corrected: int = 0
    types_corrected: int = 0
    stopped: bool = False   # should_stop() ended the pass early; it runs again next startup
    corrected_macs: List[str] = field(default_factory=list)   # rows that were rewritten
    changed: List[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.changed is None:
            self.changed = []


def _is_informative(device_type: str) -> bool:
    return (device_type or "").strip().lower() not in _UNINFORMATIVE


def _offender_vendors() -> Dict[str, str]:
    """OUI -> vendor label from offenders.json; the first entry listing an OUI wins."""
    try:
        with open(get_offenders_path(), encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        _log.debug("offenders list could not be read", exc_info=True)
        return {}
    vendors: Dict[str, str] = {}
    for entry in data if isinstance(data, list) else []:
        vendor = str(entry.get("vendor") or "").strip() if isinstance(entry, dict) else ""
        for oui in (entry.get("ouis") or []) if vendor else []:
            vendors.setdefault(str(oui).lower(), vendor)
    return vendors


def _scan_vendor(
    mac: str, hostname: str, offenders: Dict[str, str], allow_online: bool,
) -> str:
    """The vendor a scan writes for this device, in the scan's own order.

    rogue_device.scan() lets offenders.json override the curated table, names a
    device from its hostname before any IEEE answer, and only then does the
    Devices page's background lookup ask lookup_vendor(). Asking lookup_vendor()
    alone made this pass and every scan undo each other (R7).
    """
    label = offenders.get(mac[:8].lower(), "")
    if label:
        return label
    try:
        label = (_registry_lookup(mac) or {}).get("vendor", "") or ""
    except Exception:
        _log.debug("MAC registry lookup for %s failed", mac, exc_info=True)
        label = ""
    if not label and hostname:
        label = vendor_from_hostname(hostname)
    return label or lookup_vendor(mac, allow_online=allow_online) or ""


def _guessed(mac: str, vendor: str, hostname: str, label: str) -> bool:
    """True when v2.9.2 or earlier would have given this device this label because of its
    address, its maker or a word in its name, whatever the device itself says."""
    if mac[:8].lower() in _BY_ADDRESS.get(label, ""):
        return True
    maker, name = vendor.lower(), (hostname or "").lower()
    return any(label == kind and re.search(word, maker) for kind, word in _BY_MAKER) or any(
        label == kind and re.search(word, name) for kind, word in _BY_WORD)


def _announced(store: Any, mac: str, label: str) -> bool:
    """True when the newest event that wrote this label came from the device itself (what it
    announces, how it asks for its address) or from the router's list of mesh points."""
    if store is None:
        return False
    try:
        for ev in store.get_device_change_events(mac, limit=200):
            if ev.get("event_type") == "class_changed" and ev.get("new_value") == label:
                return ev.get("source") in ("passive", "dhcp", "mesh")
    except Exception:
        _log.debug("history of %s could not be read", mac, exc_info=True)
        return True  # not known, so the label stays
    return False


def _better_type(
    store: Any, mac: str, vendor: str, hostname: str, stored: str, *,
    is_gateway: bool = False, trust_maker: bool = False,
) -> Optional[ArbitratedClassification]:
    """The verdict that belongs in place of a stored type, or None to leave it.

    A name of its own, and the maker of one kind of thing, decide against any stored type: the
    next scan writes the same. The maker alone fills a blank (or decides with `trust_maker`,
    when the row never had a correct one). And a label that was only ever guessed goes, even if
    nothing takes its place.
    """
    claims = claims_from_scan(mac=mac, vendor=vendor, hostname=hostname, is_gateway=is_gateway)
    verdict = arbitrate(claims)
    if verdict.device_type == (stored or "Unknown Device"):
        return None
    if _is_informative(verdict.device_type) and (
            trust_maker or not _is_informative(stored)
            or any(c.device_type == verdict.device_type and c.confidence >= OWN_NAME for c in claims)):
        return verdict
    if _guessed(mac, vendor, hostname, stored) and not _announced(store, mac, stored):
        return verdict
    return None


def correct_restored_types(devices: List[Any], store: Any = None) -> None:
    """The same correction for the list that Devices opens with. It is saved in a file of its
    own, so until the next scan it still showed what the version before had said."""
    for d in devices:
        saved = d if isinstance(d, dict) else vars(d)
        try:
            mac = saved.get("mac") or ""
            verdict = _better_type(
                store, mac, saved.get("vendor") or "", saved.get("hostname") or "",
                saved.get("device_type") or "",
                is_gateway=bool(saved.get("is_gateway")) or saved.get("inferred_role") == "gateway",
            ) if mac else None
            if verdict is not None:
                saved.update(device_type=verdict.device_type, confidence=verdict.confidence)
        except Exception:
            _log.debug("a saved device was not checked: %r", d, exc_info=True)   # shown as saved


def reenrich_known_devices(
    store: Any, *, force: bool = False,
    allow_online: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
) -> ReenrichmentResult:
    """Re-run vendor lookup and classification over every known_device row.

    Returns a ReenrichmentResult; a no-op run (already done at this generation)
    returns ``ran=False`` and examines nothing.

    `allow_online` is the user's "Allow online MAC vendor lookups" setting, read
    by the caller. Off by default: this pass runs at startup over every stored
    MAC, so a default of on would send them all to api.macvendors.com.

    `should_stop` is checked before each row: the pass runs on a worker thread at
    startup, and an online lookup can block for seconds per MAC. A stopped pass
    leaves the generation marker unset, so it runs again at the next startup.
    """
    result = ReenrichmentResult()

    ran_before = False
    if not force:
        try:
            seen = store.get_meta(_META_KEY)
        except Exception:
            seen = None  # pre-v23 database or unavailable — treat as never run
        if seen is not None and str(seen) == str(_REENRICH_GENERATION):
            return result
        ran_before = seen is not None

    result.ran = True

    try:
        devices = store.get_known_devices()
    except Exception:
        return result

    offenders = _offender_vendors()
    for mac, kd in devices.items():
        if should_stop is not None and should_stop():
            result.stopped = True
            return result
        if not mac:
            continue
        result.rows_examined += 1

        # A pinned classification is the user's answer. Skip the row entirely:
        # correcting its vendor would change what the Devices page shows next
        # to a label the user deliberately fixed in place.
        try:
            if store.get_classification_override(mac):
                continue
        except Exception:
            pass  # no override support — treat as not overridden

        stored_vendor = (getattr(kd, "vendor", "") or "").strip()
        stored_type = (getattr(kd, "device_type", "") or "").strip()
        hostname = (getattr(kd, "hostname", "") or "").strip()

        # An empty answer means "no source knows this OUI" (a randomized MAC,
        # most often), never "the stored vendor is wrong".
        scan_vendor = _scan_vendor(mac, hostname, offenders, allow_online).strip()
        vendor_fix = bool(scan_vendor) and scan_vendor != stored_vendor
        effective_vendor = scan_vendor or stored_vendor

        # The stored type also comes from what scans saw (open ports, mDNS), which this
        # pass cannot see. A second pass goes by the maker only where that was wrong.
        verdict = _better_type(
            store, mac, effective_vendor, hostname, stored_type,
            is_gateway=getattr(kd, "inferred_role", None) == "gateway",
            trust_maker=vendor_fix or not ran_before,
        )

        if not vendor_fix and verdict is None:
            continue

        kwargs: dict = {}
        if vendor_fix:
            kwargs["vendor"] = scan_vendor
            result.vendors_corrected += 1
        if verdict is not None:
            kwargs["device_type"] = verdict.device_type
            kwargs["confidence"] = verdict.confidence
            result.types_corrected += 1
            result.changed.append(
                f"{mac}: {stored_type or 'None'} -> {verdict.device_type}"
            )

        # Preserve last_seen. Stamping it to now would report every corrected
        # device as just-seen -- including ones offline for days -- and that
        # feeds presence episodes and the LEFT/RECOVERED edge triggers. This is a
        # data repair, not an observation, so it must leave the timeline exactly as
        # it found it.
        try:
            _seen = int(getattr(kd, "last_seen", 0) or 0)
        except (TypeError, ValueError):
            _seen = 0
        if _seen:
            kwargs["ts"] = _seen

        try:
            store.upsert_known_device(mac, **kwargs)
        except Exception:
            continue  # one bad row must not abort the whole pass
        result.corrected_macs.append(mac)

    try:
        store.set_meta(_META_KEY, str(_REENRICH_GENERATION))
    except Exception:
        pass  # marker unavailable — the pass is idempotent, so a re-run is safe

    return result


# ── RULE-ID2: passive "Router / Gateway" labels written before the SSDP fix ───

_GATEWAY_LABEL = "Router / Gateway"
_REVERTED_LABEL = "Unknown Device"
_GATEWAY_REPAIR_META_KEY = "passive_gateway_repair"


@dataclass
class GatewayRepairResult:
    """What the repair did, for logging and for the tests to assert on."""
    ran: bool = False
    repaired: List[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.repaired is None:
            self.repaired = []


def _label_written_by_passive(store: Any, mac: str) -> bool:
    """True when the newest event that wrote the gateway label came from passive."""
    for ev in store.get_device_change_events(mac, limit=200):
        if ev.get("new_value") == _GATEWAY_LABEL:
            return ev.get("source") == "passive"
    return False  # no recorded writer — cannot attribute the label, leave it


def repair_passive_gateway_labels(store: Any) -> GatewayRepairResult:
    """Revert "Router / Gateway" labels that an SSDP M-SEARCH wrote (RULE-ID2).

    Before the parser fix, a phone or console SEARCHING for a gateway was
    recorded as one. The fix stops new writes but heals nothing: a scan that
    does not know the type leaves the stored one alone. The label also promoted
    the row's inferred_role to
    "infrastructure", which update_device_stability() never clears.

    The label goes back to "Unknown Device" at 0.0, so the next scan's evidence
    decides; a genuine router re-announces itself by NOTIFY and gets it back.

    Runs once per database (meta `passive_gateway_repair`): after the fix a
    passive gateway label comes from a real NOTIFY, and a re-run would erase it.
    The marker lives in the database itself, so the dev and installed databases
    each get their own run. It is set only when no row failed, so a locked write
    is retried at the next startup.
    """
    result = GatewayRepairResult()
    try:
        if store.get_meta(_GATEWAY_REPAIR_META_KEY) is not None:
            return result
    except Exception:
        # meta unavailable — the row checks below still bound the repair
        _log.debug("gateway repair: run-once marker unreadable", exc_info=True)

    result.ran = True
    try:
        devices = store.get_known_devices()
    except Exception:
        _log.debug("gateway repair: known_device unreadable, nothing repaired", exc_info=True)
        return result

    failed = False
    for mac, kd in devices.items():
        if (getattr(kd, "device_type", "") or "").strip() != _GATEWAY_LABEL:
            continue
        if getattr(kd, "inferred_role", None) == "gateway":
            continue  # the real gateway announces itself by NOTIFY — a true label
        try:
            if store.get_classification_override(mac):
                continue  # the user's answer, not a guess to repair
            if not _label_written_by_passive(store, mac):
                continue
            # Role before label: the label is what marks a row for repair, so a
            # failure between the two writes must leave the label for the retry.
            if getattr(kd, "inferred_role", None) == "infrastructure":
                store.clear_inferred_role(mac)
            # A data repair, not an observation: keep last_seen. Every column
            # not named here keeps its stored value (RULE-DB1).
            store.upsert_known_device(
                mac, device_type=_REVERTED_LABEL, confidence=0.0,
                ts=int(getattr(kd, "last_seen", 0) or 0) or None,
            )
            store.record_device_change_event(
                mac, "class_changed", _GATEWAY_LABEL, _REVERTED_LABEL, "repair")
        except Exception:
            # one bad row must not abort the repair for the rest
            _log.debug("gateway repair: row %s skipped", mac, exc_info=True)
            failed = True
            continue
        result.repaired.append(mac)

    if failed:
        return result
    try:
        store.set_meta(_GATEWAY_REPAIR_META_KEY, "1")
    except Exception:
        # marker unavailable — the repair runs again at the next startup
        _log.debug("gateway repair: run-once marker not written", exc_info=True)

    return result
