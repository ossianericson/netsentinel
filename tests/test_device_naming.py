"""Tests for modules/device_naming.py (S5-1)."""

import pytest

from modules.device_naming import brand_name, own_name, suggest_device_name


def test_prefers_real_hostname():
    assert suggest_device_name("kitchen-tv", "Sony", "Smart TV") == "kitchen-tv"


def test_falls_back_to_vendor_and_type():
    assert suggest_device_name("", "Sony", "Smart TV") == "Sony Smart TV"


def test_unknown_hostname_treated_as_missing():
    assert suggest_device_name("unknown", "Apple", "Smart Speaker") == "Apple Smart Speaker"


def test_falls_back_to_vendor_only():
    assert suggest_device_name("", "Apple", "") == "Apple"


def test_falls_back_to_type_only():
    assert suggest_device_name("", "", "Smart TV") == "Smart TV"


def test_unknown_device_type_not_used_alone():
    assert suggest_device_name("", "", "Unknown Device") == "Unnamed Device"


def test_generic_fallback_when_nothing_useful():
    assert suggest_device_name("", "", "") == "Unnamed Device"


def test_strips_whitespace():
    assert suggest_device_name("  my-laptop  ", "", "") == "my-laptop"


# ── The name a device gives itself (RULE-ID5) ─────────────────────────────────

@pytest.mark.parametrize("hostname, name", [
    ("Annas-iPad.fritz.box", "annas-ipad"),
    ("android_tv_4k.lan", "android-tv-4k"),
    ("Living Room TV", "living-room-tv"),
    ("HP LaserJet M15w (2.0)", "hp-laserjet-m15w-(2.0)"),     # a title, no address
    ("fritz.box", "fritz.box"),                               # AVM's own devices are called this
    ("fritz.repeater", "fritz.repeater"),
    ("fritz.repeater.fritz.box", "fritz.repeater"),
    ("fritz.lan", "fritz"),                                   # a person is not
    ("speedport.ip", "speedport"),
    ("", ""), (None, ""), ("  NAS-01 ", "nas-01"),
])
def test_own_name_leaves_out_what_the_router_added(hostname, name):
    assert own_name(hostname) == name


# ── One brand, one spelling ───────────────────────────────────────────────────

@pytest.mark.parametrize("brand, spellings", [
    ("TP-Link", ["TP-Link", "TP-Link Corporation Limited", "TP-LINK TECHNOLOGIES CO.,LTD.", "TP-Link Systems Inc",
                 "TP-Link (Deco mesh / RE series extenders)"]),
    ("Apple", ["Apple", "Apple, Inc.", "Apple Inc. (HomePod / AirPort / AirPort Extreme)"]),
    ("Amazon", ["Amazon Technologies Inc.", "Amazon / Echo / Ring / Eero"]),
    ("Google", ["Google", "Google, Inc.", "Google LLC", "Nest Labs Inc.", "Google / Nest Labs",
                "Google Nest / Nest Wifi / Google Wifi Router", "Google Chromecast / Google Home / Cast Audio"]),
    ("Sony", ["Sony", "Sony Corporation", "Sony Interactive Entertainment", "Sony Interactive Entertainment Inc."]),
    ("Samsung", ["Samsung Electronics Co.,Ltd", "SAMSUNG ELECTRO-MECHANICS(THAILAND)"]),
    ("LG", ["LG", "LG Electronics (Mobile Communications)", "LG Innotek", "Lge"]),
    ("ASUS", ["Asus", "ASUSTek COMPUTER INC."]),
    ("HP", ["HP", "HP Inc.", "Hewlett Packard"]),
    ("Raspberry Pi", ["Raspberry Pi", "Raspberry Pi Trading Ltd", "Raspberry Pi (Trading) Ltd", "Raspberry Pi Foundation"]),
    ("Intel", ["Intel Corporate"]), ("Netgear", ["NETGEAR", "Netgear (Orbi / Nighthawk mesh)"]),
    ("Ubiquiti", ["Ubiquiti Inc", "Ubiquiti Networks Inc.", "Ubiquiti (UniFi AP / AmpliFi)"]),
    ("Hikvision", ["Hangzhou Hikvision Digital Technology Co.,Ltd."]), ("Espressif", ["Espressif Inc."]),
])
def test_one_brand_has_one_spelling(brand, spellings):
    assert {brand_name(s) for s in spellings} == {brand}


@pytest.mark.parametrize("registered, shown", [
    ("Murata Manufacturing Co., Ltd.", "Murata Manufacturing"), ("AzureWave Technology Inc.", "AzureWave Technology"),
    ("Frontier Silicon Ltd", "Frontier Silicon"), ("Bang & Olufsen A/S", "Bang & Olufsen"),
    ("Hewlett Packard Enterprise", "Hewlett Packard Enterprise"),      # servers and switches, another company
    ("Applied Signal Corp", "Applied Signal"), ("HP Tuners LLC", "HP Tuners"), ("Company", "Company"), ("Unknown", "Unknown"), ("", ""), (None, ""),
])
def test_other_makers_lose_only_their_legal_form(registered, shown):
    assert brand_name(registered) == shown
