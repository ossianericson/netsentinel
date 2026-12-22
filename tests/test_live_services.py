"""The parts that mocks cannot prove: the real CVE database, a real certificate, a real browser.

Marked live, so the normal suite skips them. Run: pytest -m live tests/test_live_services.py -s
(.github/workflows/branch-windows.yml does, on Windows).
"""
from __future__ import annotations

import re
import sys

import pytest

pytestmark = pytest.mark.live


# Each CVE is a well-known one whose affected range holds the version in the banner.
@pytest.mark.parametrize("banner, known", [
    ("OpenSSH 8.9p1 Ubuntu-3", "CVE-2023-38408"),
    ("nginx/1.18.0", "CVE-2021-23017"),
    ("dnsmasq-2.80", "CVE-2020-25681"),
    ("MySQL 5.7.30", "CVE-2020-14539"),
])
def test_the_cve_database_answers_for_an_old_version(banner, known):
    from modules.cve_lookup import lookup
    result = lookup(banner, max_results=None)
    print(f"\n{banner}: {result.total} CVEs {result.error}{result.not_testable_reason}")
    assert not result.not_testable and not result.error
    assert known in {c.cve_id for c in result.cves}


@pytest.mark.parametrize("banner", ["OpenSSH 10.2", "nginx/1.29.4", "dnsmasq-2.92"])
def test_a_recent_version_gets_few(banner):
    from modules.cve_lookup import lookup
    result = lookup(banner, max_results=None)
    print(f"\n{banner}: {result.total} CVEs {[c.cve_id for c in result.cves][:12]}")
    assert not result.not_testable and not result.error
    assert result.total <= 12


def test_a_public_certificate_has_its_dates():
    from modules.tls_checker import check_cert
    info = check_cert("github.com", 443)
    print(f"\ngithub.com: {info.issuer}, {info.not_after}, {info.days_remaining} days")
    assert not info.error and not info.not_testable
    assert info.issuer and info.not_before and info.not_after and info.days_remaining > 0
    assert not info.is_self_signed and not info.is_expired


@pytest.mark.skipif(sys.platform != "win32", reason="the browser every Windows PC has")
def test_edge_prints_the_report(tmp_path, monkeypatch):
    from modules import report_pdf
    monkeypatch.setitem(sys.modules, "weasyprint", None)
    temp = tmp_path / "C#dev temp"
    temp.mkdir()
    monkeypatch.setattr(report_pdf.tempfile, "tempdir", str(temp))
    out = tmp_path / "report.pdf"
    body = "".join(f"<h1 style='break-before:page'>Page {i}</h1>" for i in range(1, 4))
    report_pdf.save_pdf_report(out, html_content=f"<html><title>NetSentinel</title><body>{body}</body></html>")
    data = out.read_bytes()
    pages = len(re.findall(rb"/Type\s*/Page\b", data))
    print(f"\nEdge: {len(data)} bytes, {pages} pages")
    assert data.startswith(b"%PDF") and pages == 3      # a browser error page is one page
    assert list(temp.iterdir()) == []                   # no copy of the report left in temp
