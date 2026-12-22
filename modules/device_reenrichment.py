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

* **It upgrades, it never blanks.** A row can carry a real label derived from a
  source this pass cannot see — a printer known only from an `_ipp._tcp`
  announcement, with no vendor and no hostname to re-derive it from. Replacing
  that with "Unknown Device" on upgrade would read as data loss, and the next
  scan re-derives it properly anyway.
* **It never touches a user override.** A pinned classification is the user's
  answer, not a guess to be improved on.

Pure module: no PyQt import, no raw SQL — every write goes through a
MetricStore method (ARCH RULE 1).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from modules.device_classification import arbitrate, arbitrate_stable, claims_from_scan
from modules.mac_registry import lookup as _registry_lookup
from modules.utils import get_offenders_path, lookup_vendor
from modules.vendor_hints import vendor_from_hostname

_log = logging.getLogger(__name__)

# Bumped when a change makes a re-run worthwhile. The marker stores the value
# that last ran, so an upgrade to a higher generation re-runs exactly once.
# 2 (v2.9.0): the vendor data had wrong entries, such as an iPhone or a MacBook listed as
# "Google Nest". A device that is away when the app is updated is not in the next scan.
_REENRICH_GENERATION = 2
_META_KEY = "identity_reenrich_generation"

_UNINFORMATIVE = {"", "unknown device"}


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


def reenrich_known_devices(
    store: Any, *, force: bool = False, stable: bool = False,
    allow_online: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
) -> ReenrichmentResult:
    """Re-run vendor lookup and classification over every known_device row.

    Returns a ReenrichmentResult; a no-op run (already done at this generation)
    returns ``ran=False`` and examines nothing.

    `allow_online` is the user's "Allow online MAC vendor lookups" setting, read
    by the caller. Off by default: this pass runs at startup over every stored
    MAC, so a default of on would send them all to api.macvendors.com.

    `stable` selects arbitrate_stable() + best_rule scoring. The caller reads
    the QSettings flag and passes it; this module stays pure (ARCH RULE 1).
    Hysteresis matters especially here: this pass runs over the whole stored
    inventory, so without an incumbent to defend it would rewrite every row on
    the strength of a tie.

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

        _claims = claims_from_scan(
            mac=mac,
            vendor=effective_vendor,
            hostname=hostname,
            open_ports=set(),      # known_device stores neither, so this is the
            os_family="",          # vendor+hostname axis only
            is_gateway=False,
            best_rule=stable,
        )
        verdict = (
            arbitrate_stable(
                _claims, incumbent=stored_type,
                incumbent_confidence=getattr(kd, "confidence", None),
            )
            if stable else arbitrate(_claims)
        )

        # Upgrade only. An uninformative verdict never displaces a real label.
        type_fix = (
            _is_informative(verdict.device_type)
            and verdict.device_type != stored_type
        )
        # The stored type also comes from what scans saw (open ports, mDNS), which this
        # pass cannot see. A second pass corrects it only where its vendor was wrong.
        if ran_before and not vendor_fix:
            type_fix = False

        if not vendor_fix and not type_fix:
            continue

        kwargs: dict = {}
        if vendor_fix:
            kwargs["vendor"] = scan_vendor
            result.vendors_corrected += 1
        if type_fix:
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
    recorded as one. The fix stops new writes but heals nothing:
    arbitrate_stable() keeps a stored label that a scan brings no evidence
    against, and the 0.85 it was stored at outranks the vendor claim that would
    correct it. The label also promoted the row's inferred_role to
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
