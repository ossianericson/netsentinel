"""Network Logger — opt-in TCP-connect check and the "ping OK, TCP failing" finding (item 10).

On the reference line ping and DNS stayed fine while new TCP connections
beyond the router lost SYNs (13–76 % in one morning). A ping-only logger calls
that line healthy; the TCP column lets the long-running log catch it.
"""
from __future__ import annotations

import csv

import pytest

from modules import network_logger as nl
from modules.network_log_writer import LogEntry, _compute_summary, analyse_log, load_log_file


def test_tcp_check_majority_and_lost_syns(monkeypatch):
    results = {"192.0.2.1": (True, 25.0, ""), "192.0.2.2": (True, 1040.0, ""),
               "192.0.2.3": (False, -1.0, "timed out")}
    monkeypatch.setattr(nl, "tcp_probe", lambda host, port, timeout: results[host])
    monkeypatch.setattr(nl, "_resolve_targets", lambda _hosts: ["192.0.2.1", "192.0.2.2", "192.0.2.3"])
    ok, ms, lost = nl._tcp_check()
    assert ok is True                    # 2 of 3 connected
    assert ms == pytest.approx(532.5)    # median of the successful connects
    assert lost == 2                     # one retried (≥ ~1 s), one never connected


def test_tcp_check_fails_when_majority_fails(monkeypatch):
    results = {"192.0.2.1": (True, 25.0, ""), "192.0.2.2": (False, -1.0, "x"),
               "192.0.2.3": (False, -1.0, "x")}
    monkeypatch.setattr(nl, "tcp_probe", lambda host, port, timeout: results[host])
    monkeypatch.setattr(nl, "_resolve_targets", lambda _hosts: ["192.0.2.1", "192.0.2.2", "192.0.2.3"])
    assert nl._tcp_check()[0] is False


def test_tcp_column_only_when_enabled(tmp_path):
    assert "tcp_ok" not in nl.NetworkLogger(log_path=tmp_path / "a.csv")._build_headers()
    hdr = nl.NetworkLogger(log_path=tmp_path / "b.csv", enable_tcp=True)._build_headers()
    assert hdr[-3:] == ["tcp_ok", "tcp_ms", "tcp_lost"]


def test_logger_cycle_writes_tcp_columns_on_the_first_host(monkeypatch, tmp_path):
    monkeypatch.setattr(nl, "_ping_once", lambda host: 12.0)
    monkeypatch.setattr(nl, "_dns_latency_system", lambda d="google.com": 5.0)
    monkeypatch.setattr(nl, "_tcp_check", lambda _hosts: (False, -1.0, 3))
    path = tmp_path / "log.csv"
    lg = nl.NetworkLogger(interval_s=60, targets=["8.8.8.8", "1.1.1.1"], log_path=path,
                          enable_tcp=True, rotation_hours=0)
    seen = []

    def on_entry(e):
        seen.append(e)
        if len(seen) == 2:
            lg._stop_event.set()
    lg.start(on_entry=on_entry)
    lg._thread.join(5)
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    assert (rows[0]["tcp_ok"], rows[0]["tcp_lost"]) == ("0", "3")
    assert rows[1]["tcp_ok"] == ""                    # cycle-level: first host only
    assert seen[0].tcp_ok == 0 and seen[1].tcp_ok == -1


def test_load_log_file_reads_tcp_columns(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("timestamp,host,rtt_ms,status,tcp_ok,tcp_ms,tcp_lost\n"
                 "2026-12-02T09:04:00,8.8.8.8,12.0,OK,0,,3\n"
                 "2026-12-02T09:04:00,1.1.1.1,11.0,OK,,,\n", encoding="utf-8")
    s = load_log_file(p)
    assert (s.entries[0].tcp_ok, s.entries[0].tcp_lost) == (0, 3)
    assert s.entries[1].tcp_ok == -1


def _entries(cycles):
    """cycles: list of (ping_ok, tcp_ok, tcp_lost) — one 8.8.8.8 entry per cycle."""
    out = []
    for i, (ping_ok, tcp_ok, lost) in enumerate(cycles):
        out.append(LogEntry(timestamp=f"2026-12-02T09:{i // 60:02d}:{i % 60:02d}", host="8.8.8.8",
                            rtt_ms=12.0 if ping_ok else -1.0, status="OK" if ping_ok else "FAIL",
                            tcp_ok=tcp_ok, tcp_ms=30.0 if tcp_ok else -1.0, tcp_lost=lost))
    return out


def _findings(cycles):
    return analyse_log(_compute_summary(_entries(cycles), "x.csv"))


def test_ping_ok_tcp_failing_is_a_high_finding():
    cycles = [(True, 1, 0)] * 20 + [(True, 0, 3)] * 4
    f = next(x for x in _findings(cycles) if x.category == "TCP")
    assert f.severity == "HIGH"
    assert "Ping OK" in f.title and "4" in f.title
    assert "09:00:20" in f.detail                  # first failing cycle's time


def test_tcp_failing_with_ping_down_is_an_outage_not_this_finding():
    cycles = [(True, 1, 0)] * 20 + [(False, 0, 3)] * 4
    assert not [x for x in _findings(cycles) if x.title.startswith("Ping OK")]


def test_frequent_lost_syns_without_failures_warn():
    cycles = [(True, 1, 1)] * 10 + [(True, 1, 0)] * 10      # 10 lost of 60 connects = 17 %
    f = next(x for x in _findings(cycles) if x.category == "TCP")
    assert f.severity == "WARN" and "17%" in f.title


def test_healthy_tcp_gives_no_tcp_finding():
    cycles = [(True, 1, 0)] * 30
    assert not [x for x in _findings(cycles) if x.category == "TCP"]


def test_logs_without_tcp_columns_are_unaffected():
    entries = [LogEntry(timestamp="2026-12-02T09:00:00", host="8.8.8.8", rtt_ms=12.0, status="OK")]
    assert not [x for x in analyse_log(_compute_summary(entries, "x")) if x.category == "TCP"]


def test_logger_worker_passes_enable_tcp(monkeypatch):
    from workers.scan_worker import LoggerWorker
    w = LoggerWorker(enable_tcp=True)
    assert w.enable_tcp is True
    w.deleteLater()
