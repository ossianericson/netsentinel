"""A warning needs evidence from this network, never only the maker of a device (v2.9.4, RULE-T3).

offenders.json rates devices by their address range: every Nest Wifi was HIGH, every Echo and many
Apple devices MEDIUM. A home with a mesh was yellow and red on the first scan, with nothing wrong.
"""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest

from modules.rogue_device import scan
from modules.utils import get_offenders_path

ROUTER = ("192.168.1.1", "3c:64:cf:00:00:01")          # a range that is in offenders.json
NEST_WIFI = ("192.168.1.20", "f0:72:ea:51:d3:b8")
ECHO = ("192.168.1.21", "44:65:0d:12:34:56")
AIRPORT_RANGE = ("192.168.1.22", "a8:66:7f:12:34:56")
DECO = ("192.168.1.23", "3c:64:cf:00:00:23")
LAMP = ("192.168.1.24", "ec:fa:bc:12:34:56")           # not in offenders.json
NAMES = {NEST_WIFI[0]: "Nest-Wifi-Point", ECHO[0]: "amazon-1a2b3c4d5", AIRPORT_RANGE[0]: "MacBook-Pro",
         DECO[0]: "deco-X50", ROUTER[0]: "", LAMP[0]: ""}
NETWORK_GEAR = {"Mesh Network Node", "Wireless Access Point", "Router / Gateway", "Router / Firewall"}


@pytest.fixture
def scanned(monkeypatch):
    """scan(*devices) with the real offenders.json, the real registry and the real classifier."""
    def _scan(*pairs, adverts=(), names=None, known=None, calls=2):
        from modules.name_resolver import ResolvedName
        names = NAMES if names is None else names

        def resolve(entries, on_result=None, **_kw):
            answers = {e["ip"]: ResolvedName(ip=e["ip"], hostname=names.get(e["ip"], "")) for e in entries}
            for ip, answer in answers.items():
                for _ in range(calls):
                    on_result(ip, answer)            # live, and once more for the returned dict
            return answers

        monkeypatch.setattr("modules.rogue_device._get_arp_table", lambda: [ROUTER, *pairs])
        monkeypatch.setattr("modules.rogue_device._get_default_gateway", lambda: ROUTER[0])
        monkeypatch.setattr("modules.rogue_device._get_ipv6_routers", lambda: {mac for _ip, mac in adverts})
        monkeypatch.setattr("modules.rogue_device.measure_gateway_rtt", lambda gw, **kw: 1.0)
        monkeypatch.setattr("modules.name_resolver.resolve_batch", resolve)
        result = scan(offenders_path=get_offenders_path(), known_devices=known)
        return {d.ip: d for d in result["devices"]}, result
    return _scan


# ── The scan ──────────────────────────────────────────────────────────────────

def test_a_home_with_known_brands_and_nothing_wrong_has_no_warning(scanned):
    devices, result = scanned(NEST_WIFI, ECHO, AIRPORT_RANGE, DECO, LAMP)
    assert {ip: d.risk_level for ip, d in devices.items()} == dict.fromkeys(devices, "CLEAN")
    assert result["high_risk_count"] == 0
    assert "risk" not in result["plain_verdict"].lower(), "the scan does not measure risk"


def test_what_is_known_about_mesh_gear_is_a_tip_after_the_verdict(scanned):
    devices, _ = scanned(NEST_WIFI, DECO)
    for ip in (NEST_WIFI[0], DECO[0]):
        d = devices[ip]
        assert d.device_type in NETWORK_GEAR
        assert d.verdict.startswith("No known issues")
        assert d.remediation and d.verdict.endswith(d.remediation)
        assert d.known_issues and d.forum_ref


def test_other_devices_of_the_same_maker_get_no_router_advice(scanned):
    """An Echo is told nothing about an Eero, a MacBook nothing about an AirPort."""
    devices, _ = scanned(ECHO, AIRPORT_RANGE)
    for ip in (ECHO[0], AIRPORT_RANGE[0]):
        d = devices[ip]
        assert d.device_type not in NETWORK_GEAR
        assert (d.verdict, d.known_issues, d.forum_ref, d.remediation) == ("No known issues", [], "", "")
        assert d.vendor, "the maker is still shown"


def test_the_gateway_keeps_its_own_verdict_without_the_tip(scanned):
    gateway = scanned()[0][ROUTER[0]]
    assert gateway.risk_level == "CLEAN"
    assert "primary gateway" in gateway.verdict and "no action needed" in gateway.verdict
    assert gateway.remediation and gateway.remediation not in gateway.verdict


@pytest.mark.parametrize("mac", [ECHO[1], DECO[1], LAMP[1]])
def test_a_device_without_an_address_says_so_whoever_made_it(scanned, mac):
    """The match with the list replaced this verdict: an Echo without an address read as mDNS flooding."""
    ip = "169.254.10.20"
    d = scanned((ip, mac), names={ip: "deco-X50" if mac == DECO[1] else ""})[0][ip]
    assert d.risk_level == "MEDIUM" and d.is_link_local
    assert d.verdict.startswith("This device has a self-assigned address")
    assert d.verdict.count("self-assigned") == 1, "phase 2 runs twice for a device"


def test_router_adverts_are_evidence_from_any_maker_but_normal_for_mesh_gear(scanned):
    devices, _ = scanned(NEST_WIFI, DECO, ECHO, LAMP, ROUTER, adverts=(NEST_WIFI, DECO, ECHO, LAMP, ROUTER))
    assert {ip for ip, d in devices.items() if d.risk_level == "MEDIUM"} == {ECHO[0], LAMP[0]}
    for ip in (ECHO[0], LAMP[0]):
        assert devices[ip].verdict.count("IPv6 router advertisements") == 1
        assert devices[ip].connection_type.startswith("IPv6 router")
    assert devices[DECO[0]].connection_type == "Unknown"


def test_a_mesh_point_that_gives_no_name_does_not_turn_yellow(scanned):
    """Its type is known only once the router's list of mesh points answers, after the scan."""
    d = scanned(DECO, adverts=(DECO,), names={})[0][DECO[0]]
    assert d.device_type == "Unknown Device"
    assert (d.risk_level, d.verdict) == ("CLEAN", "No known issues")


def test_the_tip_follows_the_name_that_an_earlier_scan_stored(scanned):
    known = {DECO[1]: NS(hostname="deco-X50", hostname_resolved_at=None, vendor="")}
    d = scanned(DECO, names={}, known=known)[0][DECO[0]]
    assert d.device_type == "Mesh Network Node" and d.remediation in d.verdict


# ── Device Risk Score ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("level", ["HIGH", "MEDIUM", "LOW", "CLEAN", "UNKNOWN"])
def test_the_maker_scores_no_points(level):
    from modules.risk_scorer import score_devices
    [a] = score_devices([{"ip": "192.168.1.20", "vendor": "Google Nest", "risk_level": level,
                          "known_issues": ["STP BPDU injection"]}])
    assert (a.total_score, a.findings) == (0, [])


def test_a_device_without_an_address_is_counted_once(scanned):
    from modules.risk_scorer import score_devices
    ip = "169.254.10.20"
    device = scanned((ip, LAMP[1]))[0][ip]
    [a] = score_devices([device])
    about_it = [f for f in a.findings if "Device type" not in f.title]
    assert [(f.title[:18], f.score_contribution) for f in about_it] == [("Link-local address", 15)]


# ── Inventory: the line above the table ───────────────────────────────────────

def test_the_health_line_says_what_was_seen_and_nothing_about_speed(scanned):
    from modules.device_health_summary import summarize_devices, summary_line
    devices, _ = scanned(LAMP, NEST_WIFI, adverts=(LAMP,))
    health = {h.ip: h for h in summarize_devices(list(devices.values()))}
    assert "router advertisements" in health[LAMP[0]].reason
    assert not any(w in h.reason.lower() for h in health.values() for w in ("latency", "loss", "slow"))
    assert health[NEST_WIFI[0]].state == "Online"
    assert summary_line(list(health.values())) == "1 of your 3 devices needs attention"


def test_inventory_shows_the_reason_where_it_shows_the_count(scanned, qt_app, tmp_path):
    from modules.metric_store import MetricStore
    from ui.pages.inventory_page import InventoryPage
    store = MetricStore(db_path=tmp_path / "t.db")
    page = InventoryPage(store=store)
    page.set_scan_devices(list(scanned(LAMP, adverts=(LAMP,))[0].values()))
    assert "1 of your 2 devices needs attention" in page._health_summary_lbl.text()
    assert "router advertisements" in page._health_summary_lbl.toolTip()
    page.set_scan_devices(list(scanned(LAMP)[0].values()))
    assert page._health_summary_lbl.toolTip() == "", "an old reason must not stay"
    page.deleteLater()
    store.close()


# ── Network Grade ─────────────────────────────────────────────────────────────

def _assessed(*severities, blocked=0):
    return ([NS(severity=s, insufficient_data=False) for s in severities]
            + [NS(severity="INFO", insufficient_data=True) for _ in range(blocked)])


def _safety(assessments):
    from modules.network_benchmark import grade
    result = grade(risk_assessments=assessments)
    return next((d for d in result.dimensions if d.name == "Network Device Safety"), None)


@pytest.mark.parametrize("assessments", [None, [], _assessed(blocked=3)])
def test_device_safety_is_not_measured_without_a_risk_score(assessments):
    assert _safety(assessments) is None


def test_device_safety_counts_the_high_and_critical_devices():
    assert _safety(_assessed("INFO", "LOW", "MEDIUM")).score == 100
    bad = _safety(_assessed("INFO", "HIGH", "CRITICAL"))
    assert bad.value_label == "2 high-risk device(s)" and bad.grade in ("D", "F")
    assert "Device Risk Score" in bad.verdict + bad.tip


def test_device_safety_says_which_part_it_could_not_test():
    assert "2 device(s) could not be tested" in _safety(_assessed("INFO", blocked=2)).verdict


def test_the_grade_page_sends_you_to_device_risk_score():
    from ui.nav.labels import NavLabel as L
    from ui.widgets.grade_coverage_box import group_missing
    [(names, hint, button, _action, target)] = group_missing(["Network Device Safety"])
    assert target == L.DEVICE_RISK_SCORE and "Device Risk Score" in hint and "Device Risk Score" in button
