"""What a page says is true on Linux too: nobody there needs an administrator, Npcap or the Control Panel."""
from __future__ import annotations

import re
import sys
from types import SimpleNamespace

import pytest

from modules.root_cause_types import CorrelationResult
from nethelper.adapter import CaptureError

RIGHTS = re.compile(r"(?i)administrator|\badmin[ -](rights|required)|requires admin\b|\bNpcap\b")


def _system(monkeypatch, module, name):
    monkeypatch.setattr(module, "platform", SimpleNamespace(system=lambda: name))


def test_help_and_feature_guide_name_the_system_they_speak_of():
    """"Requires Npcap and administrator privileges", read on a PC that has neither."""
    from ui.help import _PAGE_HELP
    from ui.pages.discover_data import _FEATURES
    texts = [(page, text) for page, told in _PAGE_HELP.items() for text in (told["what"], *told["hidden"])]
    texts += [(feature["name"], feature["desc"]) for feature in _FEATURES]
    wrong = [(where, sentence) for where, text in texts for sentence in re.split(r"(?<=[.;])\s+", text)
             if RIGHTS.search(sentence) and not re.search("Windows|macOS|without Npcap|No admin required", sentence)]
    assert not wrong


@pytest.mark.parametrize("system, needs", [
    ("Linux", "the right to listen to the network"), ("Windows", "Npcap and administrator rights"),
    ("Darwin", "administrator (root) rights")])
def test_a_discovery_that_could_not_do_all_names_what_was_missing(monkeypatch, system, needs):
    from modules import combined_discovery as m
    _system(monkeypatch, m, system)
    failed = m.DiscoveryResult(cidr="10.0.0.0/24", methods_failed=["arp-sweep"]).plain_verdict
    assert f"ARP sweep could not run: it needs {needs}." in failed
    seen_in_part = m.DiscoveryResult(cidr="10.0.0.0/20", partial=True).plain_verdict      # only Linux has that
    assert "without the right to listen to it only about 1,000 devices can be found" in seen_in_part


@pytest.mark.parametrize("system", ["Linux", "Windows", "Darwin"])
def test_a_scan_that_could_not_be_sent_sends_nobody_on_linux_to_the_administrator(monkeypatch, system):
    from modules import syn_scanner as m
    _system(monkeypatch, m, system)
    said = m._could_not_send(CaptureError("busy", "too many jobs"), "192.168.1.1")
    assert bool(RIGHTS.search(said)) is (system != "Linux")
    assert "could not send its packets" in said and "ry again" in said


def test_an_attack_is_told_with_steps_that_this_system_has():
    from modules.alert_engine_routing import ACTION_STEPS
    from modules.arp_monitor import ARPSniffer
    events = []
    watch = ARPSniffer({"192.168.1.1": "02:00:00:00:00:01"}, "192.168.1.1", events.append, events.append)
    watch._handle([2, "02:00:00:00:00:66", "192.168.1.1", "192.168.1.9"])
    for said in (ACTION_STEPS["ARP_SPOOF"], events[-1].verdict):
        assert bool(RIGHTS.search(said)) is (not sys.platform.startswith("linux")) and "device" in said and "immediately" in said


@pytest.mark.parametrize("system", ["Linux", "Windows", "Darwin"])
def test_how_to_turn_ipv6_off_is_told_for_this_system(monkeypatch, system):
    from modules import ipv6_health as m
    _system(monkeypatch, m, system)
    slow = m.FallbackResult(host="example.com", first_family="ipv6", system_ms=270.0, ipv4_ms=20.0, ipv6_ms=-1.0)
    told = m.ipv6_findings(m.Ipv6Check(fallback=slow, default_gateways=["fe80::1"]))
    told += m.ipv6_findings(m.Ipv6Check(global_addresses=["2001:db8::9"], ping6_ok=False))
    steps = " ".join(finding.remediation for finding in told)
    assert len(told) == 3
    for word in ("Control Panel", "ipconfig", "Command Prompt", "untick"):
        assert (word in steps) is (system == "Windows"), word
    assert "off in the router" in steps and "turn Wi-Fi off and on" in steps.replace("Turn", "turn")


def test_pages_name_no_right_that_linux_does_not_ask_for(qt_app, monkeypatch):
    from ui import npcap_banner
    from ui import worker_error_catalogue as WE
    from ui.error_display import worker_error_text
    from ui.pages.diagnosis_page import DiagnosisPage
    monkeypatch.setattr(npcap_banner, "platform", SimpleNamespace(system=lambda: "Linux"))
    monkeypatch.setattr(npcap_banner.capture, "missing", lambda: "")
    for spec in (value for value in vars(WE).values() if isinstance(value, WE.WorkerErrorSpec)):
        if spec not in (WE.WINDOWS_SHARES, WE.WIFI_MONITOR):       # the name of a page, and one that Linux does not have
            assert not re.search("(?i)windows|administrator|npcap", worker_error_text(spec)), spec.key
    page = DiagnosisPage(store=None)
    page.preset_symptom("dropping")
    page._show_result(CorrelationResult(not_checked=["broadcast storms"]))
    assert ("Not checked: broadcast storms. That needs the right to listen to the network. Broadcast Storm says how to allow it."
            in page._verdict_text.text())
    page.deleteLater()
    qt_app.processEvents()
