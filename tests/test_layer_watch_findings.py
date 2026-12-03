"""modules/layer_watch_findings.py — findings and timeline split out of layer_watch."""
from __future__ import annotations

from modules import layer_watch as lw
from modules.layer_watch import ProbeRound


def _round(ts: float, **overrides) -> ProbeRound:
    base = dict(gateway_ping=True, modem_tcp=True, public_ping=True, dns_system=True,
                dns_direct=True, tcp_internet=True, web_check=True)
    base.update(overrides)
    return ProbeRound(ts=ts, **base)


def _result():
    rounds = [_round(1000.0), _round(1002.0, tcp_internet=False), _round(1004.0)]
    return lw.build_result(rounds, duration_s=6, modem_host="192.168.254.1")


def test_import():
    from modules import layer_watch_findings as f
    assert callable(f.watch_findings) and callable(f.format_timeline)


def test_findings_for_a_tcp_drop():
    from modules import layer_watch_findings as f
    assert [x.category for x in f.watch_findings(_result())] == [lw.CAT_TCP]


def test_layer_watch_never_imports_its_findings_module():
    """CodeQL py/cyclic-import counts function-level imports too: the old
    re-export wrappers in layer_watch (deferred imports of this module, which
    imports layer_watch at module level) were reported as a cycle (RULE-LINT5).
    Callers import from modules.layer_watch_findings directly."""
    import ast
    from pathlib import Path

    src = Path(lw.__file__).read_text(encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
            imported.update(f"{node.module}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert "modules.layer_watch_findings" not in imported
    assert not hasattr(lw, "watch_findings") and not hasattr(lw, "format_timeline")


def test_layer_watch_stays_under_size_limit():
    from pathlib import Path
    n = len(Path(lw.__file__).read_text(encoding="utf-8").splitlines())
    assert n <= 700, f"layer_watch.py has {n} lines — leave headroom under the 780 limit"


# ── Connection setup timing findings (item 2) ────────────────────────────────

def _setup(dns=10.0, tcp=30.0, tls=60.0, ttfb=50.0, failed="", ts=1000.0):
    from modules.connection_timing import SetupTiming
    nl = dns
    co = nl + tcp if tcp is not None else -1.0
    ap = co + tls if (tls is not None and co >= 0) else -1.0
    st = ap + ttfb if (ttfb is not None and ap >= 0) else -1.0
    return SetupTiming(ts=ts, host="www.example.com", namelookup_ms=nl, connect_ms=co,
                       appconnect_ms=ap, starttransfer_ms=st, failed_stage=failed)


def _healthy_watch(setups):
    rounds = [_round(1000.0 + 2 * i) for i in range(30)]
    return lw.build_result(rounds, duration_s=60, modem_host="192.168.254.1",
                           setup_timings=setups)


def _cats(res):
    from modules import layer_watch_findings as f
    return [x.category for x in f.watch_findings(res)]


def test_healthy_setup_timings_give_no_findings():
    assert _cats(_healthy_watch([_setup(ts=1000.0 + i) for i in range(6)])) == []


def test_repeated_slow_dns_gives_dns_setup_finding():
    setups = [_setup(ts=1000.0 + i) for i in range(4)] + [_setup(dns=1600, ts=1010.0),
                                                          _setup(dns=2100, ts=1020.0)]
    assert _cats(_healthy_watch(setups)) == [lw.CAT_SETUP_DNS]


def test_one_slow_sample_among_many_is_not_reported():
    setups = [_setup(ts=1000.0 + i) for i in range(11)] + [_setup(tls=1500, ts=1030.0)]
    assert _cats(_healthy_watch(setups)) == []


def test_lost_syns_without_drops_give_setup_syn_finding_with_counts():
    from modules import layer_watch_findings as f
    setups = [_setup(ts=1000.0 + i) for i in range(4)] + [_setup(tcp=1040, ts=1010.0),
                                                          _setup(tcp=3050, ts=1020.0)]
    found = f.watch_findings(_healthy_watch(setups))
    assert [x.category for x in found] == [lw.CAT_SETUP_SYN]
    detail = found[0].detail
    assert "2 of 6" in detail
    assert "TCP 3.0 s" in detail          # the slowest sample, curl-style


def test_lost_syns_fold_into_existing_tcp_finding():
    from modules import layer_watch_findings as f
    rounds = [_round(1000.0 + 2 * i, tcp_internet=(i % 5 != 0)) for i in range(30)]
    setups = [_setup(tcp=1040, ts=1010.0), _setup(tcp=1100, ts=1020.0), _setup(ts=1030.0)]
    res = lw.build_result(rounds, duration_s=60, modem_host="192.168.254.1", setup_timings=setups)
    found = f.watch_findings(res)
    cats = [x.category for x in found]
    assert lw.CAT_SETUP_SYN not in cats
    tcp = next(x for x in found if x.category == lw.CAT_TCP)
    assert "2 of 3 timed connections" in tcp.detail


def test_tls_and_server_setup_findings():
    setups = [_setup(tls=1500, ts=1000.0), _setup(tls=1800, ts=1010.0),
              _setup(ttfb=2600, ts=1020.0), _setup(ttfb=3000, ts=1030.0), _setup(ts=1040.0)]
    assert _cats(_healthy_watch(setups)) == [lw.CAT_SETUP_TLS, lw.CAT_SETUP_SERVER]


def test_timeline_lists_connection_setup():
    from modules import layer_watch_findings as f
    setups = [_setup(ts=1000.0), _setup(tcp=1040, ts=1010.0)]
    text = f.format_timeline(_healthy_watch(setups))
    assert "Connection setup: 2 timed" in text
    assert "DNS 10 ms → TCP 1.0 s → TLS 60 ms → first byte 50 ms" in text
