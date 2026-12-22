"""
cve_recheck — scheduled CVE re-check for already-fingerprinted services
(V6 Sprint 3.2).

Re-runs modules.cve_lookup.lookup() for every distinct (host, service) pair
already present in the cve_lifecycle table (populated by a prior manual CVE
Lookup scan) and reports the CVEs that came out since the pair is tracked.
An older CVE that is not on the list is not news: a manual CVE Lookup shows it.

Architecture rules observed:
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 3).
  • MetricStore injected at call time — never instantiated here.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

from modules import cve_lookup
from modules.cve_lookup import CVEResult
from modules.metric_store import MetricStore


# NVD adds the affected versions days to months after it publishes a CVE, so one from
# shortly before the tracking began can still be new to the user.
_LATE_ANALYSIS_S = 90 * 86400


@dataclass
class CveRecheckReport:
    """Result of one scheduled CVE re-check run."""
    new_cves: List[Tuple[str, str, CVEResult]] = field(default_factory=list)   # (host, service, cve)


def run_cve_recheck(store: MetricStore) -> CveRecheckReport:
    """
    Re-check CVEs for every (host, service) pair already tracked in
    cve_lifecycle. Persists and reports only newly published CVE ids.
    Raises ConnectionError when no service at all could be looked up: that is a
    failed check, not "nothing new".
    """
    tracked = store.list_cve_lifecycles()
    pairs: Set[Tuple[str, str]] = {(r["host"], r["service"]) for r in tracked}
    known_ids: Set[Tuple[str, str, str]] = {(r["host"], r["service"], r["cve_id"]) for r in tracked}

    since: Dict[Tuple[str, str], int] = {}
    for r in tracked:
        pair = (r["host"], r["service"])
        since[pair] = min(since.get(pair, r["opened_ts"]), r["opened_ts"])

    # Asked fresh: a session that runs for weeks would otherwise get its first answer back.
    results = {}
    for service in sorted({s for _h, s in pairs}):
        results[service] = cve_lookup.lookup(service, max_results=None, fresh=True)
    unreachable = [res for res in results.values() if res.not_testable]
    if results and len(unreachable) == len(results):
        raise ConnectionError(unreachable[0].not_testable_reason)

    new_cves: List[Tuple[str, str, CVEResult]] = []
    for host, service in sorted(pairs):
        result = results[service]
        oldest = time.strftime("%Y-%m-%d", time.gmtime(max(0, since[(host, service)] - _LATE_ANALYSIS_S)))
        for cve in result.cves:
            if (host, service, cve.cve_id) in known_ids:
                continue
            if cve.published and cve.published < oldest:
                continue
            store.upsert_cve_lifecycle(
                cve_id=cve.cve_id,
                service=service,
                host=host,
                cvss_score=cve.cvss_score,
                severity=cve.severity,
                description=cve.description,
            )
            new_cves.append((host, service, cve))

    return CveRecheckReport(new_cves=new_cves)
