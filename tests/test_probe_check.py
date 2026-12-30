"""Tests for modules/probe_check.py — "Test these targets" on the Probe Targets card (audit B1).

Every probe is injected, so no test sends a packet.
"""
from __future__ import annotations

from dataclasses import replace

from modules import probe_check
from modules.probe_check import NO_ANSWER, TargetCheck, check_targets
from modules.probe_settings import DEFAULTS


def _fakes(*, down=(), http_codes=None, http_errors=None, web_ok=True):
    """Probe doubles: every target answers except those in ``down``."""
    calls = []

    def ping(host, timeout=2.0):
        calls.append(("ping", host))
        return -1.0 if host in down else 12.0

    def tcp(host, port, timeout=3.0):
        calls.append(("tcp", host, port))
        return (False, -1.0, "timed out") if host in down else (True, 20.0, "")

    def dns(name, server):
        calls.append(("dns", name, server))
        return server not in down

    def http(url):
        calls.append(("http", url))
        if url in down:
            return 0, -1.0, (http_errors or {}).get(url, TimeoutError("timed out"))
        return (http_codes or {}).get(url, 204), 30.0, None

    def web(url):
        calls.append(("web", url))
        return web_ok and url not in down

    return calls, dict(ping=ping, tcp=tcp, dns=dns, http=http, web=web)


def _by_target(results):
    return {(r.field, r.target): r for r in results}


def test_blocked_ping_host_is_red_and_the_others_answer():
    """Done-when (audit B1): 8.8.8.8 timing out reads "No answer from this network"."""
    _calls, fakes = _fakes(down={"8.8.8.8"})
    results = _by_target(check_targets(DEFAULTS, **fakes))

    blocked = results[("ping_hosts", "8.8.8.8")]
    assert not blocked.ok and blocked.reason == NO_ANSWER == "No answer from this network"
    assert blocked.ms < 0
    # 8.8.8.8 is also a default DNS resolver; blocked there too.
    assert not results[("dns_servers", "8.8.8.8")].ok
    others = [r for (_field, target), r in results.items() if target != "8.8.8.8"]
    assert others and all(r.ok and r.reason == "" for r in others)
    assert results[("ping_hosts", "1.1.1.1")].ms == 12.0


def test_one_row_per_tested_target_in_card_order():
    _calls, fakes = _fakes()
    results = check_targets(DEFAULTS, **fakes)
    expected = (
        [("ping_hosts", h) for h in DEFAULTS.ping_hosts]
        + [("ipv6_ping_host", DEFAULTS.ipv6_ping_host)]
        + [("tcp_hosts", h) for h in DEFAULTS.tcp_hosts]
        + [("dns_servers", s) for s in DEFAULTS.dns_servers]
        + [("web_url", DEFAULTS.web_url), ("logger_http_url", DEFAULTS.logger_http_url)]
        + [("extra_http_urls", u) for u in DEFAULTS.extra_http_urls]
    )
    assert [(r.field, r.target) for r in results] == expected
    assert all(isinstance(r, TargetCheck) for r in results)


def test_data_endpoints_are_never_contacted():
    """Download, load, public-IP and leak-test endpoints transfer data or call third
    parties; the card says they are not tested."""
    calls, fakes = _fakes()
    check_targets(DEFAULTS, **fakes)
    touched = " ".join(str(c) for c in calls)
    for skipped in (DEFAULTS.download_url, DEFAULTS.load_url, *DEFAULTS.public_ip_urls,
                    DEFAULTS.leak_base_url):
        assert skipped not in touched
    assert set(probe_check.NOT_TESTED) == {"download_url", "load_url", "public_ip_urls",
                                           "leak_base_url", "leak_domain",
                                           "ipv6_fallback_host", "dns_name"}


def test_dns_servers_are_asked_for_the_configured_test_name_and_tcp_uses_443():
    calls, fakes = _fakes()
    custom = replace(DEFAULTS, dns_name="lookup.example.org", dns_servers=("192.0.2.53",),
                     tcp_hosts=("site.example.org",))
    check_targets(custom, **fakes)
    assert ("dns", "lookup.example.org", "192.0.2.53") in calls
    assert ("tcp", "site.example.org", 443) in calls


def test_dns_server_without_an_answer_names_the_test_name():
    _calls, fakes = _fakes(down={"9.9.9.9"})
    row = _by_target(check_targets(DEFAULTS, **fakes))[("dns_servers", "9.9.9.9")]
    assert not row.ok
    assert row.reason == f"No answer for {DEFAULTS.dns_name} from this network"


def test_http_answer_with_another_status_is_reported_with_its_code():
    url = DEFAULTS.logger_http_url
    _calls, fakes = _fakes(http_codes={url: 403})
    row = _by_target(check_targets(DEFAULTS, **fakes))[("logger_http_url", url)]
    assert not row.ok and row.reason == "Answered with HTTP 403, expected 200 or 204"


def test_http_without_an_answer_is_no_answer():
    url = DEFAULTS.extra_http_urls[0]
    _calls, fakes = _fakes(down={url})
    row = _by_target(check_targets(DEFAULTS, **fakes))[("extra_http_urls", url)]
    assert not row.ok and row.reason == NO_ANSWER


def _urllib_certificate_failure():
    """The exception urllib raises for a certificate it cannot verify: a URLError raised
    while handling the ssl error, so the ssl error is its __context__."""
    import ssl
    import urllib.error
    try:
        try:
            raise ssl.SSLCertVerificationError(1, "certificate verify failed")
        except ssl.SSLError as err:
            raise urllib.error.URLError(err)
    except urllib.error.URLError as exc:
        return exc


def test_http_certificate_failure_gives_the_reason_not_no_answer():
    """R5 item 3: a certificate the PC cannot verify read "No answer"."""
    url = DEFAULTS.extra_http_urls[0]
    _calls, fakes = _fakes(down={url}, http_errors={url: _urllib_certificate_failure()})
    row = _by_target(check_targets(DEFAULTS, **fakes))[("extra_http_urls", url)]
    assert not row.ok
    assert row.reason != NO_ANSWER
    assert "certificate" in row.reason


def test_connectivity_check_uses_the_watchs_own_check():
    """web_url goes through the connection watch's check (expected body, no portal
    redirect), so the card agrees with what the watch will report."""
    _calls, fakes = _fakes(web_ok=False)
    row = _by_target(check_targets(DEFAULTS, **fakes))[("web_url", DEFAULTS.web_url)]
    assert not row.ok
    assert row.reason == "No answer, or a different page answered (a login page?)"


def test_answer_times_come_from_the_clock_for_probes_that_report_none():
    ticks = iter(range(0, 10_000, 5))
    _calls, fakes = _fakes()
    results = check_targets(DEFAULTS, **fakes, clock=lambda: next(ticks) / 1000, workers=1)
    dns_row = _by_target(results)[("dns_servers", "1.1.1.1")]
    assert dns_row.ok and dns_row.ms == 5.0


def test_a_probe_that_raises_is_a_failed_row_not_a_crash():
    _calls, fakes = _fakes()

    def boom(*_a, **_k):
        raise OSError("socket refused")

    fakes["tcp"] = boom
    rows = [r for r in check_targets(DEFAULTS, **fakes) if r.field == "tcp_hosts"]
    assert rows and all(not r.ok and r.reason == NO_ANSWER for r in rows)


# ── B3a: "Use this network's DNS servers" ────────────────────────────────────

def test_system_dns_servers_keeps_ipv4_in_order_without_repeats():
    info = {"dns_servers": ["192.168.68.1", "fe80::1", "8.8.8.8", "192.168.68.1",
                            "2001:4860:4860::8888", "1.1.1.1"]}
    assert probe_check.system_dns_servers(info) == ["192.168.68.1", "8.8.8.8", "1.1.1.1"]


def test_system_dns_servers_stops_at_five():
    info = {"dns_servers": [f"10.0.0.{i}" for i in range(1, 9)]}
    assert probe_check.system_dns_servers(info) == [f"10.0.0.{i}" for i in range(1, 6)]


def test_system_dns_servers_drops_junk_and_unspecified():
    info = {"dns_servers": ["0.0.0.0", "127.0.0.53", "not-an-ip", "", " 10.1.1.1 ", None]}
    assert probe_check.system_dns_servers(info) == ["10.1.1.1"]


def test_system_dns_servers_with_nothing_configured_is_empty():
    assert probe_check.system_dns_servers({}) == []
    assert probe_check.system_dns_servers({"dns_servers": None}) == []
