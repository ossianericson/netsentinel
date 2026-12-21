"""
Tests for modules/cve_lookup.py — pure logic (data classes + normalisation).
No live NVD API calls.
"""
from unittest.mock import patch
from urllib.error import URLError

import pytest

from modules.cve_lookup import (
    CVEResult, CVELookupResult, _normalise_service_version, lookup,
)


# ── CVEResult ──────────────────────────────────────────────────────────────────

class TestCVEResult:
    def test_nvd_url(self):
        r = CVEResult(
            cve_id="CVE-2021-44228",
            description="Log4Shell",
            cvss_score=10.0,
            severity="CRITICAL",
            published="2021-12-10",
        )
        assert r.nvd_url == "https://nvd.nist.gov/vuln/detail/CVE-2021-44228"

    def test_defaults(self):
        r = CVEResult(
            cve_id="CVE-2023-0001",
            description="Test",
            cvss_score=5.0,
            severity="MEDIUM",
            published="2023-01-01",
        )
        assert r.references == []


# ── CVELookupResult ────────────────────────────────────────────────────────────

class TestCVELookupResult:
    def _make_cves(self):
        return [
            CVEResult("CVE-2021-0001", "Desc", 9.8, "CRITICAL", "2021-01-01"),
            CVEResult("CVE-2021-0002", "Desc", 8.1, "HIGH",     "2021-01-02"),
            CVEResult("CVE-2021-0003", "Desc", 6.5, "MEDIUM",   "2021-01-03"),
            CVEResult("CVE-2021-0004", "Desc", 9.1, "CRITICAL", "2021-01-04"),
        ]

    def test_critical_count(self):
        result = CVELookupResult(keyword="openssh", cves=self._make_cves())
        assert result.critical_count == 2

    def test_high_count(self):
        result = CVELookupResult(keyword="openssh", cves=self._make_cves())
        assert result.high_count == 1

    def test_top_score(self):
        result = CVELookupResult(keyword="openssh", cves=self._make_cves())
        assert result.top_score == 9.8

    def test_top_score_empty(self):
        result = CVELookupResult(keyword="unknown")
        assert result.top_score == 0.0

    def test_critical_count_empty(self):
        result = CVELookupResult(keyword="unknown")
        assert result.critical_count == 0

    def test_error_field(self):
        result = CVELookupResult(keyword="test", error="timeout")
        assert result.error == "timeout"

    def test_from_cache_flag(self):
        result = CVELookupResult(keyword="test", from_cache=True)
        assert result.from_cache is True

    def test_not_testable_defaults_false(self):
        result = CVELookupResult(keyword="test")
        assert result.not_testable is False
        assert result.not_testable_reason == ""


# ── lookup() — network-unreachable is not_testable, not a false-clean result ───

class TestLookupNotTestable:
    def setup_method(self):
        # Force a cache miss on every test regardless of run order.
        from modules import cve_lookup as _m
        _m._cache.clear()

    def test_url_error_marks_not_testable(self):
        """Sprint 5b (A): the NVD API being unreachable must not read as
        'genuinely zero CVEs for this service' — both currently return an
        empty .cves list with no way to distinguish them."""
        with patch("modules.cve_lookup._nvd_request", side_effect=URLError("timed out")):
            result = lookup("OpenSSH 8.9p1 Ubuntu")
        assert result.cves == []
        assert result.not_testable is True
        assert result.not_testable_reason != ""

    def test_generic_exception_stays_plain_error_not_not_testable(self):
        """A non-network exception (e.g. malformed NVD response) is a genuine
        tool-level defect, not a target-unreachable signal — must stay a plain
        .error, unchanged from today's behavior."""
        with patch("modules.cve_lookup._nvd_request", side_effect=ValueError("bad json")):
            result = lookup("OpenSSH 8.9p1 Ubuntu")
        assert result.error != ""
        assert result.not_testable is False

    def test_no_parseable_version_stays_plain_error(self):
        """An unparseable banner is an input problem, not network unreachability."""
        result = lookup("")
        assert result.error != ""
        assert result.not_testable is False

    def test_successful_lookup_is_not_not_testable(self):
        with patch("modules.cve_lookup._nvd_request", return_value=[]):
            result = lookup("OpenSSH 8.9p1 Ubuntu")
        assert result.error == ""
        assert result.not_testable is False


# ── _normalise_service_version ─────────────────────────────────────────────────

class TestNormaliseServiceVersion:
    def test_openssh(self):
        result = _normalise_service_version("OpenSSH 8.9p1 Ubuntu")
        assert result is not None
        assert "OpenSSH" in result
        assert "8.9" in result

    def test_apache(self):
        result = _normalise_service_version("Apache/2.4.54")
        assert result is not None
        assert "Apache" in result
        assert "2.4.54" in result

    def test_microsoft_iis(self):
        result = _normalise_service_version("Microsoft-IIS/10.0")
        assert result is not None
        assert "IIS" in result
        assert "10.0" in result

    def test_nginx(self):
        result = _normalise_service_version("nginx/1.22.1")
        assert result is not None
        assert "nginx" in result
        assert "1.22.1" in result

    def test_mysql(self):
        result = _normalise_service_version("MySQL 8.0.31")
        assert result is not None
        assert "MySQL" in result

    def test_tomcat(self):
        result = _normalise_service_version("Tomcat/9.0.65")
        assert result is not None
        assert "Tomcat" in result

    def test_empty_string_returns_none(self):
        assert _normalise_service_version("") is None

    def test_none_input_returns_none(self):
        assert _normalise_service_version(None) is None

    def test_no_version_no_digits_returns_none(self):
        # Plain word with no digits — not useful for CVE lookup
        result = _normalise_service_version("SomeWeirdThing")
        assert result is None

    def test_fallback_preserves_version_string(self):
        # Unknown service but has a version number
        result = _normalise_service_version("FancyDaemon 3.1.4")
        assert result is not None
        assert "3.1.4" in result

    def test_truncates_at_60_chars(self):
        long_banner = "nginx/1.22.1 " + "x" * 100
        result = _normalise_service_version(long_banner)
        if result:
            assert len(result) <= 60

    def test_vsftpd(self):
        result = _normalise_service_version("vsftpd 3.0.5")
        assert result is not None
        assert "vsftpd" in result

    def test_redis(self):
        result = _normalise_service_version("redis 7.0.5")
        assert result is not None
        assert "Redis" in result


# ── Trust week D3: the keyword is only "<product> <version>" ────────────────────
# NVD keywordSearch requires every word to appear, so leftover banner text
# ("SSH-2.0-", "Ubuntu-3ubuntu0.10", "(Debian)") made real banners match nothing
# and read as "No CVEs found".

@pytest.mark.parametrize("banner, keyword", [
    ("OpenSSH 8.9p1 Ubuntu", "OpenSSH 8.9"),                       # the docstring's own example
    ("SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10", "OpenSSH 8.9"),   # a real raw SSH banner
    ("SSH-2.0-OpenSSH_9.6", "OpenSSH 9.6"),
    ("Apache/2.4.54 (Debian)", "Apache httpd 2.4.54"),
    ("Microsoft-IIS/10.0", "Microsoft IIS 10.0"),
    ("nginx/1.22.1", "nginx 1.22.1"),
    ("Tomcat/9.0.65", "Apache Tomcat 9.0.65"),
    ("MySQL 8.0.31-0ubuntu0.22.04.1", "MySQL 8.0.31"),
    ("dnsmasq-2.85", "dnsmasq 2.85"),                              # common on home routers
    ("SSH-2.0-dropbear_2020.81", "Dropbear SSH 2020.81"),          # common on home routers
])
def test_keyword_is_product_and_version_only(banner, keyword):
    assert _normalise_service_version(banner) == keyword
