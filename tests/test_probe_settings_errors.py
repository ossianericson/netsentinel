"""A4: every invalid Probe Targets field raises an error that names that field.

``ProbeSettingsError`` subclasses ``ValueError`` so svc.py and every existing caller that
catches ``ValueError`` keeps working (Probe Targets audit 2026-12-11, F5/A4).
"""
import pytest

from modules.probe_settings import (
    DEFAULTS,
    ProbeSettingsError,
    parse_probe_settings,
    settings_fields,
)

_BAD = {
    "ping_hosts": "goo gle.com",
    "tcp_hosts": "bad_host!",
    "dns_name": "-bad-",
    "dns_servers": "1.2.3",
    "web_url": "ftp://one.example.org/",
    "logger_http_url": "nonsense",
    "extra_http_urls": "ftp://a.example.org/",
    "ipv6_ping_host": "1.2.3.4",
    "ipv6_fallback_host": "bad host",
    "download_url": "ftp://d.example.org/",
    "load_url": "ftp://l.example.org/",
    "public_ip_urls": "nope",
    "leak_base_url": "https://bash.ws/dnsleak/test/?q=1",
    "leak_domain": "bad domain",
}


def test_every_field_has_a_bad_example():
    assert set(_BAD) == set(settings_fields(DEFAULTS))


@pytest.mark.parametrize("field", sorted(_BAD))
def test_invalid_field_names_itself(field):
    with pytest.raises(ProbeSettingsError) as caught:
        parse_probe_settings({field: _BAD[field]})
    assert caught.value.field == field
    assert isinstance(caught.value, ValueError)


@pytest.mark.parametrize("field", ["ping_hosts", "tcp_hosts", "dns_servers", "public_ip_urls"])
def test_message_quotes_the_bad_entry(field):
    with pytest.raises(ProbeSettingsError) as caught:
        parse_probe_settings({field: f"{settings_fields(DEFAULTS)[field]}, {_BAD[field]}"})
    assert f"'{_BAD[field]}'" in str(caught.value)


def test_too_many_hosts_names_the_limit():
    with pytest.raises(ProbeSettingsError) as caught:
        parse_probe_settings({"ping_hosts": ", ".join(f"192.0.2.{i}" for i in range(1, 7))})
    assert caught.value.field == "ping_hosts"
    assert "1 to 5" in str(caught.value)


def test_empty_required_host_list_is_refused():
    with pytest.raises(ProbeSettingsError) as caught:
        parse_probe_settings({"tcp_hosts": " , "})
    assert caught.value.field == "tcp_hosts"
