"""RULE-T7: "Test these targets" on the Probe Targets card (Probe Targets audit B1).

The probes are stubbed at modules.probe_check.check_targets, so no packet is sent; the
real worker, card and settings page run.
"""
from __future__ import annotations

import time

import pytest

QtWidgets = pytest.importorskip("PyQt6.QtWidgets")

from modules.probe_check import NO_ANSWER, TargetCheck  # noqa: E402
from modules.probe_settings import DEFAULTS, load_probe_settings, settings_fields  # noqa: E402

ROWS = [
    TargetCheck("ping_hosts", "8.8.8.8", False, -1.0, NO_ANSWER),
    TargetCheck("ping_hosts", "1.1.1.1", True, 12.4, ""),
    TargetCheck("tcp_hosts", "www.speedtest.net", True, 31.0, ""),
]


@pytest.fixture
def page(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    from ui.pages.settings_page import SettingsPage
    p = SettingsPage()
    yield p
    for name in ("_probe_check_worker", "_system_dns_worker"):
        worker = getattr(p, name, None)
        if worker is not None:
            try:
                worker.wait(60_000)  # it must have ended before the page is deleted
            except RuntimeError:
                pass  # already deleted via finished -> deleteLater()
    p.deleteLater()
    for _ in range(3):
        QtWidgets.QApplication.instance().processEvents()


def _card(page):
    return next(card for card, title, _, _ in page._all_cards if title == "Probe Targets")


def _button(page, text):
    return next(b for b in _card(page).findChildren(QtWidgets.QPushButton) if b.text() == text)


def _status_texts(page):
    return [lbl.text() for lbl in _card(page).findChildren(QtWidgets.QLabel)]


def _wait_for_rows(page, timeout_s=5.0):
    app = QtWidgets.QApplication.instance()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if page._probe_rows and page._probe_test_btn.isEnabled():
            return
        time.sleep(0.01)
    raise AssertionError("no rows arrived")


def test_result_rows_show_a_dot_and_time_per_target(page):
    page.on_probe_check_result(ROWS)
    assert page._probe_rows == [
        (False, "Ping  8.8.8.8 — No answer from this network"),
        (True, "Ping  1.1.1.1 — 12 ms"),
        (True, "TCP 443  www.speedtest.net — 31 ms"),
    ]
    from ui import styles as _s
    dots = [lbl for lbl in _card(page).findChildren(QtWidgets.QLabel) if lbl.text() == "●"]
    assert [_s.RED.lower() in d.styleSheet().lower() for d in dots] == [True, False, False]
    assert any(t.startswith("2 of 3 targets answered.") and "probably blocked" in t
               for t in _status_texts(page))


def test_clicking_tests_the_unsaved_form_and_reads_testing_while_running(page, monkeypatch):
    seen = []

    def fake_check(settings):
        seen.append(settings)
        time.sleep(0.2)
        return ROWS

    monkeypatch.setattr("modules.probe_check.check_targets", fake_check)
    ping_field = page._probe_inputs["ping_hosts"]
    ping_field.setText("8.8.8.8, 1.1.1.1")
    btn = _button(page, "Test these targets")
    btn.click()
    assert btn.text() == "Testing…" and not btn.isEnabled()
    _wait_for_rows(page)
    assert btn.text() == "Test these targets" and btn.isEnabled()
    assert seen and seen[0].ping_hosts == ("8.8.8.8", "1.1.1.1")
    assert load_probe_settings() == DEFAULTS, "testing never saves the form"
    assert len(page._probe_rows) == 3


def test_an_invalid_field_is_named_and_nothing_is_probed(page, monkeypatch):
    calls = []
    monkeypatch.setattr("modules.probe_check.check_targets",
                        lambda settings: calls.append(settings) or [])
    page._probe_inputs["ping_hosts"].setText("goo gle.com")
    _button(page, "Test these targets").click()
    assert any(t.startswith("Not tested. Ping hosts: ") for t in _status_texts(page))
    assert getattr(page, "_probe_check_worker", None) is None and calls == []


def test_a_failed_test_says_so_without_raw_text(page, monkeypatch):
    def boom(settings):
        raise RuntimeError("raw internal detail")

    monkeypatch.setattr("modules.probe_check.check_targets", boom)
    _button(page, "Test these targets").click()
    app = QtWidgets.QApplication.instance()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not page._probe_test_btn.isEnabled():
        app.processEvents()
        time.sleep(0.01)
    texts = _status_texts(page)
    assert any(t.startswith("The test could not run.") for t in texts)
    assert not any("raw internal detail" in t for t in texts)
    assert page._probe_rows == []


def test_the_form_still_has_one_field_per_setting(page):
    assert len(_card(page).findChildren(QtWidgets.QLineEdit)) == len(settings_fields(DEFAULTS))


# ── B3a: "Use this network's DNS servers" ────────────────────────────────────

def _wait_for_dns_button(page, timeout_s=5.0):
    app = QtWidgets.QApplication.instance()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if page._probe_dns_btn.isEnabled():
            return
        time.sleep(0.01)
    raise AssertionError("the DNS servers lookup did not finish")


def test_dns_button_fills_the_field_without_saving(page, monkeypatch, tmp_path):
    monkeypatch.setattr("modules.utils_net.get_network_info",
                        lambda: {"dns_servers": ["192.168.68.1", "fe80::1", "10.0.0.53"]})
    field = page._probe_inputs["dns_servers"]
    before = field.text()
    page._probe_dns_btn.click()
    assert page._probe_dns_btn.text() == "Reading…" and not page._probe_dns_btn.isEnabled()
    _wait_for_dns_button(page)

    assert field.text() == "192.168.68.1, 10.0.0.53"
    assert page._probe_dns_btn.text() == "Use this network's DNS servers"
    assert any("Filled in this network's DNS servers" in t for t in _status_texts(page))
    # Unsaved: the stored profile still has the old resolvers.
    assert ", ".join(load_probe_settings().dns_servers) == before


def test_dns_button_with_no_ipv4_server_leaves_the_field(page, monkeypatch):
    monkeypatch.setattr("modules.utils_net.get_network_info",
                        lambda: {"dns_servers": ["fe80::1"]})
    field = page._probe_inputs["dns_servers"]
    before = field.text()
    page._probe_dns_btn.click()
    _wait_for_dns_button(page)
    assert field.text() == before
    assert any("did not report an IPv4 DNS server" in t for t in _status_texts(page))


def test_dns_button_failure_is_translated(page, monkeypatch):
    def boom():
        raise OSError("registry unavailable")

    monkeypatch.setattr("modules.utils_net.get_network_info", boom)
    page._probe_dns_btn.click()
    _wait_for_dns_button(page)
    texts = _status_texts(page)
    assert any("Could not read this network's DNS servers" in t for t in texts)
    assert not any("registry unavailable" in t for t in texts)  # RULE-A2
