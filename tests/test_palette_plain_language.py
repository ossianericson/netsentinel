"""The command palette finds the right page from a plain-language question.

Trust week, session 6. Measured on v2.8.0 with the same items: 7 of these 28
questions reached the intended page, because only whole-phrase substrings
matched. Each question must now put an acceptable page in the top three.
"""
from __future__ import annotations

import pytest

from ui.command_palette import rank_matches
from ui.nav.labels import NavLabel
from ui.nav.synonyms import PAGE_SYNONYMS
from ui.pages.discover_data import _FEATURES


def _items():
    """Pages then features, built the way Dashboard._build_palette_items builds them."""
    pages = [{"label": str(lbl), "kind": "page",
              "search": f"{lbl} {PAGE_SYNONYMS.get(lbl, '')}".lower()} for lbl in NavLabel]
    feats = [{"label": f"{f['name']} — {f['desc'][:60]}", "kind": "page", "real_label": f["page"],
              "search": f"{f['name']} {f['desc']} {' '.join(f.get('tags', []))}".lower()}
             for f in _FEATURES if f.get("page")]
    return pages + feats


def _page(item):
    return item.get("real_label") or item["label"]


QUESTIONS = {
    "who is on my wifi": {"Devices"},
    "unknown device": {"Devices"},
    "what is this device": {"Devices"},
    "internet keeps dropping": {"What's Wrong?", "Rogue Bridge (STP)"},
    "is my internet slow": {"Speed Test", "What's Wrong?"},
    "slow internet": {"What's Wrong?", "Speed Test"},
    "prove outage to isp": {"Network Health Report"},
    "isp report": {"Network Health Report"},
    "which app uses bandwidth": {"App Traffic"},
    "bandwidth hog": {"App Traffic"},
    "open ports": {"Port Scanner", "Port Scan (TCP)"},
    "is anything exposed": {"Security Overview", "Exposed to Internet"},
    "wifi channel": {"WiFi Networks"},
    "weak wifi signal": {"WiFi Heatmap", "WiFi Networks"},
    "printer offline": {"Service Heartbeat", "Availability History"},
    "is my router hacked": {"Security Overview"},
    "dns slow": {"DNS & Stability"},
    "ping": {"Hop-by-Hop Trace", "Tools & Wake-on-LAN", "Network Logger"},  # the logger is a continuous ping
    "traceroute": {"Hop-by-Hop Trace"},
    "wake computer": {"Tools & Wake-on-LAN"},
    "subnet": {"IP Calculator"},
    "alert me by email": {"Notifications"},
    "home assistant": {"MQTT / Home Assistant", "Home Automation"},
    "new device joined": {"Inventory Changes"},
    "uptime": {"Uptime & SLA", "Availability History"},
    "speed test": {"Speed Test"},
    "man in the middle": {"ARP Spoof Watch"},
    "vulnerability": {"CVE Lookup", "CVE Tracker"},
}


@pytest.mark.parametrize("question, acceptable", QUESTIONS.items(), ids=list(QUESTIONS))
def test_question_finds_an_acceptable_page_in_the_top_three(question, acceptable):
    top = [_page(i) for i in rank_matches(question, _items())[:3]]
    assert acceptable & set(top), f"{question!r} → {top}"


def test_whole_phrase_matches_still_rank_first():
    items = [
        {"label": "Alpha", "kind": "page", "search": "alpha has open and ports separately"},
        {"label": "Port Scanner", "kind": "page", "search": "port scanner open ports"},
    ]
    assert [i["label"] for i in rank_matches("open ports", items)] == ["Port Scanner", "Alpha"]


def test_device_ip_search_still_works():
    items = [{"label": "Printer", "kind": "device", "search": "192.168.1.57 aa:bb printer"}]
    assert rank_matches("192.168.1.57", items) == items


def test_separators_never_match_and_empty_query_keeps_order():
    items = [{"label": "Pages", "kind": "separator"}, {"label": "A", "kind": "page"},
             {"label": "B", "kind": "page"}]
    assert [i["label"] for i in rank_matches("", items)] == ["A", "B"]
    assert rank_matches("pages", items) == []


def test_every_synonym_key_is_a_real_page():
    assert set(PAGE_SYNONYMS) <= set(NavLabel)


# ── Port Scan (TCP) range labels state real counts (session 6) ────────────────

@pytest.mark.parametrize("saved, row", [
    ("Top 1000 ports", 0), ("Common 26 ports", 1), ("Full range (slow)", 2), ("nonsense", 1),
])
def test_old_saved_port_range_still_selects_the_same_row(saved, row):
    from PyQt6.QtWidgets import QApplication, QComboBox

    from modules.port_scanner import COMMON_PORTS
    from modules.syn_scanner import TOP_1000_PORTS
    from ui.app_settings import restore_syn_port_range

    QApplication.instance() or QApplication([])  # QComboBox needs an app
    combo = QComboBox()
    combo.addItems([f"Top {len(TOP_1000_PORTS)} ports", f"Common {len(COMMON_PORTS)} ports",
                    "Full range (slow)"])
    combo.setCurrentIndex(1)   # "nonsense" must leave the current choice alone
    restore_syn_port_range(combo, saved)
    assert combo.currentIndex() == row


@pytest.mark.parametrize("question", QUESTIONS)
def test_the_way_a_question_is_written_does_not_matter(question):
    """A question mark at the end, or "Wi-Fi" with a hyphen, found nothing."""
    items = _items()
    want = [_page(i) for i in rank_matches(question, items)]
    for written in (question + "?", question.capitalize() + " ?", question.replace("wifi", "Wi-Fi") + "!"):
        assert [_page(i) for i in rank_matches(written, items)] == want, written


@pytest.mark.parametrize("question, page", [
    ("Who's on my network?", "Devices"), ("Who\u2019s on my Wi-Fi?", "Devices"),
    ("Why is my internet slow?", "Speed Test"), ("What's wrong with my internet?", "What's Wrong?"),
])
def test_more_ways_to_ask(question, page):
    assert page in [_page(i) for i in rank_matches(question, _items())[:3]]


def test_a_lone_question_mark_lists_everything():
    items = _items()
    assert rank_matches("?", items) == items
