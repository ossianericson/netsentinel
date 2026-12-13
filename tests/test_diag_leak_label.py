"""Health Check's DNS leak row: an untested result must never look like a clean one."""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication, QLabel

    from ui import styles as _s
    from ui.scan_enrichment import ScanEnrichmentMixin
    from ui.tabs_helpers import _table
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules.network_diagnostics import DnsLeakEntry, DnsLeakResult


class _Stub(ScanEnrichmentMixin):
    pass


@pytest.fixture
def stub():
    s = _Stub()
    s._diag_leak_table = _table(["Resolver IP", "Country", "ASN / Org"])
    s._diag_leak_lbl = QLabel("—")
    yield s
    for widget in (s._diag_leak_table, s._diag_leak_lbl):
        try:
            widget.deleteLater()  # RULE-WIN4
        except RuntimeError:
            pass  # already destroyed
    for _ in range(3):
        QApplication.instance().processEvents()


@pytest.mark.parametrize("flags, token", [
    ({"not_testable": True}, "VIOLET"),
    ({"leak_detected": True}, "RED"),
    ({}, "GREEN"),
])
def test_label_colour_follows_the_result(stub, flags, token):
    stub._fill_diag_leak(DnsLeakResult(plain_verdict="verdict", **flags))
    assert stub._diag_leak_lbl.text() == "verdict"
    assert f"color:{getattr(_s, token)};" in stub._diag_leak_lbl.styleSheet()


def test_resolver_rows_are_replaced_on_each_run(stub):
    entry = DnsLeakEntry(server_ip="198.51.100.1", country="Sweden", org="Cloudflare Inc")
    stub._fill_diag_leak(DnsLeakResult(resolvers_seen=[entry, entry]))
    stub._fill_diag_leak(DnsLeakResult(resolvers_seen=[entry]))
    table = stub._diag_leak_table
    assert table.rowCount() == 1
    assert [table.item(0, c).text() for c in range(3)] == ["198.51.100.1", "Sweden", "Cloudflare Inc"]
