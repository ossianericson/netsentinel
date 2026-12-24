"""Golden cases for the Reports pages (trust work, phase A5): known input, known answer.

ISP report, complaint and forum post, Network Health Report, Network Doc, Speed Test and the
shareable card. Each case reproduces a wrong answer v2.8.0 gave.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules import report_isp
from modules.diagnostic_card import build_card_data, build_card_data_from_diagnosis
from modules.metric_store import MetricStore
from modules.net_doc_generator import _inventory_section, _ports_section
from modules.network_log_writer import LogEntry, _compute_summary
from modules.report_scheduler import (
    ReportConfig, ReportScheduler, generate_status_report, generate_status_summary,
)
from modules.rogue_device import DeviceInfo
from modules.traceroute_parse import hop_loss_rows
from modules.version import APP_VERSION

HOSTS = ("1.1.1.1", "8.8.8.8", "9.9.9.9")


@pytest.fixture
def store(tmp_path):
    return MetricStore(db_path=tmp_path / "t.db")


# ── ISP report: outages ───────────────────────────────────────────────────────

def _log(down: dict, minutes: int = 60, hosts=HOSTS):
    """One check a minute; ``down`` is {host: minutes in which it did not answer}."""
    entries = []
    for m in range(minutes):
        for h in hosts:
            fail = m in down.get(h, ())
            entries.append(LogEntry(f"2026-12-05T10:{m:02d}:00", h, -1.0 if fail else 12.0,
                                    "FAIL" if fail else "OK"))
    return _compute_summary(entries, "x.csv")


def test_one_interruption_is_one_outage_in_the_complaint():
    """All three test addresses down for 5 minutes read as "3 recorded outage(s)"."""
    log = _log(dict.fromkeys(HOSTS, range(10, 15)))
    text = report_isp.generate_isp_complaint_text(log_summary=log)
    assert "• 1 recorded outage(s), 5 min in total" in text
    assert "(monitored 2026-12-05 10:00 to 2026-12-05 10:59)" in text
    page = report_isp.generate_isp_report(log_summary=log)
    assert page.count("The whole connection: no internet address answered") == 1


def test_one_silent_test_address_is_not_a_connection_outage():
    log = _log({"8.8.8.8": range(10, 15)})
    text = report_isp.generate_isp_complaint_text(log_summary=log)
    assert "no outages recorded; 1 time(s) only some test addresses stopped answering" in text
    assert "Only 8.8.8.8; other addresses answered" in report_isp.generate_isp_report(log_summary=log)


def test_an_outage_that_takes_the_router_down_too_is_not_blamed_on_the_isp():
    hosts = ("192.168.1.1", "1.1.1.1")
    log = _log(dict.fromkeys(hosts, range(10, 15)), hosts=hosts)
    assert "no outages recorded" in report_isp.generate_isp_complaint_text(log_summary=log)
    assert "The home network:" in report_isp.generate_isp_report(log_summary=log)


def test_nothing_monitored_is_not_no_outages():
    assert "outages not measured" in report_isp.generate_isp_complaint_text()
    from modules.forum_export import build_isp_forum_markdown
    assert "| Outages | not measured |" in build_isp_forum_markdown()


def test_uptime_is_not_rounded_up_and_zero_is_a_measurement():
    log = SimpleNamespace(uptime_pct=99.97, outages=[], entries=[], avg_rtt_ms=12.0, avg_jitter_ms=1.0)
    assert "<td>Uptime</td><td>99.9%" in report_isp.generate_isp_report(log_summary=log)
    log.uptime_pct = 0.0
    assert "<td>Uptime</td><td>0.0%" in report_isp.generate_isp_report(log_summary=log)


def test_no_grade_is_not_a_score_of_zero():
    """"health score: 0/100, grade N/A" went into the mail to the ISP."""
    bm = SimpleNamespace(overall_grade="N/A", overall_score=0.0, overall_color="#888",
                         overall_verdict="Too few checks", dimensions=[])
    assert "0/100" not in report_isp.generate_isp_complaint_text(benchmark_result=bm)
    assert "0/100" not in report_isp.generate_isp_report(benchmark_result=bm)


# ── ISP report: where the loss starts ─────────────────────────────────────────

def _hops(*hops, sent=20):
    """hops: (ip, lost of 20)."""
    return hop_loss_rows({i: {"ip": ip, "sent": sent, "lost": lost, "total": 10.0 * (sent - lost),
                              "last": 10.0 if lost < sent else -1.0}
                          for i, (ip, lost) in enumerate(hops, 1)})


def _path(hops):
    page = report_isp.generate_isp_report(mtr_result=hops)
    return page[page.index("Network Path"):page.index("How to Use")]


def test_a_hop_that_never_answers_has_no_time_and_is_no_fault():
    path = _path(_hops(("192.168.1.1", 0), ("*", 20), ("8.8.8.8", 0)))
    assert "-1.0 ms" not in path
    assert "No packet loss reaches the last hop" in path
    assert "loss-high" not in path


def test_loss_from_the_router_on_is_local():
    assert "starts at hop 1, the home router" in _path(
        _hops(("192.168.1.1", 6), ("81.1.1.1", 5), ("8.8.8.8", 6)))


def test_loss_from_beyond_the_router_is_named_there():
    path = _path(_hops(("192.168.1.1", 0), ("81.1.1.1", 0), ("62.1.1.1", 5), ("8.8.8.8", 6)))
    assert "starts at hop 3, beyond the home router" in path


def test_a_silent_hop_is_not_where_the_loss_starts():
    path = _path(_hops(("192.168.1.1", 0), ("*", 20), ("62.1.1.1", 5), ("8.8.8.8", 6)))
    assert "starts at hop 3, beyond the home router" in path
    assert "<td class=''>100.0% of 20</td>" in path


def test_a_private_second_hop_may_be_a_second_router_at_home():
    assert "a second device on the home network or equipment at the ISP" in _path(
        _hops(("192.168.1.1", 0), ("192.168.0.1", 5), ("8.8.8.8", 6)))


def test_a_destination_that_never_answers_proves_nothing():
    path = _path(_hops(("192.168.1.1", 0), ("81.1.1.1", 0), ("8.8.8.8", 20)))
    assert "does not show where a fault is" in path


def test_a_single_trace_says_it_did_not_measure_loss():
    diag = SimpleNamespace(trace_hops=[SimpleNamespace(hop=1, ip="192.168.1.1", rtt_ms=1.0)])
    page = report_isp.generate_isp_report(diag_result=diag)
    assert "this shows the route, not packet loss" in page
    assert "hop 2+" not in page


# ── Shareable card ────────────────────────────────────────────────────────────

def _bench(*verdicts, grade="B", score=78.0):
    dims = [SimpleNamespace(score=i * 10.0, verdict=v) for i, v in enumerate(verdicts)]
    return SimpleNamespace(overall_grade=grade, overall_score=score, dimensions=dims)


def test_the_card_names_the_provider_and_never_the_public_ip():
    """The resolver list was read under the wrong name, so every shared card showed the
    public IP address instead of the provider."""
    leak = SimpleNamespace(resolvers_seen=[SimpleNamespace(org="Cloudflare, Inc."),
                                           SimpleNamespace(org="Telia Company AB")])
    diag = SimpleNamespace(dns_leak=leak, public_ip="203.0.113.7")
    assert build_card_data(_bench("Slow DNS"), diag).isp == "Telia Company AB"
    diag.dns_leak = None
    card = build_card_data(_bench("Slow DNS"), diag)
    assert "203.0.113.7" not in str(card.to_dict())


def test_the_card_does_not_say_no_issues_when_nothing_was_graded():
    card = build_card_data(None, None)
    assert card.findings == ["Not graded yet: run Network Grade"]
    assert "0/100" not in card.score_line


def test_the_card_does_not_add_no_issues_after_an_issue():
    result = SimpleNamespace(findings=[SimpleNamespace(headline="External ISP issue")])
    assert build_card_data_from_diagnosis(result).findings == ["External ISP issue"]


# ── Network Health Report ─────────────────────────────────────────────────────

def test_the_report_states_the_version_that_made_it(store):
    page = generate_status_report(store)
    assert f"NetSentinel v{APP_VERSION} " in page and "v1.2.0" not in page


def test_a_daily_report_is_not_written_at_every_start(store, tmp_path):
    config = ReportConfig(output_dir=tmp_path / "r", interval_hours=24.0)
    (path,) = ReportScheduler(store, config).run_if_due()
    assert ReportScheduler(store, config).run_if_due() == []          # the app restarted
    old = time.time() - 25 * 3600
    os.utime(path, (old, old))
    assert ReportScheduler(store, config).is_due()


def test_generate_now_works_with_the_schedule_off(store, tmp_path):
    """The button stayed on "Generating…" for good: nothing was written and nothing said so."""
    sched = ReportScheduler(store, ReportConfig(output_dir=tmp_path / "r", enabled=False))
    assert sched.run_if_due() == []
    assert len(sched.generate_now(force=True)) == 1


def test_the_summary_is_text_not_a_web_page(store):
    store.record_grade("B", 78.0, "Good")
    text = generate_status_summary(store)
    assert "<" not in text
    assert "Network grade: B (78/100)" in text
    assert "Uptime, last 24 hours: not monitored" in text


def test_grade_history_leaves_out_not_graded(store):
    store.record_grade("B", 78.0, "Good")
    store.record_grade("N/A", 0.0, "Too few checks")
    assert [r["score"] for r in store.query_grade_history()] == [78.0]


def test_the_pdf_holds_the_report_and_leaves_no_copy_in_temp(store, tmp_path, monkeypatch):
    """The PDF was made without any data: every section said "Module not run"."""
    pytest.importorskip("PyQt6")
    from modules import report_pdf
    from ui.pages.reports_page import ReportsPage
    printed: list = []

    def fake_browser(cmd, **_k):
        from urllib.parse import urlparse
        from urllib.request import url2pathname      # "/C:/Users/…" is not a path on Windows
        source = Path(url2pathname(urlparse(cmd[-1]).path))
        printed.append((source, source.read_text(encoding="utf-8")))
        out = next(a for a in cmd if a.startswith("--print-to-pdf=")).split("=", 1)[1]
        Path(out).write_bytes(b"%PDF")
        return SimpleNamespace(returncode=0)

    monkeypatch.setitem(__import__("sys").modules, "weasyprint", None)
    monkeypatch.setattr(report_pdf.sys, "platform", "linux")
    monkeypatch.setattr(report_pdf.subprocess, "run", fake_browser)
    monkeypatch.setattr("ui.pages.reports_page.QFileDialog.getSaveFileName",
                        staticmethod(lambda *a, **k: (str(tmp_path / "r.pdf"), "")))
    monkeypatch.setattr("ui.widgets.toast.ToastManager.show", staticmethod(lambda *a, **k: None))
    # A real error dialog waits for a click, so a failure here stopped the whole suite.
    failures: list = []
    monkeypatch.setattr("ui.pages.reports_page.show_error_dialog",
                        lambda _page, exc, *_a, **_k: failures.append(exc))
    page = ReportsPage(store)
    try:
        from tests._wait import until
        page._export_pdf()
        until(page._btn_pdf.isEnabled)      # a worker makes it
        assert not failures
    finally:
        page.deleteLater()
    (source, content), = printed
    assert "Device Uptime" in content and "Module not run" not in content
    assert not source.exists()


# ── Network Doc ───────────────────────────────────────────────────────────────

def test_network_doc_shows_the_system_and_kind_of_device():
    """Both columns read fields a scanned device does not have, so they were always "—"."""
    out = _inventory_section([
        DeviceInfo(ip="192.168.1.10", mac="a", os_family="Windows", device_type="Laptop"),
        DeviceInfo(ip="192.168.1.9", mac="b", device_type="Router", is_gateway=True)])
    assert "<td>Windows</td><td>Laptop</td>" in out and "<td>Gateway</td>" in out
    assert "Last Seen" not in out                                    # unknown for every device
    assert out.index("192.168.1.9<") < out.index("192.168.1.10<")    # by number, not text


def test_network_doc_orders_port_hosts_by_number():
    port = [{"port": 80}]
    out = _ports_section({"192.168.1.10": port, "192.168.1.9": port})
    assert out.index("192.168.1.9<") < out.index("192.168.1.10<")


# ── Speed Test ────────────────────────────────────────────────────────────────

def test_every_speed_server_gets_a_latency(monkeypatch):
    """speedtest-cli writes a latency on the winner only; all others showed "—"."""
    speedtest = pytest.importorskip("speedtest")
    from modules import speed_tester, speed_tester_servers
    servers = [{"id": n, "sponsor": f"S{n}", "name": "X", "country": "SE", "host": f"s{n}:8080"}
               for n in (1, 2, 3)]

    class Client:
        def __init__(self, **_k): pass
        def get_servers(self): pass
        def get_closest_servers(self, limit): return servers
        def get_best_server(self, closest):
            closest[1]["latency"] = 5.0
            return closest[1]

    monkeypatch.setattr(speedtest, "Speedtest", Client)
    monkeypatch.setattr(speed_tester_servers, "tcp_probe",
                        lambda host, *_a, **_k: (True, {"s1": 30.0, "s2": 5.0, "s3": 12.0}[host], ""))
    found = speed_tester._fetch_servers_cascade(10, lambda _m: None)
    assert [(s.id, s.latency_ms) for s in found] == [("2", 5.0), ("3", 12.0), ("1", 30.0)]


def _tests_at(hours, server="A"):
    import datetime as dt
    return [SimpleNamespace(ts=dt.datetime(2026, 12, d, h).timestamp(), download_mbps=mbps,
                            server_name=server) for d, h, mbps in hours]


def test_one_test_per_hour_is_no_daily_pattern():
    pytest.importorskip("PyQt6")
    from ui.pages.speed_test_page import _time_of_day_insight
    assert _time_of_day_insight(_tests_at([(d, 8 + d, 300 + 40 * d) for d in range(1, 7)])) is None
    steady = [(d, h, 300 + h) for d in range(1, 4) for h in (8, 14, 20)]
    assert _time_of_day_insight(_tests_at(steady)) is None              # 4 % apart
    evening = [(d, h, 300 if h < 20 else 120) for d in range(1, 4) for h in (8, 14, 20)]
    assert "slowest around 8pm" in _time_of_day_insight(_tests_at(evening))
