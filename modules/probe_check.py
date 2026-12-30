"""Test a Probe Targets profile against this network — "Test these targets" (audit B1).

Runs each target through the same probe the app's monitoring uses for that field, so
the card shows what the monitors will see: ICMP for ping hosts, TCP 443 for the
TCP / TLS hosts, an A query for the DNS test name at each resolver, the connection
watch's own connectivity check for the check URL, and the diagnostics HTTP check for
the other HTTP URLs. No new network code: every probe is an existing function.

Download, load-test, public-IP and DNS-leak endpoints are not contacted — testing them
would transfer data or call a third-party service. ``NOT_TESTED`` names those fields
so the card can say so.

Pure Python — no PyQt imports. Run off the GUI thread by
workers/probe_check_worker.py.
"""
from __future__ import annotations

import ipaddress
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, List, Mapping, Tuple

from modules.layer_watch_probes import _dns_answers, _web_check
from modules.error_text import explain
from modules.network_diagnostics import _http_check_detail
from modules.probe_settings import ProbeSettings
from modules.utils_net import icmp_ping, tcp_probe

log = logging.getLogger(__name__)

__all__ = ["NO_ANSWER", "NOT_TESTED", "TargetCheck", "check_targets",
           "system_dns_servers", "MAX_SYSTEM_DNS"]

NO_ANSWER = "No answer from this network"
_WEB_FAILED = "No answer, or a different page answered (a login page?)"
# An HTTPS answer whose certificate this PC could not verify (error_text kind "certificate").
_CERT_FAILED = ("Answered, but its security certificate could not be verified "
                "(is the PC clock wrong, or is something on this network intercepting it?)")
_HTTP_OK = (200, 204)
_PING_TIMEOUT_S = 2.0
_TCP_TIMEOUT_S = 3.0

#: Fields the card does not test (data transfer, third-party services, or not a
#: destination of its own: ``dns_name`` is what the resolvers are asked for).
NOT_TESTED: Tuple[str, ...] = ("download_url", "load_url", "public_ip_urls", "leak_base_url",
                               "leak_domain", "ipv6_fallback_host", "dns_name")


@dataclass(frozen=True)
class TargetCheck:
    """One target's answer. ``ms`` is -1.0 when there was no usable answer."""
    field: str
    target: str
    ok: bool
    ms: float
    reason: str = ""


Job = Callable[[], Tuple[bool, float, str]]


#: "Use this network's DNS servers" fills at most this many resolvers (audit B3a).
MAX_SYSTEM_DNS = 5


def system_dns_servers(net_info: Mapping, limit: int = MAX_SYSTEM_DNS) -> List[str]:
    """The resolvers this network configured (``utils_net.get_network_info()``'s
    ``dns_servers``), for the Probe Targets DNS field: IPv4 only — the field and the
    direct DNS probe are IPv4 — in order, without repeats, at most ``limit``."""
    out: List[str] = []
    for raw in net_info.get("dns_servers") or ():
        try:
            addr = ipaddress.IPv4Address(str(raw or "").strip())
        except ValueError:
            continue  # IPv6 or not an address: not usable in this field
        text = str(addr)
        if addr.is_unspecified or addr.is_loopback or text in out:      # Linux: a service on this PC, not the server
            continue
        out.append(text)
        if len(out) >= limit:
            break
    return out


def check_targets(
    settings: ProbeSettings,
    *,
    ping: Callable = icmp_ping,
    tcp: Callable = tcp_probe,
    dns: Callable = _dns_answers,
    http: Callable = _http_check_detail,
    web: Callable = _web_check,
    clock: Callable[[], float] = time.perf_counter,
    workers: int = 8,
) -> List[TargetCheck]:
    """Probe every tested target of ``settings``; one result per target, in card order."""

    def timed(fn: Callable[[], bool], reason: str) -> Tuple[bool, float, str]:
        t0 = clock()
        ok = bool(fn())
        ms = (clock() - t0) * 1000
        return (True, ms, "") if ok else (False, -1.0, reason)

    def ping_job(host: str) -> Job:
        def run():
            rtt = ping(host, timeout=_PING_TIMEOUT_S)
            return (True, rtt, "") if rtt >= 0 else (False, -1.0, NO_ANSWER)
        return run

    def tcp_job(host: str) -> Job:
        def run():
            ok, ms, _err = tcp(host, 443, timeout=_TCP_TIMEOUT_S)
            return (True, ms, "") if ok else (False, -1.0, NO_ANSWER)
        return run

    def dns_job(server: str) -> Job:
        reason = f"No answer for {settings.dns_name} from this network"
        return lambda: timed(lambda: dns(settings.dns_name, server), reason)

    def web_job(url: str) -> Job:
        return lambda: timed(lambda: web(url), _WEB_FAILED)

    def http_job(url: str) -> Job:
        def run():
            t0 = clock()
            code, _latency, exc = http(url)
            ms = (clock() - t0) * 1000
            if code in _HTTP_OK:
                return True, ms, ""
            if code and code > 0:
                return False, -1.0, f"Answered with HTTP {code}, expected 200 or 204"
            if exc is not None and explain(exc).kind == "certificate":
                return False, -1.0, _CERT_FAILED
            return False, -1.0, NO_ANSWER
        return run

    plan: List[Tuple[str, str, Job]] = (
        [("ping_hosts", h, ping_job(h)) for h in settings.ping_hosts]
        + [("ipv6_ping_host", settings.ipv6_ping_host, ping_job(settings.ipv6_ping_host))]
        + [("tcp_hosts", h, tcp_job(h)) for h in settings.tcp_hosts]
        + [("dns_servers", s, dns_job(s)) for s in settings.dns_servers]
        + [("web_url", settings.web_url, web_job(settings.web_url)),
           ("logger_http_url", settings.logger_http_url, http_job(settings.logger_http_url))]
        + [("extra_http_urls", u, http_job(u)) for u in settings.extra_http_urls]
    )

    def run_one(item: Tuple[str, str, Job]) -> TargetCheck:
        field, target, job = item
        try:
            ok, ms, reason = job()
        except Exception:
            # A probe that raises did not get an answer; the row says so (RULE-SURF1).
            log.debug("probe_check: %s %s raised", field, target, exc_info=True)
            ok, ms, reason = False, -1.0, NO_ANSWER
        return TargetCheck(field=field, target=target, ok=ok, ms=ms, reason=reason)

    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="ProbeCheck") as ex:
        return list(ex.map(run_one, plan))
