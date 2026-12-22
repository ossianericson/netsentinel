"""
CVE Lookup — queries the NVD REST API v2 for known vulnerabilities matching
a service name + version string detected by the port scanner.

A product modules/cve_cpe.py knows is looked up by its CPE name: NVD is asked for all of
the product's CVEs once, and which of them cover the version is worked out here. Anything
else is a keyword search, which only finds CVEs whose text names the version.

Rate limits (NVD):
  - Without API key: 5 requests / 30 seconds
  - With API key  : 50 requests / 30 seconds  (set NVD_API_KEY env var)

Results are cached in memory for the lifetime of the process to avoid
hammering the API when the same service appears on multiple devices.

If the API is unreachable nothing is raised: the result is marked not_testable, so it
never reads as "no CVEs".
"""

from __future__ import annotations

import os
import time
import threading
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from urllib.error import URLError
import json
from modules.cve_cpe import Software, identify, is_affected, match_string
from modules.error_text import reason as _reason

# ── Configuration ─────────────────────────────────────────────────────────────

NVD_BASE = "https://services.nvd.nist.gov/rest/json/cves/2.0"
_API_KEY  = os.environ.get("NVD_API_KEY", "")

# Delay between requests (seconds) — stay inside rate limit
_DELAY_NO_KEY  = 6.5   # ~4.6/30s safe margin without key
_DELAY_WITH_KEY = 0.7  # ~42/30s safe margin with key
_REQUEST_DELAY  = _DELAY_WITH_KEY if _API_KEY else _DELAY_NO_KEY

_PAGE_SIZE = 2000   # the most NVD sends at once

# In-memory cache: NVD query (as sent) → its raw "vulnerabilities" entries
_cache: dict[tuple, list] = {}
_cache_lock = threading.Lock()
_last_request_time: float = 0.0
_rate_lock = threading.Lock()


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class CVEResult:
    cve_id:      str
    description: str
    cvss_score:  float       # V3 base score, 0.0 if unavailable
    severity:    str         # CRITICAL / HIGH / MEDIUM / LOW / NONE
    published:   str         # ISO date string
    references:  List[str] = field(default_factory=list)

    @property
    def nvd_url(self) -> str:
        return f"https://nvd.nist.gov/vuln/detail/{self.cve_id}"


@dataclass
class CVELookupResult:
    keyword:    str
    cves:       List[CVEResult] = field(default_factory=list)
    from_cache: bool = False
    error:      str  = ""
    total:      int  = 0     # every match; `cves` holds only the most severe of them
    not_testable:        bool = False
    not_testable_reason: str  = ""

    @property
    def critical_count(self) -> int:
        return sum(1 for c in self.cves if c.severity == "CRITICAL")

    @property
    def high_count(self) -> int:
        return sum(1 for c in self.cves if c.severity == "HIGH")

    @property
    def top_score(self) -> float:
        return max((c.cvss_score for c in self.cves), default=0.0)


# ── Version normalisation ─────────────────────────────────────────────────────

def _normalise_service_version(service_version: str) -> Optional[str]:
    """
    Convert a raw banner version string into a useful NVD keyword, or None when it
    shows no version (every CVE a product ever had says nothing about this device).

    Examples:
      "OpenSSH 8.9p1 Ubuntu"   → "OpenSSH 8.9"
      "Apache/2.4.54"           → "Apache httpd 2.4.54"
      "Microsoft-IIS/10.0"      → "Microsoft IIS 10.0"
      "nginx/1.22.1"            → "nginx 1.22.1"
      "vsftpd 3.0.5"            → "vsftpd 3.0.5"
      "Postfix"                 → None
    """
    if not service_version:
        return None
    sv = service_version.strip()
    software = identify(sv)
    if software:
        # Only the product and version: NVD keywordSearch requires EVERY word, so
        # leftovers like "SSH-2.0-", "Ubuntu-3ubuntu0.10" or "(Debian)" made real
        # banners match nothing and read as "No CVEs found" (trust week, D3).
        return software.keyword

    # Fallback: strip trailing metadata, keep first 60 chars
    sv_clean = sv.split(" (")[0].split("\n")[0][:60].strip()
    if any(c.isdigit() for c in sv_clean):
        return sv_clean
    return None


# ── HTTP helper ───────────────────────────────────────────────────────────────

def _nvd_page(params: Dict[str, object]) -> dict:
    """One rate-limited NVD API v2 request. Raises on network/API errors."""
    global _last_request_time

    headers = {"Accept": "application/json", "User-Agent": "NetSentinel-CVELookup/3.0"}
    if _API_KEY:
        headers["apiKey"] = _API_KEY

    # Rate-limit enforcement
    with _rate_lock:
        now = time.monotonic()
        wait = _REQUEST_DELAY - (now - _last_request_time)
        if wait > 0:
            time.sleep(wait)
        _last_request_time = time.monotonic()

    req = Request(f"{NVD_BASE}?{urlencode(params)}", headers=headers)
    with urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _nvd_request(param: str, value: str) -> list:
    """Every raw "vulnerabilities" entry NVD has for one search. Raises on errors."""
    items: list = []
    while True:
        data = _nvd_page({param: value, "resultsPerPage": _PAGE_SIZE, "startIndex": len(items)})
        page = data.get("vulnerabilities", [])
        items += page
        if not page or len(items) >= int(data.get("totalResults", 0)):
            return items


def _query(param: str, value: str, fresh: bool) -> Tuple[list, bool]:
    """(entries, came from the cache). A failed request is never cached."""
    key = (param, value)
    with _cache_lock:
        if key in _cache and not fresh:
            return _cache[key], True
    items = _nvd_request(param, value)
    with _cache_lock:
        _cache[key] = items
    return items, False


def _cvss(metrics: dict) -> Tuple[float, str]:
    """(base score, severity), from NVD's own rating when there is one."""
    for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV40", "cvssMetricV2"):
        ratings = metrics.get(key) or []
        if ratings:
            rating = next((r for r in ratings if r.get("type") == "Primary"), ratings[0])
            data = rating.get("cvssData", {})
            severity = data.get("baseSeverity") or rating.get("baseSeverity") or "NONE"
            return float(data.get("baseScore", 0.0)), str(severity).upper()
    return 0.0, "NONE"


def _parse(cve: dict) -> CVEResult:
    desc = next((d["value"] for d in cve.get("descriptions", []) if d.get("lang") == "en"),
                "No description")
    score, severity = _cvss(cve.get("metrics", {}))
    return CVEResult(
        cve_id=cve.get("id", ""),
        description=desc[:200],
        cvss_score=score,
        severity=severity,
        published=cve.get("published", "")[:10],
        references=[r["url"] for r in cve.get("references", [])[:3]],
    )


def _find(keyword: str, software: Optional[Software], fresh: bool) -> Tuple[List[CVEResult], bool]:
    """(matching CVEs, most severe first; whether all of it came from the cache)."""
    entries: list = []
    cached = True
    for vendor, product in (software.cpes if software else ()):
        items, hit = _query("virtualMatchString", match_string(vendor, product), fresh)
        entries += items
        cached = cached and hit
    by_cpe = bool(entries)
    if not by_cpe:
        # Not a product with a known CPE name, or a name NVD does not use (any more):
        # not one CVE in all its history is a wrong name, not a clean product.
        entries, hit = _query("keywordSearch", keyword, fresh)
        cached = cached and hit

    found: Dict[str, CVEResult] = {}
    for item in entries:
        cve = item.get("cve", {})
        if cve.get("vulnStatus") == "Rejected":
            continue
        if by_cpe and not is_affected(
                cve.get("configurations", []), software, cve.get("published", "")):
            continue
        found[cve.get("id", "")] = _parse(cve)
    return sorted(found.values(), key=lambda c: (c.cvss_score, c.published), reverse=True), cached


# ── Public API ────────────────────────────────────────────────────────────────

def lookup(service_version: str, max_results: Optional[int] = 8, fresh: bool = False) -> CVELookupResult:
    """
    Look up CVEs for a given service version string.

    Parameters
    ----------
    service_version   Raw version string from banner (e.g. "OpenSSH 8.9p1 Ubuntu").
    max_results       Return only this many, the most severe ones (default 8, None = all).
    fresh             Ask NVD again even when this session already did.

    Returns a CVELookupResult; `.total` counts every match. Offline it is not_testable.
    """
    keyword = _normalise_service_version(service_version)
    if not keyword:
        return CVELookupResult(
            keyword=service_version or "",
            error=f"\u201c{service_version}\u201d shows no version number." if service_version
            else "No parseable version in banner.")

    try:
        cves, cached = _find(keyword, identify(service_version), fresh)
        return CVELookupResult(keyword=keyword, cves=cves[:max_results], total=len(cves),
                               from_cache=cached)
    except (URLError, TimeoutError, ConnectionError) as exc:
        # The NVD API being unreachable (network down, DNS failure, timeout,
        # rate-limit) must not read as "genuinely zero CVEs" — both otherwise
        # return an identical empty .cves list.
        inner = getattr(exc, "reason", None)
        cause: BaseException = inner if isinstance(inner, BaseException) else exc
        reason = f"The CVE database (NVD) could not be reached. {_reason(cause)}"
        return CVELookupResult(
            keyword=keyword, error=reason,
            not_testable=True, not_testable_reason=reason,
        )
    except Exception as exc:
        return CVELookupResult(keyword=keyword, error=_reason(exc))


def lookup_many(
    service_versions: List[str],
    progress_cb=None,
    max_results: int = 10,
) -> dict[str, CVELookupResult]:
    """
    Look up CVEs for multiple service versions sequentially (rate-limited).
    Returns {original_service_version: CVELookupResult}.
    """
    results: dict[str, CVELookupResult] = {}
    _cb = progress_cb or (lambda m: None)
    _cb(f"CVE lookup: checking {len(service_versions)} service version(s)…")

    # Look each product and version up once, however many banners show it
    groups: Dict[tuple, List[str]] = {}
    for sv in service_versions:
        software = identify(sv)
        key = (software.keyword, software.update) if software else (_normalise_service_version(sv) or sv, "")
        groups.setdefault(key, []).append(sv)

    for done, ((name, _update), banners) in enumerate(groups.items(), 1):
        res = lookup(banners[0], max_results=max_results)
        for sv in banners:
            results[sv] = res
        _cb(f"CVE lookup: {done}/{len(groups)} — {name} → {res.total} CVE(s)")

    _cb(f"CVE lookup complete — {sum(r.total for r in results.values())} CVE(s) found.")
    return results
