"""Live layer ladder for the connection watch (What's Wrong? → "keeps dropping").

One row per network layer, from this device outward. Each row shows a status
dot for the latest round, a strip of the last ``HISTORY`` rounds and the latest
value (ping time, lost-SYN rate, …). The user sees *which* layer breaks while it
happens — e.g. router and ping green while "Opening connections" turns red —
instead of waiting for a verdict.

``keep_all=True`` (the result card) keeps every round instead and folds a longer
watch into ``HISTORY`` marks, each the worst state of the rounds it covers, so
the strip shows the whole watch at the same width.

Fed with ``modules.layer_watch.WatchUpdate`` objects (via
``DiagnosisWorker.watch_round``). Plain-English labels; the exact probe behind
each row is in its tooltip.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime
from typing import Deque, Dict, List, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout

from modules import connection_timing as ct
from modules import layer_watch as lw
from ui import styles as _s

HISTORY = 30

OK, SLOW, FAIL, UNTESTED = "ok", "slow", "fail", "untested"

# (row key, plain-English label, ProbeRound attribute)
_ROWS: Tuple[Tuple[str, str, str], ...] = (
    ("gateway",  "This device → router",       "gateway_ping"),
    ("modem",    "Router → modem",             "modem_tcp"),
    ("internet", "Internet (ping)",    "public_ping"),
    ("dns",      "Name lookups (DNS)",         "dns_system"),
    ("tcp",      "Opening connections",        "tcp_internet"),
    ("web",      "HTTP connectivity check", "web_check"),
)
ROW_KEYS: Tuple[str, ...] = tuple(k for k, _, _ in _ROWS)

_STATE_TOKEN = {OK: "GREEN", SLOW: "AMBER", FAIL: "RED", UNTESTED: "TEXT_MUTED"}
# A folded mark shows the worst state it covers — a drop is never averaged away.
_WORST = {UNTESTED: 0, OK: 1, SLOW: 2, FAIL: 3}
_GLYPH = "▮"

_LAST_DROP_TEXT = {
    lw.LAYER_LOCAL_LINK: "this device lost its link to the router",
    lw.LAYER_ROUTER:     "the router lost its link to the modem",
    lw.LAYER_UPSTREAM:   "the internet stopped answering while the router was fine",
    lw.LAYER_DNS:        "name lookups failed",
    lw.LAYER_TCP:        "websites failed while the router and ping were fine",
    lw.LAYER_OS_CHECK:   "HTTP connectivity probe failed while websites worked",
}

_SETUP_ISSUE_TEXT = {
    ct.ISSUE_DNS:    "name lookup slow",
    ct.ISSUE_SYN:    "first packet lost, connect retried",
    ct.ISSUE_TLS:    "packets lost in the secure handshake",
    ct.ISSUE_REFUSED: "the secure handshake was refused",
    ct.ISSUE_SERVER: "website slow to answer",
}

_SETUP_TIP = ("Every 10 s one website connection is timed step by step, like curl: name lookup "
              "(DNS), opening the connection (TCP), the secure handshake (TLS) and the website's "
              "first byte. A TCP step near 1, 3, 7 or 15 s means 1, 2, 3 or 4 lost packets.")

_UNTESTABLE_REASON = ("Never answered while the path beyond it worked (for example the "
                      "router ignores ping) — not counted as a failure.")


def _colour(state: str) -> str:
    return str(getattr(_s, _STATE_TOKEN[state]))


def _fmt_ms(ms: float) -> str:
    """One decimal below 10 ms (probe times are sub-millisecond accurate), else whole ms."""
    return f"{ms:.1f} ms" if ms < 10 else f"{ms:.0f} ms"


class ConnectionLadder(QFrame):
    """Six-row live view of the connection watch. GUI thread only."""

    def __init__(self, parent=None, *, keep_all: bool = False):
        super().__init__(parent)
        self.setObjectName("connectionLadder")
        _s.themed_ss(self, lambda: _s.qss_frame("connectionLadder"))
        self.setFixedWidth(600)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(6)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        outer.addLayout(grid)

        self._dot: Dict[str, QLabel] = {}
        self._name: Dict[str, QLabel] = {}
        self._strip: Dict[str, QLabel] = {}
        self._value: Dict[str, QLabel] = {}
        for i, (key, label, _attr) in enumerate(_ROWS):
            dot = QLabel("●")
            name = QLabel(label)
            _s.themed_ss(name, "font-size:12px; color:{TEXT_PRIMARY}; background:transparent; border:none;")
            strip = QLabel("")
            strip.setTextFormat(Qt.TextFormat.RichText)
            strip.setStyleSheet("font-size:11px; letter-spacing:1px; background:transparent; border:none;")
            value = QLabel("—")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            value.setMinimumWidth(110)
            _s.themed_ss(value, "font-size:11px; color:{TEXT_SECONDARY}; background:transparent; border:none;")
            grid.addWidget(dot, i, 0)
            grid.addWidget(name, i, 1)
            grid.addWidget(strip, i, 2)
            grid.addWidget(value, i, 3)
            self._dot[key], self._name[key], self._strip[key], self._value[key] = dot, name, strip, value
        grid.setColumnStretch(2, 1)

        # Latest connection-setup sample: DNS → TCP → TLS → first byte (curl -w style).
        self._setup = QLabel("")
        self._setup.setWordWrap(True)
        self._setup.setToolTip(_s.safe_tooltip(_SETUP_TIP))
        outer.addWidget(self._setup)
        self._setup.hide()

        self._load = QLabel("")
        self._load.setWordWrap(True)
        _s.themed_ss(self._load, "font-size:11px; color:{ACCENT}; background:transparent; border:none;")
        outer.addWidget(self._load)
        self._load.hide()

        self._last_drop = QLabel("")
        self._last_drop.setWordWrap(True)
        _s.themed_ss(self._last_drop, "font-size:11px; color:{TEXT_PRIMARY}; background:transparent; border:none;")
        outer.addWidget(self._last_drop)

        self._legend = QLabel("")
        self._legend.setTextFormat(Qt.TextFormat.RichText)
        _s.themed_ss(self._legend, "font-size:10px; color:{TEXT_MUTED}; background:transparent; border:none;")
        outer.addWidget(self._legend)

        self._history: Dict[str, Deque[str]] = {
            k: deque(maxlen=None if keep_all else HISTORY) for k in ROW_KEYS}
        self._state: Dict[str, str] = {}
        self._tooltip: Dict[str, str] = {}
        self.reset()

    # ── Public API ────────────────────────────────────────────────────────────

    def reset(self) -> None:
        for key in ROW_KEYS:
            self._history[key].clear()
            self._state[key] = UNTESTED
            self._tooltip[key] = ""
            self._value[key].setText("—")
        self._last_drop.setText("")
        self._setup.setText("")
        self._setup.hide()
        self._load.setText("")
        self._load.hide()
        self._render()

    def update_round(self, update: "lw.WatchUpdate") -> None:
        r = update.round
        for key, _label, attr in _ROWS:
            state = self._row_state_for(key, attr, r, update.untestable)
            self._state[key] = state
            self._history[key].append(state)
            self._value[key].setText(self._value_for(key, attr, r, state, update))
            self._tooltip[key] = self._tooltip_for(key, attr, r, update)
        ep = update.last_drop
        if ep is not None:
            when = datetime.fromtimestamp(ep.start_ts).strftime("%H:%M:%S")
            self._last_drop.setText(
                f"Last drop {when} — {_LAST_DROP_TEXT.get(ep.layer, 'connection failed')}")
        if update.setup is not None:
            self._show_setup(update.setup)
        if update.load_active:
            self._load.setText("Load test running — downloading to see whether connections "
                               "fail when the line is busy")
            self._load.show()
        elif not self._load.isHidden():
            self._load.setText("Load test finished — the results compare the checks during "
                               "the download with the rest")
        self._render()

    def _show_setup(self, t: "ct.SetupTiming") -> None:
        issues = ct.classify(t)
        text = f"Opening {t.host}: {ct.format_timing(t)}"
        if issues:
            text += " — " + "; ".join(_SETUP_ISSUE_TEXT[i] for i in issues)
        colour = "AMBER" if issues else "TEXT_SECONDARY"
        self._setup.setStyleSheet(
            f"font-size:11px; color:{getattr(_s, colour)}; background:transparent; border:none;")
        self._setup.setText(text)
        self._setup.show()

    def strip_cells(self, key: str) -> List[str]:
        """The states drawn in one row's strip, oldest first: one per round, or —
        once a keep_all ladder holds more than HISTORY rounds — HISTORY marks, each
        the worst state of the consecutive rounds it covers."""
        states = list(self._history[key])
        n = len(states)
        if n <= HISTORY:
            return states
        return [max(states[j * n // HISTORY:(j + 1) * n // HISTORY], key=_WORST.__getitem__)
                for j in range(HISTORY)]

    # ── Internals ─────────────────────────────────────────────────────────────

    @staticmethod
    def _row_state_for(key: str, attr: str, r: "lw.ProbeRound", untestable) -> str:
        if attr in untestable:
            return UNTESTED
        value = getattr(r, attr)
        if key == "dns" and value is None:
            value = r.dns_direct
        if value is None:
            return UNTESTED
        if not value:
            return FAIL
        if key == "tcp" and any(ms < 0 or ms >= lw.SYN_RETRY_MS for ms in r.tcp_ms.values()):
            return SLOW   # connected, but at least one connect lost its first packet
        return OK

    @staticmethod
    def _value_for(key: str, attr: str, r: "lw.ProbeRound", state: str,
                   update: "lw.WatchUpdate") -> str:
        if key == "tcp":
            pct = update.lost_syn_pct
            if pct is not None:
                return f"lost-SYN {pct:.0f}%"
            return {OK: "OK", SLOW: "slow", FAIL: "failed"}.get(state, "—")
        if state == UNTESTED:
            return "—"
        if state == FAIL:
            return "failed" if key == "web" else "no answer"
        if key == "web":
            return "OK"
        ms = r.ms.get(attr)
        return _fmt_ms(ms) if ms is not None and ms >= 0 else "OK"

    @staticmethod
    def _tooltip_for(key: str, attr: str, r: "lw.ProbeRound", update: "lw.WatchUpdate") -> str:
        ctx = update.context or {}
        if key == "gateway":
            tip = f"Ping to your router ({ctx.get('gateway_ip') or 'gateway'}) every 2 s."
        elif key == "modem":
            if ctx.get("modem_host"):
                tip = (f"TCP connect to the modem's web page ({ctx['modem_host']}, "
                       f"port {ctx.get('modem_port')}). Tells a router problem from a modem/ISP one.")
            else:
                tip = ("Modem not found — add it in the Hardware Hub if it has an unusual address. "
                       "Without it, router and modem problems cannot be told apart.")
        elif key == "internet":
            target = ctx.get("public_ping_target", lw.PUBLIC_PING_TARGET)
            tip = f"Ping to {target}. IP targets test reachability without a DNS lookup."
        elif key == "dns":
            tip = (f"DNS query to your resolver ({ctx.get('dns_server') or 'system'}), "
                   f"compared with {ctx.get('direct_dns_server') or 'a public resolver'}; "
                   f"lookup: {ctx.get('dns_name', lw.DNS_QUERY_NAME)}.")
        elif key == "tcp":
            targets = ", ".join(ctx.get("tcp_targets") or ()) or "3 websites"
            tip = (f"New TCP connection to port 443 on {targets} — a majority must connect within "
                   f"{int(lw.TCP_TIMEOUT_S)} s. Amber: connected only after a retry (first packet lost).")
        else:
            url = ctx.get("web_url", lw.NCSI_URL)
            tip = f"HTTP connectivity probe: {url}. This is not a reading of the OS network status."
        if attr in update.untestable:
            tip += "\n" + _UNTESTABLE_REASON
        return tip

    def _render(self) -> None:
        for key in ROW_KEYS:
            state = self._state[key]
            self._dot[key].setStyleSheet(
                f"font-size:13px; color:{_colour(state)}; background:transparent; border:none;")
            cells = "".join(
                f"<span style='color:{_colour(s)}'>{_GLYPH}</span>" for s in self.strip_cells(key))
            self._strip[key].setText(cells)
            tip = self._tooltip[key]
            for w in (self._dot[key], self._name[key], self._strip[key]):
                w.setToolTip(_s.safe_tooltip(tip) if tip else "")
        legend = "  ".join(
            f"<span style='color:{_colour(s)}'>{_GLYPH}</span> {label}" for s, label in (
                (OK, "OK"), (SLOW, "slow — first packet lost, retried"),
                (FAIL, "failed"), (UNTESTED, "not tested")))
        rounds = len(self._history[ROW_KEYS[0]])
        if rounds > HISTORY:
            per = rounds / HISTORY
            legend += (f"  ·  each mark = {per:.0f} checks" if rounds % HISTORY == 0
                       else f"  ·  each mark ≈ {per:.0f} checks")
        self._legend.setText(legend)
