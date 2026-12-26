"""modules/device_classifier_rules.py — the _RULES table (RULE-T1).

Split out of device_classifier.py to keep that module inside the RULE-AH1 budget.
These tests guard the split itself: that the table still imports, still carries the
shape device_classifier.py's evaluation loop assumes, and did not lose entries on
the way across.
"""
from modules.device_classifier_rules import _RULES

# Every key the evaluation loop in device_classifier.classify_with_evidence()
# branches on. A rule carrying anything else is a typo that would silently never
# match -- the loop only ever *skips* on a key it knows.
_KNOWN_KEYS = {
    "label", "vendor_re", "hostname_re", "os_re", "ports", "any_ports", "any_ports_b",
    "vendor_gate", "platform",     # v2.9.3: "P110" is a plug only from TP-Link; "android-1a2b" says little
}


def test_rules_table_imports_and_is_non_empty():
    """79 is the count carried across the split, verified against the pre-split
    file. A ratchet, not a ceiling: adding a device signature should raise it."""
    assert isinstance(_RULES, list)
    assert len(_RULES) >= 79, "the table lost entries"


def test_every_rule_has_a_label():
    for i, rule in enumerate(_RULES):
        assert rule.get("label"), f"_RULES[{i}] has no label: {rule!r}"


def test_every_rule_has_at_least_one_discriminator():
    """A rule with only a label matches everything and would shadow the whole
    rest of the table from wherever it sits."""
    for i, rule in enumerate(_RULES):
        discriminators = set(rule) - {"label"}
        assert discriminators, f"_RULES[{i}] has no discriminator: {rule!r}"


def test_no_rule_carries_an_unrecognised_key():
    for i, rule in enumerate(_RULES):
        unknown = set(rule) - _KNOWN_KEYS
        assert not unknown, f"_RULES[{i}] has unrecognised key(s) {unknown}: {rule!r}"


def test_port_fields_are_sets_of_ints():
    """`ports` is used with .issubset() and `any_ports` with .intersection();
    a list would raise, a set of strings would silently never match."""
    for i, rule in enumerate(_RULES):
        for key in ("ports", "any_ports", "any_ports_b"):
            if key not in rule:
                continue
            assert isinstance(rule[key], set), f"_RULES[{i}][{key!r}] is not a set"
            assert all(isinstance(p, int) for p in rule[key]), \
                f"_RULES[{i}][{key!r}] holds a non-int port"


def test_regex_fields_compile():
    import re

    for i, rule in enumerate(_RULES):
        for key in ("vendor_re", "vendor_gate", "hostname_re", "os_re"):
            if key in rule:
                re.compile(rule[key])  # raises re.error on a malformed pattern


def test_the_order_is_the_order_of_evidence():
    """RULE-ID5: what it calls itself, then what it answers, then who made it."""
    def kind(rule):
        if "hostname_re" in rule:
            return 0
        return 1 if set(rule) & {"ports", "any_ports", "os_re"} else 2

    order = [kind(r) for r in _RULES]
    assert order == sorted(order)


def test_device_classifier_uses_this_table():
    """The split must not leave a second copy behind in the original module."""
    from modules import device_classifier

    assert device_classifier._RULES is _RULES


# ── R3 (regional networks §6.4): Chinese-market brands ────────────────────────
#
# Vendor strings exactly as the offline OUI database (scapy manuf) returns them.

import pytest  # noqa: E402

from modules.device_classifier import classify, classify_with_evidence  # noqa: E402

_WEB = {80}


@pytest.mark.parametrize("vendor, ports, label", [
    # Routers / gateways: only with a web admin port, like the rule they join.
    ("Hangzhou H3C Technologies Co., Limited", _WEB, "Router / Gateway"),
    ("New H3C Technologies Co., Ltd", _WEB, "Router / Gateway"),
    ("Tenda Technology Co., Ltd.", _WEB, "Router / Gateway"),
    ("Shenzhen Mercury Communication Technologies Co.,Ltd.", _WEB, "Router / Gateway"),
    ("Mercury Communication Technologies Co.,Ltd.", _WEB, "Router / Gateway"),
    ("Phicomm (Shanghai) Co., Ltd.", _WEB, "Router / Gateway"),
    ("Netis Technology Co., Ltd.", _WEB, "Router / Gateway"),
    ("Fiberhome Telecommunication Technologies Co.,LTD", _WEB, "Router / Gateway"),
    # Operator ONTs: already caught by the gateway rule — pinned, not changed.
    ("Huawei Technologies Co., Ltd.", _WEB, "Router / Gateway"),
    ("ZTE Corporation", _WEB, "Router / Gateway"),
    # Enterprise lines.
    ("New H3C Technologies Co., Ltd", {22}, "Network Switch"),
    ("Ruijie Networks Co.,LTD", {22}, "Network Switch"),
    ("Ruijie Networks Co.,LTD", set(), "Wireless Access Point"),
    # Smart home and cameras.
    ("Lumi United Technology Co., Ltd", set(), "Smart Home Hub"),
    ("Yeelink", set(), "Smart Bulb"),
    ("Beijing Roborock Technology Co., Ltd.", set(), "IoT Device"),
    ("Dreame Technology (Suzhou) Limited", set(), "IoT Device"),
    ("Dreame Innovation Technology(Suzhou) Co.,Ltd.", set(), "IoT Device"),
    ("Hangzhou Ezviz Software Co.,Ltd.", set(), "IP Camera"),
])
def test_chinese_market_vendor_is_recognised(vendor, ports, label):
    assert classify(vendor, "", ports) == label


@pytest.mark.parametrize("vendor, ports, not_label", [
    # Rule-order hazards: brands that make phones and routers stay off "router" with no web port.
    ("Huawei Device Co., Ltd.", set(), "Router / Gateway"),
    ("Beijing Xiaomi Electronics Co., Ltd.", set(), "Router / Gateway"),
    ("Tenda Technology Co., Ltd.", set(), "Router / Gateway"),
    # A same-named company that is not the Chinese router maker.
    ("Mercury Computer Systems, Inc.", _WEB, "Router / Gateway"),
])
def test_brand_without_router_evidence_is_not_a_router(vendor, ports, not_label):
    assert classify(vendor, "", ports) != not_label


@pytest.mark.parametrize("vendor, hostname, label", [
    ("Shenzhen Skyworth Digital Technology CO., Ltd", "living-room-tv", "Smart TV"),
    ("Sichuan Changhong Electric Ltd.", "living-room-tv", "Smart TV"),
    ("Konka Group Co., Ltd.", "living-room-tv", "Smart TV"),
    ("Honor Device Co., Ltd.", "android-5f1c", "Android Device"),
    ("MEIZU Technology Co., Ltd.", "android-5f1c", "Android Device"),
    ("Nubia Technology Co.,Ltd.", "android-5f1c", "Android Device"),
])
def test_tv_and_phone_brands_corroborate_their_hostname(vendor, hostname, label):
    """These brands join rules that also need a hostname, as Hisense/TCL do: the vendor
    adds confidence, it never decides the label on its own."""
    result = classify_with_evidence(vendor, hostname, set())
    assert result.device_type == label
    assert "vendor" in result.evidence
