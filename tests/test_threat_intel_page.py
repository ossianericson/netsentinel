"""
Sprint 5b (B) -- ThreatIntelPage feed-refresh not_testable signal.

_on_db_ready() previously always emitted scan_complete regardless of outcome,
so "every OSINT feed failed to download and none had a cached fallback" (an
unreachable-network coverage gap) read identically to "feeds downloaded fine,
0 indicators today" -- the same false-clean-result pattern fixed elsewhere in
Sprint 5b, applied here without needing to touch modules/threat_intel.py at
all: _fetch_one_feed() already falls back to a stale local cache file on
download failure, so an EMPTY combined list from a live refresh specifically
means every feed failed AND none had ANY cached data -- a near-impossible
outcome for genuinely reachable public OSINT blocklists (which always carry
entries), not a plausible "0 threats found today" result.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication  # noqa: E402


def _make_page():
    from ui.pages.threat_intel_page import ThreatIntelPage
    app = QApplication.instance() or QApplication([])
    return ThreatIntelPage(parent=None), app


def _cleanup(page, app):
    page.deleteLater()
    for _ in range(3):
        app.processEvents()


class TestThreatIntelNotTestableSignal:
    def test_zero_entries_from_live_refresh_emits_not_testable(self):
        from modules.threat_intel import ThreatIntelDB
        page, app = _make_page()
        try:
            not_testable_msgs: list = []
            complete_count = [0]
            page.scan_not_testable.connect(lambda msg: not_testable_msgs.append(msg))
            page.scan_complete.connect(lambda: complete_count.__setitem__(0, complete_count[0] + 1))

            empty_db = ThreatIntelDB.from_entries([])
            page._on_db_ready(empty_db, from_cache=False)

            assert len(not_testable_msgs) == 1
            assert not_testable_msgs[0] != ""
            assert complete_count[0] == 0
        finally:
            _cleanup(page, app)

    def test_zero_entries_from_cache_load_does_not_emit_not_testable(self):
        """Loading an empty LOCAL cache (e.g. fresh install, never fetched) is
        a deliberate, expected action -- not a network coverage gap."""
        from modules.threat_intel import ThreatIntelDB
        page, app = _make_page()
        try:
            not_testable_msgs: list = []
            page.scan_not_testable.connect(lambda msg: not_testable_msgs.append(msg))

            empty_db = ThreatIntelDB.from_entries([])
            page._on_db_ready(empty_db, from_cache=True)

            assert not_testable_msgs == []
        finally:
            _cleanup(page, app)

    def test_nonzero_entries_emits_scan_complete_not_not_testable(self):
        from modules.threat_intel import ThreatEntry, ThreatIntelDB
        page, app = _make_page()
        try:
            not_testable_msgs: list = []
            complete_count = [0]
            page.scan_not_testable.connect(lambda msg: not_testable_msgs.append(msg))
            page.scan_complete.connect(lambda: complete_count.__setitem__(0, complete_count[0] + 1))

            db = ThreatIntelDB.from_entries([
                ThreatEntry(indicator="1.2.3.4", itype="ip", categories=["botnet_c2"],
                            source="test", confidence=80, last_seen=""),
            ])
            page._on_db_ready(db, from_cache=False)

            assert not_testable_msgs == []
            assert complete_count[0] == 1
        finally:
            _cleanup(page, app)


class TestAbuseNotTestableHandler:
    def test_on_abuse_not_testable_shows_could_not_test_not_private_ip_text(self):
        """Sprint 5b (B): an unreachable AbuseIPDB API must render as a
        distinguishable 'could not test' message, not the private/no-data
        wording used for a genuinely private IP or missing API key."""
        page, app = _make_page()
        try:
            page._lookup_btn.setEnabled(False)
            page._lookup_btn.setText("Checking…")
            page._lookup_result.setText("1.2.3.4: not in local blocklist.")

            page._on_abuse_not_testable("timed out")

            text = page._lookup_result.text()
            assert "could not test" in text.lower()
            # S6b (RULE-A2): the raw reason goes to the app log, not the verdict line.
            assert "timed out" not in text
            assert "private" not in text.lower()
            assert page._lookup_btn.isEnabled() is True
        finally:
            _cleanup(page, app)


class TestThreatIntelScanStartedSignal:
    def test_run_refresh_emits_scan_started(self, monkeypatch):
        """Sprint 5b (B): _run_refresh() previously set zero nav state at all
        (RULE-SS1 gap) -- the Scan Status card 'running' row depends on this.

        _run_refresh() defers the actual worker start via a zero-delay
        QTimer (RULE-WIN5) so WM_LBUTTONUP can return to Windows first. The
        autouse _flush_qt_events fixture calls processEvents() during test
        teardown, which would fire that deferred timer AFTER this test
        returns and spin up a real network-touching QThread -- neutered here
        by stubbing _start_refresh_worker to a no-op before triggering it."""
        page, app = _make_page()
        try:
            monkeypatch.setattr(page, "_start_refresh_worker", lambda: None)
            started_count = [0]
            page.scan_started.connect(lambda: started_count.__setitem__(0, started_count[0] + 1))
            page._run_refresh()
            assert started_count[0] == 1
        finally:
            _cleanup(page, app)


class TestFeedRefreshStatusLine:
    """R3 (regional networks §5.5): the status line says which feed is stale or missing."""

    def _db(self, entries, feeds):
        from modules.threat_intel import ThreatIntelDB
        db = ThreatIntelDB.from_entries(entries)
        db.feeds = feeds
        return db

    def test_a_feed_using_its_saved_copy_is_named_in_amber(self):
        from modules.threat_intel import FeedStatus, ThreatEntry
        from ui import styles as _s
        page, app = _make_page()
        try:
            entry = ThreatEntry(indicator="1.2.3.4", itype="ip", categories=["botnet_c2"],
                                source="test", confidence=80, last_seen="")
            page._on_db_ready(self._db([entry], [
                FeedStatus("Feodo Tracker (Botnet C2)", "fresh"),
                FeedStatus("Emerging Threats Compromised IPs", "cache", "It did not answer."),
            ]), from_cache=False)

            text = page._status_lbl.text()
            assert "Emerging Threats Compromised IPs" in text and "saved copy" in text
            assert "Feodo" not in text
            assert _s.AMBER.lower() in page._status_lbl.styleSheet().lower()
        finally:
            _cleanup(page, app)

    def test_every_feed_failed_reads_could_not_test_in_violet(self):
        from modules.threat_intel import FeedStatus
        from ui import styles as _s
        page, app = _make_page()
        try:
            page._on_db_ready(self._db([], [
                FeedStatus("Feodo Tracker (Botnet C2)", "failed", "The host name could not be found."),
                FeedStatus("Emerging Threats Compromised IPs", "failed", "The host name could not be found."),
            ]), from_cache=False)

            text = page._status_lbl.text()
            assert text.startswith("Could not test")
            assert "0 indicator" not in text
            assert _s.VIOLET.lower() in page._status_lbl.styleSheet().lower()
        finally:
            _cleanup(page, app)

    def test_all_feeds_fresh_keeps_the_plain_status(self):
        from modules.threat_intel import FeedStatus, ThreatEntry
        from ui import styles as _s
        page, app = _make_page()
        try:
            entry = ThreatEntry(indicator="1.2.3.4", itype="ip", categories=["botnet_c2"],
                                source="test", confidence=80, last_seen="")
            page._on_db_ready(self._db([entry], [FeedStatus("A", "fresh")]), from_cache=False)

            assert page._status_lbl.text().startswith("1 indicator(s) loaded from feeds.")
            assert _s.TEXT_SECONDARY.lower() in page._status_lbl.styleSheet().lower()
        finally:
            _cleanup(page, app)


class TestStatusLineShowsItsWholeText:
    """R4: at a 1328 px window the two-feed AMBER line was cut off ("…its saved cc")."""

    def test_the_long_saved_copy_line_wraps_to_its_full_height(self):
        from modules.threat_intel import FeedStatus, ThreatEntry, ThreatIntelDB
        page, app = _make_page()
        try:
            page.resize(1328, 900)
            page.show()
            entry = ThreatEntry(indicator="1.2.3.4", itype="ip", categories=["botnet_c2"],
                                source="test", confidence=80, last_seen="")
            db = ThreatIntelDB.from_entries([entry] * 3)
            reason = "The host name could not be found. DNS may be unavailable, or the name is misspelled."
            db.feeds = [
                FeedStatus("Feodo Tracker (Botnet C2)", "cache", reason),
                FeedStatus("Emerging Threats Compromised IPs", "cache", reason),
            ]
            page._on_db_ready(db, from_cache=False)
            for _ in range(5):
                app.processEvents()

            lbl = page._status_lbl
            assert lbl.wordWrap()
            assert lbl.height() >= lbl.heightForWidth(lbl.width()), "the tail is clipped"
            right = lbl.mapTo(page, lbl.rect().topRight()).x()
            assert right <= page.width(), "the line runs past the page"
        finally:
            _cleanup(page, app)

class TestLookupWordingByConfidence:
    """R5 item 1 (RULE-T7): a local blocklist hit is worded by its confidence, with the
    same bands as the feed table. NetAPI is ~94% of entries at confidence 60, so a
    scanner hit must not read like a Feodo botnet C2."""

    class _FakeDb:
        def __init__(self, entry):
            self._entry = entry

        def check_ip(self, _ip):
            return self._entry

    def _lookup(self, page, entry):
        from ui import styles as _s
        page._db = self._FakeDb(entry)
        page._consent_chk.setChecked(False)    # local feeds only, no AbuseIPDB worker
        page._lookup_field.setText(entry.indicator)
        page._run_lookup()
        return page._lookup_result.text(), _s

    def test_a_netapi_hit_reads_amber_suspicious_seen_attacking_honeypots(self):
        from modules.threat_intel import ThreatEntry
        page, app = _make_page()
        try:
            text, _s = self._lookup(page, ThreatEntry(
                "198.51.100.9", "ip", ["attacker"], "NetAPI", 60, ""))
            assert "Suspicious" in text
            assert "seen attacking honeypots" in text
            assert f"color:{_s.AMBER}" in text
            assert "THREAT" not in text
        finally:
            _cleanup(page, app)

    def test_a_feodo_c2_hit_still_reads_red_threat(self):
        from modules.threat_intel import ThreatEntry
        page, app = _make_page()
        try:
            text, _s = self._lookup(page, ThreatEntry(
                "198.51.100.10", "ip", ["botnet_c2"], "Feodo Tracker", 90, ""))
            assert "THREAT" in text
            assert "botnet_c2" in text
            assert f"color:{_s.RED}" in text
        finally:
            _cleanup(page, app)


class TestTableFillScaling:
    """RULE-PERF1: insertRow() per row with a cell widget in each row is O(n²).

    A real feed refresh fills 5,000 rows (each IP row carries a "View on map →"
    button); with insertRow() in the loop that blocked the GUI thread for 18 s and
    hung the 2026-12-13 chaos run right after Update Feeds.
    """

    @staticmethod
    def _entries(n):
        from modules.threat_intel import ThreatEntry
        return [ThreatEntry(indicator=f"10.{i // 65536}.{i // 256 % 256}.{i % 256}",
                            itype="ip", categories=["botnet_c2"], source="test",
                            confidence=80, last_seen="") for i in range(n)]

    def test_table_fill_time_grows_linearly(self):
        import statistics
        import time

        page, app = _make_page()
        try:
            # Only a visible view repositions its cell widgets on every insert —
            # a never-shown page hides the O(n²) cost entirely.
            page.resize(1600, 900)
            page.show()
            app.processEvents()
            page._first_shown = True
            small, large = self._entries(250), self._entries(1500)

            def _median_time(entries, repeats=3):
                times = []
                for _ in range(repeats):
                    t0 = time.perf_counter()
                    page._fill_table(entries)
                    times.append(time.perf_counter() - t0)
                return statistics.median(times)

            t_small = _median_time(small)
            t_large = _median_time(large)
            assert page._table.rowCount() == 1500
            if t_small < 1e-7:
                pytest.skip("below measurement threshold")
            ratio = t_large / t_small
            assert ratio < 15, (
                f"Scaling ratio {ratio:.1f}x for 6x rows suggests an O(n^2) table fill — "
                f"size the table once with setRowCount() instead of insertRow() per row "
                f"(RULE-PERF1; t_small={t_small:.4f}s, t_large={t_large:.4f}s)"
            )
        finally:
            _cleanup(page, app)


def test_the_empty_panel_shows_its_whole_sentence():
    """Phase 4: the layout centred every item, so the wrapped sentence got its narrow width and
    the height of another one: "check any IP address against them." lost its bottom (RULE-UI2)."""
    from PyQt6.QtWidgets import QLabel
    page, app = _make_page()
    try:
        page.resize(1060, 760)
        page.show()
        page._empty_lbl.show()
        for _ in range(5):
            app.processEvents()
        sub = next(lbl for lbl in page._empty_lbl.findChildren(QLabel) if lbl.wordWrap())
        assert sub.height() >= sub.heightForWidth(sub.width()), (
            f"{sub.width()} px wide needs {sub.heightForWidth(sub.width())} px, has {sub.height()}")
    finally:
        _cleanup(page, app)


def test_the_page_claims_no_blocking(qt_app, monkeypatch):
    """"Blocked IPs: 28,516". NetSentinel blocks nothing: it compares an address with public lists."""
    from PyQt6.QtWidgets import QAbstractButton, QLabel
    from ui.pages.threat_intel_page import ThreatIntelPage
    monkeypatch.setattr(ThreatIntelPage, "_load_cache", lambda self, *a, **k: None, raising=False)
    page = ThreatIntelPage()
    try:
        said = [w.text().upper() for kind in (QLabel, QAbstractButton) for w in page.findChildren(kind)]
        assert "ADDRESSES ON THE LISTS" in said and "DOMAINS ON THE LISTS" in said
        assert not [t for t in said if "BLOCKED" in t]
    finally:
        page.deleteLater()
        for _ in range(3):
            qt_app.processEvents()
