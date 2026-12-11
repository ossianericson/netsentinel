"""Tests for ui/widgets/connection_ladder.py — the live layer view shown during
What's Wrong? → "My connection keeps dropping" (RULE-T7 behavioural test)."""
from __future__ import annotations

import pytest

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)

from modules import layer_watch as lw


def _round(ts, **kw):
    fields = dict(gateway_ping=True, modem_tcp=True, public_ping=True, dns_system=True,
                  dns_direct=True, tcp_internet=True, web_check=True)
    fields.update(kw)
    return lw.ProbeRound(ts=ts, **fields)


def _update(r, layer=lw.LAYER_HEALTHY, untestable=frozenset(), drops=0, last_drop=None,
            lost_syn_pct=None, context=None):
    return lw.WatchUpdate(round=r, layer=layer, untestable=untestable, elapsed_s=r.ts,
                          total_s=120, drops=drops, lost_syn_pct=lost_syn_pct,
                          last_drop=last_drop, context=context or {})


@pytest.fixture
def ladder(qt_app):
    from ui.widgets.connection_ladder import ConnectionLadder
    w = ConnectionLadder()
    yield w
    try:
        w.deleteLater()
    except RuntimeError:
        pass  # already destroyed — safe to skip
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()


def test_six_layer_rows_start_empty(ladder):
    from ui.widgets.connection_ladder import ROW_KEYS
    assert len(ROW_KEYS) == 6
    for key in ROW_KEYS:
        assert ladder._state[key] == "untested"
        assert len(ladder._history[key]) == 0


def test_healthy_round_turns_every_row_green(ladder):
    from ui.widgets.connection_ladder import ROW_KEYS
    r = _round(0)
    r.ms = {"gateway_ping": 3.0, "public_ping": 12.0}
    ladder.update_round(_update(r))
    for key in ROW_KEYS:
        assert ladder._state[key] == "ok", key
    assert ladder._value["gateway"].text() == "3.0 ms"
    assert "12 ms" in ladder._value["internet"].text()


def test_tcp_failure_shows_red_and_last_drop_line(ladder):
    r = _round(1_000.0, tcp_internet=False)
    ep = lw.Episode(layer=lw.LAYER_TCP, start_ts=1_000.0, end_ts=1_000.0, rounds=1)
    ladder.update_round(_update(r, layer=lw.LAYER_TCP, drops=1, last_drop=ep))
    assert ladder._state["tcp"] == "fail"
    assert ladder._state["internet"] == "ok"
    text = ladder._last_drop.text()
    assert "Last drop" in text
    assert "router" in text   # plain-English: websites failed while router/ping were fine


def test_connect_that_needed_a_retry_is_amber(ladder):
    r = _round(0)
    r.tcp_ms = {"a": 1031.0, "b": 20.0, "c": 25.0}
    ladder.update_round(_update(r, lost_syn_pct=33.3))
    assert ladder._state["tcp"] == "slow"
    assert "lost-SYN 33%" in ladder._value["tcp"].text()


def test_untested_and_untestable_rows_are_grey_with_reason(ladder):
    r = _round(0, modem_tcp=None, gateway_ping=False)
    ladder.update_round(_update(r, untestable=frozenset({"gateway_ping"})))
    assert ladder._state["modem"] == "untested"
    assert "not found" in ladder._tooltip["modem"].lower()
    assert ladder._state["gateway"] == "untested"
    assert "never answered" in ladder._tooltip["gateway"].lower()


def test_strip_keeps_last_30_rounds(ladder):
    from ui.widgets.connection_ladder import HISTORY
    for i in range(HISTORY + 5):
        ladder.update_round(_update(_round(i * 2, public_ping=(i != HISTORY + 4))))
    states = ladder._history["internet"]
    assert len(states) == HISTORY
    assert states[-1] == "fail" and states[-2] == "ok"


def test_reset_clears_everything(ladder):
    ladder.update_round(_update(_round(0, tcp_internet=False), layer=lw.LAYER_TCP, drops=1,
                                last_drop=lw.Episode(lw.LAYER_TCP, 0.0, 0.0, 1)))
    ladder.reset()
    assert len(ladder._history["tcp"]) == 0
    assert ladder._state["tcp"] == "untested"
    assert ladder._last_drop.text() == ""


def test_context_names_the_probe_targets_in_tooltips(ladder):
    ctx = {"gateway_ip": "10.0.0.1", "modem_host": "10.8.0.1", "modem_port": 80,
           "tcp_targets": ("www.speedtest.net", "www.cloudflare.com")}
    ladder.update_round(_update(_round(0), context=ctx))
    # Exact equality, not a substring test (tests.md; CodeQL
    # py/incomplete-url-substring-sanitization).
    assert ladder._tooltip["tcp"].split(" — ")[0] == (
        "New TCP connection to port 443 on www.speedtest.net, www.cloudflare.com")
    assert "port 80" in ladder._tooltip["modem"]


def test_sub_10ms_times_keep_a_decimal(ladder):
    """perf_counter timing is sub-millisecond; "0 ms" for a 0.4 ms DNS answer
    reads as broken. Below 10 ms one decimal is shown; above, whole ms."""
    r = _round(0)
    r.ms = {"gateway_ping": 23.4, "dns_system": 0.4, "public_ping": 4.25}
    ladder.update_round(_update(r))
    assert ladder._value["gateway"].text() == "23 ms"
    assert ladder._value["dns"].text() == "0.4 ms"
    assert ladder._value["internet"].text() == "4.2 ms"


def test_setup_sample_shows_curl_style_steps(ladder):
    from modules.connection_timing import SetupTiming
    assert ladder._setup.isHidden()
    u = _update(_round(0))
    u.setup = SetupTiming(ts=0.0, host="www.example.com", namelookup_ms=12, connect_ms=47,
                          appconnect_ms=127, starttransfer_ms=267)
    ladder.update_round(u)
    assert not ladder._setup.isHidden()
    assert ladder._setup.text() == ("Opening www.example.com: DNS 12 ms → TCP 35 ms → "
                                    "TLS 80 ms → first byte 140 ms")


def test_setup_sample_with_lost_syn_says_so(ladder):
    from modules.connection_timing import SetupTiming
    u = _update(_round(0))
    u.setup = SetupTiming(ts=0.0, host="www.example.com", namelookup_ms=12, connect_ms=1062,
                          appconnect_ms=1142, starttransfer_ms=1282)
    ladder.update_round(u)
    assert "TCP 1.1 s" in ladder._setup.text()
    assert "first packet lost" in ladder._setup.text()
    ladder.reset()
    assert ladder._setup.isHidden()


def _fill(ladder, n, fail_at):
    for i in range(n):
        ladder.update_round(_update(_round(i * 2, tcp_internet=(i != fail_at))))


def test_result_ladder_folds_a_long_watch_into_the_strip(qt_app):
    """keep_all (the result card): every round is kept and folded into HISTORY marks,
    each the worst state it covers, so an early drop is never scrolled away."""
    from ui.widgets.connection_ladder import ConnectionLadder, HISTORY
    full, live = ConnectionLadder(keep_all=True), ConnectionLadder()
    try:
        _fill(full, 2 * HISTORY, fail_at=3)
        _fill(live, 2 * HISTORY, fail_at=3)
        assert "fail" not in live.strip_cells("tcp")      # live view scrolled past it
        cells = full.strip_cells("tcp")
        assert len(cells) == HISTORY
        assert cells.count("fail") == 1 and cells[1] == "fail"
        assert "each mark = 2 checks" in full._legend.text()
    finally:
        full.deleteLater()
        live.deleteLater()


def test_result_ladder_short_watch_is_one_mark_per_check(qt_app):
    from ui.widgets.connection_ladder import ConnectionLadder
    full = ConnectionLadder(keep_all=True)
    try:
        _fill(full, 12, fail_at=5)
        cells = full.strip_cells("tcp")
        assert len(cells) == 12 and cells[5] == "fail"
        assert "each mark" not in full._legend.text()
    finally:
        full.deleteLater()
