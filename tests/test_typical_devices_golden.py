"""What is it? Devices that people have at home, and what the app calls them (v2.9.3, RULE-T3).

Measured on v2.9.1: of the 50 devices in TYPICAL, 29 were right, 13 unknown and 8 wrong when the
maker was known, and 21 right, 21 unknown, 8 wrong through a real scan. A PC with an ASUS board
was the "Router / Gateway", an Echo too, a TP-Link plug a "Mesh Network Node", a MacBook an
"iPhone / iPad". Every wrong one came from the same mistake: a range of addresses belongs to a
company, not to a product (RULE-ID5).

"Unknown Device" is allowed. A wrong answer is not.
"""
from __future__ import annotations

import time

import pytest

from modules.device_classification import arbitrate, claims_from_scan
from modules.device_classifier import classify_registry_first
from modules.utils import get_offenders_path, lookup_vendor
from modules.vendor_hints import vendor_from_hostname

UNKNOWN = "Unknown Device"

HUB = {"Smart Home Hub"}
DISPLAY = {"Smart Home Hub / Display"}
SPEAKER = {"Smart Speaker"}
AUDIO = {"Smart Speaker / Audio"}
PRINTER = {"Print Server"}
CAMERA = {"IP Camera"}
BELL = {"Video Doorbell / Intercom"}
PC = {"Computer / Workstation", "Windows PC"}
MAC = {"macOS Device"}
IOS = {"iPhone / iPad"}
ANDROID = {"Android Device"}
TABLET = {"Tablet"}
WATCH = {"Wearable"}
TV = {"Smart TV"}
STREAM = {"Streaming Stick"}
TV_BOX = TV | STREAM
CONSOLE = {"Games Console"}
NAS = {"File / NAS Server"}
SERVER = {"Web / App Server"}
LINUX = {"Linux / Unix Host"}
SBC = {"Single Board Computer"}
PLUG = {"Smart Plug"}
BULB = {"Smart Bulb"}
HEAT = {"Smart Thermostat"}
IOT = {"IoT Device"}
AP = {"Wireless Access Point"}
SWITCH = {"Network Switch"}
MESH = {"Mesh Network Node"}
ROUTER = {"Router / Gateway", "Router / Firewall"}

PRIVATE = "da:12:34:56:78:%02x"      # what a phone shows a network: no maker can be read from it

# what it is: (its address, the name it gives itself, what the app may call it)
TYPICAL = {
    "Hue bridge": ("00:17:88:aa:00:23", "Philips-hue", HUB),
    "Raspberry Pi": ("b8:27:eb:12:34:56", "raspberrypi", SBC),
    "Raspberry Pi 5": ("2c:cf:67:12:34:56", "raspberrypi", SBC),
    "Synology NAS": ("00:11:32:12:34:56", "DiskStation", NAS),
    "QNAP NAS": ("24:5e:be:12:34:56", "NAS4F2A1C", NAS),
    "TrueNAS server": ("00:25:90:12:34:56", "truenas", NAS),
    "Unraid server": ("a8:a1:59:12:34:56", "Tower", PC | NAS | SERVER),
    "Proxmox server": ("00:25:90:12:34:57", "pve", SERVER),
    "virtual machine (Proxmox)": ("bc:24:11:12:34:56", "ubuntu", LINUX),
    "virtual machine (VMware)": ("00:0c:29:12:34:56", "debian", LINUX),
    "Sonos speaker": ("48:a6:b8:12:34:56", "SonosZP", AUDIO),
    "Google Nest Mini": ("f4:f5:d8:12:34:56", "Google-Nest-Mini", SPEAKER),
    "Chromecast": ("54:60:09:12:34:56", "Chromecast", STREAM),
    "Amazon Echo": ("44:65:0d:12:34:56", "amazon-1a2b3c4d5", IOT | SPEAKER),
    "iPhone": (PRIVATE % 1, "iPhone", IOS),
    "iPad": (PRIVATE % 2, "iPad", IOS | TABLET),
    "MacBook": ("a4:83:e7:12:34:56", "MacBook-Pro", MAC),
    "Apple TV": ("d0:03:4b:12:34:56", "Apple-TV", TV_BOX),
    "HomePod": ("d4:90:9c:12:34:56", "HomePod", SPEAKER),
    "Galaxy phone": (PRIVATE % 3, "Galaxy-S24", ANDROID),
    "Pixel phone": (PRIVATE % 4, "Pixel-8", ANDROID),
    "other Android phone": (PRIVATE % 5, "android-1a2b3c4d5e6f", ANDROID),
    "LG TV": ("a8:23:fe:12:34:56", "LGwebOSTV", TV),
    "Sony TV": ("fc:f1:52:12:34:56", "BRAVIA-4K-UR1", TV),
    "PlayStation 5": ("bc:60:a7:12:34:56", "PS5-123", CONSOLE),
    "Xbox": ("98:5f:d3:12:34:56", "XboxOne", CONSOLE),
    "Nintendo Switch": ("98:b6:e9:12:34:56", "", CONSOLE),
    "HP printer": ("3c:52:82:12:34:56", "NPI123456", PRINTER),
    "Brother printer": ("30:05:5c:12:34:56", "BRN30055C123456", PRINTER),
    "Canon printer": ("00:1e:8f:12:34:56", "Canon123456", PRINTER),
    "Epson printer": ("44:d2:44:12:34:56", "EPSON123456", PRINTER),
    "Shelly plug": ("84:0d:8e:12:34:56", "shelly1pm-840D8E123456", PLUG),
    "Tasmota plug": ("84:0d:8e:12:34:57", "tasmota-123457-1111", IOT | PLUG),
    "ESP board": ("24:0a:c4:12:34:56", "ESP-123456", IOT),
    "Kasa plug": ("50:c7:bf:12:34:56", "HS110", PLUG),
    "Tapo camera": ("50:c7:bf:12:34:57", "C200_123457", CAMERA),
    "IKEA hub": (PRIVATE % 6, "TRADFRI-Gateway-b072bf123456", HUB),
    "Ring doorbell": (PRIVATE % 7, "Ring-1a2b3c", BELL | CAMERA),
    "robot vacuum": (PRIVATE % 8, "roborock-vacuum-s5_miio123456", IOT),
    "UniFi access point": ("78:8a:20:12:34:56", "UAP-AC-LR", AP),
    "UniFi switch": ("78:8a:20:12:34:57", "USW-24-PoE", SWITCH),
    "FRITZ!Repeater": (PRIVATE % 9, "fritz.repeater", AP | MESH),
    "Reolink camera": ("ec:71:db:12:34:56", "Reolink", CAMERA),
    "Hikvision camera": ("44:19:b6:12:34:56", "", CAMERA),
    "PC with an ASUS board": ("04:d9:f5:12:34:56", "DESKTOP-AB12CD3", PC),
    "laptop with Intel Wi-Fi": ("a4:c3:f0:12:34:56", "LAPTOP-AB12CD3", PC),
    "Denon receiver": ("00:05:cd:12:34:56", "Denon-AVR-X2700H", AUDIO),
    "Netatmo weather station": ("70:ee:50:12:34:56", "", IOT),
    "OctoPrint": ("dc:a6:32:12:34:57", "octopi", SBC | PRINTER),
    "Kindle": ("44:65:0d:12:34:58", "kindle-1a2b3c", TABLET),
}


def _maker(mac: str, name: str) -> str:
    """The maker as a scan finds it: the address first, then the name."""
    return lookup_vendor(mac, allow_online=False) or vendor_from_hostname(name)


def _answers(mac: str, name: str, **more) -> tuple:
    """(what a scan says, what the arbiter says): the two places that name a device."""
    maker = _maker(mac, name)
    scan = classify_registry_first(mac=mac, vendor=maker, hostname=name, **more)
    return scan, arbitrate(claims_from_scan(mac=mac, vendor=maker, hostname=name, **more)).device_type


def _sorted_out(answers: dict, wanted: dict) -> tuple:
    right = {w for w, a in answers.items() if a in wanted[w]}
    unknown = {w for w, a in answers.items() if a in ("", UNKNOWN)}
    wrong = {w: a for w, a in answers.items() if w not in right | unknown}
    return right, unknown, wrong


# ── The 50 ────────────────────────────────────────────────────────────────────

def test_the_list_is_the_50_that_were_measured():
    assert len(TYPICAL) == 50


def test_no_typical_device_is_called_something_it_is_not():
    answers = {what: _answers(mac, name)[0] for what, (mac, name, _ok) in TYPICAL.items()}
    right, unknown, wrong = _sorted_out(answers, {w: ok for w, (_m, _n, ok) in TYPICAL.items()})
    assert wrong == {}
    assert len(right) >= 45, f"only {len(right)} of 50 right; unknown: {sorted(unknown)}"


def test_the_scan_and_the_arbiter_give_the_same_answer():
    """RULE-ID4: one of them writes at the scan, the other whenever a device says something.
    With two answers the type goes back and forth."""
    differ = {}
    for what, (mac, name, _ok) in {**TYPICAL, **{n: (m, n, None) for n, m in _more_names()}}.items():
        scan, arbiter = _answers(mac, name)
        if scan != arbiter:
            differ[what] = (scan, arbiter)
    assert differ == {}


def _real_scan(monkeypatch, hosts: dict, gateway=None) -> dict:
    """rogue_device.scan() with these devices on the network: {address: DeviceInfo}."""
    from modules import rogue_device as rd

    class Cached:                    # a name that was looked up a moment ago: no network needed
        def __init__(self, name):
            self.hostname, self.hostname_resolved_at = name, int(time.time())

    table = {f"192.168.1.{i + 10}": mac for i, mac in enumerate(hosts)}
    monkeypatch.setattr(rd, "_get_arp_table", lambda: list(table.items()))
    monkeypatch.setattr(rd, "_get_default_gateway", lambda: gateway)
    monkeypatch.setattr(rd, "_get_ipv6_routers", set)
    monkeypatch.setattr(rd, "measure_gateway_rtt", lambda *_a, **_k: 1.0)
    found = rd.scan(get_offenders_path(), known_devices={m: Cached(n) for m, n in hosts.items()})
    return {d.mac: d for d in found["devices"]}


def test_a_real_scan_names_them_too(monkeypatch):
    """The scan did not know the maker when it decided the type: that came later, from another
    thread, and nobody asked again. A camera without a name stayed unknown beside its maker."""
    found = _real_scan(monkeypatch, {mac: name for mac, name, _ok in TYPICAL.values()})
    answers = {what: found[mac].device_type for what, (mac, _n, _ok) in TYPICAL.items()}
    right, unknown, wrong = _sorted_out(answers, {w: ok for w, (_m, _n, ok) in TYPICAL.items()})
    assert wrong == {}
    assert len(right) >= 45, f"only {len(right)} of 50 right; unknown: {sorted(unknown)}"


# ── Names that the rules were not made from the 50 for ────────────────────────

MORE = {
    "Annas-MacBook-Air": MAC, "MacBook-Pro-2.local": MAC, "Annas-MBP": MAC, "iMac-von-Anna": MAC,
    "Mac-mini": MAC, "Mac-Studio": MAC, "Annas-iPhone": IOS, "Novas-iPad": IOS, "iPhone.fritz.box": IOS,
    "Annas-Apple-Watch": WATCH, "Galaxy-Watch4": WATCH, "Galaxy-Tab-S9": TABLET, "SM-X700": TABLET,
    "SM-S918B": ANDROID, "OnePlus-9": ANDROID, "Redmi-Note-12": ANDROID, "Pixel-Tablet": TABLET,
    "Galaxy-Book3": PC, "Toms-PC": PC, "PC-Anna": PC, "Annas-Laptop": PC, "DESKTOP-9KQ2M1P.lan": PC,
    "ThinkPad-T14": PC, "Surface-Pro": PC, "WIN-4F9A2B7C1D3": PC, "laptop-kitchen": PC,
    "ubuntu": LINUX, "fedora": LINUX, "kali": LINUX, "archlinux": LINUX,
    "proxmox": SERVER, "esxi01": SERVER, "home-server": SERVER, "ubuntu-server": SERVER,
    "print-server": PRINTER, "nas-01": NAS, "freenas.local": NAS, "unraid": NAS, "MyCloudEX2": NAS,
    "RackStation": NAS, "TS-251D": NAS, "DS920plus": NAS,
    "HP7C4D8F": PRINTER, "HP-LaserJet-M15w": PRINTER, "BRW30055C123456": PRINTER, "EPSON12AB34": PRINTER,
    "Canon12ab34": PRINTER, "ET0021B7A3091A": PRINTER, "XRX9C934E123456": PRINTER, "KM1A2B3C": PRINTER,
    "Samsung-TV": TV, "SamsungTV": TV, "LG-SmartTV": TV, "webOSTV": TV, "BRAVIA-KD-55X9000": TV,
    "Android-TV": TV, "android_tv_4k": TV, "Philips-TV": TV, "Hisense-TV": TV, "TCLRokuTV": TV,
    "Chromecast-Ultra": STREAM, "bedroom-firestick": STREAM, "SHIELD": TV_BOX,
    "Echo-Dot": SPEAKER, "kitchen-echo": SPEAKER, "Google-Home-Mini": SPEAKER, "Nest-Audio": SPEAKER,
    "Google-Nest-Hub": DISPLAY, "Nest-Hub-Max": DISPLAY, "Sonos-Beam": AUDIO, "Bose-SoundTouch": AUDIO,
    "marantz-SR6015": AUDIO, "Chromecast-Audio-Vardagsrum": AUDIO | STREAM,
    "PS4-C8208A": CONSOLE, "PlayStation-5": CONSOLE, "Xbox-SystemOS": CONSOLE, "Nintendo-Switch": CONSOLE,
    "steamdeck": CONSOLE,
    "hue-bridge": HUB, "DIRIGERA": HUB, "SmartThings-Hub": HUB, "homeassistant": HUB, "homey-pro": HUB,
    "shellyplug-s-1A2B3C": PLUG, "ShellyPlus1PM-A8032ABD1234": PLUG, "HS100": PLUG, "KP115": PLUG,
    "shellydimmer-1A2B3C": BULB, "shellyrgbw2-1A2B3C": BULB, "LIFX-Bulb": BULB, "wiz_a1b2c3": BULB,
    "shellyflood-1A2B3C": IOT, "shellyht-1A2B3C": IOT, "sonoff-1234": IOT, "wled-kitchen": IOT,
    "ESP_1A2B3C": IOT, "esp32-9C9C1F": IOT, "Roomba-3193C6": IOT, "tuya_smart": IOT,
    "ecobee": HEAT, "Nest-Thermostat": HEAT, "tado-IB01": HEAT,
    "C100_1A2B3C": CAMERA, "Tapo_C210_1234": CAMERA, "RLC-410": CAMERA, "ipcam-01": CAMERA,
    "cam-frontdoor": CAMERA, "nvr-basement": CAMERA, "WyzeCam": CAMERA, "RingDoorbell-1a": BELL,
    "U6-Pro": AP, "U7-Pro-Max": AP, "UAP-nanoHD": AP, "EAP225": AP, "RE450": AP, "EX7300": AP,
    "fritz-repeater.fritz.box": AP, "US-8-60W": SWITCH, "USW-Lite-8-PoE": SWITCH, "GS308E": SWITCH,
    "TL-SG108E": SWITCH, "deco-hall.lan": MESH, "Deco-XE75": MESH, "orbi-satellite": MESH,
    "eero-kitchen": MESH, "Velop": MESH, "google-wifi": MESH,
    "OpenWrt": ROUTER, "pfSense": ROUTER, "UDM-Pro": ROUTER, "fritz.box": ROUTER, "speedport.ip": ROUTER,
    "RT-AX88U-1234": ROUTER, "MikroTik": ROUTER,
    "octopi": SBC, "raspberrypi4": SBC, "rpi-kitchen": SBC,
}


def _more_names():
    """Each with an address that names no maker, as a phone or a new device has it."""
    return [(name, "da:00:00:00:%02x:%02x" % divmod(i, 256)) for i, name in enumerate(MORE)]


def test_other_ordinary_names_are_understood_and_none_is_wrong():
    answers = {name: _answers(mac, name)[0] for name, mac in _more_names()}
    right, unknown, wrong = _sorted_out(answers, MORE)
    assert wrong == {}
    assert unknown == set()


# ── A word in a name is not a device ──────────────────────────────────────────

_PEOPLE = ["Ernest", "Nestor", "Hubert", "Nova", "Casanova", "Halo", "Eero", "Camilla", "Jonas", "Brad",
           "Alexa", "Roku", "Cam", "Mac", "Dell", "Ring", "Decoster", "Orbin", "Nasrin", "Macey", "Ronas",
           "Echols", "Tvrtko", "Hue", "Homer", "Shelly", "Canon", "Brother", "Earth2024", "Sleep10"]
_THINGS = {"Smart Speaker", "Smart Speaker / Audio", "Smart Home Hub", "Smart Home Hub / Display", "Smart TV",
           "Mesh Network Node", "IP Camera", "File / NAS Server", "Domain Controller", "Print Server",
           "Smart Plug", "Smart Bulb", "Smart Thermostat", "Video Doorbell / Intercom", "Router / Gateway",
           "Router / Firewall", "Network Switch", "Wireless Access Point", "Streaming Stick", "IoT Device",
           "Games Console", "Web / App Server"}


@pytest.mark.parametrize("form", ["{}-PC", "{}s-Laptop", "{}-Desktop", "PC-{}", "{}s-iPhone", "{}s-MacBook-Air"])
def test_a_machine_named_after_its_owner_is_a_machine(form):
    """"Ernest-PC" was a Smart Speaker ("nest"), "Novas-dator" a mesh point, "jeep2000" a plug."""
    called = {form.format(p): _answers("da:00:00:00:00:01", form.format(p))[0] for p in _PEOPLE}
    assert {n: t for n, t in called.items() if t in _THINGS} == {}


@pytest.mark.parametrize("name", ["Novas-dator", "github-runner", "jeep2000", "greenest", "techoffice",
                                  "windshield", "earth2024", "sleep10", "decorah", "month2024", "mycampc"])
def test_a_product_word_inside_another_word_says_nothing(name):
    assert _answers("da:00:00:00:00:01", name)[0] == UNKNOWN


@pytest.mark.parametrize("name", ["DESKTOP-AB12CD3.fritz.box", "Annas-dator.fritz.box", "sdf.router", "x1.hub"])
def test_the_routers_own_domain_is_not_part_of_the_name(name):
    """On a FRITZ!Box network every name ends in .fritz.box."""
    assert vendor_from_hostname(name) == ""
    assert _answers("da:00:00:00:00:01", name)[0] in PC | {UNKNOWN}


# ── A maker is not a product ──────────────────────────────────────────────────

_MANY_PRODUCTS = {
    "Apple": "a4:83:e7:00:00:01", "Apple (was: iPhone)": "7c:6d:62:00:00:01", "Google": "f4:f5:d8:00:00:01",
    "Google (was: access point)": "30:fd:38:00:00:01", "Nest": "18:b4:30:00:00:01", "Amazon": "44:65:0d:00:00:01",
    "Amazon (was: camera)": "74:c2:46:00:00:01", "TP-Link": "50:c7:bf:00:00:01", "TP-Link (2)": "ec:08:6b:00:00:01",
    "ASUS": "04:d9:f5:00:00:01", "Netgear": "28:c6:8e:00:00:01", "Samsung": "8c:77:12:00:00:01",
    "Samsung (was: phone)": "e8:03:9a:00:00:01", "LG": "64:99:5d:00:00:01", "Sony": "ac:9b:0a:00:00:01",
    "Microsoft": "98:5f:d3:00:00:01", "HP": "3c:d9:2b:00:00:01", "HP (was: printer)": "d4:c9:ef:00:00:01",
    "Ubiquiti": "78:8a:20:00:00:01", "Ubiquiti (was: TP-Link)": "fc:ec:da:00:00:01",
}


def test_a_maker_of_many_things_gives_no_type(monkeypatch):
    called = {who: _answers(mac, "")[0] for who, mac in _MANY_PRODUCTS.items()}
    assert {w: t for w, t in called.items() if t != UNKNOWN} == {}
    found = _real_scan(monkeypatch, {mac: "" for mac in _MANY_PRODUCTS.values()})
    assert {m: d.device_type for m, d in found.items() if d.device_type != UNKNOWN} == {}
    assert all(d.vendor and d.vendor != "Unknown" for d in found.values()), "the maker is still named"
    assert {m: d.model for m, d in found.items() if d.model} == {}


@pytest.mark.parametrize("maker", ["Carlo Gavazzi Controls", "Shenzhen Engineering Co., Ltd", "Github", "Hubbell",
                                   "Canonical Group", "Robert Bosch GmbH", "BUFFALO.INC", "Sharp Corporation",
                                   "Amazon / Echo / Ring / Eero", "Rabbit Semiconductor",
                                   "Google Nest / Nest Wifi / Google Wifi Router"])
def test_part_of_a_makers_name_is_no_evidence(maker):
    """Carlo Gavazzi builds controls for factories; "arlo" made it a doorbell, as "ring" did
    with everybody in engineering."""
    from modules.device_classifier import classify
    assert classify(vendor=maker) == UNKNOWN


@pytest.mark.parametrize("mac, is_a", [
    ("98:b6:e9:00:00:01", CONSOLE), ("0c:fe:45:00:00:01", CONSOLE), ("48:a6:b8:00:00:01", AUDIO),
    ("b8:27:eb:00:00:01", SBC), ("cc:6d:a0:00:00:01", STREAM),
    # filed as "Sony Bravia TV", but registered to the PlayStation company
    ("f8:d0:ac:00:00:01", CONSOLE), ("fc:0f:e6:00:00:01", CONSOLE),
])
def test_a_maker_of_one_thing_still_does(mac, is_a):
    assert _answers(mac, "")[0] in is_a


# ── One thing has one name, whoever says it ───────────────────────────────────

def test_every_source_uses_the_same_names():
    """DHCP said "Apple Mac" and the name rules "macOS Device": the arbiter took that for a
    disagreement and halved its confidence, and one Mac could be shown as either."""
    from modules import dhcp_fingerprint, passive_observer
    from modules.device_classifier import get_all_device_types

    # no such type among the others, and nothing to confuse them with
    alone = {"", "Matter/Thread Device", "Network Switch/Router", "PXE Boot Client"}
    known = set(get_all_device_types()) | alone
    assert {hint for _p, hint, _os, _c in dhcp_fingerprint._VCI_MAP} - known == set()
    assert {hint for hint, _c in passive_observer._SSDP_HINTS.values()} - known == set()
    assert {hint for hint, _c in passive_observer._MDNS_HINTS.values()} - known == set()


@pytest.mark.parametrize("asks_for_its_address_as, name, is_a", [
    ("MacBook Pro", "Annas-MacBook-Pro", MAC),
    ("android-dhcp-14", "Galaxy-S24", ANDROID),
    ("MSFT 5.0", "DESKTOP-AB12CD3", {"Windows PC"}),
    ("MSFT 5.0 XBOX", "", CONSOLE),
    ("Linux 5.15", "ubuntu", LINUX),
])
def test_what_dhcp_says_agrees_with_the_name(asks_for_its_address_as, name, is_a):
    from modules.device_classification import claim_from_dhcp
    from modules.dhcp_fingerprint import fingerprint_vci

    claims = claims_from_scan(mac="da:00:00:00:00:01", hostname=name)
    dhcp = claim_from_dhcp(fingerprint_vci(asks_for_its_address_as))
    verdict = arbitrate([*claims, dhcp])
    assert verdict.device_type in is_a
    assert not any("conflicts" in e for e in verdict.evidence)


@pytest.mark.parametrize("name, announces, is_a", [
    ("Annas-MacBook", "_ipp._tcp", MAC),            # shares its printer
    ("LGwebOSTV", "_hap._tcp", TV),                 # works with HomeKit
    ("Toms-PC", "_smb._tcp", PC),                   # shares a folder
    ("android-1a2b3c4d5e6f", "_ipp._tcp", PRINTER), # the name says only what runs on it
    ("Vardagsrum", "_sleep-proxy._udp", {UNKNOWN}), # HomePod and Apple TV do that, not only a Mac
])
def test_what_a_device_offers_is_less_than_its_name(name, announces, is_a):
    from modules.device_classification import claim_from_passive
    from modules.passive_observer import _MDNS_HINTS, PassiveObservation

    hint, confidence = _MDNS_HINTS[announces]
    said = claim_from_passive(PassiveObservation(
        ip="192.168.1.9", mac="da:00:00:00:00:01", protocol="mdns", service_type=announces,
        device_hint=hint, confidence=confidence))
    claims = claims_from_scan(mac="da:00:00:00:00:01", hostname=name)
    assert arbitrate([*claims, *([said] if said else [])]).device_type in is_a


# ── What the risk list says about them ────────────────────────────────────────

def test_only_the_gateway_is_called_one():
    """Under the PC with the ASUS board stood "Gateway device: any misconfiguration affects all
    network traffic"."""
    from modules.rogue_device import DeviceInfo
    from modules.risk_scorer import score_devices

    router = DeviceInfo(ip="192.168.1.1", mac="a", device_type="Router / Gateway", is_gateway=True)
    second = DeviceInfo(ip="192.168.1.2", mac="b", device_type="Router / Gateway")
    texts = {a.ip: " ".join(f.impact for f in a.findings) for a in score_devices([router, second])}
    assert "Gateway device" in texts["192.168.1.1"]
    assert "Gateway device" not in texts["192.168.1.2"]


# ── Devices that are stored already ───────────────────────────────────────────

@pytest.fixture
def store(tmp_path):
    from modules.metric_store import MetricStore
    s = MetricStore(db_path=tmp_path / "home.db")
    yield s
    s.close()


def _stored_by_v292(store, mac, name, device_type, **more):
    """A row as v2.9.2 left it: its first correction ran, at generation 2."""
    store.upsert_known_device(mac, ip="192.168.1.9", hostname=name, vendor=_maker(mac, name),
                              device_type=device_type, confidence=more.pop("confidence", 0.9), ts=1_700_000_000)
    store.set_meta("identity_reenrich_generation", "2")


@pytest.mark.parametrize("mac, name, was, now", [
    ("04:d9:f5:12:34:56", "DESKTOP-AB12CD3", "Router / Gateway", PC),
    ("44:65:0d:12:34:56", "amazon-1a2b3c4d5", "Router / Gateway", IOT | SPEAKER),
    ("50:c7:bf:12:34:56", "HS110", "Mesh Network Node", PLUG),
    ("a4:83:e7:12:34:56", "MacBook-Pro", "iPhone / iPad", MAC),
    ("78:8a:20:12:34:57", "USW-24-PoE", "Router / Firewall", SWITCH),
    # nothing but the address ever said so
    ("04:d9:f5:12:34:99", "", "Router / Gateway", {UNKNOWN}),
    ("d4:90:9c:12:34:56", "Vardagsrum", "iPhone / iPad", {UNKNOWN}),
    ("f8:d0:ac:12:34:56", "", "Smart TV", CONSOLE),
    # unknown before, and its name says it now
    ("00:17:88:aa:00:23", "Philips-hue", "Unknown Device", HUB),
])
def test_a_stored_device_is_corrected_once(store, mac, name, was, now):
    from modules.device_reenrichment import reenrich_known_devices
    _stored_by_v292(store, mac, name, was)
    assert reenrich_known_devices(store).ran
    row = store.get_known_devices()[mac]
    assert row.device_type in now
    assert row.last_seen == 1_700_000_000, "a correction is not a sighting"
    assert not reenrich_known_devices(store).ran, "once per version is enough"


def test_what_the_user_set_himself_stays(store):
    from modules.device_reenrichment import reenrich_known_devices
    _stored_by_v292(store, "04:d9:f5:12:34:56", "DESKTOP-AB12CD3", "Router / Gateway")
    store.set_classification_override("04:d9:f5:12:34:56", "Router / Gateway")
    reenrich_known_devices(store)
    assert store.get_known_devices()["04:d9:f5:12:34:56"].device_type == "Router / Gateway"


def test_a_type_that_the_device_announced_itself_stays(store):
    """An ASUS router that answers "I am a gateway" is one, whatever its address says now."""
    from modules.device_reenrichment import reenrich_known_devices
    mac = "04:d9:f5:12:34:56"
    _stored_by_v292(store, mac, "", "Router / Gateway", confidence=0.85)
    store.record_device_change_event(mac, "class_changed", "Unknown Device", "Router / Gateway", "passive")
    reenrich_known_devices(store)
    assert store.get_known_devices()[mac].device_type == "Router / Gateway"


def test_your_own_router_keeps_being_the_router(store):
    from modules.device_reenrichment import reenrich_known_devices
    mac = "3c:64:cf:12:34:56"                         # a TP-Link Deco: "Mesh Network Node" by its address
    _stored_by_v292(store, mac, "", "Mesh Network Node")
    store.update_device_stability(mac, scan_count=40, ip_stability=1.0, inferred_role="gateway")
    reenrich_known_devices(store)
    assert store.get_known_devices()[mac].device_type in ROUTER | MESH


def test_the_list_from_the_last_run_is_corrected_too():
    """Devices opens with the list of the last run, from a file of its own: until the next scan it
    still showed the old type."""
    from modules.device_reenrichment import correct_restored_types
    from modules.rogue_device import DeviceInfo

    saved = [DeviceInfo(ip="192.168.1.9", mac="04:d9:f5:12:34:56", hostname="DESKTOP-AB12CD3", vendor="Asus",
                        device_type="Router / Gateway"),
             {"ip": "192.168.1.1", "mac": "04:d9:f5:00:00:01", "hostname": "", "vendor": "Asus",
              "device_type": "Router / Gateway", "is_gateway": True},
             {"ip": "192.168.1.8", "mac": "48:a6:b8:00:00:01", "hostname": "", "vendor": "Sonos",
              "device_type": "Smart Speaker / Audio"}]
    correct_restored_types(saved)
    assert saved[0].device_type in PC
    assert saved[1]["device_type"] == "Router / Gateway"
    assert saved[2]["device_type"] == "Smart Speaker / Audio"


def test_after_a_scan_the_correction_has_nothing_left_to_do(store, monkeypatch):
    """RULE-ID4: a pass that writes something else than a scan undoes it at every start."""
    from modules.device_reenrichment import reenrich_known_devices
    from modules.device_tracker import DeviceTracker

    found = _real_scan(monkeypatch, {mac: name for mac, name, _ok in TYPICAL.values()})
    DeviceTracker(store).process_scan(list(found.values()))
    before = {m: (k.vendor, k.device_type) for m, k in store.get_known_devices().items()}
    reenrich_known_devices(store, force=True)
    assert {m: (k.vendor, k.device_type) for m, k in store.get_known_devices().items()} == before


# ── How sure it is (2.9.4) ────────────────────────────────────────────────────

def _scan_where_no_device_gives_a_name(monkeypatch) -> dict:
    """Many names come from the router's list, after the scan: the next scan has only the stored one."""
    from modules import rogue_device as rd
    monkeypatch.setattr("modules.name_resolver.resolve_batch", lambda *_a, **_k: {})
    real = rd.scan

    def scan(path, known_devices):
        for row in known_devices.values():
            row.hostname_resolved_at = 0       # looked up too long ago to be used as an answer
        return real(path, known_devices=known_devices)

    monkeypatch.setattr(rd, "scan", scan)
    return _real_scan(monkeypatch, {mac: name for mac, name, _ok in TYPICAL.values()})


@pytest.mark.parametrize("who_names_them", ["the devices", "the last scan"])
def test_a_scan_says_how_sure_it_is_of_each_type(store, monkeypatch, who_names_them):
    """Inventory Changes said "Confidence: unknown" beside every type of a scan, and 0 was stored
    for each device whose name was only known from before."""
    from modules.device_tracker import DeviceTracker

    if who_names_them == "the devices":
        found = _real_scan(monkeypatch, {mac: name for mac, name, _ok in TYPICAL.values()})
    else:
        found = _scan_where_no_device_gives_a_name(monkeypatch)
        assert not any(d.hostname for d in found.values())
    named = {m: d.device_type for m, d in found.items() if d.device_type != UNKNOWN}
    assert len(named) >= 45
    assert {m: t for m, t in named.items() if not found[m].confidence} == {}
    assert not any(d.confidence for m, d in found.items() if m not in named)

    DeviceTracker(store).process_scan(list(found.values()))
    rows = store.get_known_devices()
    assert {m: rows[m].confidence for m in named} == {m: found[m].confidence for m in named}


def test_inventory_changes_shows_how_sure_the_scan_was(store, monkeypatch, qt_app):
    from ui.pages.inventory_page import InventoryPage

    mac = TYPICAL["Synology NAS"][0]
    page = InventoryPage(store=store)
    try:
        found = _real_scan(monkeypatch, {mac: "DiskStation"})
        page.set_scan_devices(list(found.values()))
        tip = page._snap_table.item(0, 7).toolTip()
        assert f"Confidence: {found[mac].confidence:.0%} (high)" in tip, tip
    finally:
        page.deleteLater()


def test_a_device_that_did_not_answer_keeps_how_sure_the_app_was(store):
    """The rows that a scan did not see come from the database, without the number it holds."""
    from ui.scan_wiring import ScanResultMixin

    mac = TYPICAL["Synology NAS"][0]
    store.upsert_known_device(mac, ip="192.168.1.9", hostname="DiskStation", vendor="Synology",
                              device_type="File / NAS Server", confidence=0.9, ts=int(time.time()) - 60)
    store.update_device_ha_info(mac, is_pinned=True)

    class Window(ScanResultMixin):
        _store = store

    rows = Window()._merge_scan_with_persistent([])
    assert [(d["mac"], d["confidence"]) for d in rows] == [(mac, 0.9)]


# ── The services of a device ──────────────────────────────────────────────────

def test_the_services_ask_only_for_types_that_exist():
    """No type is called "NAS / File Server", "Streaming Device" or "Mobile Phone": a NAS never got
    Plex, a Chromecast no Netflix, and an iPhone or a Mac no iCloud."""
    import json

    from modules import device_types
    from modules.service_mapper import get_services
    from modules.utils import get_offenders_path as _root

    real = {v for k, v in vars(device_types).items() if k.startswith("TYPE_")}
    entries = json.loads((_root().parent / "data" / "service_map.json").read_text(encoding="utf-8"))
    asked = {t for e in entries["services"] for t in e["match"]["device_types"]}
    assert asked - real == set()

    def names(device_type, vendor=""):
        return {s.name for s in get_services(device_type=device_type, vendor=vendor)}
    assert "Plex Media Server" in names("File / NAS Server")
    assert "Netflix" in names("Streaming Stick")
    assert "iCloud" in names("iPhone / iPad", "Apple") & names("macOS Device", "Apple")
