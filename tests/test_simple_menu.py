"""Simple menu re-orders the rail and never hides a page (trust week, session 7).

The owner's rule: easy for non-technical users, nothing hidden from technical ones.
The end-to-end flows (tour choice, Settings switch) run in a real Dashboard in
tests/_first_session_child.py; these pin the pure re-ordering.
"""
from __future__ import annotations

from types import SimpleNamespace

from ui.nav import simple_menu
from ui.nav.labels import NavLabel as L


def _sections():
    def e(label):
        return SimpleNamespace(label=label)
    return [
        {"name": "Getting Started", "icon": "grid",
         "entries": [e(L.HOME), e(L.WHATS_WRONG), e(L.DASHBOARD), e(L.SPEED_TEST)]},
        {"name": "Discover", "icon": "network",
         "entries": [e(L.DEVICES), e(L.NETWORK_MAP), e(L.WIFI_NETWORKS), e(L.DHCP_LEASES)]},
        {"name": "Reports", "icon": "bar-chart", "entries": [e(L.NETWORK_HEALTH_REPORT)]},
        {"name": "Security Audit", "icon": "shield",
         "entries": [e(L.SECURITY_OVERVIEW), e(L.PORT_SCAN_TCP)]},
    ]


def _labels(sections):
    return [x.label for s in sections for x in s["entries"]]


def test_everyday_section_comes_first_in_the_listed_order():
    out = simple_menu.apply(_sections())
    assert out[0]["name"] == simple_menu.SECTION_NAME
    assert _labels([out[0]]) == list(simple_menu.EVERYDAY_PAGES)


def test_every_page_is_kept_exactly_once():
    before = _sections()
    out = simple_menu.apply(before)
    assert sorted(_labels(out)) == sorted(_labels(before))
    assert len(_labels(out)) == len(set(_labels(out)))


def test_other_pages_stay_in_their_own_section_and_order():
    out = {s["name"]: _labels([s]) for s in simple_menu.apply(_sections())}
    assert out["Getting Started"] == [L.DASHBOARD]
    assert out["Discover"] == [L.DHCP_LEASES]
    assert out["Security Audit"] == [L.PORT_SCAN_TCP]
    assert "Reports" not in out, "a section whose pages all moved up is dropped, not left empty"


def test_input_is_not_modified():
    before = _sections()
    simple_menu.apply(before)
    assert _labels(before) == _labels(_sections())


def test_missing_everyday_pages_are_skipped_not_invented():
    only = [{"name": "Discover", "icon": "network",
             "entries": [SimpleNamespace(label=L.DEVICES), SimpleNamespace(label=L.DHCP_LEASES)]}]
    out = simple_menu.apply(only)
    assert _labels([out[0]]) == [L.DEVICES]


def test_everyday_pages_are_real_pages():
    assert set(simple_menu.EVERYDAY_PAGES) <= set(L)


def test_setting_defaults_off():
    from PyQt6.QtCore import QSettings
    QSettings("NetSentinel", "NetSentinel").remove(simple_menu.SETTING_KEY)
    assert simple_menu.is_enabled() is False
    simple_menu.set_enabled(True)
    assert simple_menu.is_enabled() is True
    simple_menu.set_enabled(False)
