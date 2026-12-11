"""Characterization: today's derived probe values (Probe Targets audit 2026-12-11, A3).

These pin what v2.6.2 does, quirks included, so the A3 change (each derived value
depends only on its own field) moves exactly the values it means to and nothing else.
A3 (done): the F2 quirks are gone. ``_READS`` lists the fields each derived value
depends on; the parametrised test proves no other field moves it.
"""
from dataclasses import replace

import pytest

from modules import dns_correlator
from modules.probe_settings import DEFAULTS, parse_probe_settings, settings_fields

_DEFAULT_DERIVED = {
    "quick_ping_host": "1.1.1.1",
    "availability_hosts": ("8.8.8.8", "1.1.1.1"),
    "internet_reference_hosts": ("1.1.1.1", "8.8.8.8"),
    "isp_reference_resolvers": ("8.8.8.8", "1.1.1.1", "208.67.222.222"),
    "route_reference": "8.8.8.8",
    "diagnostic_ping_hosts": ("1.1.1.1", "8.8.8.8", "google.com", "cloudflare.com"),
    "comparison_domains": ("google.com", "cloudflare.com", "amazon.com",
                           "microsoft.com", "github.com"),
}


@pytest.mark.parametrize(("name", "expected"), sorted(_DEFAULT_DERIVED.items()))
def test_default_profile_derived_values(name, expected):
    assert getattr(DEFAULTS, name) == expected


def test_every_derived_property_is_pinned():
    props = {n for n, v in vars(type(DEFAULTS)).items() if isinstance(v, property)}
    assert props == set(_DEFAULT_DERIVED)


def test_parsed_default_fields_equal_defaults():
    # The Settings card saves parsed form text; an untouched form must stay "default".
    assert parse_probe_settings(settings_fields(DEFAULTS)) == DEFAULTS


# A3: each derived value reads only these fields. Changing any other field must leave
# it unchanged; this is the table the parametrised test below enforces.
_READS = {
    "quick_ping_host": {"ping_hosts"},
    "availability_hosts": {"ping_hosts"},
    "diagnostic_ping_hosts": {"ping_hosts"},
    "internet_reference_hosts": {"tcp_hosts"},
    "isp_reference_resolvers": {"dns_servers"},
    "route_reference": {"dns_servers"},
    "comparison_domains": {"dns_name", "tcp_hosts"},
}

# One valid non-default value per field.
_ALTERNATE = {
    "ping_hosts": ("192.0.2.1", "192.0.2.2"),
    "tcp_hosts": ("one.example.org", "two.example.org"),
    "dns_name": "lookup.example.org",
    "dns_servers": ("192.0.2.53", "198.51.100.53"),
    "web_url": "https://one.example.org/connect",
    "logger_http_url": "https://two.example.org/connect",
    "extra_http_urls": (),
    "ipv6_ping_host": "2001:db8::1",
    "ipv6_fallback_host": "dual.example.org",
    "download_url": "",
    "load_url": "",
    "public_ip_urls": ("https://ip.example.org",),
    "leak_base_url": "",
    "leak_domain": "leak.example.org",
}


def test_reads_table_covers_every_derived_property_and_field():
    assert set(_READS) == set(_DEFAULT_DERIVED)
    assert set(_ALTERNATE) == set(settings_fields(DEFAULTS))


@pytest.mark.parametrize("field", sorted(_ALTERNATE))
def test_changing_one_field_changes_only_the_values_that_read_it(field):
    profile = replace(DEFAULTS, **{field: _ALTERNATE[field]})
    for name, reads in _READS.items():
        if field not in reads:
            assert getattr(profile, name) == _DEFAULT_DERIVED[name], name


_CUSTOM_PING = replace(DEFAULTS, ping_hosts=_ALTERNATE["ping_hosts"])
_CUSTOM_DNS = replace(DEFAULTS, dns_servers=_ALTERNATE["dns_servers"])
_CUSTOM_TCP = replace(DEFAULTS, tcp_hosts=_ALTERNATE["tcp_hosts"])
_NO_LOAD_URL = replace(DEFAULTS, load_url="")


def test_custom_ping_hosts():
    p = _CUSTOM_PING
    assert p.quick_ping_host == "192.0.2.1"
    assert p.availability_hosts == ("192.0.2.1", "192.0.2.2")
    assert p.diagnostic_ping_hosts == ("192.0.2.1", "192.0.2.2")


def test_custom_dns_servers():
    p = _CUSTOM_DNS
    assert p.isp_reference_resolvers == ("192.0.2.53", "198.51.100.53")
    assert p.route_reference == "192.0.2.53"


def test_custom_tcp_hosts_become_the_offline_banner_and_comparison_hosts():
    p = _CUSTOM_TCP
    assert p.internet_reference_hosts == ("one.example.org", "two.example.org")
    assert p.comparison_domains == ("www.google.com", "one.example.org", "two.example.org")


def test_custom_dns_name_leads_the_comparison_domains():
    p = replace(DEFAULTS, dns_name="lookup.example.org")
    assert p.comparison_domains == ("lookup.example.org", *DEFAULTS.tcp_hosts)


def _correlator_targets(monkeypatch, profile, gateway=None):
    pinged, resolved = [], []
    monkeypatch.setattr(dns_correlator, "load_probe_settings", lambda: profile)
    monkeypatch.setattr(dns_correlator, "PING_COUNT", 1)
    monkeypatch.setattr(dns_correlator, "_ping_once",
                        lambda target, *a, **k: pinged.append(target) or 1.0)
    monkeypatch.setattr(dns_correlator, "_dns_resolve",
                        lambda domain: resolved.append(domain) or 1.0)
    monkeypatch.setattr(dns_correlator.time, "sleep", lambda _s: None)
    dns_correlator.scan(gateway_ip=gateway)
    return sorted(pinged), resolved


def test_dns_correlator_default_targets(monkeypatch):
    pinged, resolved = _correlator_targets(monkeypatch, DEFAULTS, gateway="192.168.1.1")
    assert pinged == ["1.1.1.1", "192.168.1.1", "8.8.8.8"]
    assert resolved == list(_DEFAULT_DERIVED["comparison_domains"])


def test_dns_correlator_targets_ignore_unrelated_fields(monkeypatch):
    pinged, _ = _correlator_targets(monkeypatch, _NO_LOAD_URL)
    assert pinged == ["1.1.1.1", "8.8.8.8"]


def test_dns_correlator_pings_every_custom_ping_host(monkeypatch):
    pinged, _ = _correlator_targets(monkeypatch, _CUSTOM_PING)
    assert pinged == ["192.0.2.1", "192.0.2.2"]
