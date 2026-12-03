"""modules/path_mtu.py — one-click path MTU test (What's Wrong? step).

Ping 1.1.1.1 with don't-fragment set at 1472 bytes of payload; if it does not
get through, step down by 10 until it does, then narrow to the exact byte.
Working payload + 28 (IP + ICMP headers) = path MTU.
"""
from __future__ import annotations

import pytest

from modules import path_mtu as pm


def _path(mtu):
    """Fake DF ping: replies when payload + 28 fits ``mtu``. Records sizes tried."""
    tried = []

    def ping(target, size):
        tried.append(size)
        return size + 28 <= mtu
    ping.tried = tried
    return ping


def test_import():
    assert callable(pm.find_path_mtu)


def test_full_1500_path_needs_one_ping():
    ping = _path(1500)
    r = pm.find_path_mtu(ping=ping, plain_ping=lambda t: True)
    assert r.mtu == 1500 and r.payload == 1472
    assert ping.tried == [1472]


@pytest.mark.parametrize("mtu", [1492, 1480, 1460, 1440, 1420, 1400, 1280])
def test_reduced_path_finds_the_exact_mtu(mtu):
    ping = _path(mtu)
    r = pm.find_path_mtu(ping=ping, plain_ping=lambda t: True)
    assert r.mtu == mtu
    # 1472, then one floor probe, then steps of 10: 1462, 1452, ... then exact
    assert ping.tried[:3] == [1472, pm.FLOOR_PAYLOAD, 1462]
    assert len(ping.tried) <= (1472 - (mtu - 28)) // 10 + 12


def test_df_pings_filtered_is_decided_in_two_pings():
    ping = _path(0)
    r = pm.find_path_mtu(ping=ping, plain_ping=lambda t: True)
    assert r.not_testable and r.mtu is None
    assert ping.tried == [1472, pm.FLOOR_PAYLOAD]


def test_icmp_blocked_is_not_testable():
    r = pm.find_path_mtu(ping=lambda t, s: False, plain_ping=lambda t: False)
    assert r.mtu is None and r.not_testable


def test_nothing_fits_down_to_the_floor_is_not_testable():
    r = pm.find_path_mtu(ping=lambda t, s: False, plain_ping=lambda t: True)
    assert r.mtu is None and r.not_testable


# ── DF ping command per platform ─────────────────────────────────────────────

class _Run:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode, self.calls = stdout, returncode, []

    def __call__(self, args, **kw):
        self.calls.append((args, kw))

        class R:
            pass
        r = R()
        r.stdout, r.returncode = self.stdout, self.returncode
        return r


# Swedish Windows: labels translated, "TTL=" and "=" structure not (RULE-WIN23).
_WIN_REPLY_SV = ("\r\nPingar 1.1.1.1 med 1472 byte data:\r\n"
                 "Svar från 1.1.1.1: byte=1472 tid=14ms TTL=57\r\n")
_WIN_NEEDS_FRAG_SV = ("\r\nPingar 1.1.1.1 med 1472 byte data:\r\n"
                      "Paketet måste fragmenteras men DF har angetts.\r\n")


def test_windows_df_ping_command_and_reply():
    run = _Run(_WIN_REPLY_SV)
    assert pm.df_ping("1.1.1.1", 1472, run=run, system="Windows") is True
    args, kw = run.calls[0]
    assert args[0] == "ping" and "-f" in args
    assert args[args.index("-l") + 1] == "1472"
    assert kw.get("encoding") == "oem"


def test_windows_needs_fragment_is_a_failure_even_with_exit_code_0():
    assert pm.df_ping("1.1.1.1", 1472, run=_Run(_WIN_NEEDS_FRAG_SV, 0), system="Windows") is False


def test_macos_and_linux_df_flags():
    run = _Run("", 0)
    assert pm.df_ping("1.1.1.1", 1400, run=run, system="Darwin") is True
    args = run.calls[0][0]
    assert "-D" in args and args[args.index("-s") + 1] == "1400"
    run = _Run("", 1)
    assert pm.df_ping("1.1.1.1", 1400, run=run, system="Linux") is False
    args = run.calls[0][0]
    assert args[args.index("-M") + 1] == "do" and args[args.index("-s") + 1] == "1400"


def test_ping_that_cannot_run_is_a_failure():
    def boom(*a, **k):
        raise OSError("no ping")
    assert pm.df_ping("1.1.1.1", 1472, run=boom, system="Windows") is False


# ── Findings ─────────────────────────────────────────────────────────────────

def test_full_mtu_gives_no_finding():
    assert pm.mtu_findings(pm.MtuResult(target="1.1.1.1", payload=1472, mtu=1500)) == []


def test_reduced_mtu_finding_names_the_value_and_router_setting():
    found = pm.mtu_findings(pm.MtuResult(target="1.1.1.1", payload=1412, mtu=1440))
    assert [f.category for f in found] == [pm.CAT_MTU]
    assert "1440" in found[0].headline
    assert "1440" in found[0].remediation and "MTU" in found[0].remediation


def test_not_testable_gives_no_finding():
    assert pm.mtu_findings(pm.MtuResult(target="1.1.1.1", not_testable=True)) == []


def test_correlate_includes_mtu_finding_and_metric():
    from modules.root_cause_correlator import correlate
    res = correlate(path_mtu=pm.MtuResult(target="1.1.1.1", payload=1412, mtu=1440))
    assert [f.category for f in res.findings] == [pm.CAT_MTU]
    assert res.metrics["path_mtu"] == 1440



def test_forum_markdown_shows_path_mtu():
    from modules.forum_export import build_diagnosis_markdown
    from modules.root_cause_correlator import correlate
    res = correlate(path_mtu=pm.MtuResult(target="1.1.1.1", payload=1412, mtu=1440))
    md = build_diagnosis_markdown(res, symptom="slow")
    rows = [line for line in md.splitlines() if line.startswith("| Path MTU")]
    assert rows == ["| Path MTU | 1440 bytes |"]
