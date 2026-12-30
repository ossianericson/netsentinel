"""
Automation Hooks — trigger local scripts when network events occur.

Events watched:
  device_joined  — a new (or returning) MAC appeared on the network
  device_left    — a known MAC stopped responding to ARP
  alert_fired    — the alert engine raised an alert at a given level

Rule storage:  get_app_data_dir() / "automation_rules.json"

Script execution:
  subprocess.Popen  (non-blocking; stdout/stderr forwarded to an optional
  streaming callback so the UI can display them in an Automation Log panel)

Templates (as factory functions). NetSentinel does these two itself, see BUILT_IN:
  template_wol(target_mac, broadcast)   — sends Wake-on-LAN
  template_log_to_file()                — appends event JSON to a log file
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, List, Optional

from modules.app_paths import write_whole
from modules.utils import get_app_data_dir, send_wol


# ── Constants ─────────────────────────────────────────────────────────────────

_RULES_FILE = "automation_rules.json"

#: What stands as the script of a rule that a template made, and what the page calls it. NetSentinel does it itself:
#: an installed version has no Python that code could be given to.
WAKE, NOTE = "netsentinel:wake-on-lan", "netsentinel:log-to-file"
BUILT_IN = {WAKE: "Wake-on-LAN (built in)", NOTE: "Log to a file (built in)"}


# ── Data model ────────────────────────────────────────────────────────────────

class Trigger(str, Enum):
    DEVICE_JOINED = "device_joined"
    DEVICE_LEFT   = "device_left"
    ALERT_FIRED   = "alert_fired"


@dataclass
class AutomationRule:
    """One automation rule."""
    id:          str   = field(default_factory=lambda: str(uuid.uuid4())[:8])
    name:        str   = ""
    trigger:     str   = Trigger.DEVICE_JOINED.value   # Trigger enum value
    # Condition — match on MAC address, IP address, hostname, or alert level.
    # Use "*" or "" to match anything.
    match_field: str   = "mac"    # "mac" | "ip" | "hostname" | "alert_level" | "any"
    match_value: str   = "*"      # e.g. "AA:BB:CC:DD:EE:FF" or "HIGH"
    # Execution
    script_path: str   = ""
    args:        str   = ""       # extra CLI arguments (space-separated or with $VARS)
    webhook_url: str   = ""       # optional — POSTs a JSON payload here (Slack/Discord compatible)
    enabled:     bool  = True
    # Metadata
    description: str   = ""


# ── Rules engine ──────────────────────────────────────────────────────────────

class AutomationEngine:
    """
    Load/save rules and evaluate them against incoming network events.

    Instantiated once and shared; safe to call from any thread.
    Script execution always runs in a daemon thread so it never blocks callers.
    """

    def __init__(self) -> None:
        self._lock  = threading.Lock()
        self._rules: List[AutomationRule] = []
        self._last_triggered: float = 0.0
        self.save_error: Optional[Exception] = None
        self._load()

    def get_last_triggered(self) -> float:
        """Return Unix timestamp of most recent rule execution, or 0."""
        return self._last_triggered

    # ── Persistence ───────────────────────────────────────────────────────────

    def _rules_path(self) -> Path:
        return get_app_data_dir() / _RULES_FILE

    def _load(self) -> None:
        try:
            p = self._rules_path()
            if p.exists():
                raw = json.loads(p.read_text(encoding="utf-8"))
                with self._lock:
                    self._rules = [AutomationRule(**_without_python(r)) for r in raw]
        except Exception:
            pass  # corrupt file → start fresh

    def save(self) -> None:
        """Store the rules. ``save_error`` says why when that failed, for the page to tell."""
        self.save_error = None
        try:
            p = self._rules_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                data = [asdict(r) for r in self._rules]
            write_whole(p, json.dumps(data, indent=2))
        except Exception as exc:
            self.save_error = exc

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def get_rules(self) -> List[AutomationRule]:
        with self._lock:
            return list(self._rules)

    def add_rule(self, rule: AutomationRule) -> None:
        with self._lock:
            self._rules.append(rule)
        self.save()

    def update_rule(self, rule: AutomationRule) -> None:
        with self._lock:
            for i, r in enumerate(self._rules):
                if r.id == rule.id:
                    self._rules[i] = rule
                    break
        self.save()

    def delete_rule(self, rule_id: str) -> None:
        with self._lock:
            self._rules = [r for r in self._rules if r.id != rule_id]
        self.save()

    def set_enabled(self, rule_id: str, enabled: bool) -> None:
        with self._lock:
            for r in self._rules:
                if r.id == rule_id:
                    r.enabled = enabled
                    break
        self.save()

    # ── Event evaluation ──────────────────────────────────────────────────────

    def evaluate(
        self,
        trigger: str,
        event_data: Dict,
        on_log: Optional[Callable[[str, str, str], None]] = None,
    ) -> None:
        """
        Evaluate all enabled rules against the trigger + event_data.

        event_data keys (all optional):
          mac, ip, hostname, vendor, risk_level, alert_level, message

        on_log(rule_id, stream, text) — called with stdout/stderr lines
          stream ∈ {"stdout", "stderr", "system"}
        """
        with self._lock:
            candidates = [r for r in self._rules
                          if r.enabled and r.trigger == trigger]

        import time as _time
        for rule in candidates:
            if self._matches(rule, event_data):
                self._last_triggered = _time.time()
                threading.Thread(
                    target=self._run_rule,
                    args=(rule, event_data, on_log),
                    daemon=True,
                ).start()

    def _matches(self, rule: AutomationRule, event_data: Dict) -> bool:
        if rule.match_field in ("", "any", "*"):
            return True
        val = rule.match_value.strip().lower()
        if not val or val == "*":
            return True
        field_val = str(event_data.get(rule.match_field, "")).strip().lower()
        if rule.match_field == "mac":
            field_val, val = field_val.replace("-", ":"), val.replace("-", ":")
        elif rule.match_field == "alert_level":
            # The page suggested HIGH, which no alert is ever called.
            val = {"high": "critical", "medium": "warning", "low": "info"}.get(val, val)
        return field_val == val

    def _run_rule(
        self,
        rule: AutomationRule,
        event_data: Dict,
        on_log: Optional[Callable[[str, str, str], None]],
    ) -> None:
        """Fire a rule's configured actions: webhook POST and/or script execution."""
        def _log(stream: str, text: str) -> None:
            if on_log:
                try:
                    on_log(rule.id, stream, text)
                except Exception:
                    pass  # non-fatal

        script = rule.script_path.strip()
        webhook_url = rule.webhook_url.strip()

        if not script and not webhook_url:
            _log("system", f"[Rule '{rule.name}'] No script or webhook configured — skipped")
            return

        if webhook_url:
            self._send_webhook(rule, event_data, webhook_url, _log)

        if not script:
            return

        if script in BUILT_IN:
            _log("system", f"[Rule '{rule.name}'] {_do_it(script, rule.args, event_data)}")
            return

        # Expand environment placeholders in args
        try:
            # Split first, then fill in: a device picks its own hostname, and one with spaces
            # or quotes in it would otherwise add arguments of its own to the command.
            argv = [_expand_vars(arg, event_data) if i else arg
                    for i, arg in enumerate(_build_argv(script, rule.args))]
        except Exception as exc:
            _log("system", f"[Rule '{rule.name}'] Arg parse error: {exc}")
            return

        _log("system", f"[Rule '{rule.name}'] → {' '.join(argv)}")

        # Build env with event data injected as NS_* variables
        env = os.environ.copy()
        for k, v in event_data.items():
            env[f"NS_{k.upper()}"] = str(v)

        popen_kwargs: dict = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text":   True,
            "env":    env,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

        try:
            proc = subprocess.Popen(argv, **popen_kwargs)
        except FileNotFoundError:
            _log("system", f"[Rule '{rule.name}'] Script not found: {argv[0]}")
            return
        except Exception as exc:
            _log("system", f"[Rule '{rule.name}'] Launch error: {exc}")
            return

        # Stream stdout/stderr concurrently
        def _drain(pipe, stream: str) -> None:
            # A user script may emit anything at all; a decode or read error here
            # must not kill the drain thread silently and leave the pipe unread.
            try:
                for line in pipe:
                    _log(stream, line.rstrip("\n"))
            except Exception as exc:  # noqa: BLE001 — reported to the rule's log
                _log("system", f"[Rule '{rule.name}'] {stream} read error: {exc}")

        t_out = threading.Thread(target=_drain, args=(proc.stdout, "stdout"), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, "stderr"), daemon=True)
        t_out.start(); t_err.start()
        # _run_rule executes on a bare daemon thread with no top-level handler, so
        # a TimeoutExpired here would escape unlogged and abandon the child process.
        try:
            proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            _log("system", f"[Rule '{rule.name}'] Timed out after 120 s — terminating")
            try:
                proc.kill()
            except Exception:
                pass  # non-fatal — process may have exited between wait() and kill()
        except Exception as exc:  # noqa: BLE001 — bare thread has no other reporter
            _log("system", f"[Rule '{rule.name}'] Wait error: {exc}")
        t_out.join(timeout=5); t_err.join(timeout=5)
        _log("system", f"[Rule '{rule.name}'] Exit code: {proc.returncode}")

    def _send_webhook(
        self,
        rule: AutomationRule,
        event_data: Dict,
        url: str,
        _log: Callable[[str, str], None],
    ) -> None:
        """POST event_data to a user-configured webhook URL (F-37).

        Includes both "text" and "content" keys so the same payload works
        as-is against Slack's and Discord's incoming-webhook formats.
        """
        import json as _json
        import urllib.error
        import urllib.request

        summary = (
            event_data.get("message")
            or event_data.get("mac")
            or event_data.get("ip")
            or "event fired"
        )
        message = f"NetSentinel: {rule.name} — {summary}"
        payload = {"text": message, "content": message, "rule": rule.name, **event_data}
        try:
            req = urllib.request.Request(
                url,
                data=_json.dumps(payload).encode("utf-8"),
                # Discord turns Python's own User-Agent away.
                headers={"Content-Type": "application/json", "User-Agent": "NetSentinel"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                _log("system", f"[Rule '{rule.name}'] Webhook → {resp.status}")
        except (urllib.error.URLError, OSError) as exc:
            _log("system", f"[Rule '{rule.name}'] Webhook error: {exc}")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _expand_vars(args: str, event_data: Dict) -> str:
    """Replace $MAC, $IP, $HOSTNAME, $ALERT_LEVEL in args string."""
    result = args
    for k, v in event_data.items():
        # A .bat script hands its arguments to cmd.exe, which acts on these characters.
        result = result.replace(f"${k.upper()}", re.sub(r'[&|<>^%!"\r\n]', "_", str(v)))
    return result


def _build_argv(script: str, args_str: str) -> List[str]:
    """Split script + args into argv, detecting interpreter."""
    argv = [script]
    if args_str.strip():
        argv += shlex.split(args_str)
    return argv


# ── What NetSentinel does itself ──────────────────────────────────────────────

_one_writes = threading.Lock()


def _do_it(script: str, args: str, event_data: Dict) -> str:
    """Returns what happened, for the log of the rule."""
    if script == WAKE:
        mac, _, broadcast = _expand_vars(args, event_data).strip().partition(" ")
        if send_wol(mac, broadcast.strip() or "255.255.255.255"):
            return f"Wake-on-LAN packet sent to {mac}"
        return f'No Wake-on-LAN packet was sent: "{mac}" is not a MAC address, or this PC is offline'
    file = args.strip().strip("'\"") or str(get_app_data_dir() / "automation_events.jsonl")
    line = json.dumps({"ts": str(datetime.now()), "mac": event_data.get("mac", ""), "ip": event_data.get("ip", "")})
    try:
        with _one_writes, open(file, "a", encoding="utf-8") as log:
            log.write(line + "\n")
    except OSError as exc:
        return f"{file} could not be written: {exc.strerror or exc}"
    return f"Written to {file}"


def _without_python(stored: Dict) -> Dict:
    """A rule that a template of v2.9.4 or older made goes on with what is built in now. It held Python code for
    sys.executable, which in every installed version is NetSentinel: its window came to the front, and that was all."""
    try:
        option, code, _folder, last = shlex.split(stored.get("args") or "")
    except ValueError:
        return stored                                    # another number of words: a script of the user's own
    if option == "-c" and "send_wol(os.environ.get('NS_MAC'" in code:
        return {**stored, "script_path": WAKE, "args": f"$MAC {last}"}
    if option == "-c" and "f.write(json.dumps({'ts':str(datetime.datetime.now())" in code:
        return {**stored, "script_path": NOTE, "args": last}
    return stored


# ── Template rule factories ───────────────────────────────────────────────────

def template_wol(target_mac: str = "", broadcast: str = "255.255.255.255") -> AutomationRule:
    """Rule: wake a computer when a device joins."""
    if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", broadcast):
        broadcast = "255.255.255.255"
    return AutomationRule(
        name="Wake-on-LAN",
        trigger=Trigger.DEVICE_JOINED.value,
        match_field="mac",
        match_value=target_mac or "*",
        script_path=WAKE,
        args=f"$MAC {broadcast}",
        description="Args: the MAC address to wake. Match value: the device that sets it off.",
    )


def template_log_to_file(log_path: str = "") -> AutomationRule:
    """Rule: append event JSON to a log file."""
    if not log_path:
        log_path = str(get_app_data_dir() / "automation_events.jsonl")
    return AutomationRule(
        name="Log Event to File",
        trigger=Trigger.DEVICE_JOINED.value,
        match_field="any",
        match_value="*",
        script_path=NOTE,
        args=log_path,
        description=f"Append device join event to {log_path}.",
    )


# ── AlertEngine bridge ──────────────────────────────────────────────────────

_MAC_RE = re.compile(r"^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")

_RULE_TYPE_TRIGGERS = {
    "NEW_DEVICE":  Trigger.DEVICE_JOINED.value,
    "DEVICE_GONE": Trigger.DEVICE_LEFT.value,
}


def automation_event_from_alert(alert) -> tuple[str, Dict]:
    """
    Map an AlertEngine `AlertFired` object to an (trigger, event_data) pair
    for AutomationEngine.evaluate(). NEW_DEVICE/DEVICE_GONE map to their
    dedicated triggers; every other rule_type (device-down, high-RTT, etc.)
    maps to the generic "alert_fired" trigger.
    """
    rule_type = getattr(alert, "rule_type", "") or ""
    trigger = _RULE_TYPE_TRIGGERS.get(rule_type, Trigger.ALERT_FIRED.value)
    host = getattr(alert, "host", "") or ""
    is_mac = bool(_MAC_RE.match(host))
    event_data = {
        "mac": host if is_mac else "",
        "ip": host if not is_mac else "",
        "alert_level": getattr(alert, "severity", ""),
        "message": getattr(alert, "message", ""),
    }
    return trigger, event_data


# ── Module-level singleton ────────────────────────────────────────────────────

_engine: Optional[AutomationEngine] = None


def get_engine() -> AutomationEngine:
    """Return the module-level AutomationEngine singleton."""
    global _engine
    if _engine is None:
        _engine = AutomationEngine()
    return _engine
