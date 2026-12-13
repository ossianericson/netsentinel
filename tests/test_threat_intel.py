"""Tests for modules/threat_intel.py — threat intelligence feed.

Also covers P3 regression: ThreatIntelPage._fill_table must cap rows at
_MAX_TABLE_ROWS to prevent a 20-26 s main-thread freeze on large feeds.

And a stability regression: refresh_from_feeds() must fetch feeds concurrently,
not sequentially — sequential fetching held the calling QThread (and the
UI-visible "Update Feeds" wait) busy for the sum of both feeds' timeouts,
widening the window in which unrelated main-thread contention (page-crossfade
animation + the WM_NCHITTEST native callback in ui/header.py) could fault.
"""
import json
import time
from unittest.mock import patch

import pytest

from modules.threat_intel import (
    ThreatEntry, ThreatIntelDB, _is_public_ip,
    _parse_feodo_json, _parse_urlhaus_text, _parse_plain_ip_list,
    lookup_abuseipdb, AbuseIpDbUnreachableError,
)


def test_import():
    from modules import threat_intel as m
    assert hasattr(m, "ThreatEntry")
    assert hasattr(m, "ThreatIntelDB")
    assert hasattr(m, "_is_public_ip")
    assert hasattr(m, "refresh_from_feeds")


def test_threat_entry_fields():
    e = ThreatEntry(
        indicator="198.51.100.1",
        itype="ip",
        categories=["botnet"],
        source="feodo",
        confidence=85,
        last_seen="2024-01-01",
    )
    assert e.indicator == "198.51.100.1"
    assert e.source == "feodo"
    assert "botnet" in e.categories
    assert e.confidence == 85


def test_is_public_ip_rfc1918():
    assert _is_public_ip("192.168.1.1") is False
    assert _is_public_ip("10.0.0.1") is False
    assert _is_public_ip("172.16.0.1") is False


def test_is_public_ip_loopback():
    assert _is_public_ip("127.0.0.1") is False


def test_is_public_ip_public():
    assert _is_public_ip("1.1.1.1") is True
    assert _is_public_ip("8.8.4.4") is True


# ── lookup_abuseipdb — network-unreachable is distinguishable (Sprint 5b B) ─────

class TestLookupAbuseIpDbNotTestable:
    """Before the fix, `except Exception: return None` conflated three causes
    (no API key / private IP / the API itself being unreachable) into an
    identical None return -- AbuseIpDbWorker then told the user a legitimate
    public IP was 'private/local or lookup returned no data', which is wrong
    when the real cause was a network/API failure."""

    def test_network_failure_raises_unreachable_error(self):
        with patch("urllib.request.urlopen", side_effect=OSError("timed out")):
            with pytest.raises(AbuseIpDbUnreachableError):
                lookup_abuseipdb("1.1.1.1", api_key="fake-key")

    def test_no_api_key_returns_none_not_error(self):
        """A missing API key is an expected, by-design 'nothing to check'
        outcome -- not a coverage gap -- so it must stay a plain None."""
        assert lookup_abuseipdb("1.1.1.1", api_key="") is None

    def test_private_ip_returns_none_not_error(self):
        """A private IP was never meant to be queried against a public
        database -- correct-by-design, not a testing gap."""
        assert lookup_abuseipdb("192.168.1.1", api_key="fake-key") is None

    def test_successful_lookup_returns_result_not_raising(self):
        fake_body = json.dumps({"data": {
            "abuseConfidenceScore": 0, "countryCode": "US", "isp": "Test ISP",
            "reports": [], "categories": [], "lastReportedAt": "", "totalReports": 0,
            "isPublic": True,
        }}).encode("utf-8")

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return fake_body

        with patch("urllib.request.urlopen", return_value=_FakeResp()):
            result = lookup_abuseipdb("1.1.1.1", api_key="fake-key")
        assert result is not None
        assert result.ip == "1.1.1.1"


def test_parse_feodo_json_valid():
    # Feodo feed is a flat JSON array (not nested under "blocklist")
    data = json.dumps([
        {"ip_address": "1.2.3.4", "malware": "Emotet", "last_online": "2024-01-01", "status": "online"}
    ]).encode()
    entries = _parse_feodo_json(data)
    assert len(entries) >= 1
    assert any(e.indicator == "1.2.3.4" for e in entries)


def test_parse_feodo_json_invalid():
    entries = _parse_feodo_json(b"not json")
    assert entries == []


def test_parse_urlhaus_text_returns_list():
    data = b"# comment\n2024-01-01,http://1.2.3.4/malware,online,phishing,\n"
    entries = _parse_urlhaus_text(data)
    assert isinstance(entries, list)


def test_parse_plain_ip_list():
    data = b"# comment\n1.2.3.4\n5.6.7.8\n"
    entries = _parse_plain_ip_list(data, "test_source", ["malware"], 75)
    assert len(entries) == 2
    indicators = {e.indicator for e in entries}
    assert "1.2.3.4" in indicators
    assert "5.6.7.8" in indicators


def test_plain_ip_list_parses_ips():
    # _parse_plain_ip_list parses all IPs; RFC1918 filtering happens at query time
    data = b"1.2.3.4\n5.6.7.8\n"
    entries = _parse_plain_ip_list(data, "test", [], 50)
    indicators = {e.indicator for e in entries}
    assert "1.2.3.4" in indicators
    assert "5.6.7.8" in indicators


def test_threat_intel_db_empty():
    db = ThreatIntelDB()
    assert db.check_ip("1.2.3.4") is None


def test_threat_intel_db_from_entries():
    entry = ThreatEntry(
        indicator="1.2.3.4", itype="ip", categories=["botnet"],
        source="feodo", confidence=90, last_seen="2024",
    )
    db = ThreatIntelDB.from_entries([entry])
    result = db.check_ip("1.2.3.4")
    assert result is not None
    assert result.indicator == "1.2.3.4"


def test_threat_intel_db_miss():
    entry = ThreatEntry(
        indicator="1.2.3.4", itype="ip", categories=[],
        source="feodo", confidence=50, last_seen="",
    )
    db = ThreatIntelDB.from_entries([entry])
    assert db.check_ip("5.5.5.5") is None


@pytest.mark.parametrize("order", ["strong_first", "weak_first"])
def test_an_address_on_two_feeds_keeps_the_stronger_entry(order):
    """R6: entries load in feed order and the last one won, so NetAPI (60, loaded last)
    replaced Emerging Threats (70) for 905 of its 1,801 addresses, and a Feodo C2 (90,
    red THREAT) listed by NetAPI too would read amber "Suspicious"."""
    feodo = ThreatEntry(indicator="5.6.7.8", itype="ip", categories=["botnet_c2"],
                        source="Feodo Tracker", confidence=90, last_seen="")
    netapi = ThreatEntry(indicator="5.6.7.8", itype="ip", categories=["attacker"],
                         source="NetAPI", confidence=60, last_seen="")
    entries = [feodo, netapi] if order == "strong_first" else [netapi, feodo]

    hit = ThreatIntelDB.from_entries(entries).check_ip("5.6.7.8")

    assert hit is feodo


def test_threat_intel_db_size():
    entries = [
        ThreatEntry(indicator=f"1.2.3.{i}", itype="ip", categories=[], source="test", confidence=50, last_seen="")
        for i in range(10)
    ]
    db = ThreatIntelDB.from_entries(entries)
    assert len(db) == 10


# ── Stability regression: feeds must be fetched concurrently, not sequentially ─

def test_refresh_from_feeds_runs_feeds_concurrently(tmp_path, monkeypatch):
    """Each feed's simulated download sleeps _DELAY seconds. Sequential fetching
    takes >= len(FEEDS) * _DELAY; concurrent fetching takes ~= _DELAY regardless
    of feed count. Assert wall time stays close to a single feed's delay."""
    from modules import threat_intel as ti

    assert len(ti.FEEDS) >= 2, "test assumes at least 2 configured feeds"
    _DELAY = 0.4

    class _FakeResp:
        def __init__(self, data):
            self._data = data
        def read(self, n=-1):
            return self._data
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def _fake_urlopen(req, timeout=None):
        time.sleep(_DELAY)
        return _FakeResp(b"")

    monkeypatch.setattr(ti.urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    t0 = time.time()
    ti.refresh_from_feeds(cache_dir=tmp_path)
    elapsed = time.time() - t0

    # Sequential would take len(FEEDS) * _DELAY (0.8s+ for 2 feeds); concurrent
    # should land close to a single _DELAY. Generous margin for CI jitter.
    assert elapsed < _DELAY * 1.8, (
        f"refresh_from_feeds took {elapsed:.2f}s for {len(ti.FEEDS)} feeds each "
        f"delayed {_DELAY}s — feeds appear to be fetched sequentially, not concurrently"
    )


def test_fetch_one_feed_falls_back_to_cache_on_failure(tmp_path, monkeypatch):
    from modules import threat_intel as ti

    feed = ti.FEEDS[0]
    cache_path = tmp_path / feed["filename"]
    cache_path.write_bytes(b"1.2.3.4\n")

    def _fail_urlopen(req, timeout=None):
        raise OSError("network unreachable")

    monkeypatch.setattr(ti.urllib.request, "urlopen", _fail_urlopen)
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    entries, status = ti._fetch_one_feed(feed, tmp_path, progress_cb=None)
    # Whatever the feed's parser makes of "1.2.3.4\n" — just confirm the cache
    # path was read (no exception) rather than the function returning empty
    # solely because the network call raised.
    assert isinstance(entries, list)
    assert status.state == "cache"


# ── P3 regression: _fill_table must cap rows at _MAX_TABLE_ROWS ───────────────

def test_fill_table_max_rows_constant_defined():
    """_MAX_TABLE_ROWS must be defined and have a sane value (P3 regression)."""
    from ui.pages.threat_intel_page import ThreatIntelPage
    cap = ThreatIntelPage._MAX_TABLE_ROWS
    assert isinstance(cap, int)
    assert 1_000 <= cap <= 20_000, f"_MAX_TABLE_ROWS={cap} is outside expected 1k-20k range"


def test_fill_table_caps_at_max_rows(qt_app):
    """_fill_table with N > _MAX_TABLE_ROWS must only insert _MAX_TABLE_ROWS rows.

    Regression for P3: rendering 50k+ rows caused a 20-26 s main-thread freeze.
    """
    import pytest
    if qt_app is None:
        pytest.skip("No QApplication")

    from ui.pages.threat_intel_page import ThreatIntelPage

    cap = ThreatIntelPage._MAX_TABLE_ROWS
    # Build cap+50 entries to exercise the limiting code path
    entries = [
        ThreatEntry(
            indicator=f"198.51.100.{i % 256}",
            itype="ip",
            categories=["test"],
            source="test",
            confidence=50,
            last_seen="2024-01-01",
        )
        for i in range(cap + 50)
    ]

    page = ThreatIntelPage()
    page._threat_entries = entries
    page._fill_table(entries)

    assert page._table.rowCount() == cap, (
        f"Expected exactly {cap} rows, got {page._table.rowCount()}"
    )

    try:
        page.deleteLater()
    except RuntimeError:
        pass  # non-fatal
    if qt_app:
        for _ in range(3):
            qt_app.processEvents()


# ── R3 (regional networks §5.5): a blocked feed says why, never the raw error ─────

_RAW = "RAW-EXCEPTION-TEXT-xyz"


def _blocked(req, timeout=None):
    raise ConnectionResetError(10054, _RAW)


def _feed_ok(req, timeout=None):
    class _Resp:
        def read(self, n=-1):
            return b"1.2.3.4\n"
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    return _Resp()


@pytest.mark.parametrize("cached, state", [(True, "cache"), (False, "failed")])
def test_a_blocked_feed_reports_a_plain_reason_and_its_state(tmp_path, monkeypatch, cached, state):
    from modules import threat_intel as ti
    from modules.error_text import explain

    feed = ti.FEEDS[1]
    if cached:
        (tmp_path / feed["filename"]).write_bytes(b"1.2.3.4\n")
    monkeypatch.setattr(ti.urllib.request, "urlopen", _blocked)
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)
    lines: list = []

    entries, status = ti._fetch_one_feed(feed, tmp_path, progress_cb=lines.append)

    assert status.name == feed["name"]
    assert status.state == state
    assert status.reason == explain(ConnectionResetError(10054, _RAW)).why
    assert bool(entries) is cached
    assert lines and not any(_RAW in line for line in lines), lines
    assert any(status.reason in line for line in lines), lines


def test_a_feed_that_downloads_is_fresh(tmp_path, monkeypatch):
    from modules import threat_intel as ti

    monkeypatch.setattr(ti.urllib.request, "urlopen", _feed_ok)
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    entries, status = ti._fetch_one_feed(ti.FEEDS[1], tmp_path, progress_cb=None)

    assert entries and status.state == "fresh" and status.reason == ""


def test_refresh_returns_each_feeds_state_in_feed_order(tmp_path, monkeypatch):
    from modules import threat_intel as ti

    monkeypatch.setattr(ti.urllib.request, "urlopen", _blocked)
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    refresh = ti.refresh_from_feeds(cache_dir=tmp_path)

    assert refresh.entries == []
    assert [f.name for f in refresh.feeds] == [f["name"] for f in ti.FEEDS]
    assert all(f.state == "failed" for f in refresh.feeds)
    assert refresh.all_failed


def test_feed_summary_names_what_is_stale_or_missing():
    from modules.threat_intel import FeedStatus, feed_summary

    assert feed_summary([FeedStatus("A", "fresh"), FeedStatus("B", "fresh")]) == ""
    stale = feed_summary([FeedStatus("A", "fresh"), FeedStatus("B", "cache", "It timed out.")])
    assert "B" in stale and "saved copy" in stale and "A" not in stale
    missing = feed_summary([FeedStatus("A", "failed", "It timed out.")])
    assert "A" in missing and "missing" in missing


# ── RULE 23: the feed cache lives under get_app_data_dir() ──────────────────
#
# _cache_dir() used %APPDATA% (Roaming), not get_app_data_dir() (%LOCALAPPDATA%).
# Moving it must keep a user's saved copies: they are what the page falls back
# to when a feed cannot be downloaded from this network.

@pytest.fixture
def cache_homes(tmp_path, monkeypatch):
    """Point the old (%APPDATA%) and new (get_app_data_dir()) homes at tmp_path."""
    from modules.app_paths import get_app_data_dir

    old_home = tmp_path / "roaming"
    monkeypatch.setenv("APPDATA", str(old_home))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "local"))
    # macOS takes the app data dir from Path.home(), not from an env var:
    # without this, "new" is the shared session dir an earlier test created.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    old = old_home / "NetSentinel" / "threat_feeds"
    new = get_app_data_dir() / "threat_feeds"
    return old, new


def test_feed_cache_lives_in_the_app_data_dir(cache_homes):
    from modules.threat_intel import _cache_dir

    _old, new = cache_homes
    assert _cache_dir() == new
    assert new.is_dir()


def test_saved_feed_copies_move_to_the_app_data_dir(cache_homes):
    import os
    from modules.threat_intel import FEEDS, _cache_dir

    old, new = cache_homes
    old.mkdir(parents=True)
    stamp = 1_700_000_000
    for feed in FEEDS:
        p = old / feed["filename"]
        p.write_text("saved " + feed["filename"], encoding="utf-8")
        os.utime(p, (stamp, stamp))

    _cache_dir()

    for feed in FEEDS:
        moved = new / feed["filename"]
        assert moved.read_text(encoding="utf-8") == "saved " + feed["filename"]
        assert int(moved.stat().st_mtime) == stamp   # the page reads feed age from mtime
        assert not (old / feed["filename"]).exists()
    assert not old.exists()   # emptied, so removed


def test_a_copy_already_in_the_app_data_dir_is_kept(cache_homes):
    from modules.threat_intel import FEEDS, _cache_dir

    old, new = cache_homes
    name = FEEDS[0]["filename"]
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / name).write_text("older", encoding="utf-8")
    (new / name).write_text("current", encoding="utf-8")

    _cache_dir()

    assert (new / name).read_text(encoding="utf-8") == "current"
    assert (old / name).read_text(encoding="utf-8") == "older"   # left, not deleted

# ── NetAPI honeypot feed (issue #58) ─────────────────────────────────────────

def _feed_by_host(host):
    from urllib.parse import urlparse
    from modules.threat_intel import FEEDS
    matches = [f for f in FEEDS if urlparse(f["url"]).hostname == host]
    assert len(matches) == 1, f"expected one feed from {host}, found {len(matches)}"
    return matches[0]


def test_netapi_feed_parses_one_attacker_ip_per_line():
    feed = _feed_by_host("netapi.com")
    data = b"# NetAPI honeypot attackers\n203.0.113.7\n\n198.51.100.23\nnot-an-ip\n"

    entries = feed["parser"](data)

    assert [e.indicator for e in entries] == ["203.0.113.7", "198.51.100.23"]
    for e in entries:
        assert e.itype == "ip"
        assert e.source == "NetAPI"           # CC BY 4.0: the source is named
        assert e.categories == ["attacker"]


def test_netapi_feed_is_weighted_below_emerging_threats():
    # A 48-hour honeypot list is mostly scanners on short-lived addresses, so a
    # hit counts for less than one from the curated Emerging Threats list.
    netapi = _feed_by_host("netapi.com")["parser"](b"203.0.113.7\n")[0]
    et = _feed_by_host("rules.emergingthreats.net")["parser"](b"203.0.113.7\n")[0]
    assert netapi.confidence < et.confidence


def test_netapi_feed_is_saved_under_its_own_file():
    from modules.threat_intel import FEEDS
    names = [f["filename"] for f in FEEDS]
    assert len(names) == len(set(names))
    assert _feed_by_host("netapi.com")["filename"].endswith(".txt")


# ── Lookup wording by confidence (R5 item 1) ─────────────────────────────────
# Same thresholds as the feed table's confidence colours (threat_intel_page):
# >= 80 is a threat, 50-79 is suspicious and worded by what the feed saw.

def _hit(source: str, confidence: int, categories=None) -> ThreatEntry:
    return ThreatEntry(indicator="203.0.113.7", itype="ip", categories=categories or [],
                       source=source, confidence=confidence, last_seen="")


class TestLookupVerdict:
    def test_a_feodo_c2_hit_is_a_threat(self):
        from modules.threat_intel import lookup_verdict
        v = lookup_verdict(_hit("Feodo Tracker", 90, ["botnet_c2"]))
        assert v.level == "threat"
        assert v.label == "THREAT"

    def test_a_netapi_honeypot_hit_is_suspicious_not_a_threat(self):
        from modules.threat_intel import lookup_verdict
        v = lookup_verdict(_hit("NetAPI", 60, ["attacker"]))
        assert v.level == "suspicious"
        assert v.label == "Suspicious"
        assert "seen attacking honeypots" in v.reason

    def test_an_emerging_threats_hit_says_listed_as_compromised(self):
        from modules.threat_intel import lookup_verdict
        v = lookup_verdict(_hit("Emerging Threats", 70, ["compromised"]))
        assert v.level == "suspicious"
        assert "listed as compromised" in v.reason

    @pytest.mark.parametrize("conf, level", [(80, "threat"), (79, "suspicious"),
                                             (50, "suspicious"), (49, "listed")])
    def test_thresholds_match_the_feed_table(self, conf, level):
        from modules.threat_intel import lookup_verdict
        assert lookup_verdict(_hit("custom", conf)).level == level

    def test_an_unknown_source_in_the_suspicious_band_gets_a_generic_reason(self):
        from modules.threat_intel import lookup_verdict
        v = lookup_verdict(_hit("custom", 60))
        assert v.reason == "listed on a blocklist"

    def test_a_low_confidence_listing_is_never_called_a_threat(self):
        from modules.threat_intel import lookup_verdict
        v = lookup_verdict(_hit("custom", 30))
        assert v.label == "Listed"


# ── R6: a feed that answers with junk must not replace the last good copy ─────────

def _answers(body: bytes):
    def _urlopen(req, timeout=None):
        class _Resp:
            def read(self, n=-1):
                return body if n is None or n < 0 else body[:n]
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
        return _Resp()
    return _urlopen


def test_a_download_with_no_usable_addresses_keeps_the_saved_copy(tmp_path, monkeypatch):
    """The response was written over the cache before it was parsed, so an HTML error
    page or an empty body replaced the last good list and read as "fresh", 0 indicators."""
    from modules import threat_intel as ti

    feed = ti.FEEDS[2]
    cache = tmp_path / feed["filename"]
    cache.write_bytes(b"1.2.3.4\n")
    monkeypatch.setattr(ti.urllib.request, "urlopen", _answers(b"<html>502 Bad Gateway</html>"))
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    entries, status = ti._fetch_one_feed(feed, tmp_path, progress_cb=None)

    assert [e.indicator for e in entries] == ["1.2.3.4"]
    assert status.state == "cache"
    assert status.reason
    assert cache.read_bytes() == b"1.2.3.4\n"


@pytest.mark.parametrize("feed_index, body", [(0, b"[]"), (1, b"# no compromised hosts today\n")])
def test_a_well_formed_empty_list_is_fresh_and_replaces_the_saved_copy(
        tmp_path, monkeypatch, feed_index, body):
    """Feodo lists 5 C2s today and can list none: that is news, not junk. Keeping the old
    copy would show servers that are gone and blame the service for nothing."""
    from modules import threat_intel as ti

    feed = ti.FEEDS[feed_index]
    cache = tmp_path / feed["filename"]
    cache.write_bytes(b"1.2.3.4\n")
    monkeypatch.setattr(ti.urllib.request, "urlopen", _answers(body))
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    entries, status = ti._fetch_one_feed(feed, tmp_path, progress_cb=None)

    assert entries == []
    assert status.state == "fresh"
    assert cache.read_bytes() == body


@pytest.mark.parametrize("indicator, probe", [
    ("0.0.0.0/0", "8.8.8.8"),            # would make every address a hit
    ("8.0.0.0/8", "8.8.8.8"),            # wider than any blocklist range we trust
    ("192.168.0.0/16", "192.168.1.10"),  # the user's own LAN
    ("10.0.0.5", "10.0.0.5"),
    ("127.0.0.1", "127.0.0.1"),
])
def test_a_feed_line_cannot_flag_private_addresses_or_huge_ranges(indicator, probe):
    """Feeds are run by others and parsed as given. One bad line (an error, a format
    change, junk) must not turn the user's LAN or the whole internet into "threats"."""
    bad = ThreatEntry(indicator=indicator, itype="ip", categories=["attacker"],
                      source="NetAPI", confidence=60, last_seen="")
    good = ThreatEntry(indicator="1.2.3.4", itype="ip", categories=["attacker"],
                       source="NetAPI", confidence=60, last_seen="")

    db = ThreatIntelDB.from_entries([bad, good])

    assert db.check_ip(probe) is None
    assert db.check_ip("1.2.3.4") is good


def test_a_narrow_public_range_still_matches():
    net = ThreatEntry(indicator="45.95.147.0/24",
                      itype="ip", categories=["attacker"], source="NetAPI", confidence=60,
                      last_seen="")
    assert ThreatIntelDB.from_entries([net]).check_ip("45.95.147.20") is net


def test_an_oversized_download_keeps_the_saved_copy(tmp_path, monkeypatch):
    """resp.read() had no limit: a feed answering with gigabytes would be read whole
    into memory. The largest feed is ~390 KB today."""
    from modules import threat_intel as ti

    feed = ti.FEEDS[2]
    cache = tmp_path / feed["filename"]
    cache.write_bytes(b"1.2.3.4\n")
    huge = b"5.6.7.8\n" * (ti._MAX_FEED_BYTES // 8 + 2)
    monkeypatch.setattr(ti.urllib.request, "urlopen", _answers(huge))
    monkeypatch.setattr(ti, "_rate_wait", lambda host: None)

    entries, status = ti._fetch_one_feed(feed, tmp_path, progress_cb=None)

    assert [e.indicator for e in entries] == ["1.2.3.4"]
    assert status.state == "cache"
    assert cache.read_bytes() == b"1.2.3.4\n"
