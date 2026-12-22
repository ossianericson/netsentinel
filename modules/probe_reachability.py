"""Notice test addresses that are blocked on this network (Probe Targets audit B2, §5.4).

On some networks a default test address never answers — 8.8.8.8 and google.com in
mainland China, for example — while the internet works. Counting such a target as
"down" turns every check into a false outage. This module decides when a target is
**blocked here** rather than down:

  * it failed at ``MIN_FAILED_CHECKS`` (3) or more check times,
  * each of those times something proved the internet worked: another target
    answered or the HTTP check passed. System DNS resolving the test name is recorded
    and named, but never counts alone: the OS and the router answer it from cache
    during an outage. The gateway answering proves only the local link, so it is not
    evidence at all — counting either would hide a real ISP outage (RULE-SURF1),
  * and it answered at **no** check time in the window. A target that answers
    sometimes is flaky, and its failures stay real.

Inputs are ``CheckMoment`` values, built by the caller from what it already measured
(``moments_from_log`` does this for Network Logger entries). Nothing here sends a
packet. Gated by the ``experimental/probe_reachability_hint`` QSettings flag
(``FLAG_KEY``, default on, RULE-EXP1); the Qt side reads it and passes it down.

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import socket
from collections import deque
from dataclasses import dataclass, field, replace
from typing import Deque, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from modules.root_cause_types import INFO, CorrelatedFinding

__all__ = [
    "FLAG_KEY", "FLAG_DEFAULT", "MIN_FAILED_CHECKS",
    "EVIDENCE_OTHER_TARGET", "EVIDENCE_SYSTEM_DNS", "EVIDENCE_HTTP", "SUFFICIENT_EVIDENCE",
    "CheckMoment", "BlockedTarget", "blocked_targets", "moments_from_log",
    "CAT_BLOCKED_TARGET", "blocked_targets_finding",
    "CAT_TRACE_INCONCLUSIVE", "trace_target_unanswered", "trace_inconclusive_finding",
    "internet_evidence", "router_answers", "ProbeReachabilityWatch",
]

log = logging.getLogger(__name__)

FLAG_KEY = "experimental/probe_reachability_hint"
FLAG_DEFAULT = True

MIN_FAILED_CHECKS = 3

EVIDENCE_OTHER_TARGET = "other_target"
EVIDENCE_SYSTEM_DNS = "system_dns"
EVIDENCE_HTTP = "http_check"
#: A check time counts only with one of these; other kinds are supporting detail.
SUFFICIENT_EVIDENCE = frozenset({EVIDENCE_OTHER_TARGET, EVIDENCE_HTTP})

_HTTP_OK = (200, 204)

CAT_BLOCKED_TARGET = "Test Address Blocked on This Network"
CAT_TRACE_INCONCLUSIVE = "Route Test Inconclusive"
_ANSWERED = ("OK", "SLOW")

_EVIDENCE_TEXT = {
    EVIDENCE_OTHER_TARGET: "other test addresses answered",
    EVIDENCE_SYSTEM_DNS: "your DNS server answered",
    EVIDENCE_HTTP: "the web connectivity check passed",
}
_EVIDENCE_ORDER = (EVIDENCE_OTHER_TARGET, EVIDENCE_HTTP, EVIDENCE_SYSTEM_DNS)


@dataclass(frozen=True)
class CheckMoment:
    """One check time: which targets answered, and outside evidence the internet worked.

    ``evidence`` holds kinds that do not come from ``answered`` (system DNS, HTTP
    check, or a TCP check to other sites); "another target in ``answered`` answered"
    is worked out per target by ``blocked_targets``.
    """
    ts: float
    answered: Mapping[str, bool]
    evidence: FrozenSet[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class BlockedTarget:
    host: str
    failed_checks: int
    evidence: FrozenSet[str]


def blocked_targets(moments: Sequence[CheckMoment],
                    min_failures: int = MIN_FAILED_CHECKS) -> Tuple[BlockedTarget, ...]:
    """Targets that never answered and failed ``min_failures``+ times with evidence."""
    hosts: Dict[str, None] = {}
    for m in moments:
        hosts.update(dict.fromkeys(m.answered))
    blocked: List[BlockedTarget] = []
    for host in hosts:
        if any(m.answered.get(host) for m in moments):
            continue
        failed = 0
        kinds: set = set()
        for m in moments:
            if host not in m.answered:
                continue
            seen = set(m.evidence)
            if any(ok for other, ok in m.answered.items() if other != host):
                seen.add(EVIDENCE_OTHER_TARGET)
            if seen & SUFFICIENT_EVIDENCE:
                failed += 1
                kinds |= seen
        if failed >= min_failures:
            blocked.append(BlockedTarget(host=host, failed_checks=failed,
                                         evidence=frozenset(kinds)))
    return tuple(blocked)


def moments_from_log(entries: Iterable) -> List[CheckMoment]:
    """Group Network Logger entries into one moment per logger cycle.

    A cycle pings each target once, so a host seen again starts the next cycle. The
    cycle's DNS / HTTP / TCP results ride on its first entry only
    (``network_logger``); a value of -1 means "not run".
    """
    moments: List[CheckMoment] = []
    answered: Dict[str, bool] = {}
    evidence: set = set()
    first_ts = 0.0

    def close() -> None:
        if answered:
            moments.append(CheckMoment(ts=first_ts, answered=dict(answered),
                                       evidence=frozenset(evidence)))

    for e in entries:
        if e.host in answered:
            close()
            answered, evidence = {}, set()
        if not answered:
            first_ts = float(len(moments))
        answered[e.host] = e.status != "FAIL"
        if getattr(e, "dns_ms", -1.0) >= 0:
            evidence.add(EVIDENCE_SYSTEM_DNS)
        if getattr(e, "http_status", -1) in _HTTP_OK:
            evidence.add(EVIDENCE_HTTP)
        if getattr(e, "tcp_ok", -1) == 1:
            evidence.add(EVIDENCE_OTHER_TARGET)
        evidence.update(k for k in (getattr(e, "evidence", "") or "").split(",") if k)
    close()
    return moments


@dataclass(frozen=True)
class UptimeView:
    uptime_pct: float
    total_pings: int
    outages: list
    blocked: Tuple[BlockedTarget, ...]


def uptime_excluding_blocked(log_summary) -> UptimeView:
    """The Network Logger's uptime with blocked test addresses left out.

    A host this network blocks fails every cycle while the internet works; counted as
    lost pings it drags uptime down for an outage that never happened. One rule for the
    Root Cause Correlator, Network Grade and the ISP report.
    """
    uptime = getattr(log_summary, "uptime_pct", 100.0)
    total = getattr(log_summary, "total_pings", 0)
    outages = list(getattr(log_summary, "outages", []) or [])
    entries = getattr(log_summary, "entries", None) or []
    blocked = blocked_targets(moments_from_log(entries))
    if blocked:
        hosts = {b.host for b in blocked}
        kept = [e for e in entries if e.host not in hosts]
        total = len(kept)
        ok = sum(1 for e in kept if e.status != "FAIL")
        uptime = ok / total * 100 if total else 100.0
        outages = [o for o in outages if o.host not in hosts]
    return UptimeView(uptime_pct=uptime, total_pings=total, outages=outages, blocked=blocked)


def _join(items: Sequence[str]) -> str:
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def blocked_targets_finding(blocked: Sequence[BlockedTarget], source: str) -> CorrelatedFinding:
    """One Info finding naming every blocked target, for the Root Cause Correlator."""
    hosts = [b.host for b in blocked]
    kinds = frozenset().union(*(b.evidence for b in blocked))
    proof = _join([_EVIDENCE_TEXT[k] for k in _EVIDENCE_ORDER if k in kinds])
    checks = max(b.failed_checks for b in blocked)
    verb = "does" if len(hosts) == 1 else "do"
    return CorrelatedFinding(
        source=source,
        category=CAT_BLOCKED_TARGET,
        severity=INFO,
        headline=(f"{_join(hosts)} never answered from this network — probably blocked "
                  "here, not an outage"),
        detail=(f"{_join(hosts)} failed every check ({checks} in this period) while "
                f"{proof}. Some networks block or filter these addresses, so they {verb} "
                "not show whether your connection works. They are left out of the uptime "
                "figures."),
        remediation=("Choose test addresses that answer on this network in Settings → "
                     "Monitoring → Probe Targets. \"Test these targets\" checks them before "
                     "you save."),
        verify_step=("After saving, restart the Network Logger so it uses the new targets, "
                     "then run the correlator again."),
    )


# ── Network Diagnostics traceroute (one run = one check time) ────────────────

def trace_target_unanswered(diag_result) -> FrozenSet[str]:
    """Evidence kinds when the trace target did not answer while the internet worked.

    One diagnostics run is a single check time, so this never says "blocked": it only
    says the route test cannot place a fault. Empty when the target answered, when
    nothing proves the internet worked, or when the run does not record its target.
    """
    target = getattr(diag_result, "trace_target", "") or ""
    if not target:
        return frozenset()
    gateway = getattr(diag_result, "gateway_ip", None)
    pings = list(getattr(diag_result, "ping_results", None) or [])
    own = [p for p in pings if target in (p.host, p.ip)]
    if not own or any(p.status in _ANSWERED for p in own):
        return frozenset()
    kinds = set()
    if any(p.status in _ANSWERED for p in pings
           if p not in own and p.host != "Gateway" and (not gateway or p.ip != gateway)):
        kinds.add(EVIDENCE_OTHER_TARGET)
    if any(getattr(h, "status", "") == "OK" for h in getattr(diag_result, "http_results", None) or []):
        kinds.add(EVIDENCE_HTTP)
    return frozenset(kinds) if kinds & SUFFICIENT_EVIDENCE else frozenset()


def trace_inconclusive_finding(target: str, evidence: FrozenSet[str], silent_hops: int,
                               total_hops: int) -> CorrelatedFinding:
    """Info finding in place of "likely your ISP" when the trace target never answered."""
    proof = _join([_EVIDENCE_TEXT[k] for k in _EVIDENCE_ORDER if k in evidence])
    return CorrelatedFinding(
        source="Path Tracer (MTR)",
        category=CAT_TRACE_INCONCLUSIVE,
        severity=INFO,
        headline=f"Route test inconclusive — {target} did not answer in this test",
        detail=(f"The route test follows the path to {target}, which did not answer a "
                f"single ping in this test while {proof}. A destination that does not "
                "answer cannot show where a fault is, so the "
                f"{silent_hops}/{total_hops} onward hops that stayed silent are not "
                "evidence of an ISP problem. Some networks block or filter this address."),
        remediation=(f"If {target} never answers on this network, put an address that "
                     "does first in Ping hosts (Settings → Monitoring → Probe Targets); "
                     "the route test uses it."),
        verify_step="Run What's Wrong? again after saving the new targets.",
    )


# ── Background monitoring → app-health condition ─────────────────────────────

def internet_evidence() -> FrozenSet[str]:
    """Check whether the internet works without the probe hosts: the connection
    watch's HTTP check on the Probe Targets check URL, and system DNS for the test
    name. Called by the availability monitor only when every target failed.

    The checks are looked up at call time so tests that patch
    ``layer_watch_probes._web_check`` reach them.
    """
    from modules import layer_watch_probes
    from modules.probe_settings import load_probe_settings

    probes = load_probe_settings()
    kinds = set()
    if layer_watch_probes._web_check(probes.web_url):
        kinds.add(EVIDENCE_HTTP)
    try:
        if socket.getaddrinfo(probes.dns_name, 443, socket.AF_INET):
            kinds.add(EVIDENCE_SYSTEM_DNS)
    except OSError:
        # No answer is simply no evidence.
        log.debug("probe reachability: system DNS did not answer for %s", probes.dns_name,
                  exc_info=True)
    return frozenset(kinds)


def router_answers(tries: int = 3) -> Tuple[str, Optional[bool]]:
    """(default gateway, does it answer a ping); ("", None) when no gateway is known.

    Called by the internet monitor only when every test address failed. A few tries: one
    lost ping must not make an outage of the internet look like one of the router.
    """
    from modules.network_logger import _ping_once
    from modules.utils_net import get_network_info

    gateway = get_network_info().get("gateway") or ""
    if not gateway:
        return "", None
    return gateway, any(_ping_once(gateway) >= 0 for _ in range(tries))


class ProbeReachabilityWatch:
    """Feeds availability cycles into ``blocked_targets`` and keeps the
    ``probes:target_unreachable`` app-health condition in step with the result.

    ``on_cycle`` takes the ``AvailabilityWorker.cycle_done`` payload
    (``availability_monitor.cycle_payload``); a host answered when its raw RTT is
    >= 0. The window holds the last ``max_moments`` cycles (an hour at 60 s).
    """

    def __init__(self, health, max_moments: int = 60) -> None:
        self._health = health
        self._moments: Deque[CheckMoment] = deque(maxlen=max_moments)
        self.blocked: Tuple[BlockedTarget, ...] = ()

    def on_cycle(self, payload: Mapping) -> None:
        rtts = payload.get("rtts") or {}
        if not rtts:
            return
        self._moments.append(CheckMoment(
            ts=float(payload.get("ts") or 0),
            answered={host: rtt >= 0 for host, rtt in rtts.items()},
            evidence=frozenset(payload.get("evidence") or ()),
        ))
        self.blocked = blocked_targets(list(self._moments))
        self._publish()

    def reset(self) -> None:
        """Forget every cycle — the targets changed (Probe Targets saved)."""
        self._moments.clear()
        self.blocked = ()
        self._publish()

    def _publish(self) -> None:
        from modules.app_health_catalogue import PROBE_TARGET_UNREACHABLE as spec
        if not self.blocked:
            self._health.report_ok(spec.key)
            return
        hosts = [b.host for b in self.blocked]
        verb = "never answers" if len(hosts) == 1 else "never answer"
        what = f"{_join(hosts)} {verb} from this network"
        detail = "; ".join(f"{b.host}: no answer in {b.failed_checks} checks while "
                           + _join([_EVIDENCE_TEXT[k] for k in _EVIDENCE_ORDER if k in b.evidence])
                           for b in self.blocked)
        self._health.report_failure(replace(spec, what=what), detail=detail)
