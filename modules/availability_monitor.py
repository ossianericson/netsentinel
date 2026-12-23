"""
AvailabilityMonitor — continuous background device availability tracker.

Pings a list of targets on a configurable interval. For each cycle it:
  1. Pings each target.
  2. Computes state: UP / DEGRADED / DOWN.
  3. Writes an rtt_sample and device_state row to MetricStore.
  4. When state *changes*, writes a device_event row.
  5. Returns a list of StateChange objects so callers can react (alerts, UI).

State machine per device:
  • UP         — last ping succeeded, RTT ≤ degraded_threshold_ms
  • DEGRADED   — last ping succeeded but RTT > degraded_threshold_ms
  • DOWN       — last ping failed

State transitions that emit events:
  UP   → DEGRADED  : event DEGRADED
  UP   → DOWN      : event DOWN
  DEGRADED → DOWN  : event DOWN
  DEGRADED → UP    : event RECOVERED
  DOWN → UP        : event RECOVERED
  DOWN → DEGRADED  : event RECOVERED  (note: still emits RECOVERED to clear the down)
  None → *         : no event (first seen)

While this PC is off the targets' network (Wi-Fi gone, laptop taken elsewhere) a
cycle records nothing: no answer then says nothing about the devices.

The home monitor checks the devices of the last scan, and always the ones the user is told
about (`watched_targets`): the app promises an alert for those, with or without a scan.

This module is pure Python — no PyQt imports.
The QThread wrapper lives in workers/availability_worker.py.

Architecture note (ARCH RULE 1 + 2):
  This module does NOT import PyQt6 or ui/.
  The MetricStore instance is injected — never created here.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Collection, Dict, FrozenSet, List, Mapping, Optional, Sequence, Tuple

from modules.network_logger import _ping_once as _ping   # reuse existing ping helper
from modules.network_logger import _ping_jitter          # 3-sample stddev, JITTER_HIGH
from modules.metric_store import MetricStore
from modules.device_baseline import DOWN_CONFIRMATION_CYCLES
from modules.evidence import EvidenceGate
from modules.utils_net import parallel_map

_log = logging.getLogger(__name__)


# ── Constants ─────────────────────────────────────────────────────────────────

DEFAULT_INTERVAL_S        = 60      # seconds between scan cycles
DEFAULT_DEGRADED_THRESHOLD = 150.0  # ms above which a host is DEGRADED not UP
from modules.probe_settings import DEFAULTS

DEFAULT_TARGETS = list(DEFAULTS.availability_hosts)

# States meaning "the host answered". Used by the Phase 3b DOWN confirmation to
# decide whether there is a reachable prior state worth holding.
_REACHABLE_STATES = ("UP", "DEGRADED")

# Pings sent before a device that answered until now is called DOWN. Busy Wi-Fi loses one
# ping in three for minutes on end, so two failed checks in a row are still no outage.
_RECHECK_PINGS = 3
# ... and repeated for this many failed checks: a phone counts as offline after ten of them.
# A device that is off for longer gets its one ping a minute again.
_RECHECK_CYCLES = 10


# ── Data types ────────────────────────────────────────────────────────────────

@dataclass
class TargetConfig:
    host: str
    label: str = ""           # friendly name shown in UI; falls back to host
    degraded_threshold_ms: float = DEFAULT_DEGRADED_THRESHOLD
    mac: Optional[str] = None
    hostname: Optional[str] = None

    @property
    def display_name(self) -> str:
        return self.label or self.host


@dataclass
class StateChange:
    """Emitted when a target's state changes."""
    host: str
    previous: Optional[str]   # None on first seen
    current: str
    event_type: str            # JOINED / DOWN / DEGRADED / RECOVERED
    rtt_ms: float
    ts: int


@dataclass
class CycleResult:
    """Result of one full monitoring cycle across all targets."""
    ts: int
    changes: List[StateChange] = field(default_factory=list)
    states: Dict[str, str]    = field(default_factory=dict)  # host → state
    rtts:   Dict[str, float]  = field(default_factory=dict)  # host → rtt_ms
    # Evidence the internet worked, gathered only when every target failed
    # (``evidence_fn``; modules/probe_reachability.py, audit B2).
    evidence: FrozenSet[str] = frozenset()
    # True when this PC was off the targets' network: nothing was learned about them,
    # so ``states`` and ``rtts`` are empty and nothing was stored.
    off_network: bool = False
    # Hosts whose check failed again but that answered when asked once more: ping loss, not
    # an outage. Their ``rtts`` entry stays -1, which is what was measured.
    rechecked: FrozenSet[str] = frozenset()
    # True for the monitor of the internet test addresses (``router_fn`` given). In a cycle
    # where every one of them failed: the default gateway, and whether it answered
    # (None = no gateway known).
    internet: bool = False
    router: str = ""
    router_answers: Optional[bool] = None


def cycle_payload(result: CycleResult) -> dict:
    """The ``AvailabilityWorker.cycle_done`` payload for one cycle."""
    return {
        "ts":       result.ts,
        "states":   dict(result.states),
        "rtts":     dict(result.rtts),
        "evidence": sorted(result.evidence),
        "off_network": result.off_network,
        "rechecked": sorted(result.rechecked),
        "internet": result.internet,
        "router": result.router,
        "router_answers": result.router_answers,
    }


# ── Which home devices are checked ────────────────────────────────────────────

def _mac(value: Optional[str]) -> str:
    return (value or "").strip().lower().replace("-", ":")


def scan_targets(devices: Sequence[Any]) -> List[TargetConfig]:
    """The devices of a scan (DeviceInfo or dict) that have an address."""
    out = []
    for device in devices:
        ip, mac, name = ((device.get(key) if isinstance(device, dict) else getattr(device, key, ""))
                         for key in ("ip", "mac", "hostname"))
        if ip:
            out.append(TargetConfig(host=ip, mac=mac or None, hostname=name or None, label=name or ip))
    return out


def watched_targets(
    known: Mapping[str, Any], equipment: Collection[str], here: Collection[str],
) -> List[TargetConfig]:
    """The devices the user watches, the router and the mesh points, each at its last address.

    `known`: MetricStore.get_known_devices(). `equipment`: IPs and MACs
    (alert_suppressor.network_equipment_ids). `here`: MACs of the devices that belong to the
    network this PC is on (topology_snapshot.seen_behind). A laptop in a hotel must not report
    the NAS at home as offline, not even where both networks use the same addresses.
    """
    latest: Dict[str, Any] = {}        # address -> who was seen there last, a watched one first
    names: Dict[str, list] = {}
    for device in known.values():
        if not device.ip or _mac(device.mac) not in here:
            continue
        rival = latest.get(device.ip)
        if rival is None or (device.last_seen, device.alert_opt_in) > (
                rival.last_seen, rival.alert_opt_in):
            latest[device.ip] = device
        names.setdefault((device.hostname or "").lower(), []).append(device)
    out = []
    for ip, device in latest.items():
        if not (device.alert_opt_in or ip in equipment or _mac(device.mac) in equipment):
            continue
        namesakes = [d for d in names[(device.hostname or "").lower()] if d is not device]
        if (device.mac_randomized and device.hostname and len(namesakes) == 1
                and namesakes[0].first_seen >= device.last_seen):
            continue        # a phone that took a new private address did not go offline
        name = device.custom_name or device.hostname or ""
        out.append(TargetConfig(host=ip, mac=device.mac, hostname=name or None, label=name or ip))
    return out


# ── Core monitoring logic ─────────────────────────────────────────────────────

class AvailabilityMonitor:
    """
    Stateful availability monitor. Call run_cycle() periodically (from a thread).

    Parameters
    ----------
    store : MetricStore
        Injected MetricStore singleton.
    targets : list[TargetConfig]
        Hosts to monitor.
    interval_s : int
        Seconds between cycles (used by callers to schedule; not enforced here).
    on_cycle : callable | None
        Optional callback(CycleResult) invoked after each cycle completes.
        Called synchronously — keep it fast (queue work, don't block).
    threshold_provider : callable | None
        Signal Quality Phase 3b. callable(host) -> DEGRADED threshold in ms,
        normally `DeviceBaselines.degraded_threshold`. None (the default) uses
        each target's own `degraded_threshold_ms`, i.e. the global 150 ms
        constant — the behaviour every release up to now has shipped.
    confirm_down : bool
        Signal Quality Phase 3b. When True, a host must fail
        `DOWN_CONFIRMATION_CYCLES` consecutive checks before it is *classified*
        DOWN. One dropped ping is a dropped ping, not an outage. The raw RTT is
        never altered — only the classification waits.
    evidence_fn : callable | None
        Probe Targets audit B2. callable() -> frozenset of evidence kinds that the
        internet works (``probe_reachability.internet_evidence``), called only in a
        cycle where every target failed, so a blocked default target can be told
        apart from an outage. None (the default) gathers nothing.
    router_fn : callable | None
        callable() -> (gateway address, does it answer), normally
        ``probe_reachability.router_answers``. Given only to the monitor of the internet
        test addresses, and called only when every one of them failed, so an outage of the
        router can be told apart from one of the internet connection.
    lan_check : callable | None
        callable(hosts) -> can this PC be on their network at all
        (``utils_net.on_same_network_as``). A cycle in which every target failed while
        this says no is not stored, so it cannot lower anyone's uptime. None (the
        default) stores every cycle.
    always_fn : callable | None
        callable() -> targets to check besides `targets`, asked anew every cycle
        (``watched_targets``). Given, an empty `targets` stays empty.
    router : str
        MAC of the router this PC is behind; see set_network().
    """

    def __init__(
        self,
        store: MetricStore,
        targets: Optional[List[TargetConfig]] = None,
        interval_s: int = DEFAULT_INTERVAL_S,
        on_cycle: Optional[Callable[[CycleResult], None]] = None,
        threshold_provider: Optional[Callable[[str], float]] = None,
        confirm_down: bool = False,
        jitter_hosts: Optional[Sequence[str]] = None,
        evidence_fn: Optional[Callable[[], FrozenSet[str]]] = None,
        lan_check: Optional[Callable[[List[str]], bool]] = None,
        router_fn: Optional[Callable[[], Tuple[str, Optional[bool]]]] = None,
        always_fn: Optional[Callable[[], List[TargetConfig]]] = None,
        router: Optional[str] = None,
    ):
        self._store     = store
        self._router_fn = router_fn
        self._always_fn = always_fn
        self._router    = _mac(router)
        self._elsewhere: Dict[str, List[TargetConfig]] = {}   # router -> targets of its scan
        self._lan_check = lan_check
        self._evidence_fn = evidence_fn
        from modules.probe_settings import load_probe_settings
        if not targets and always_fn is None:
            targets = [TargetConfig(h) for h in load_probe_settings().availability_hosts]
        self._targets   = list(targets or [])
        self.interval_s = interval_s
        self._on_cycle  = on_cycle
        # Hosts to measure jitter for. Bounded on purpose — see run_cycle().
        self._jitter_hosts = frozenset(jitter_hosts or ())
        # host → current state string (UP / DEGRADED / DOWN / None)
        self._current_state: Dict[str, Optional[str]] = {}
        self._rechecked: set = set()
        self._misses: Dict[str, int] = {}     # failed checks in a row, this round
        # ── Signal Quality Phase 3b (both off by default — RULE-EXP1) ─────────
        self._threshold_provider = threshold_provider
        self._down_gate: Optional[EvidenceGate] = (
            EvidenceGate(min_consecutive=DOWN_CONFIRMATION_CYCLES)
            if confirm_down else None
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def set_targets(self, targets: List[TargetConfig]) -> None:
        """Replace the target list. Thread-safe if called between cycles."""
        self._targets = list(targets)

    def rename_targets(self, targets: List[TargetConfig]) -> None:
        """Newer names (from the mesh, a plugin) for the targets there are. Adds none: the
        list can be the stored one, or older than this PC's move to another network."""
        newer = {t.host: t for t in targets}
        self._targets = [newer.get(t.host, t) for t in self._targets]

    def set_network(self, router_mac: Optional[str]) -> None:
        """This PC is behind this router now. The targets of a scan belong to the network it
        ran on: they wait while the PC is on another one, and are back when it is."""
        router = _mac(router_mac)
        if not router or router == self._router:
            return
        if self._router:
            self._elsewhere[self._router] = self._targets
            self._targets = self._elsewhere.pop(router, [])
        self._router = router

    def _all_targets(self) -> List[TargetConfig]:
        targets = list(self._targets)
        if self._always_fn is None:
            return targets
        try:
            always = self._always_fn()
        except Exception:
            _log.debug("availability: watched devices unreadable", exc_info=True)
            return targets
        have = {t.host for t in targets} | {_mac(t.mac) for t in targets if t.mac}
        return targets + [t for t in always if t.host not in have and _mac(t.mac) not in have]

    @property
    def jitter_hosts(self) -> frozenset:
        """Hosts currently nominated for 3-sample jitter measurement."""
        return self._jitter_hosts

    def set_jitter_hosts(self, hosts: Optional[Sequence[str]]) -> None:
        """Replace the jitter nomination. Thread-safe if called between cycles.

        Needed because the nomination's source can be unavailable at
        construction time and only become known later. `ui/scan_wiring.py`
        nominates the gateway from `_net_info["gateway"]`, which is
        `Optional[str]` (RULE-NET1) and empty whenever the scan worker beats the
        network-info worker at startup -- and the rescan path calls
        `set_targets()`, which used to leave the empty nomination frozen for the
        rest of the session. Measured before this existed: the gateway had 1,067
        `rtt_sample` rows and zero carrying jitter, so JITTER_HIGH had no LAN
        data source at all despite being wired for one.
        """
        self._jitter_hosts = frozenset(hosts or ())

    def get_current_states(self) -> Dict[str, Optional[str]]:
        """Return a snapshot of the last known state per host."""
        return dict(self._current_state)

    def run_cycle(self) -> CycleResult:
        """
        Ping all targets once, update MetricStore, return a CycleResult.
        Designed to be called in a loop from a background thread.

        rtt_sample/device_state writes for the whole cycle are flushed once,
        in a single transaction, via record_availability_cycle() (Phase B1 —
        was 2 commits/target/cycle). record_device_event stays per-transition:
        it is rare and event ordering matters.
        """
        now    = int(time.time())
        result = CycleResult(ts=now, internet=self._router_fn is not None)
        rtt_rows:   list = []
        state_rows: list = []
        targets = self._all_targets()
        # Asked before AND after the pings: a long cycle can start without Wi-Fi (resume
        # from sleep) and end with it.
        on_network = self._on_their_network(targets)
        measured: list = []

        for cfg in targets:
            # Jitter costs three ping.exe invocations instead of one, and this
            # loop is sequential with a 2 s timeout per probe — so it is
            # collected only for the nominated hosts (gateway + internet
            # targets). Measuring every LAN device would put worst-case cycle
            # time past the 60 s interval whenever several hosts are down.
            if cfg.host in self._jitter_hosts:
                rtt_ms, jitter_ms = _ping_jitter(cfg.host)
            else:
                rtt_ms, jitter_ms = _ping(cfg.host), -1.0
            measured.append((cfg, rtt_ms, jitter_ms))

        if measured and all(rtt < 0 for _c, rtt, _j in measured) and not (
                on_network and self._on_their_network(targets)):
            _log.debug("availability: this PC is off the network, cycle not recorded")
            result.off_network = True
            if self._down_gate is not None:
                for cfg in targets:      # a miss from before does not count towards the next one
                    self._down_gate.observe(cfg.host, False, now)
            if self._on_cycle:
                self._on_cycle(result)
            return result

        self._rechecked = self._answer_when_asked_again(measured, now)
        for cfg, rtt_ms, jitter_ms in measured:
            new_state = self._classify_confirmed(cfg, rtt_ms)

            rtt_rows.append({"host": cfg.host, "rtt_ms": rtt_ms,
                             "jitter_ms": jitter_ms, "ts": now})
            state_rows.append({
                "ip": cfg.host,
                "mac": cfg.mac,
                "hostname": cfg.hostname or cfg.label or None,
                "state": new_state,
                "rtt_ms": rtt_ms if rtt_ms >= 0 else None,
                "ts": now,
            })

            result.states[cfg.host] = new_state
            result.rtts[cfg.host]   = rtt_ms

            # State change detection
            prev = self._current_state.get(cfg.host)
            if prev is not None and prev != new_state:
                event_type = self._event_for_transition(prev, new_state)
                self._store.record_device_event(
                    ip=cfg.host,
                    event_type=event_type,
                    mac=cfg.mac,
                    detail=(f"RTT={rtt_ms:.1f}ms" if rtt_ms >= 0 else
                            "answered when asked again" if cfg.host in self._rechecked else
                            "no reply") + f"  prev={prev}",
                    ts=now,
                )
                change = StateChange(
                    host=cfg.host,
                    previous=prev,
                    current=new_state,
                    event_type=event_type,
                    rtt_ms=rtt_ms,
                    ts=now,
                )
                result.changes.append(change)

            self._current_state[cfg.host] = new_state
        result.rechecked = frozenset(self._rechecked)

        self._store.record_availability_cycle(rtt_rows, state_rows)

        if self._evidence_fn is not None and result.rtts and all(
                r < 0 for r in result.rtts.values()):
            try:
                result.evidence = frozenset(self._evidence_fn())
            except Exception:
                # A check that cannot run proves nothing; the cycle carries no evidence.
                _log.debug("availability: evidence check failed", exc_info=True)

        if self._router_fn is not None and result.rtts and all(
                r < 0 for r in result.rtts.values()):
            try:
                result.router, result.router_answers = self._router_fn()
            except Exception:
                # Unknown, which never hides an outage.
                _log.debug("availability: router check failed", exc_info=True)

        if self._on_cycle:
            self._on_cycle(result)

        return result

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _on_their_network(self, targets: List[TargetConfig]) -> bool:
        """False only when the injected check is sure. Unknown must not hide an outage."""
        if self._lan_check is None:
            return True
        try:
            return bool(self._lan_check([t.host for t in targets]))
        except Exception:
            _log.debug("availability: network check failed", exc_info=True)
            return True

    def _threshold_for(self, cfg: TargetConfig) -> float:
        """The DEGRADED threshold to apply to `cfg` this cycle.

        Phase 3b: a learned per-device threshold when a provider is injected,
        otherwise the target's own (global 150 ms) value. A provider that raises
        must never take the monitoring loop down — it is an optimisation, and
        falling back to the global constant is exactly the old behaviour.
        """
        if self._threshold_provider is not None:
            try:
                return float(self._threshold_provider(cfg.host))
            except Exception:
                pass  # no baseline available — fall back to the fixed threshold
        return cfg.degraded_threshold_ms

    def _answer_when_asked_again(self, measured: list, now: int) -> set:
        """Hosts that missed this check but answer one of `_RECHECK_PINGS` more.

        Side by side: one after the other, at 2 seconds a ping, a switch that fails with 40
        devices behind it held up the round for more than five minutes.
        """
        self._misses = {}
        if self._down_gate is None:
            return set()
        ask = []
        for cfg, rtt_ms, _jitter in measured:
            misses = self._down_gate.observe(cfg.host, rtt_ms < 0, now).consecutive
            self._misses[cfg.host] = misses
            previous = self._current_state.get(cfg.host)
            if rtt_ms < 0 and misses >= DOWN_CONFIRMATION_CYCLES and (
                    previous in _REACHABLE_STATES
                    or (previous == "DOWN" and misses <= _RECHECK_CYCLES)):
                ask.append(cfg.host)
        answers = parallel_map(
            lambda host: any(_ping(host) >= 0 for _ in range(_RECHECK_PINGS)), ask, workers=16)
        return {host for host, answered in zip(ask, answers) if answered}

    def _classify_confirmed(
        self, cfg: TargetConfig, rtt_ms: float
    ) -> str:
        """Classify `rtt_ms`, holding an unconfirmed DOWN at the prior state.

        Phase 3b. A device is not offline until it has failed to answer
        `DOWN_CONFIRMATION_CYCLES` times running; until then the monitor keeps
        reporting the last reachable state, so a single dropped ping produces no
        DOWN event and no matching RECOVERED. That pair, repeated, is most of
        the 1,226 DOWN/RECOVERED events measured on the reference network.

        Only a transition *into* DOWN from a reachable state is debounced. A
        host that is already DOWN stays DOWN unless it answered when asked again
        (`_answer_when_asked_again`), and a first-ever observation is
        reported as it is measured — there is no prior reachability to hold, and
        claiming UP would invent one.

        The `rtt_sample` row keeps the raw `-1` either way: this changes the
        classification, never the measurement.
        """
        raw_state = self._classify(rtt_ms, self._threshold_for(cfg))
        if self._down_gate is None or raw_state != "DOWN":
            return raw_state

        previous = self._current_state.get(cfg.host)
        if cfg.host in self._rechecked:
            return previous if previous in _REACHABLE_STATES else "UP"
        if previous in _REACHABLE_STATES and self._misses[cfg.host] < DOWN_CONFIRMATION_CYCLES:
            return previous
        return raw_state

    @staticmethod
    def _classify(rtt_ms: float, degraded_threshold: float) -> str:
        if rtt_ms < 0:
            return "DOWN"
        if rtt_ms > degraded_threshold:
            return "DEGRADED"
        return "UP"

    @staticmethod
    def _event_for_transition(prev: str, curr: str) -> str:
        if curr == "DOWN":
            return "DOWN"
        if curr in ("UP", "DEGRADED") and prev == "DOWN":
            return "RECOVERED"
        if curr == "DEGRADED" and prev == "UP":
            return "DEGRADED"
        if curr == "UP" and prev == "DEGRADED":
            return "RECOVERED"
        return "UP"
