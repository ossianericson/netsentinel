"""App-wide settings feed the real probe entry points without outbound traffic."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import urllib.request

import pytest

from modules import layer_watch as watch
from modules import network_diagnostics as diag
from modules import network_logger as logger
from modules.probe_settings import (
    DEFAULTS,
    load_probe_settings,
    parse_probe_settings,
    save_probe_settings,
    settings_fields,
)



CUSTOM = parse_probe_settings({
    "ping_hosts": "192.0.2.21, 192.0.2.22",
    "tcp_hosts": "one.example.org, two.example.org",
    "dns_name": "lookup.example.org",
    "dns_servers": "192.0.2.53, 198.51.100.53",
    "web_url": "https://one.example.org/connect",
    "logger_http_url": "https://two.example.org/connect",
})

@pytest.fixture
def appdata(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    return tmp_path


def test_persist_custom_values_and_restore_defaults(appdata):
    assert load_probe_settings() == DEFAULTS
    save_probe_settings(CUSTOM)
    assert load_probe_settings() == CUSTOM
    save_probe_settings(DEFAULTS)
    assert load_probe_settings() == DEFAULTS
    (appdata / "probe-settings.json").write_text("invalid")
    assert load_probe_settings() == DEFAULTS


@pytest.mark.parametrize(("key", "bad"), [
    ("ping_hosts", "--network"),
    ("tcp_hosts", "https://example.org"),
    ("dns_servers", "2001:db8::53"),
    ("dns_name", "223.5.5.5"),
    ("web_url", "file:///C:/Windows"),
    ("logger_http_url", "https://a:b@example.com"),
    ("tcp_hosts", ""),
])
def test_reject_invalid_input(key, bad):
    with pytest.raises(ValueError):
        parse_probe_settings({**settings_fields(CUSTOM), key: bad})


def test_connection_watch_uses_saved_profile(appdata, monkeypatch):
    calls = []
    save_probe_settings(CUSTOM)
    monkeypatch.setattr("modules.utils_net.get_network_info",
                        lambda: {"gateway": "192.168.1.1", "dns_servers": [CUSTOM.dns_servers[0]]})
    monkeypatch.setattr(watch.socket, "getaddrinfo",
                        lambda host, *_: [(None, None, None, None, (host, 443))])
    monkeypatch.setattr(watch, "find_modem_host", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(watch, "icmp_ping", lambda host, **_: calls.append(("ping", host)) or 5.0)
    monkeypatch.setattr(watch, "tcp_probe", lambda host, *_: calls.append(("tcp", host)) or (True, 5.0, ""))
    monkeypatch.setattr(watch, "_dns_answers",
                        lambda name, server: calls.append(("dns", name, server)) or True)
    monkeypatch.setattr(watch, "_web_check", lambda url: calls.append(("http", url)) or True)
    ctx = watch._resolve_context(None, None)
    with ThreadPoolExecutor() as pool:
        report = watch._probe_round(ctx, pool)
    assert report.gateway_ping and report.tcp_internet and report.dns_direct and report.web_check
    assert set(calls) == {
        ("ping", "192.168.1.1"), ("ping", CUSTOM.ping_hosts[0]),
        *(("tcp", host) for host in CUSTOM.tcp_hosts),
        *(("dns", CUSTOM.dns_name, ip) for ip in CUSTOM.dns_servers),
        ("http", CUSTOM.web_url),
    }


def test_dns_benchmark_and_logger_use_saved_profile(appdata: Path, monkeypatch):
    save_probe_settings(CUSTOM)
    used = []
    monkeypatch.setattr(diag, "_dns_latency", lambda name, ip: used.append((name, ip)) or (1.0, ""))
    monkeypatch.setattr(diag, "_system_dns_server", lambda: "")
    assert len(diag.run_dns_benchmark()) == 3
    assert list(dict.fromkeys(used)) == [(CUSTOM.dns_name, None), *((CUSTOM.dns_name, ip) for ip in CUSTOM.dns_servers)]
    assert logger.NetworkLogger(log_path=appdata / "a.csv").targets == list(CUSTOM.ping_hosts)
    assert logger.NetworkLogger(targets=["example.org"], log_path=appdata / "b.csv").targets == ["example.org"]
    used.clear()
    monkeypatch.setattr(logger.socket, "getaddrinfo",
                        lambda host, port, *_: used.append((host, port)) or [(0, 0, 0, "", (host, port))])
    assert logger._dns_latency_system() >= 0
    assert logger._resolve_targets() == list(CUSTOM.tcp_hosts)
    assert used == [(CUSTOM.dns_name, None), *((host, 443) for host in CUSTOM.tcp_hosts)]


def test_http_checks_request_configured_url(appdata, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    save_probe_settings(CUSTOM)
    urls = []

    def respond(req, **_):
        urls.append(req.full_url)
        return nullcontext(SimpleNamespace(status=200, geturl=lambda: req.full_url, read=lambda _: b"content"))

    monkeypatch.setattr(urllib.request, "urlopen", respond)
    assert watch._web_check(load_probe_settings().web_url)
    assert logger._http_check_204()[0] == 200
    assert urls == [CUSTOM.web_url, CUSTOM.logger_http_url]


def test_settings_card_saves_and_reopens(appdata):
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
    from ui.pages.settings_page import SettingsPage

    page = SettingsPage()
    reopened = None
    try:
        card = next(card for card, title, _, _ in page._all_cards if title == "Probe Targets")
        fields = card.findChildren(QtWidgets.QLineEdit)
        assert [f.text() for f in fields] == list(settings_fields(DEFAULTS).values())

        for field, value in zip(fields, settings_fields(CUSTOM).values(), strict=True):
            field.setText(value)
        buttons = {b.text(): b for b in card.findChildren(QtWidgets.QPushButton)}
        assert set(buttons) == {"Advanced destinations", "Reset defaults", "Save",
                                "Test these targets", "Use this network's DNS servers"}
        advanced = fields[6].parentWidget()
        assert advanced.isHidden()
        buttons["Advanced destinations"].click()
        assert not advanced.isHidden()
        buttons["Save"].click()
        assert load_probe_settings() == CUSTOM
        assert not page._saved_lbl.isHidden(), "a successful save flashes the header's ✓ Saved"
        reopened = page._build_probe_targets_card()
        assert ([f.text() for f in reopened.findChildren(QtWidgets.QLineEdit)]
                == list(settings_fields(CUSTOM).values()))

        fields[3].setText("bad resolver")
        buttons["Save"].click()
        assert load_probe_settings() == CUSTOM
        status = next(lbl for lbl in card.findChildren(QtWidgets.QLabel)
                      if lbl.text().startswith("Not saved"))
        from ui import styles as _s
        assert _s.RED.lower() in status.styleSheet().lower(), "a rejected save reads as an error"
        buttons["Reset defaults"].click()
        assert load_probe_settings() == CUSTOM
        buttons["Save"].click()
        assert load_probe_settings() == DEFAULTS
    finally:
        # RULE-WIN4: release through the event loop, never by Python GC. The reopened
        # card has no parent, so the page's deletion does not cover it.
        for widget in (reopened, page):
            if widget is not None:
                try:
                    widget.deleteLater()
                except RuntimeError:
                    pass  # already destroyed with its parent
        for _ in range(3):
            QtWidgets.QApplication.instance().processEvents()


def test_settings_card_names_the_field_that_was_rejected(appdata):
    """A4 (RULE-T7): each invalid field produces a message naming its own label."""
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
    from tests.test_probe_settings_errors import _BAD
    from ui.pages.settings_page import SettingsPage

    page = SettingsPage()
    try:
        card = next(card for card, title, _, _ in page._all_cards if title == "Probe Targets")
        fields = dict(zip(settings_fields(DEFAULTS), card.findChildren(QtWidgets.QLineEdit),
                          strict=True))
        buttons = {b.text(): b for b in card.findChildren(QtWidgets.QPushButton)}
        for key, bad in _BAD.items():
            buttons["Reset defaults"].click()
            fields[key].setText(bad)
            buttons["Save"].click()
            status = next(lbl for lbl in card.findChildren(QtWidgets.QLabel)
                          if lbl.text().startswith("Not saved"))
            label = fields[key].accessibleName().split(" (")[0]
            assert status.text().startswith(f"Not saved. {label}: "), (key, status.text())
            assert not fields[key].parentWidget().isHidden(), f"{key}: named field is hidden"
        assert load_probe_settings() == DEFAULTS
    finally:
        page.deleteLater()
        for _ in range(3):
            QtWidgets.QApplication.instance().processEvents()


def test_advanced_diagnostics_share_config_without_default_destinations(appdata, monkeypatch):
    from dataclasses import replace
    from modules import ipv6_health, isp_vs_router_test, path_mtu

    custom = replace(
        CUSTOM, ipv6_ping_host="2001:db8::21", ipv6_fallback_host="dual.example.org",
        extra_http_urls=("https://third.example.org/", "https://fourth.example.org/"),
        download_url="", load_url="", public_ip_urls=(), leak_base_url="",
    )
    save_probe_settings(custom)
    seen = []
    path_mtu.find_path_mtu(plain_ping=lambda host: seen.append(host) or False)
    assert seen == [custom.ping_hosts[0]]
    seen.clear()
    ipv6 = ipv6_health.check(
        fallback_fn=lambda: None, addresses_fn=lambda: ["2001:db8::22"],
        gateways_fn=list, ping_fn=lambda host: seen.append(host) or 5.0,
    )
    assert ipv6.ping6_ok and seen == [custom.ipv6_ping_host]
    seen.clear()
    fallback = ipv6_health.measure_fallback(resolve=lambda host, *_: seen.append(host) or [])
    assert seen == [custom.ipv6_fallback_host] and fallback.host == custom.ipv6_fallback_host

    seen.clear()
    monkeypatch.setattr(isp_vs_router_test, "_ping_once", lambda host: seen.append(host) or 5.0)
    chain = isp_vs_router_test.run_isp_vs_router_test(gateway_ip="192.168.1.1")
    assert chain.category == "all_ok"
    assert seen == ["192.168.1.1", *custom.dns_servers]

    seen.clear()
    monkeypatch.setattr(diag, "_ping_host", lambda host, **_: (5.0, host))
    monkeypatch.setattr(diag, "_dns_latency", lambda *_: (5.0, "192.0.2.53"))
    monkeypatch.setattr(diag, "_http_check", lambda url: seen.append(url) or (200, 5.0))
    monkeypatch.setattr(diag, "_traceroute", lambda host, **_: seen.append(host) or [])
    out = diag.scan(gateway_ip="192.168.1.1")
    assert seen == [custom.web_url, custom.logger_http_url, *custom.extra_http_urls, custom.ping_hosts[0]]
    assert out.download_mbps < 0 and not out.public_ip
    assert "disabled" in out.dns_leak.plain_verdict


def test_configured_load_url_obeys_byte_limit(appdata):
    from dataclasses import replace
    from io import BytesIO

    from modules import load_burst

    custom = replace(CUSTOM, load_url="https://load.example.org/sample")
    save_probe_settings(custom)
    calls = []

    def open_url(url, _timeout):
        calls.append(url)
        return BytesIO(b"0" * 2_000)

    result = load_burst.run_burst(open_url=open_url, max_bytes=256, streams=2)
    assert calls and set(calls) == {custom.load_url}
    assert result.capped and result.bytes == 256


def test_watch_reports_unexpected_http_redirect_as_failure(appdata, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    save_probe_settings(CUSTOM)

    def redirected(_req, **_):
        return nullcontext(SimpleNamespace(status=200,
                                           geturl=lambda: "https://login.example.org/"))

    monkeypatch.setattr(urllib.request, "urlopen", redirected)
    assert not watch._web_check(CUSTOM.web_url)


def test_watch_accepts_a_same_host_redirect(appdata, monkeypatch):
    """Any redirect failed the check, so a custom http:// URL that upgrades to https on
    the same host reported a permanent "Configured HTTP check failed". Captive portals
    redirect to a different host; that stays a failure (test above)."""
    from contextlib import nullcontext
    from types import SimpleNamespace

    url = "http://one.example.org/connect"
    monkeypatch.setattr(urllib.request, "urlopen", lambda _req, **_: nullcontext(
        SimpleNamespace(status=200, geturl=lambda: "https://one.example.org/connect")))
    assert watch._web_check(url)


def _service_with_bad_probe_settings(monkeypatch, tmp_path):
    """svc.py pointed (via its INI) at a probe-settings file that is not valid JSON."""
    import svc

    bad = tmp_path / "probe-settings.json"
    bad.write_text("{not json", encoding="utf-8")
    ini = tmp_path / "netsentinel-svc.ini"
    ini.write_text(f"[logger]\ntargets =\nprobe_settings_path = {bad}\n", encoding="utf-8")
    monkeypatch.setattr(svc, "_CONFIG_DIR", tmp_path)
    monkeypatch.setattr(svc, "_CONFIG_FILE", ini)
    monkeypatch.setattr(svc, "_LOG_DIR", tmp_path / "logs")
    return svc, bad


def test_service_debug_names_an_unreadable_probe_settings_path(monkeypatch, tmp_path, capsys):
    """A bad probe_settings_path died with a bare JSONDecodeError traceback that never
    said which setting or file was wrong; blank targets printed an empty Targets line."""
    import signal

    svc, bad = _service_with_bad_probe_settings(monkeypatch, tmp_path)
    monkeypatch.setattr(signal, "signal", lambda *_: None)

    with pytest.raises(SystemExit) as exit_info:
        svc._cmd_debug()

    out, err = capsys.readouterr()
    assert exit_info.value.code == 1
    assert "probe_settings_path" in err and str(bad) in err
    targets = next(ln for ln in out.splitlines() if ln.startswith("Targets:"))
    assert "probe settings" in targets.lower()


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Windows service / Event Log")
def test_service_event_log_names_an_unreadable_probe_settings_path(monkeypatch, tmp_path):
    """The service stopped with "An unexpected error occurred. Try again." in the Event
    Log — no hint that its own probe_settings_path was the problem."""
    import threading

    import win32event

    svc, bad = _service_with_bad_probe_settings(monkeypatch, tmp_path)
    errors = []

    class _EventLog:
        EVENTLOG_INFORMATION_TYPE = 4
        PYS_SERVICE_STARTED = 1
        PYS_SERVICE_STOPPED = 2

        def LogMsg(self, *args):  # noqa: N802 - servicemanager's own name
            pass  # start/stop notices are not under test

        def LogErrorMsg(self, text):  # noqa: N802
            errors.append(text)

    monkeypatch.setattr(svc, "servicemanager", _EventLog())
    service = object.__new__(svc._NetSentinelLoggerService)
    service._win32_stop = win32event.CreateEvent(None, 0, 0, None)
    service._thread_stop = threading.Event()
    try:
        service.SvcDoRun()
    finally:
        win32event.SetEvent(service._win32_stop)

    assert len(errors) == 1
    assert "probe_settings_path" in errors[0] and str(bad) in errors[0]


def test_logger_uses_one_saved_profile_until_recreated(appdata, monkeypatch):
    from dataclasses import replace

    save_probe_settings(CUSTOM)
    active = logger.NetworkLogger(
        log_path=appdata / "running.csv", enable_http=True, enable_dns=True, enable_tcp=True,
    )
    updated = replace(
        CUSTOM, ping_hosts=("198.51.100.11",), dns_name="new.example.org",
        tcp_hosts=("new.example.org",), logger_http_url="https://new.example.org/check",
    )
    save_probe_settings(updated)
    assert logger.NetworkLogger(log_path=appdata / "new.csv").probes == updated
    seen = []
    monkeypatch.setattr(logger, "_dns_latency_system",
                        lambda host: seen.append(("dns", host)) or 1.0)
    monkeypatch.setattr(logger, "_http_check_204",
                        lambda url: seen.append(("http", url)) or (204, 1.0))
    monkeypatch.setattr(logger, "_tcp_check",
                        lambda hosts: seen.append(("tcp", hosts)) or (True, 1.0, 0))
    monkeypatch.setattr(logger, "_ping_once", lambda host: seen.append(("ping", host)) or 1.0)
    count = []

    def stop_after_cycle(entry):
        count.append(entry)
        if len(count) == len(CUSTOM.ping_hosts):
            active._stop_event.set()

    active.start(on_entry=stop_after_cycle)
    try:
        active._thread.join(5)
        assert seen == [("dns", CUSTOM.dns_name), ("http", CUSTOM.logger_http_url),
                        ("tcp", CUSTOM.tcp_hosts), *(("ping", h) for h in CUSTOM.ping_hosts)]
    finally:
        active.stop()
