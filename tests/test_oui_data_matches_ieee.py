"""Every curated OUI must belong to the vendor it is filed under (trust week, D1).

offenders.json names a device's vendor AND its risk level (rogue_device.scan
overrides the IEEE vendor with it), and data/catalogue.json suggests a hardware
plugin from the gateway's OUI (hw_detect). An OUI filed under the wrong vendor
labelled real MacBooks, Intel laptops and Nintendo consoles as "Google Nest —
Risk: HIGH". This test checks both files against scapy's bundled IEEE manuf
database, with the same vendors_agree() rule mac_registry uses at runtime.

A pair listed in _KNOWN_MAKERS is a documented exception: the IEEE holder is
the brand's owner (past or present) or the contract manufacturer that builds
it, so the OUI genuinely appears on that brand's hardware. Add a pair only with
that evidence; when unsure, drop the OUI instead. A missing OUI costs one
warning, a wrong one accuses the user's own device.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.mac_registry import vendor_key, vendors_agree

ROOT = Path(__file__).resolve().parents[1]

# (curated brand key, IEEE holder key): why the IEEE holder ships this brand.
_KNOWN_MAKERS = {
    ("linksys", "cisco"): "Cisco owned Linksys 2003-2013",
    ("linksys", "belkin"): "Belkin owned Linksys 2013-2018",
    ("netgear", "pegatron"): "contract manufacturer for Netgear",
    ("netgear", "sagemcom"): "contract manufacturer for Netgear",
    ("mikrotik", "routerboard"): "MikroTik registers as Routerboard.com",
    ("zte", "arcadyan"): "contract manufacturer for ZTE CPE",
    ("zte", "liteon"): "contract manufacturer for ZTE CPE",
    ("avm", "arcadyan"): "contract manufacturer for FRITZ!Box variants",
    ("avm", "sercomm"): "contract manufacturer for FRITZ!Box variants",
    ("tp", "zioncom"): "contract manufacturer for TP-Link",
}


def _manufdb():
    try:
        from scapy.all import conf
        return conf.manufdb
    except ImportError:  # pragma: no cover - scapy is a hard dependency
        pytest.skip("scapy manuf database unavailable")


def _ieee(db, oui: str) -> str:
    query = f"{oui.lower()}:00:00:00"
    name = db._get_manuf(query)
    return "" if not name or name in (query, oui.lower()) else name


def _brand_keys(curated: str) -> set[str]:
    return {vendor_key(part) for part in curated.replace("(", "/").split("/")} - {""}


def _mismatches(rows):
    db = _manufdb()
    bad = []
    for brand, oui in rows:
        ieee = _ieee(db, oui)
        if not ieee or vendors_agree(brand, ieee):
            continue
        holder = vendor_key(ieee)
        if any((key, holder) in _KNOWN_MAKERS for key in _brand_keys(brand)):
            continue
        bad.append(f"{oui} filed under {brand!r} but IEEE assigns it to {ieee!r}")
    return bad


def _offender_rows():
    data = json.loads((ROOT / "offenders.json").read_text(encoding="utf-8"))
    return [(e["vendor"], o) for e in data for o in e.get("ouis", [])]


def _catalogue_rows():
    data = json.loads((ROOT / "data" / "catalogue.json").read_text(encoding="utf-8"))
    return [
        (p["manufacturer"], o)
        for p in data["plugins"]
        for o in (p.get("fingerprints") or {}).get("oui_prefixes", [])
    ]


def _home_automation_rows():
    from modules.ha_detector import _OUI_SIGNATURES
    brand = {"hue_bridge": "Philips", "google_nest": "Google/Nest", "smartthings": "Physical Graph"}
    return [(brand.get(s["ha_type"], s["label"]), oui) for oui, s in _OUI_SIGNATURES.items()]


def test_home_automation_ouis_belong_to_their_maker():
    """TP-Link was filed as "Amazon eero", Samsung as "Apple HomePod", Xiaomi as "Ring"."""
    assert _mismatches(_home_automation_rows()) == []


def test_offender_ouis_belong_to_their_vendor():
    assert _mismatches(_offender_rows()) == []


def test_catalogue_ouis_belong_to_their_manufacturer():
    assert _mismatches(_catalogue_rows()) == []


@pytest.mark.parametrize("rows", [_offender_rows, _catalogue_rows, _home_automation_rows],
                         ids=["offenders", "catalogue", "home_automation"])
def test_ouis_are_well_formed_unicast_and_unique(rows):
    seen: dict[str, str] = {}
    for brand, oui in rows():
        parts = oui.split(":")
        assert len(parts) == 3 and all(len(p) == 2 for p in parts), oui
        first = int(parts[0], 16)
        assert not first & 0x01, f"{oui} has the multicast bit set; it cannot be a vendor OUI"
        assert oui.lower() not in seen or seen[oui.lower()] == brand, (
            f"{oui} is listed under both {seen[oui.lower()]!r} and {brand!r}"
        )
        seen[oui.lower()] = brand


def test_known_offender_oui_still_flags_its_vendor():
    """The fix must not lose the real ones: Nest Labs and Google OUIs stay listed."""
    google = next(e for e in json.loads((ROOT / "offenders.json").read_text(encoding="utf-8"))
                  if e["vendor"].startswith("Google Nest"))
    assert {"64:16:66", "30:fd:38"} <= set(google["ouis"])
    assert google["risk_level"] == "HIGH"


def test_google_speakers_displays_and_phones_are_not_rated_high():
    """Vendor alone is not evidence: only Wi-Fi points stay HIGH; speakers and
    displays are LOW (Cast chatter); phones, cameras and thermostats carry no
    known-issue entry at all. Real STP or rogue-router behaviour is caught by
    the Rogue Bridge (STP) and IPv6 router-advert checks instead."""
    data = json.loads((ROOT / "offenders.json").read_text(encoding="utf-8"))
    level = {o: e["risk_level"] for e in data for o in e["ouis"]}
    for speaker_or_display in ("f4:f5:d8", "48:d6:d5", "3c:5a:b4", "e8:aa:7a"):
        assert level[speaker_or_display] == "LOW"
    for unrelated in ("1c:f2:9a", "20:df:b9", "18:b4:30", "9c:28:b4"):  # Pixel x2, thermostat, camera
        assert unrelated not in level


def test_scan_with_shipped_offenders_does_not_accuse_other_vendors(monkeypatch):
    """Golden case from a real home LAN: a MacBook and an Intel laptop are not Google Nests."""
    from modules.rogue_device import scan

    gw = ("192.168.68.1", "aa:bb:cc:00:00:01")
    macbook = ("192.168.68.72", "3c:22:fb:8a:11:04")   # Apple, Inc.
    intel_pc = ("192.168.68.80", "b8:9a:2a:10:20:30")  # Intel Corporate
    nest = ("192.168.68.90", "64:16:66:10:20:30")      # Nest Labs Inc. (Nest Wifi point)
    monkeypatch.setattr("modules.rogue_device._get_arp_table", lambda: [gw, macbook, intel_pc, nest])
    monkeypatch.setattr("modules.rogue_device._get_default_gateway", lambda: gw[0])
    monkeypatch.setattr("modules.rogue_device._get_ipv6_routers", lambda: set())
    monkeypatch.setattr("modules.rogue_device.measure_gateway_rtt", lambda g, **kw: 1.0)
    monkeypatch.setattr("modules.rogue_device._resolve_name", None)
    monkeypatch.setattr("modules.rogue_device._mac_registry_lookup", None)

    by_ip = {d.ip: d for d in scan(offenders_path=ROOT / "offenders.json")["devices"]}

    for ip, _mac in (macbook, intel_pc):
        assert by_ip[ip].risk_level == "CLEAN", by_ip[ip].verdict
        assert "google" not in (by_ip[ip].vendor or "").lower()
    assert by_ip[nest[0]].risk_level == "CLEAN"   # its maker is known; that is no evidence of a risk
    assert by_ip[nest[0]].vendor.startswith("Google Nest")
