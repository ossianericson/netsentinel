"""Tests for modules/report_isp.py — see also test_sprint20_splits.py."""


def test_import():
    from modules import report_isp as m
    assert hasattr(m, "generate_isp_report")
    assert hasattr(m, "save_isp_report")
    assert hasattr(m, "_ISP_CSS")


def test_generate_isp_report_returns_html():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report()
    assert "<!DOCTYPE html>" in html
    assert "ISP Accountability Report" in html
    assert "NetSentinel" in html


def test_generate_isp_report_no_data_grade():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report()
    assert "N/A" in html or "grade-F" in html


def test_isp_css_non_empty():
    from modules.report_isp import _ISP_CSS
    assert len(_ISP_CSS) > 100
    assert "isp-header" in _ISP_CSS


# ── generate_isp_complaint_text ───────────────────────────────────────────────

def test_complaint_text_import():
    from modules.report_isp import generate_isp_complaint_text
    assert callable(generate_isp_complaint_text)


def test_complaint_text_no_data():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text()
    assert "ISP" in text or "broadband" in text
    assert "NetSentinel" in text


def test_complaint_text_isp_name():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(isp_name="Acme Broadband")
    assert "Acme Broadband" in text


def test_complaint_text_account_ref():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(account_ref="REF-9999")
    assert "REF-9999" in text


def test_complaint_text_legal_block():
    from modules.report_isp import generate_isp_complaint_text
    text_no_legal = generate_isp_complaint_text(include_legal=False)
    text_legal    = generate_isp_complaint_text(include_legal=True)
    assert "Consumer Rights Act" in text_legal
    assert "Consumer Rights Act" not in text_no_legal


def test_complaint_text_with_measurements():
    from modules.network_log_writer import OutageSummary
    from modules.report_isp import generate_isp_complaint_text

    class _FakeLog:
        uptime_pct   = 97.5
        avg_rtt_ms   = 42.0
        avg_jitter_ms = 8.3
        outages      = [OutageSummary("1.1.1.1", "2026-12-05T10:00:00", "2026-12-05T10:01:00", 120.0, 0.0, 2),
                        OutageSummary("1.1.1.1", "2026-12-05T12:00:00", "2026-12-05T12:01:00", 120.0, 0.0, 2)]

    from modules.speed_drop_detector import DownloadEvidence
    ev = DownloadEvidence(mbps=78.4, ts=1_796_461_760.0, server_name="Telenor AB",
                          server_city="Stockholm")

    text = generate_isp_complaint_text(log_summary=_FakeLog(), download_evidence=ev)
    assert "97.5%" in text
    assert "42.0 ms" in text
    assert "78.4 Mbps" in text
    assert "2 recorded outage" in text



# ── 3a: download evidence is a Speed Test, never the Health Check's 2 MB probe ─

class _ProbeOnlyDiag:
    download_mbps = 61.3      # 2 MB single-stream probe on a ~490 Mbps line


def _ev():
    from modules.speed_drop_detector import DownloadEvidence
    return DownloadEvidence(mbps=214.6, ts=1_796_461_760.0, server_name="SUNET",
                            server_city="Stockholm")


def _medians():
    from modules.speed_drop_detector import ServerMedian
    return [ServerMedian("Telenor AB", 583.0, 16), ServerMedian("SUNET", 214.6, 1)]


def test_complaint_never_quotes_the_health_check_probe():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(diag_result=_ProbeOnlyDiag())
    assert "61.3" not in text
    assert "download speed not measured" in text


def test_complaint_quotes_the_speed_test_and_per_server_medians():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(diag_result=_ProbeOnlyDiag(),
                                       download_evidence=_ev(), speed_medians=_medians())
    assert "61.3" not in text
    assert "214.6 Mbps download speed (Speed Test, SUNET, Stockholm," in text
    assert "Telenor AB: 583 Mbps median of 16 tests" in text
    assert "SUNET: 215 Mbps (1 test)" in text


def test_html_report_quotes_the_speed_test_not_the_probe():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report(diag_result=_ProbeOnlyDiag(),
                               download_evidence=_ev(), speed_medians=_medians())
    assert "61.3" not in html
    assert "214.6 Mbps" in html and "SUNET, Stockholm" in html
    assert "Telenor AB: 583 Mbps median of 16 tests" in html


def test_html_report_without_a_speed_test_says_not_measured():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report(diag_result=_ProbeOnlyDiag())
    assert "61.3" not in html
    assert "Not measured (no Speed Test in the last 7 days)" in html


# ── 3c: the report quotes the plan speed ─────────────────────────────────────

def test_complaint_quotes_the_plan_and_the_share_of_it_measured():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(download_evidence=_ev(), plan_mbps=500.0)
    assert "My plan promises 500 Mbps download." in text
    assert "214.6 Mbps download speed (Speed Test, SUNET, Stockholm," in text
    assert "— 43 % of the 500 Mbps plan" in text


def test_complaint_quotes_the_plan_even_without_a_speed_test():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(plan_mbps=500.0)
    assert "My plan promises 500 Mbps download." in text
    assert "download speed not measured" in text


def test_complaint_without_a_plan_says_nothing_about_one():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(download_evidence=_ev())
    assert "plan" not in text.lower()


def test_html_report_quotes_the_plan():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report(download_evidence=_ev(), plan_mbps=500.0)
    assert "<tr><td>Plan speed</td><td>500 Mbps</td></tr>" in html
    assert "214.6 Mbps — Speed Test, SUNET, Stockholm" in html
    assert "— 43 % of the 500 Mbps plan" in html


def test_html_report_without_a_plan_has_no_plan_row():
    from modules.report_isp import generate_isp_report
    assert "Plan speed" not in generate_isp_report(download_evidence=_ev())


# ── Blocked test addresses (R5 item 4, R2 deviation d) ───────────────────────
# A host this network blocks is not an ISP outage; a complaint that says so is wrong.

def _summary_with_a_blocked_host():
    """8.8.8.8 never answers while 1.1.1.1 and the HTTP check do: blocked, not down."""
    from modules.network_log_writer import LogEntry, _compute_summary
    entries = []
    for _ in range(4):
        entries += [
            LogEntry(timestamp="2026-12-13T10:00:00", host="8.8.8.8", rtt_ms=-1.0,
                     status="FAIL", dns_ms=15.0, http_status=204, tcp_ok=1),
            LogEntry(timestamp="2026-12-13T10:00:00", host="1.1.1.1", rtt_ms=12.0,
                     status="OK"),
        ]
    return _compute_summary(entries, "test.csv")


def test_complaint_text_leaves_out_a_blocked_host():
    from modules.report_isp import generate_isp_complaint_text
    text = generate_isp_complaint_text(log_summary=_summary_with_a_blocked_host())
    assert "100.0% uptime" in text
    assert "no outages recorded" in text


def test_report_leaves_out_a_blocked_host():
    from modules.report_isp import generate_isp_report
    html = generate_isp_report(log_summary=_summary_with_a_blocked_host())
    assert "<tr><td>Uptime</td><td>100.0%" in html
    assert "No outages recorded" in html


def test_report_counts_every_host_with_the_hint_off():
    from modules.report_isp import generate_isp_complaint_text, generate_isp_report
    summary = _summary_with_a_blocked_host()
    assert "50.0% uptime" in generate_isp_complaint_text(log_summary=summary,
                                                         reachability_hint=False)
    assert "<tr><td>Uptime</td><td>50.0%" in generate_isp_report(log_summary=summary,
                                                                 reachability_hint=False)
