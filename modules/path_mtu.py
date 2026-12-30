"""Path MTU test — the largest packet that crosses the internet path unfragmented.

One What's Wrong? step. Pings the configured internet host with don't-fragment set and 1472 bytes
of payload (1500 − 20 IP − 8 ICMP header). If that does not get through, it
steps down by 10 until a ping does, then narrows to the exact byte; working
payload + 28 = path MTU.

A path MTU below 1500 is normal on PPPoE (1492), many 4G/5G and CGNAT lines
(~1420–1480) and VPNs. It turns into a problem — some pages half-load, big
uploads stall, VPNs hang — when a router or the ISP drops the "packet too big"
messages that let devices adapt. Setting the router's WAN MTU to the measured
value avoids that.

The reply is recognised by its untranslated ``TTL=`` structure, never by the
localised "needs to be fragmented" text (RULE-WIN23); Windows' ping exits 0
for that message too, so the exit code cannot be trusted there.

Pure Python — no PyQt imports. Called from workers/diagnosis_worker.py.
"""
from __future__ import annotations

import logging
import platform
import subprocess
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from modules import ping as linux_ping
from modules.probe_settings import load_probe_settings
from modules.root_cause_types import LOW, CorrelatedFinding
from modules.utils_net import icmp_ping

log = logging.getLogger(__name__)

__all__ = ["MtuResult", "find_path_mtu", "df_ping", "mtu_findings", "CAT_MTU", "MTU_CATEGORIES"]

CAT_MTU = "Reduced Path MTU"
MTU_CATEGORIES = frozenset({CAT_MTU})

HEADER_BYTES = 28           # 20 IPv4 + 8 ICMP
FULL_PAYLOAD = 1472         # 1500 − 28
STEP = 10
FLOOR_PAYLOAD = 548         # 576-byte MTU, the IPv4 minimum every link must carry
PING_TIMEOUT_MS = 1000         # a black-holed big packet costs this per step


@dataclass
class MtuResult:
    target: str
    payload: Optional[int] = None        # largest payload that got through unfragmented
    mtu: Optional[int] = None            # payload + 28
    not_testable: bool = False           # ICMP blocked — no answer even without DF
    tried: List[Tuple[int, bool]] = field(default_factory=list, repr=False)


def df_ping(target: str, size: int, *, run: Optional[Callable] = None,
            system: Optional[str] = None) -> bool:
    """One ping with don't-fragment set and ``size`` bytes of payload."""
    system = system or platform.system()
    kw: dict = {"capture_output": True, "text": True, "timeout": PING_TIMEOUT_MS / 1000 + 3}
    if system == "Windows":
        args = ["ping", "-n", "1", "-f", "-l", str(size), "-w", str(PING_TIMEOUT_MS), target]
        kw.update(encoding="oem", errors="replace",
                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif system == "Darwin":
        args = ["ping", "-c", "1", "-D", "-s", str(size), "-W", str(PING_TIMEOUT_MS), target]
    else:
        args = ["ping", "-c", "1", "-M", "do", "-s", str(size),
                "-W", str(PING_TIMEOUT_MS // 1000), target]
    try:
        if run is None and system == "Linux":
            r = linux_ping.run(args[1:], timeout=kw["timeout"])
        else:
            r = (run or subprocess.run)(args, **kw)
    except Exception:
        log.debug("path_mtu: ping %s failed to run", size, exc_info=True)
        return False
    if system == "Windows":
        return any("TTL=" in line.upper() for line in (r.stdout or "").splitlines())
    return r.returncode == 0


def find_path_mtu(
    target: Optional[str] = None,
    *,
    ping: Callable[[str, int], bool] = df_ping,
    plain_ping: Callable[[str], bool] = lambda t: icmp_ping(t, timeout=2.0) >= 0,
) -> MtuResult:
    """Step down from 1472 by 10 until a DF ping gets through, then narrow by 1."""
    target = target or load_probe_settings().quick_ping_host
    res = MtuResult(target=target)

    def _try(size: int) -> bool:
        ok = bool(ping(target, size))
        res.tried.append((size, ok))
        return ok

    if not plain_ping(target):
        res.not_testable = True
        return res
    size = FULL_PAYLOAD
    if not _try(size):
        # One small DF ping first: if even that fails, DF pings are filtered —
        # stepping down 90 sizes would only confirm it, slowly.
        if not _try(FLOOR_PAYLOAD):
            res.not_testable = True
            return res
        size -= STEP
        while size > FLOOR_PAYLOAD and not _try(size):
            size -= STEP
        size = max(size, FLOOR_PAYLOAD)
    # ``size`` works and ``size + STEP`` did not (unless it is the full 1472):
    # narrow to the exact byte.
    if size < FULL_PAYLOAD:
        for bigger in range(size + STEP - 1, size, -1):
            if _try(bigger):
                size = bigger
                break
    res.payload, res.mtu = size, size + HEADER_BYTES
    return res


def mtu_findings(res: Optional[MtuResult]) -> List[CorrelatedFinding]:
    if res is None or res.mtu is None or res.mtu >= FULL_PAYLOAD + HEADER_BYTES:
        return []
    mtu = res.mtu
    if mtu == 1492:
        why = "That is normal for a PPPoE (DSL/fibre) connection."
    elif mtu >= 1400:
        why = "That is common on 4G/5G, shared-address (CGNAT) and tunnelled connections."
    else:
        why = "That is unusually small — often a VPN or a misconfigured router."
    return [CorrelatedFinding(
        source="Path MTU Test",
        category=CAT_MTU,
        severity=LOW,
        headline=f"The largest packet your connection carries is {mtu} bytes, not 1500",
        detail=(f"A don't-fragment ping to {res.target} got through at {res.payload} bytes of "
                f"data ({mtu}-byte packets) but not larger. {why} It only causes trouble when "
                "the 'packet too big' messages that let devices adapt are blocked: then some "
                "pages load half-way, large uploads stall or a VPN hangs while small things "
                "like ping and DNS keep working."),
        remediation=(f"If you see those symptoms, set the router's WAN/Internet MTU to {mtu} "
                     "(in the router's app or web page, usually under Internet or WAN "
                     "settings) and restart it. If everything already loads fine, leave it."),
        verify_step="Run What's Wrong? again — the test re-measures the path each time.",
    )]
