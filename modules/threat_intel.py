"""
threat_intel.py — Threat Intelligence Feed integration (item 7).

Provides:
  • ThreatEntry  — data class for a threat indicator record
  • ThreatIntelDB — in-memory database; load from local cache files and check IPs/domains
  • refresh_from_feeds(cache_dir, progress_cb) — download public OSINT blocklists; returns
    the indicators plus each feed's state (fresh / saved copy / failed) and why
  • lookup_abuseipdb(ip, api_key) — query AbuseIPDB (only with explicit user consent)

Security rules observed
-----------------------
  • Only OUI prefix (first 3 octets) or full public IPs are sent to external APIs,
    never private/RFC1918 addresses (checked before any HTTP call).
  • AbuseIPDB API key stored in OS keychain by the UI layer (RULE 22-A).
  • All external HTTP calls: per-request timeout, 1-second rate-limit between
    calls to the same host (ARCH security requirement).
  • Never sends hostnames or full MACs to external services.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional
import urllib.error
import urllib.parse
import urllib.request

from modules.app_paths import get_app_data_dir
from modules.error_text import explain

_log = logging.getLogger(__name__)

_UA = "NetSentinel/1.9 (github.com/ossianericson/netsentinel)"

# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class ThreatEntry:
    indicator: str          # IP address or domain name
    itype:     str          # "ip" or "domain"
    categories: List[str]  # e.g. ["botnet_c2", "malware", "phishing"]
    source:    str          # feed name, e.g. "Feodo Tracker", "URLhaus", "custom"
    confidence: int         # 0–100
    last_seen:  str         # ISO-8601 date or empty string
    comment:   str = ""


@dataclass
class FeedStatus:
    """How one feed's refresh went. ``state``: "fresh" (downloaded), "cache" (download failed,
    the saved copy was used) or "failed" (download failed, no saved copy). ``reason`` is the
    plain-English why of a failed download (RULE-A2); the raw error goes to the log only."""
    name:   str
    state:  str
    reason: str = ""


# Same bands as the feed table's confidence colours (ui/pages/threat_intel_page.py).
THREAT_CONFIDENCE = 80
SUSPICIOUS_CONFIDENCE = 50

# What each lower-confidence feed actually saw, keyed by ThreatEntry.source.
_SUSPICIOUS_REASON = {
    "NetAPI":           "seen attacking honeypots",
    "Emerging Threats": "listed as compromised",
}


@dataclass(frozen=True)
class LookupVerdict:
    """How a local blocklist hit reads in the Threat Intel lookup.

    ``level`` is "threat" (>= 80), "suspicious" (50-79) or "listed" (below 50); the page
    picks the colour. A NetAPI honeypot hit (confidence 60) must not read like a Feodo C2.
    """
    level:  str
    label:  str
    reason: str


def lookup_verdict(entry: ThreatEntry) -> LookupVerdict:
    if entry.confidence >= THREAT_CONFIDENCE:
        return LookupVerdict("threat", "THREAT", ", ".join(entry.categories) or "unknown")
    reason = _SUSPICIOUS_REASON.get(entry.source, "listed on a blocklist")
    if entry.confidence >= SUSPICIOUS_CONFIDENCE:
        return LookupVerdict("suspicious", "Suspicious", reason)
    return LookupVerdict("listed", "Listed", reason)


@dataclass
class FeedRefresh:
    entries: List[ThreatEntry]
    feeds:   List[FeedStatus]

    @property
    def all_failed(self) -> bool:
        """No feed downloaded and none had a saved copy: nothing here is current."""
        return bool(self.feeds) and all(f.state == "failed" for f in self.feeds)


def feed_summary(feeds: List[FeedStatus]) -> str:
    """One line naming every feed that is stale or missing; "" when all downloaded."""
    parts = []
    for f in feeds:
        if f.state == "cache":
            parts.append(f"{f.name} could not be downloaded from this network, so its saved copy is used.")
        elif f.state == "failed":
            parts.append(f"{f.name} could not be downloaded and has no saved copy, so its indicators are missing.")
    return " ".join(parts)


class AbuseIpDbUnreachableError(Exception):
    """The AbuseIPDB API itself could not be reached (network error, timeout,
    rate-limit, malformed response) — distinct from a missing API key or a
    private IP, both of which are expected, by-design "nothing to check"
    outcomes that lookup_abuseipdb() still returns as a plain None."""


@dataclass
class AbuseIpDbResult:
    ip:             str
    abuse_score:    int      # 0–100
    country:        str
    isp:            str
    categories:     List[str] = field(default_factory=list)
    last_reported:  str = ""
    total_reports:  int = 0
    is_public:      bool = True


# ── Rate limiter ──────────────────────────────────────────────────────────────

_rate_locks: Dict[str, float] = {}
_rate_mutex = threading.Lock()
_MIN_INTERVAL = 1.0   # seconds between calls to the same host


def _rate_wait(host: str) -> None:
    """Enforce minimum 1-second gap between calls to the same host."""
    with _rate_mutex:
        last = _rate_locks.get(host, 0.0)
        now  = time.monotonic()
        wait = max(0.0, _MIN_INTERVAL - (now - last))
        _rate_locks[host] = now + wait
    if wait > 0:
        time.sleep(wait)


# ── Public IP guard ───────────────────────────────────────────────────────────

def _is_public_ip(ip: str) -> bool:
    """Return True only for globally-routable public IP addresses."""
    try:
        obj = ipaddress.ip_address(ip)
        return (
            obj.is_global
            and not obj.is_private
            and not obj.is_loopback
            and not obj.is_link_local
            and not obj.is_multicast
            and not obj.is_reserved
        )
    except ValueError:
        return False


# ── Feed parsers ──────────────────────────────────────────────────────────────

def _parse_feodo_json(data: bytes) -> List[ThreatEntry]:
    """
    Parse Abuse.ch Feodo Tracker botnet C2 JSON feed.
    Format: list of objects with "ip_address", "status", "malware", "first_seen", "last_online"
    """
    entries: List[ThreatEntry] = []
    try:
        records = json.loads(data)
        if isinstance(records, list):
            for r in records:
                ip = r.get("ip_address", "").strip()
                if not ip:
                    continue
                entries.append(ThreatEntry(
                    indicator=ip,
                    itype="ip",
                    categories=["botnet_c2"],
                    source="Feodo Tracker",
                    confidence=90,
                    last_seen=r.get("last_online", ""),
                    comment=r.get("malware", ""),
                ))
    except Exception:
        pass  # non-fatal
    return entries


def _parse_urlhaus_text(data: bytes) -> List[ThreatEntry]:
    """
    Parse URLhaus online hosts text file (one domain/IP per line, # comments).
    """
    entries: List[ThreatEntry] = []
    try:
        for raw_line in data.decode(errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            # Strip scheme if present
            line = re.sub(r"^https?://", "", line).split("/")[0].split(":")[0]
            if not line:
                continue
            try:
                ipaddress.ip_address(line)
                itype = "ip"
            except ValueError:
                itype = "domain"
            entries.append(ThreatEntry(
                indicator=line,
                itype=itype,
                categories=["malware"],
                source="URLhaus",
                confidence=75,
                last_seen="",
            ))
    except Exception:
        pass  # non-fatal
    return entries


def _parse_plain_ip_list(data: bytes, source: str, categories: List[str],
                         confidence: int) -> List[ThreatEntry]:
    """Generic parser for newline-delimited IP address files (# comments ignored)."""
    entries: List[ThreatEntry] = []
    try:
        for raw_line in data.decode(errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            # May contain CIDR or trailing text — extract the IP/CIDR
            ip_part = line.split()[0].split(",")[0]
            try:
                ipaddress.ip_network(ip_part, strict=False)
                entries.append(ThreatEntry(
                    indicator=ip_part,
                    itype="ip",
                    categories=categories,
                    source=source,
                    confidence=confidence,
                    last_seen="",
                ))
            except ValueError:
                pass  # non-fatal
    except Exception:
        pass  # non-fatal
    return entries


# ── Feed definitions ──────────────────────────────────────────────────────────

FEEDS = [
    {
        "name":       "Feodo Tracker (Botnet C2)",
        "url":        "https://feodotracker.abuse.ch/downloads/ipblocklist.json",
        "filename":   "feodo.json",
        "parser":     _parse_feodo_json,
    },
    {
        "name":       "Emerging Threats Compromised IPs",
        "url":        "https://rules.emergingthreats.net/blockrules/compromised-ips.txt",
        "filename":   "et_compromised.txt",
        "parser":     lambda d: _parse_plain_ip_list(d, "Emerging Threats", ["compromised"], 70),
    },
    {
        # Honeypot attackers from the last 48 h, CC BY 4.0 (https://netapi.com/compromised-ips/).
        # Weighted below Emerging Threats: mostly scanners on short-lived addresses.
        "name":       "NetAPI Nightwatch (honeypot attackers)",
        "url":        "https://netapi.com/api2/netapi-compromised-ips.txt",
        "filename":   "netapi_nightwatch.txt",
        "parser":     lambda d: _parse_plain_ip_list(d, "NetAPI", ["attacker"], 60),
    },
]

_DEFAULT_TIMEOUT = 15   # seconds per HTTP request
_MAX_FEED_BYTES = 16 * 1024 * 1024   # largest feed is ~390 KB; more is not a blocklist


# ── Cache management ──────────────────────────────────────────────────────────

def _cache_dir() -> Path:
    """Return the local cache directory for threat feed files (RULE 23).

    Earlier builds kept the files under %APPDATA% (Roaming). Saved copies found
    there move here, so a feed that cannot be downloaded still has one; a copy
    already here is never overwritten.
    """
    base = get_app_data_dir() / "threat_feeds"
    base.mkdir(parents=True, exist_ok=True)
    _migrate_old_cache(base)
    return base


def _migrate_old_cache(base: Path) -> None:
    old = Path(os.environ.get("APPDATA", Path.home())) / "NetSentinel" / "threat_feeds"
    if not old.is_dir() or old == base:
        return
    for feed in FEEDS:
        src, dst = old / feed["filename"], base / feed["filename"]
        if src.is_file() and not dst.exists():
            try:
                shutil.move(str(src), str(dst))   # keeps mtime: feed age is read from it
            except OSError:
                _log.debug("threat feed cache: %s not moved", src, exc_info=True)
    try:
        old.rmdir()
    except OSError:
        pass  # not empty (a copy was kept or not moved) — leave the old folder


_NO_USABLE_ADDRESSES = "The feed answered, but held no usable addresses (the service may be down or changed)."
_TOO_LARGE = "The feed answered with far more data than a blocklist holds, so it was not used."


class _UnusableFeed(ValueError):
    """A download that answered but cannot replace the saved copy; ``reason`` is shown."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _is_well_formed_empty_list(data: bytes) -> bool:
    """True for a feed that says "nothing listed right now" (``[]``, or only # comments),
    as opposed to an error page or an empty body, which hold no list at all."""
    text = data.decode("utf-8", errors="replace").strip()
    if text.startswith("["):
        try:
            return json.loads(text) == []
        except ValueError:
            return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return bool(lines) and all(line.startswith("#") for line in lines)


def _fetch_one_feed(
    feed: dict,
    cache_dir: Path,
    progress_cb: Optional[Callable[[str], None]],
) -> "tuple[List[ThreatEntry], FeedStatus]":
    """Download, cache, and parse a single feed. Falls back to the local
    cache file on any download failure, and says which happened. Runs inside the shared ThreadPoolExecutor
    in refresh_from_feeds() — one thread per feed, so a slow/unreachable host
    doesn't add its full timeout to every other feed's wait."""
    if progress_cb:
        progress_cb(f"Downloading {feed['name']}…")
    host = urllib.parse.urlparse(feed["url"]).hostname or feed["name"]
    cache_path = cache_dir / feed["filename"]
    try:
        _rate_wait(host)
        req = urllib.request.Request(feed["url"], headers={"User-Agent": _UA})
        with urllib.request.urlopen(req, timeout=_DEFAULT_TIMEOUT) as resp:
            data = resp.read(_MAX_FEED_BYTES + 1)
        if len(data) > _MAX_FEED_BYTES:
            raise _UnusableFeed(_TOO_LARGE)
        entries = feed["parser"](data)
        if not entries and not _is_well_formed_empty_list(data):
            raise _UnusableFeed(_NO_USABLE_ADDRESSES)
        cache_path.write_bytes(data)   # only a usable list replaces the saved copy
        if progress_cb:
            progress_cb(f"  {feed['name']}: {len(entries)} indicators loaded.")
        return entries, FeedStatus(feed["name"], "fresh")
    except Exception as exc:
        _log.warning("Threat feed %s could not be downloaded", feed["name"], exc_info=True)
        reason = exc.reason if isinstance(exc, _UnusableFeed) else explain(exc).why
        if progress_cb:
            progress_cb(f"  {feed['name']}: could not be downloaded. {reason}")
        if cache_path.exists():
            try:
                data = cache_path.read_bytes()
                entries = feed["parser"](data)
                if progress_cb:
                    progress_cb(f"  {feed['name']}: loaded from cache ({len(entries)} indicators).")
                return entries, FeedStatus(feed["name"], "cache", reason)
            except Exception:
                _log.debug("Threat feed cache %s unreadable", cache_path, exc_info=True)  # treated as no cache
        return [], FeedStatus(feed["name"], "failed", reason)


def refresh_from_feeds(
    cache_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> FeedRefresh:
    """
    Download all configured threat feeds, cache them locally, and return
    the combined ThreatEntry records plus each feed's state, in FEEDS order.

    Feeds are fetched concurrently (one thread per feed) so total wall time
    is bounded by the slowest single feed rather than their sum — with 2+
    feeds each carrying a 15 s timeout, sequential fetching held the calling
    thread busy long enough (and the UI-visible "Update Feeds" wait long
    enough) to widen the window for unrelated main-thread contention.

    Safe to call in a background thread. On complete failure ``entries`` is empty and
    ``all_failed`` is True.
    """
    if cache_dir is None:
        cache_dir = _cache_dir()

    from concurrent.futures import ThreadPoolExecutor

    all_entries: List[ThreatEntry] = []
    statuses: List[FeedStatus] = []
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        futures = [pool.submit(_fetch_one_feed, feed, cache_dir, progress_cb) for feed in FEEDS]
        for future in futures:
            entries, status = future.result()
            all_entries.extend(entries)
            statuses.append(status)

    if progress_cb:
        progress_cb(f"Done. {len(all_entries)} threat indicators loaded.")
    return FeedRefresh(all_entries, statuses)


def newest_saved_list(cache_dir: Optional[Path] = None) -> float:
    """When the newest saved list was downloaded (epoch seconds); 0.0 when there is none."""
    folder = cache_dir or _cache_dir()
    times = [0.0]
    for feed in FEEDS:
        try:
            times.append((folder / feed["filename"]).stat().st_mtime)
        except OSError:
            _log.debug("threat intel: no saved copy of %s", feed["name"])
    return max(times)


def load_from_cache(cache_dir: Optional[Path] = None) -> List[ThreatEntry]:
    """Load threat entries from local cache files without downloading."""
    if cache_dir is None:
        cache_dir = _cache_dir()
    all_entries: List[ThreatEntry] = []
    for feed in FEEDS:
        cache_path = cache_dir / feed["filename"]
        if cache_path.exists():
            try:
                data = cache_path.read_bytes()
                all_entries.extend(feed["parser"](data))
            except Exception:
                pass  # non-fatal
    return all_entries


# ── ThreatIntelDB ─────────────────────────────────────────────────────────────

#: The widest range a feed may list (IPv4 /16, IPv6 /32). A wider one is far more likely
#: a feed error than a real blocklist entry, and would flag whole providers.
_MIN_PREFIX = {4: 16, 6: 32}


def _trusted_network(indicator: str):
    """The address or range a feed line may flag, or None when it must never match:
    unparseable, not a public internet address (LAN, loopback, reserved), or too wide."""
    try:
        net = ipaddress.ip_network(indicator, strict=False)
    except ValueError:
        return None
    if not net.is_global or net.prefixlen < _MIN_PREFIX[net.version]:
        return None
    return net


class ThreatIntelDB:
    """
    In-memory threat indicator database.

    Build with ThreatIntelDB.from_entries() or ThreatIntelDB.from_cache().
    Use check_ip() / check_domain() to look up indicators.
    """

    def __init__(self) -> None:
        self._ip_index: Dict[str, ThreatEntry]     = {}
        self._cidr_list: List[tuple]                = []   # (network, ThreatEntry)
        self._domain_index: Dict[str, ThreatEntry]  = {}
        self._entries: List[ThreatEntry]            = []
        #: How each feed's download went when this DB came from a refresh; empty when it
        #: was built from the cache or from entries alone.
        self.feeds: List[FeedStatus]                = []

    @classmethod
    def from_entries(cls, entries: List[ThreatEntry]) -> "ThreatIntelDB":
        db = cls()
        db.load(entries)
        return db

    @classmethod
    def from_cache(cls, cache_dir: Optional[Path] = None) -> "ThreatIntelDB":
        return cls.from_entries(load_from_cache(cache_dir))

    def load(self, entries: List[ThreatEntry]) -> None:
        """Load (or replace) the database with a list of ThreatEntry records."""
        self._ip_index.clear()
        self._cidr_list.clear()
        self._domain_index.clear()
        self._entries = []
        for entry in entries:
            if entry.itype == "ip":
                ind = entry.indicator
                net = _trusted_network(ind)
                if net is None:
                    continue   # private, reserved, too wide or unparseable: never a hit
                self._entries.append(entry)
                if "/" in ind:
                    self._cidr_list.append((net, entry))
                else:
                    # Several feeds list the same address: keep the strongest
                    # claim, never just the last feed loaded (R6).
                    held = self._ip_index.get(ind)
                    if held is None or entry.confidence > held.confidence:
                        self._ip_index[ind] = entry
                continue
            self._entries.append(entry)
            if entry.itype == "domain":
                self._domain_index[entry.indicator.lower()] = entry

    def check_ip(self, ip: str) -> Optional[ThreatEntry]:
        """Return a ThreatEntry if the IP is in the database, else None."""
        entry = self._ip_index.get(ip)
        if entry:
            return entry
        try:
            addr = ipaddress.ip_address(ip)
            for net, e in self._cidr_list:
                if addr in net:
                    return e
        except ValueError:
            pass  # non-fatal
        return None

    def check_domain(self, domain: str) -> Optional[ThreatEntry]:
        """Return a ThreatEntry if the domain (or a parent) is in the database."""
        domain = domain.lower().rstrip(".")
        entry = self._domain_index.get(domain)
        if entry:
            return entry
        # Check parent domains
        parts = domain.split(".")
        for i in range(1, len(parts) - 1):
            parent = ".".join(parts[i:])
            entry = self._domain_index.get(parent)
            if entry:
                return entry
        return None

    def all_entries(self) -> List[ThreatEntry]:
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)


# ── AbuseIPDB integration (consent-gated, public IPs only) ───────────────────

_ABUSEIPDB_BASE = "https://api.abuseipdb.com/api/v2/check"
_ABUSE_CATEGORY_MAP = {
    3:  "Fraud Orders",     4:  "DDoS Attack",    5:  "FTP Brute-Force",
    6:  "Ping of Death",    7:  "Phishing",        8:  "Fraud VoIP",
    9:  "Open Proxy",       10: "Web Spam",        11: "Email Spam",
    12: "Blog Spam",        13: "VPN IP",          14: "Port Scan",
    15: "Hacking",          16: "SQL Injection",   17: "Spoofing",
    18: "Brute-Force",      19: "Bad Web Bot",     20: "Exploited Host",
    21: "Web App Attack",   22: "SSH",             23: "IoT Targeted",
}


def lookup_abuseipdb(
    ip: str,
    api_key: str,
    max_age_days: int = 30,
    timeout_s: int = 8,
) -> Optional[AbuseIpDbResult]:
    """
    Query AbuseIPDB for an IP reputation score.

    SECURITY: Only public IPs are queried (RFC1918/loopback/link-local blocked).
    PRIVACY:  Caller must obtain explicit user consent before calling this function.
    RATE:     1-second minimum gap enforced via _rate_wait().
    API KEY:  Must be loaded from OS keychain (RULE 22-A); never stored in QSettings.

    Returns None on failure or if the IP is private.
    """
    if not api_key:
        return None
    if not _is_public_ip(ip):
        return None

    _rate_wait("api.abuseipdb.com")
    params = f"ipAddress={urllib.parse.quote(ip)}&maxAgeInDays={max_age_days}&verbose"
    url = f"{_ABUSEIPDB_BASE}?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "Key":        api_key,
            "Accept":     "application/json",
            "User-Agent": _UA,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read())
        data = body.get("data", {})
        raw_cats = data.get("reports", [{}])
        cats_flat = []
        for report in raw_cats:
            for cat_id in report.get("categories", []):
                label = _ABUSE_CATEGORY_MAP.get(cat_id, str(cat_id))
                if label not in cats_flat:
                    cats_flat.append(label)
        # Fallback: top-level categories field (older API response format)
        if not cats_flat:
            for cat_id in data.get("categories", []):
                label = _ABUSE_CATEGORY_MAP.get(cat_id, str(cat_id))
                if label not in cats_flat:
                    cats_flat.append(label)
        return AbuseIpDbResult(
            ip=ip,
            abuse_score=data.get("abuseConfidenceScore", 0),
            country=data.get("countryCode", ""),
            isp=data.get("isp", ""),
            categories=cats_flat,
            last_reported=data.get("lastReportedAt", "") or "",
            total_reports=data.get("totalReports", 0),
            is_public=data.get("isPublic", True),
        )
    except Exception as exc:
        raise AbuseIpDbUnreachableError(str(exc)) from exc

