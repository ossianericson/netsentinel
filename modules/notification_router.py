"""
NotificationRouter — routes AlertFired events to one or more delivery channels.

Each channel is registered with a severity filter and optional rule_type filter.
When an alert fires, the router dispatches it to every matching enabled channel.

Supported channel types
-----------------------
  TOAST       — desktop system-tray notification (callback injected by UI layer)
  WEBHOOK     — HTTP POST JSON payload to a configurable URL
  EMAIL_SMTP  — SMTP email via smtplib (TLS/STARTTLS)

Architecture rules observed
---------------------------
  • Pure Python — no PyQt6, no ui/ imports (ARCH RULE 3).
  • AlertEngine injected; router registers itself as the on_alert callback.
  • Delivery is asynchronous (threading.Thread) — the evaluate_* call returns
    immediately and channels fire in background threads.
  • Channel config is persisted externally (QSettings in the UI layer); this
    module only holds runtime state.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from modules.alert_engine import AlertFired
from modules.alert_types import (
    CLASS_INTERRUPT_RULE_TYPES, INSIGHT_RULE_TYPES, INTERRUPT_RULE_TYPES,
)
from modules.app_health import AppHealth
from modules.app_health_catalogue import notification_channel
from modules.utils import get_app_data_dir
from modules.notification_channels import (
    _deliver_webhook_tracked, _deliver_email_tracked,
    _deliver_pushover_tracked, _deliver_ntfy_tracked, _deliver_telegram_tracked,
)

_log = logging.getLogger(__name__)

#: How long one channel's delivery failures collapse into a single warning. A webhook
#: pointed at a dead host fails on every alert, and the point of the record is the
#: condition ("Slack has been unreachable since 14:02"), not the repetition.
_DELIVERY_WARN_WINDOW_S = 300.0

#: Consecutive failed deliveries on one channel before it is an app-health condition.
#: One failure is not one: a webhook host rebooting is ordinary. Three in a row, with no
#: success between, means alerts through that channel are not arriving.
_CONDITION_AFTER_FAILURES = 3

# ── Severity ordering ─────────────────────────────────────────────────────────

# HEALTHY  — a resolution ("back online"). Ranked with WARNING so a WARNING-floor
#            channel does not silently drop it; resolutions also bypass the floor
#            entirely in _matches_channel().
# HIGH / MEDIUM — aliases that reach the router from ui/system_tray.py's
#            vocabulary; mapped here so the two agree.
_SEVERITY_ORDER = {"INFO": 0, "MEDIUM": 1, "WARNING": 1, "HEALTHY": 1,
                   "HIGH": 2, "CRITICAL": 2}

SEVERITY_LEVELS = ["INFO", "WARNING", "CRITICAL"]   # user-selectable only — unchanged


def _severity_gte(severity: str, minimum: str) -> bool:
    """Return True if severity >= minimum in INFO < WARNING < CRITICAL order."""
    return _SEVERITY_ORDER.get(severity, 0) >= _SEVERITY_ORDER.get(minimum, 0)


# ── Channel config dataclasses ────────────────────────────────────────────────

@dataclass
class ToastChannel:
    """Desktop system-tray notification. Callback injected by the UI layer."""
    name:             str  = "Desktop Notification"
    enabled:          bool = False         # strict opt-in — see notif/toast_enabled
    min_severity:     str  = "WARNING"     # INFO | WARNING | CRITICAL
    rule_types:       List[str] = field(default_factory=list)  # empty = all


@dataclass
class WebhookChannel:
    """HTTP POST JSON to a URL (e.g. Slack, Teams, generic webhook)."""
    name:         str  = "Webhook"
    enabled:      bool = False
    url:          str  = ""
    min_severity: str  = "CRITICAL"
    rule_types:   List[str] = field(default_factory=list)
    # Optional: static headers dict (e.g. {"Authorization": "Bearer TOKEN"})
    headers:      Dict[str, str] = field(default_factory=dict)
    timeout_s:    int  = 8


@dataclass
class EmailChannel:
    """SMTP email notification."""
    name:         str  = "Email Alert"
    enabled:      bool = False
    smtp_host:    str  = ""
    smtp_port:    int  = 587
    use_tls:      bool = True            # STARTTLS on port 587; set False for SSL port 465
    username:     str  = ""
    password:     str  = ""             # loaded from OS keychain by the UI layer (RULE 22-A)
    from_addr:    str  = ""
    to_addrs:     List[str] = field(default_factory=list)
    min_severity: str  = "CRITICAL"
    rule_types:   List[str] = field(default_factory=list)
    timeout_s:    int  = 10


@dataclass
class PushoverChannel:
    """Pushover mobile push notification (https://pushover.net)."""
    name:         str  = "Pushover"
    enabled:      bool = False
    api_token:    str  = ""   # loaded from OS keychain by the UI layer (RULE 22-A)
    user_key:     str  = ""   # loaded from OS keychain by the UI layer (RULE 22-A)
    min_severity: str  = "WARNING"
    rule_types:   List[str] = field(default_factory=list)
    timeout_s:    int  = 8


@dataclass
class NtfyChannel:
    """ntfy.sh (or self-hosted) push notification (https://ntfy.sh)."""
    name:         str  = "ntfy"
    enabled:      bool = False
    topic_url:    str  = ""    # e.g. https://ntfy.sh/my-topic — stored in QSettings
    access_token: str  = ""    # optional; loaded from OS keychain (RULE 22-A)
    min_severity: str  = "WARNING"
    rule_types:   List[str] = field(default_factory=list)
    timeout_s:    int  = 8


@dataclass
class TelegramChannel:
    """Telegram bot push notification."""
    name:         str  = "Telegram"
    enabled:      bool = False
    bot_token:    str  = ""   # loaded from OS keychain by the UI layer (RULE 22-A)
    chat_id:      str  = ""   # Telegram chat/channel/group ID — stored in QSettings
    min_severity: str  = "WARNING"
    rule_types:   List[str] = field(default_factory=list)
    timeout_s:    int  = 8


# Union type alias
Channel = ToastChannel | WebhookChannel | EmailChannel | PushoverChannel | NtfyChannel | TelegramChannel

# Maps the "Escalate via channel" combo box text (ui/pages/notif_extra_channels.py)
# to the channel dataclass it should force-deliver through.
_ESCALATION_CHANNEL_TYPES: Dict[str, type] = {
    "Email":    EmailChannel,
    "Webhook":  WebhookChannel,
    "Pushover": PushoverChannel,
    "ntfy":     NtfyChannel,
    "Telegram": TelegramChannel,
}


def _matches_channel(alert: AlertFired, min_severity: str, rule_types: List[str]) -> bool:
    """Return True if the alert should be dispatched to a channel with these filters."""
    if rule_types and alert.rule_type not in rule_types:
        return False
    if getattr(alert, "is_resolution", False):
        # A resolution exists only because the user opted into the rule AND it
        # already fired. Delivering "it's broken" but suppressing "it's fixed"
        # leaves an open loop, so resolutions skip the severity floor (same
        # reasoning dispatch_escalation() uses). rule_types still applies.
        return True
    return _severity_gte(alert.severity, min_severity)


def _interrupts(alert: AlertFired, by_class: bool = False) -> bool:
    """May this alert interrupt (toast/push/email) on a channel with no explicit
    rule picks? Legacy: Critical always, otherwise INTERRUPT_RULE_TYPES.
    By class (alert model v3, RULE-ALERT3): Insight never; otherwise Critical or
    CLASS_INTERRUPT_RULE_TYPES."""
    if by_class:
        if alert.rule_type in INSIGHT_RULE_TYPES:
            return False
        allowed = CLASS_INTERRUPT_RULE_TYPES
    else:
        allowed = INTERRUPT_RULE_TYPES
    return (
        _SEVERITY_ORDER.get(alert.severity, 0) >= _SEVERITY_ORDER["CRITICAL"]
        or alert.rule_type in allowed
    )


# ── Router ────────────────────────────────────────────────────────────────────

class NotificationRouter:
    """
    Routes AlertFired events to registered delivery channels.

    Usage::
        router = NotificationRouter()
        router.set_toast_callback(lambda a: show_toast(a.severity, a.message))
        router.set_channels([
            ToastChannel(min_severity="WARNING"),
            WebhookChannel(enabled=True, url="https://hooks.slack.com/..."),
        ])
        # Attach to AlertEngine:
        alert_engine.set_on_alert(router.dispatch)
    """

    def __init__(self) -> None:
        self._channels: List[Channel] = [
            ToastChannel(),   # strict opt-in — disabled until the user enables it
        ]
        self._toast_cb: Optional[Callable[[AlertFired], None]] = None
        self._lock = threading.Lock()
        # channel name → rule_name::host keys whose problem it delivered and
        # whose recovery it has not yet delivered.
        self._opened: Dict[str, set] = {}
        # Alert model v3 — see set_class_delivery(). False = legacy routing.
        self._class_delivery = False

        # In-memory delivery log — last N dispatches for the UI
        self._log: List[dict] = []
        self._log_max = 500

        # channel name → [last warned at (monotonic), failures suppressed since].
        # The delivery log above is in-memory and capped, so before this a channel
        # that had been failing for days left nothing on disk to read (F2-HOOK).
        self._warn_state: Dict[str, list] = {}

        # S3.3 — channel name → failed deliveries since its last success, and the
        # registry that hears about a channel crossing _CONDITION_AFTER_FAILURES.
        self._fail_streak: Dict[str, int] = {}
        self._app_health: Optional[AppHealth] = None

        # Snooze registry: rule_name → expiry Unix timestamp (float); 0 = forever
        self._snooze: Dict[str, float] = {}
        self._restore_snoozes()

    # ── Snooze management ─────────────────────────────────────────────────────

    @staticmethod
    def _snooze_path() -> Path:
        return get_app_data_dir() / "notification_snoozes.json"

    def _restore_snoozes(self) -> None:
        """Restore persisted snooze state from JSON file on startup."""
        try:
            data: dict = json.loads(self._snooze_path().read_text("utf-8"))
            now = time.time()
            for rule_name, expiry in data.items():
                try:
                    expiry = float(expiry)
                except (TypeError, ValueError):
                    continue
                if expiry == 0 or expiry > now:
                    self._snooze[rule_name] = expiry
        except FileNotFoundError:
            return      # nothing was ever snoozed
        except Exception as exc:
            _log.warning("Failed to restore snooze registry from %s: %s", self._snooze_path(), exc)

    def _persist_snoozes(self) -> None:
        """Write current snooze registry to disk."""
        try:
            path = self._snooze_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self._snooze), encoding="utf-8")
        except Exception as exc:
            _log.warning("Failed to persist snooze registry: %s", exc)

    def set_snooze(self, rule_name: str, until_ts: float) -> None:
        """Snooze rule_name until until_ts (Unix seconds). Pass 0 for 'forever'."""
        with self._lock:
            self._snooze[rule_name] = until_ts
            snapshot = dict(self._snooze)
        try:
            path = self._snooze_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(snapshot), encoding="utf-8")
        except Exception as exc:
            _log.warning("Failed to persist snooze for rule %r: %s", rule_name, exc)

    def clear_snooze(self, rule_name: str) -> None:
        with self._lock:
            self._snooze.pop(rule_name, None)
            snapshot = dict(self._snooze)
        try:
            path = self._snooze_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(snapshot), encoding="utf-8")
        except Exception as exc:
            _log.warning("Failed to persist snooze clear for rule %r: %s", rule_name, exc)

    def get_snooze_expiry(self, rule_name: str) -> Optional[float]:
        """Return expiry ts for snoozed rule, 0 if forever, None if not snoozed."""
        with self._lock:
            return self._snooze.get(rule_name)

    def get_all_snoozes(self) -> Dict[str, float]:
        with self._lock:
            return dict(self._snooze)

    def _is_snoozed(self, rule_name: str) -> bool:
        expiry = self._snooze.get(rule_name)
        if expiry is None:
            return False
        return expiry == 0 or time.time() < expiry

    # ── Configuration ─────────────────────────────────────────────────────────

    def set_channels(self, channels: List[Channel]) -> None:
        with self._lock:
            self._channels = list(channels)
            health = self._app_health
        if health is None:
            return
        # A channel the user switched off or removed is not a channel that is failing:
        # its condition would otherwise stay on Home with nothing left to resolve it.
        live = {f"notify:{ch.name}" for ch in channels if ch.enabled}
        for cond in health.active():
            if cond.key.startswith("notify:") and cond.key not in live:
                health.report_ok(cond.key)

    def get_channels(self) -> List[Channel]:
        with self._lock:
            return list(self._channels)

    def set_class_delivery(self, enabled: bool) -> None:
        """Decide pop-ups per alert class (RULE-ALERT3): Insight alerts never
        toast or push; New Device and the other security events do."""
        self._class_delivery = bool(enabled)

    def set_app_health(self, health: AppHealth) -> None:
        """Report channels that keep failing to the app-health registry (D1)."""
        self._app_health = health

    def set_toast_callback(self, cb: Callable[[AlertFired], None]) -> None:
        """Inject the UI toast function (called on the UI's thread via signal)."""
        self._toast_cb = cb

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def dispatch(self, alert: AlertFired) -> None:
        """
        Called by AlertEngine.on_alert. Routes the alert to each matching
        channel. Toast is called synchronously; Webhook and Email fire in
        daemon threads so they never block the monitoring cycle.
        """
        with self._lock:
            channels = list(self._channels)
            snoozed = self._is_snoozed(alert.rule_name)

        if snoozed:
            return

        key = f"{alert.rule_name}::{alert.host or ''}"
        is_resolution = bool(getattr(alert, "is_resolution", False))
        for ch in channels:
            if not ch.enabled:
                continue
            if not _matches_channel(alert, ch.min_severity, ch.rule_types):
                continue
            with self._lock:
                opened = self._opened.setdefault(ch.name, set())
                if is_resolution:
                    # "Fixed" only where "broken" was delivered — otherwise a
                    # problem kept to the inbox still pops up as a recovery.
                    if key not in opened:
                        continue
                    opened.discard(key)
                else:
                    if not ch.rule_types and not _interrupts(alert, self._class_delivery):
                        continue  # inbox only — Alert History still has it
                    opened.add(key)
            self._deliver(ch, alert)

    def dispatch_escalation(self, alert: AlertFired, channel_name: str) -> bool:
        """
        Force-deliver alert through the channel matching channel_name (one of
        _ESCALATION_CHANNEL_TYPES' keys), bypassing the severity/rule_types
        gate — escalation is an explicit override of normal routing, used by
        AlertEngine.check_escalations() for alerts unacknowledged past their
        wait threshold. Returns True if a configured, enabled channel of that
        type was found and delivery was attempted.
        """
        target_cls = _ESCALATION_CHANNEL_TYPES.get(channel_name)
        if target_cls is None:
            return False
        with self._lock:
            channels = list(self._channels)
        for ch in channels:
            if isinstance(ch, target_cls) and ch.enabled:
                self._deliver(ch, alert)
                return True
        return False

    def _deliver(self, ch: Channel, alert: AlertFired) -> None:
        """Dispatch alert through one already-selected, enabled channel."""
        if isinstance(ch, ToastChannel):
            entry = self._log_delivery(ch.name, "TOAST", alert)
            if self._toast_cb:
                try:
                    self._toast_cb(alert)
                except Exception as exc:
                    self._mark_failed(entry, str(exc))
                else:
                    self._mark_delivered(entry)
            else:
                self._mark_delivered(entry)

        elif isinstance(ch, WebhookChannel):
            if ch.url:
                entry = self._log_delivery(ch.name, "WEBHOOK", alert)
                t = threading.Thread(
                    target=_deliver_webhook_tracked,
                    args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                    daemon=True,
                )
                t.start()

        elif isinstance(ch, EmailChannel):
            if ch.smtp_host and ch.to_addrs:
                entry = self._log_delivery(ch.name, "EMAIL", alert)
                t = threading.Thread(
                    target=_deliver_email_tracked,
                    args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                    daemon=True,
                )
                t.start()

        elif isinstance(ch, PushoverChannel):
            entry = self._log_delivery(ch.name, "PUSHOVER", alert)
            t = threading.Thread(
                target=_deliver_pushover_tracked,
                args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                daemon=True,
            )
            t.start()

        elif isinstance(ch, NtfyChannel):
            entry = self._log_delivery(ch.name, "NTFY", alert)
            t = threading.Thread(
                target=_deliver_ntfy_tracked,
                args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                daemon=True,
            )
            t.start()

        elif isinstance(ch, TelegramChannel):
            entry = self._log_delivery(ch.name, "TELEGRAM", alert)
            t = threading.Thread(
                target=_deliver_telegram_tracked,
                args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                daemon=True,
            )
            t.start()

    # ── Delivery log ──────────────────────────────────────────────────────────

    def _log_delivery(
        self, channel_name: str, channel_type: str, alert: AlertFired
    ) -> dict:
        entry = {
            "ts":           alert.ts,
            "channel_name": channel_name,
            "channel_type": channel_type,
            "severity":     alert.severity,
            "rule_name":    alert.rule_name,
            "host":         alert.host,
            "message":      alert.message,
            "status":       "PENDING",
            "error":        "",
        }
        with self._lock:
            self._log.append(entry)
            if len(self._log) > self._log_max:
                self._log = self._log[-self._log_max:]
        return entry

    def _mark_delivered(self, entry: dict) -> None:
        with self._lock:
            entry["status"] = "DELIVERED"
            channel = entry.get("channel_name", "") or entry.get("channel_type", "?")
            # A channel that works again is allowed to report its next failure at once.
            # Without this, a five-minute window opened by an outage that has since
            # ended would mute the start of the *next* one.
            self._warn_state.pop(channel, None)
            self._fail_streak.pop(channel, None)
            health = self._app_health
        if health is not None:
            health.report_ok(notification_channel(entry.get("channel_type", "?"), channel).key)

    def _mark_failed(self, entry: dict, error: str) -> None:
        with self._lock:
            entry["status"] = "FAILED"
            entry["error"]  = error
            channel = entry.get("channel_name", "") or entry.get("channel_type", "?")
            kind = entry.get("channel_type", "?")
            report, suppressed = self._should_warn(channel)
            streak = self._fail_streak.get(channel, 0) + 1
            self._fail_streak[channel] = streak
            health = self._app_health
        if health is not None and streak >= _CONDITION_AFTER_FAILURES:
            # Every failure past the threshold, not only the crossing: the registry
            # keeps one condition and counts the repeats (modules/app_health.py).
            health.report_failure(notification_channel(kind, channel), detail=error)
        if not report:
            return
        # Outside the lock: logging acquires its own, and a handler doing file I/O
        # under this one would hold up every delivery thread behind it.
        #
        # This is deliberately NOT left to the shared RepeatLimiter in
        # modules/app_logging.py. That one is keyed on (logger, message template),
        # which is identical for every channel here, so a webhook failing every
        # minute would swallow the first — and only — report from email as well.
        if suppressed:
            _log.warning(
                "%s notification delivery failed via %s: %s (%d more in the last %d minutes)",
                kind, channel, error, suppressed, int(_DELIVERY_WARN_WINDOW_S // 60),
            )
        else:
            _log.warning(
                "%s notification delivery failed via %s: %s", kind, channel, error
            )

    def _should_warn(self, channel: str) -> tuple:
        """Rate-limit per channel. Caller holds ``self._lock``.

        Returns ``(report_now, suppressed_since_last_report)``.
        """
        now = time.monotonic()
        state = self._warn_state.get(channel)
        if state is None or (now - state[0]) >= _DELIVERY_WARN_WINDOW_S:
            suppressed = state[1] if state else 0
            self._warn_state[channel] = [now, 0]
            return True, suppressed
        state[1] += 1
        return False, 0

    def retry_delivery(self, entry: dict) -> None:
        """Re-attempt delivery for a failed log entry."""
        ch_name = entry.get("channel_name", "")
        alert = AlertFired(
            ts=entry.get("ts", 0.0),
            severity=entry.get("severity", "WARNING"),
            rule_name=entry.get("rule_name", ""),
            host=entry.get("host", ""),
            message=entry.get("message", ""),
            rule_type="",
        )
        for ch in self._channels:
            if ch.name == ch_name:
                entry["status"] = "PENDING"
                entry["error"]  = ""
                if isinstance(ch, WebhookChannel) and ch.url:
                    t = threading.Thread(
                        target=_deliver_webhook_tracked,
                        args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                        daemon=True,
                    )
                    t.start()
                elif isinstance(ch, EmailChannel) and ch.smtp_host and ch.to_addrs:
                    t = threading.Thread(
                        target=_deliver_email_tracked,
                        args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                        daemon=True,
                    )
                    t.start()
                elif isinstance(ch, PushoverChannel):
                    t = threading.Thread(
                        target=_deliver_pushover_tracked,
                        args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                        daemon=True,
                    )
                    t.start()
                elif isinstance(ch, NtfyChannel):
                    t = threading.Thread(
                        target=_deliver_ntfy_tracked,
                        args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                        daemon=True,
                    )
                    t.start()
                elif isinstance(ch, TelegramChannel):
                    t = threading.Thread(
                        target=_deliver_telegram_tracked,
                        args=(ch, alert, entry, self._mark_delivered, self._mark_failed),
                        daemon=True,
                    )
                    t.start()
                break

    def get_delivery_log(self) -> List[dict]:
        """Return a copy of the recent delivery log (newest last)."""
        with self._lock:
            return list(self._log)

    def clear_delivery_log(self) -> None:
        with self._lock:
            self._log.clear()


# ── Serialisation helpers (for QSettings persistence) ────────────────────────

def channels_to_dict(channels: List[Channel]) -> List[dict]:
    """Serialise channel list to a JSON-safe list of dicts."""
    out = []
    for ch in channels:
        if isinstance(ch, ToastChannel):
            out.append({"type": "TOAST",    **ch.__dict__})
        elif isinstance(ch, WebhookChannel):
            d = ch.__dict__.copy()
            d.pop("password", None)
            out.append({"type": "WEBHOOK",  **d})
        elif isinstance(ch, EmailChannel):
            d = ch.__dict__.copy()
            d.pop("password", None)
            out.append({"type": "EMAIL",    **d})
        elif isinstance(ch, PushoverChannel):
            d = ch.__dict__.copy()
            d.pop("api_token", None)   # RULE 22-A — never serialise secrets
            d.pop("user_key",  None)
            out.append({"type": "PUSHOVER", **d})
        elif isinstance(ch, NtfyChannel):
            d = ch.__dict__.copy()
            d.pop("access_token", None)
            out.append({"type": "NTFY",     **d})
        elif isinstance(ch, TelegramChannel):
            d = ch.__dict__.copy()
            d.pop("bot_token", None)
            out.append({"type": "TELEGRAM", **d})
    return out


def channels_from_dict(data: List[dict]) -> List[Channel]:
    """Deserialise channel list from QSettings-stored JSON."""
    result: List[Channel] = []
    for d in data:
        t = d.get("type", "").upper()
        d2 = {k: v for k, v in d.items() if k != "type"}
        try:
            if t == "TOAST":
                result.append(ToastChannel(**d2))
            elif t == "WEBHOOK":
                result.append(WebhookChannel(**d2))
            elif t == "EMAIL":
                result.append(EmailChannel(**d2))
            elif t == "PUSHOVER":
                result.append(PushoverChannel(**d2))
            elif t == "NTFY":
                result.append(NtfyChannel(**d2))
            elif t == "TELEGRAM":
                result.append(TelegramChannel(**d2))
        except TypeError:
            pass  # schema mismatch — skip stale entry
    return result


# ── Per-rule x per-channel routing matrix (QSettings 'notif/rule_routing') ────

ROUTE_CHANNEL_KEYS = ("toast", "webhook", "email", "pushover", "ntfy", "telegram")


def routing_matrix_to_json(matrix: Dict[str, List[str]]) -> str:
    """Serialise {channel_key: [rule_type, ...]} for QSettings 'notif/rule_routing'.

    A channel covering every RULE_TYPES member is stored as [] — the canonical
    'all rules' value _matches_channel() already understands, so an install that
    never opens this card behaves exactly as before.
    """
    from modules.alert_types import RULE_TYPES

    out: Dict[str, List[str]] = {}
    for ch, rule_types in matrix.items():
        if ch not in ROUTE_CHANNEL_KEYS:
            continue
        rt_list = list(rule_types)
        if rt_list and set(rt_list) >= RULE_TYPES:
            out[ch] = []
        else:
            out[ch] = rt_list
    return json.dumps(out)


def routing_matrix_from_json(raw: Optional[str]) -> Dict[str, List[str]]:
    """Inverse of routing_matrix_to_json(). Unknown channel keys and rule
    types are dropped; malformed or absent input yields {} (= every channel
    routes all rules)."""
    from modules.alert_types import RULE_TYPES

    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for ch, rule_types in data.items():
        if ch not in ROUTE_CHANNEL_KEYS or not isinstance(rule_types, list):
            continue
        out[ch] = [rt for rt in rule_types if rt in RULE_TYPES]
    return out


# Rule types that came after the first version of the routing matrix (v2.8.0), and the
# older type whose channels they follow until the user has saved a choice of their own.
_FOLLOWS_RULE_TYPE = {"INTERNET_DOWN": "HOST_DOWN"}


def adopt_new_rule_types(
    matrix: Dict[str, List[str]], known: Optional[List[str]],
) -> Dict[str, List[str]]:
    """`matrix` with the rule types that did not exist yet when it was saved.

    A channel's picks are a list of what it receives, so after an update a new rule
    was missing from every such list and reached none of those channels, silently.
    `known` = the rule types the saving version offered; None = v2.8.0 or older.
    """
    offered = set(known or ())
    out = {ch: list(types) for ch, types in matrix.items()}
    for new, like in _FOLLOWS_RULE_TYPE.items():
        if new in offered:
            continue   # the user has seen it; not being on a list is their choice
        for types in out.values():
            if like in types and new not in types:
                types.append(new)
    return out
