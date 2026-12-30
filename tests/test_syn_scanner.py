"""Tests for modules/syn_scanner.py — SYN stealth port scanner."""
from unittest.mock import patch

import pytest

from modules.syn_scanner import SYNPortResult, SYNScanResult, syn_scan, udp_scan
from nethelper.adapter import CaptureError
from tests._frames import SYN_ACK, network_says


def test_import():
    from modules import syn_scanner as m
    assert hasattr(m, "SYNPortResult")
    assert hasattr(m, "SYNScanResult")
    assert hasattr(m, "syn_scan")
    assert hasattr(m, "udp_scan")


def test_syn_port_result_fields():
    r = SYNPortResult(port=443, state="open", proto="TCP", service="HTTPS")
    assert r.port == 443
    assert r.state == "open"
    assert r.service == "HTTPS"
    assert r.proto == "TCP"
    assert r.banner == ""
    assert r.service_version == ""


def test_syn_port_result_states():
    for state in ("open", "closed", "filtered"):
        r = SYNPortResult(port=80, state=state, proto="TCP", service="")
        assert r.state == state


def test_syn_scan_result_fields():
    r = SYNScanResult(host="192.168.1.1")
    assert r.host == "192.168.1.1"
    assert r.open_ports == []
    assert r.error == ""


@pytest.mark.parametrize("scan, port", [(syn_scan, 80), (udp_scan, 53)])
@pytest.mark.parametrize("wrong, says", [
    (CaptureError("no_permission", "Operation not permitted"), "needs administrator rights"),
    (CaptureError("no_driver", "wpcap.dll"), "Npcap"),
    (CaptureError("network", "[Errno 101] Network is unreachable"), "no way from this PC"),
    (ValueError("host: the IPv4 address of a device"), "not the address of one device"),
])
def test_a_scan_that_cannot_be_sent_says_what_to_do(scan, port, wrong, says):
    """In plain words, never the exception's own (RULE-A2), and never as a clean result (RULE-SURF1).
    On Windows and macOS; the words for Linux are in test_words_on_linux.py."""
    with patch("modules.syn_scanner.ask", network_says({}, wrong=wrong)), \
         patch("modules.syn_scanner.platform.system", return_value="Windows"):
        result = scan("192.168.1.1", ports=[port], timeout=0.1)
    assert isinstance(result, SYNScanResult)
    assert says in result.error and str(wrong) not in result.error
    assert result.open_ports == [] and result.plain_verdict == ""


def test_syn_scan_counts_unanswered_ports_as_filtered():
    """Regression: line ~280 used to iterate a stale empty placeholder (`_`)
    instead of the real `unanswered` list returned by sr(), so every
    genuinely-filtered (no-response) port silently vanished from open_ports,
    filtered, AND closed — not even miscounted, just dropped."""
    with patch("modules.syn_scanner.ask", network_says({})), \
         patch("modules.syn_scanner._grab_banners"):
        result = syn_scan("127.0.0.1", ports=[80, 443], timeout=0.1)

    assert result.error == ""
    assert result.open_ports == []
    assert result.closed == 0
    assert result.filtered == 2


def test_syn_scan_all_filtered_is_not_testable():
    """A firewall silently dropping every probe must not read as a clean
    'no open ports' verdict — it must be flagged not_testable with a reason."""
    with patch("modules.syn_scanner.ask", network_says({})), \
         patch("modules.syn_scanner._grab_banners"):
        result = syn_scan("127.0.0.1", ports=[80, 443], timeout=0.1)

    assert result.not_testable is True
    assert "127.0.0.1" in result.not_testable_reason or "filtered" in result.not_testable_reason.lower()
    assert "not_testable" not in result.plain_verdict  # sanity: verdict is prose, not the field name


def test_syn_scan_some_open_is_still_testable():
    """A scan that finds at least one open port is a confirmed result, not not_testable."""
    with patch("modules.syn_scanner.ask", network_says({80: SYN_ACK})), \
         patch("modules.syn_scanner._grab_banners"):
        result = syn_scan("127.0.0.1", ports=[80, 443], timeout=0.1)

    assert len(result.open_ports) == 1
    assert result.not_testable is False


def test_udp_scan_all_silent_is_not_testable():
    """Sprint 5b (F): a firewall silently dropping every UDP probe AND every
    ICMP unreachable response must not read as ordinary UDP ambiguity — zero
    ICMP-closed and zero explicit-open across the whole scan means no signal
    got through in either direction, distinct from a normal mixed
    open|filtered/closed picture (which stays non-error, per Sprint 5a)."""
    with patch("modules.syn_scanner.ask", network_says({})):
        result = udp_scan("127.0.0.1", ports=[53, 123], timeout=0.1)

    assert result.not_testable is True
    assert "127.0.0.1" in result.not_testable_reason
    assert all(p.state == "open|filtered" for p in result.open_ports)
    assert "not_testable" not in result.plain_verdict  # sanity: verdict is prose


def test_udp_scan_with_icmp_closed_is_still_testable():
    """At least one ICMP port-unreachable proves packets are getting through
    in both directions — ordinary open|filtered ambiguity on OTHER ports is
    expected and must not be flagged not_testable."""
    with patch("modules.syn_scanner.ask", network_says({53: (3, 3)})):
        result = udp_scan("127.0.0.1", ports=[53, 123], timeout=0.1)

    assert result.closed == 1
    assert result.not_testable is False


def test_udp_scan_with_explicit_open_is_still_testable():
    """At least one explicit non-ICMP response also proves the scan reached
    the host — must not be flagged not_testable."""
    with patch("modules.syn_scanner.ask", network_says({53: "open"})):
        result = udp_scan("127.0.0.1", ports=[53, 123], timeout=0.1)

    open_states = [p.state for p in result.open_ports if p.port == 53]
    assert open_states == ["open"]
    assert result.not_testable is False


def test_grab_banners_populates_open_ports():
    from modules.syn_scanner import _grab_banners

    open_ports = [
        SYNPortResult(port=22, state="open", proto="tcp", service="SSH"),
        SYNPortResult(port=9999, state="open", proto="tcp", service="port 9999"),
    ]

    def _fake_probe_service(sock, port, ip, timeout):
        if port == 22:
            return "SSH-2.0-OpenSSH_8.9p1", "OpenSSH 8.9p1"
        raise OSError("connection refused")

    with patch("modules.syn_scanner.socket.create_connection") as mock_conn, \
         patch("modules.syn_scanner.probe_service", side_effect=_fake_probe_service):
        mock_conn.return_value.__enter__.return_value = object()
        _grab_banners(open_ports, ip="192.168.1.1", timeout=0.5)

    assert open_ports[0].banner == "SSH-2.0-OpenSSH_8.9p1"
    assert open_ports[0].service_version == "OpenSSH 8.9p1"
    # A failed probe must not raise — banner/version simply stay empty
    assert open_ports[1].banner == ""
    assert open_ports[1].service_version == ""


# ── What is asked ─────────────────────────────────────────────────────────────

def _questions(ports, **how):
    asked: list = []
    with patch("modules.syn_scanner.ask", network_says({}, asked)), patch("modules.syn_scanner._grab_banners"):
        result = syn_scan("192.168.1.9", ports=ports, **how)
    return result, [args for _op, args in asked]


def test_a_long_list_of_single_ports_goes_out_in_pieces_that_fit_a_question():
    """The helper takes a list of 8,192 characters. 5,000 ports that are no range need 30,000."""
    from nethelper.ops import ports_from
    ports = list(range(1, 10_000, 2))
    result, asked = _questions(ports, rate_pps=5000)
    assert sorted(p for args in asked for p in ports_from(args["ports"])) == ports
    assert all(len(args["ports"]) <= 8192 for args in asked) and result.filtered == 5000


@pytest.mark.parametrize("politeness, slowest, fastest", [("normal", 500, 500), ("polite", 10, 500), ("sneaky", 1 / 3, 2),
                                                          ("paranoid", 1 / 15, 1 / 5)])
def test_the_pace_is_the_one_that_was_chosen(politeness, slowest, fastest):
    _result, asked = _questions([80], politeness=politeness)
    assert slowest - 1e-9 <= asked[0]["pps"] <= fastest + 1e-9


def test_a_pace_is_never_faster_than_the_page_offers():
    assert _questions([80], rate_pps=0)[1][0]["pps"] == _questions([80], rate_pps=99_999)[1][0]["pps"] == 5000


def test_ordinary_connections_are_named_in_the_verdict():
    """Without the right to send its own packets the scan connects. The device can see that."""
    def ask(op, on_fact, **args):
        network_says({80: SYN_ACK})(op, on_fact=on_fact, **args)
        return {"probed": 1, "how": "connections"}
    with patch("modules.syn_scanner.ask", ask), patch("modules.syn_scanner._grab_banners"):
        far = syn_scan("192.168.1.9", ports=[80])
        own = syn_scan("127.0.0.1", ports=[80])
    assert "ordinary connections" in far.plain_verdict and "may log them" in far.plain_verdict
    assert far.scan_type == "connect" and [p.port for p in far.open_ports] == [80]
    assert "ordinary connections" not in own.plain_verdict, "this PC has nothing to hide from itself"
