"""App-wide settings feed the real probe entry points without outbound traffic."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
    monkeypatch.setattr("modules.utils.get_app_data_dir", lambda: tmp_path)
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
    assert len(diag.run_dns_benchmark()) == 3
    assert used == [(CUSTOM.dns_name, None), *((CUSTOM.dns_name, ip) for ip in CUSTOM.dns_servers)]
    assert logger.NetworkLogger(log_path=appdata / "a.csv").targets == list(CUSTOM.ping_hosts)
    assert logger.NetworkLogger(targets=["example.org"], log_path=appdata / "b.csv").targets == ["example.org"]
    used.clear()
    monkeypatch.setattr(logger.socket, "getaddrinfo",
                        lambda host, port, *_: used.append((host, port)) or [(0, 0, 0, "", (host, port))])
    assert logger._dns_latency_system() >= 0
    assert logger._resolve_targets() == list(CUSTOM.tcp_hosts)
    assert used == [(CUSTOM.dns_name, None), *((host, 443) for host in CUSTOM.tcp_hosts)]


def test_http_checks_request_configured_url(appdata):
    from dataclasses import replace
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(204 if self.path == "/watch" else 200)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as local:
        server = Thread(target=local.serve_forever, daemon=True)
        server.start()
        try:
            url = f"http://127.0.0.1:{local.server_port}"
            saved = replace(CUSTOM, web_url=url + "/watch", logger_http_url=url + "/log")
            save_probe_settings(saved)
            assert watch._web_check(load_probe_settings().web_url)
            assert logger._http_check_204()[0] == 200
            assert paths == ["/watch", "/log"]
        finally:
            local.shutdown()
            server.join()


def test_settings_card_saves_and_reopens(appdata):
    QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
    from ui.pages.settings_page import SettingsPage

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    page = SettingsPage()
    card = page._build_probe_targets_card()
    fields = card.findChildren(QtWidgets.QLineEdit)
    assert [f.text() for f in fields] == list(settings_fields(DEFAULTS).values())

    for field, value in zip(fields, settings_fields(CUSTOM).values(), strict=True):
        field.setText(value)
    buttons = {b.text(): b for b in card.findChildren(QtWidgets.QPushButton)}
    assert set(buttons) == {"Reset defaults", "Save"}
    buttons["Save"].click()
    assert load_probe_settings() == CUSTOM
    reopened = page._build_probe_targets_card()
    assert [f.text() for f in reopened.findChildren(QtWidgets.QLineEdit)] == list(settings_fields(CUSTOM).values())

    fields[3].setText("bad resolver")
    buttons["Save"].click()
    assert load_probe_settings() == CUSTOM
    buttons["Reset defaults"].click()
    assert load_probe_settings() == CUSTOM
    buttons["Save"].click()
    assert load_probe_settings() == DEFAULTS
    app.processEvents()
