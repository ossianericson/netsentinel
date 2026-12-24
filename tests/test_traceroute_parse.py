"""modules/traceroute_parse.py: every hop is a row, answered or not."""
from __future__ import annotations

from modules.traceroute_parse import TraceRow, parse_trace_rows, trace_destination

WINDOWS = """
Spårar väg till www.example.com [93.184.215.14]
över högst 15 hopp:

  1    <1 ms    <1 ms    <1 ms  192.168.1.1
  2     *       12 ms    11 ms  10.0.0.1
  3     *        *        *     Begäran gjorde timeout.
  4    22 ms    14 ms     9 ms  93.184.215.14

Spårningen är klar.
"""
POSIX = """traceroute to www.example.com (93.184.215.14), 15 hops max, 60 byte packets
 1  192.168.1.1  0.412 ms  0.398 ms  0.391 ms
 2  * 10.0.0.1  12.1 ms  11.9 ms
 3  * * *
 4  93.184.215.14  22.4 ms 93.184.215.15  14.1 ms  9.9 ms
"""


def test_windows_rows():
    assert parse_trace_rows(WINDOWS) == [
        TraceRow(1, "192.168.1.1", (1.0, 1.0, 1.0), 0),
        TraceRow(2, "10.0.0.1", (12.0, 11.0), 1),
        TraceRow(3, "*", (), 3),
        TraceRow(4, "93.184.215.14", (22.0, 14.0, 9.0), 0),
    ]


def test_posix_rows():
    assert parse_trace_rows(POSIX) == [
        TraceRow(1, "192.168.1.1", (0.412, 0.398, 0.391), 0),
        TraceRow(2, "10.0.0.1", (12.1, 11.9), 1),
        TraceRow(3, "*", (), 3),
        TraceRow(4, "93.184.215.14", (22.4, 14.1, 9.9), 0),
    ]


def test_ipv6_and_unreachable_rows():
    rows = parse_trace_rows(
        "  1     3 ms     2 ms     2 ms  2001:db8::1 \n"
        "  2  192.168.1.20  reports: Destination host unreachable.\n")
    assert [(r.ip, r.rtt_ms) for r in rows] == [("2001:db8::1", 3.0), ("192.168.1.20", -1.0)]


def test_destination_comes_from_the_header():
    assert trace_destination(WINDOWS) == trace_destination(POSIX) == "93.184.215.14"
    assert trace_destination("Tracing route to 1.1.1.1 over a maximum of 8 hops\n\n") == "1.1.1.1"
    assert trace_destination("") == ""
