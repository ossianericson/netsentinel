"""Behavioural tests for tools/run_all_monkey_tests.ps1's report writer.

The runner is a script with a top-level body (it launches phases), so it cannot
be dot-sourced. These tests ask PowerShell's own parser for the script's
function definitions, define only those, and drive them on fixture files —
no phase is ever launched.

Defects pinned here, all from run_20261214_115854 (v2.7.4):
  * The Exceptions column read 0 while netsentinel_exceptions.log grew at
    13:13:31 (a scapy OSError in _sndrcv_snd) — it only ever counted exceptions
    the harness itself caught (2026-12-06/07 had the same blind spot: 38 webhook
    tracebacks, column 0).
  * The table said Peak RSS 1753.1 MB for the moderate soak while its Health
    block said "Peak RSS 1352 MB": two samplers (2 s health monitor vs the
    every-25-iterations progress line), neither labelled.
  * A health-monitor restart reset RSS and hid the trend; the run log had to cut
    the moderate soak at the 77-minute mark by hand.
  * The monkey typed "test@example.com" into a report folder field and the app
    wrote two HTML reports into <repo root>\\test@example.com\\ (its CWD).

Windows-only (Windows PowerShell 5.1 runs the harness).
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PS1 = REPO / "tools" / "run_all_monkey_tests.ps1"

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("powershell") is None,
    reason="run_all_monkey_tests.ps1 runs under Windows PowerShell",
)

_LOADER = r"""
$ErrorActionPreference = 'Stop'
$errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($env:NS_PS1, [ref]$null, [ref]$errs)
if ($errs.Count -gt 0) { throw "run_all_monkey_tests.ps1 does not parse: $($errs[0])" }
$defs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)
foreach ($d in $defs) { . ([scriptblock]::Create($d.Extent.Text)) }
"""


def _run_ps(tmp_path: Path, body: str) -> str:
    script = tmp_path / "drive.ps1"
    # BOM: Windows PowerShell 5.1 reads a BOM-less script as the ANSI codepage.
    script.write_text(_LOADER + body, encoding="utf-8-sig")
    env = {**__import__("os").environ, "NS_PS1": str(PS1)}
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=env,
    )
    assert res.returncode == 0, f"PowerShell failed:\n{res.stdout}\n{res.stderr}"
    return res.stdout


_OLD_ENTRY = (
    "--- 2026-12-14T06:55:41.663924 main ---\n"
    "Traceback (most recent call last):\n"
    '  File "C:\\Code\\netsentinel\\ui\\dashboard.py", line 683, in closeEvent\n'
    "KeyboardInterrupt\n\n"
)
_NEW_ENTRIES = (
    "--- 2026-12-14T13:13:31.289453 thread Thread-861 (_sndrcv_snd) ---\n"
    "Traceback (most recent call last):\n"
    '  File "...\\scapy\\automaton.py", line 203, in send\n'
    '    os.write(self.__wr, b"X")\n'
    "OSError: [Errno 9] Bad file descriptor\n\n"
    "--- 2026-12-14T13:20:02.000001 main ---\n"
    "Traceback (most recent call last):\n"
    '  File "x.py", line 1, in f\n'
    "ValueError: boom\n"
)


def test_new_app_exceptions_are_read_from_the_phase_baseline(tmp_path):
    log = tmp_path / "netsentinel_exceptions.log"
    log.write_bytes(_OLD_ENTRY.encode("utf-8"))
    offset = log.stat().st_size
    with open(log, "ab") as f:
        f.write(_NEW_ENTRIES.encode("utf-8"))
    out = _run_ps(tmp_path, f"""
$e = @(Get-NewAppExceptions -LogPath '{log}' -Offset {offset})
$e | ConvertTo-Json -Compress
""")
    entries = json.loads(out)
    assert [e["Thread"] for e in entries] == ["Thread-861 (_sndrcv_snd)", "main"]
    assert entries[0]["Exception"] == "OSError: [Errno 9] Bad file descriptor"
    assert entries[1]["Exception"] == "ValueError: boom"
    assert entries[0]["Ts"].startswith("2026-12-14T13:13:31")


def test_no_new_app_exceptions_when_log_unchanged_missing_or_replaced(tmp_path):
    log = tmp_path / "netsentinel_exceptions.log"
    log.write_bytes(_OLD_ENTRY.encode("utf-8"))
    size = log.stat().st_size
    out = _run_ps(tmp_path, f"""
$same = @(Get-NewAppExceptions -LogPath '{log}' -Offset {size})
$missing = @(Get-NewAppExceptions -LogPath '{tmp_path / "nope.log"}' -Offset 0)
$replaced = @(Get-NewAppExceptions -LogPath '{log}' -Offset {size + 5000})
"$($same.Count) $($missing.Count) $($replaced.Count)"
""")
    # A file shorter than the baseline was replaced: everything in it is new.
    assert out.split() == ["0", "0", "1"]


def test_phase_health_counts_child_limit_breaches_separately(tmp_path):
    d = tmp_path / "phase"
    d.mkdir()
    (d / "monkey.log").write_text(
        "13:13:23 [WARNING] [health] main RSS 900 MB exceeds limit 800 MB (children 12 MB)\n"
        "13:13:25 [WARNING] [health] child RSS 832 MB exceeds child limit 500 MB: ping.exe x64, conhost.exe x64\n"
        "13:13:27 [WARNING] [health] child RSS 840 MB exceeds child limit 500 MB: ping.exe x64, conhost.exe x64\n"
        "13:14:00 [INFO ] Progress iter=25  elapsed=60s/330s  controls=25  exceptions=0  rss=912MB (main 900 + children 12)\n",
        encoding="utf-8",
    )
    out = _run_ps(tmp_path, f"""
$h = Get-PhaseHealth -OutDir '{d}'
"$($h.MemExceeded) $($h.ChildMemExceeded) $(Format-HealthCell $h)"
($h.Events -join "`n")
""")
    first, _, events = out.partition("\n")
    assert first.split(" ", 2) == ["1", "2", "mem x1, child-mem x2"]
    assert "child RSS exceeded child-mem-limit x2" in events
    assert "ping.exe x64" in events


_REPORT_DRIVER = r"""
$segs = @(
    [pscustomobject]@{ segment = 1; pid = 111; started = '13:52:10'; start_iter = 1; end_iter = 1851; samples = 2300
        peak_main_mb = 1500.2; peak_children_mb = 253.0; peak_total_mb = 1753.1
        last_main_mb = 1200.0; last_children_mb = 150.0; last_total_mb = 1350.0 },
    [pscustomobject]@{ segment = 2; pid = 222; started = '15:46:14'; start_iter = 1852; end_iter = 2700; samples = 1100
        peak_main_mb = 1077.0; peak_children_mb = 40.0; peak_total_mb = 1117.0
        last_main_mb = 1037.0; last_children_mb = 40.0; last_total_mb = 1077.0 }
)
$health = [pscustomobject]@{ PeakRssMb = 1352; LastRssMb = 1077; LastIter = 2700; MemExceeded = 0
    ChildMemExceeded = 0; Hangs = 0; Restarts = 1; Events = @('15:45:59 [WARNING] [restart] restarting app (attempt 1/3)'); HasLog = $true }
$appExc = @([pscustomobject]@{ Ts = '2026-12-14T13:13:31.289453'; Thread = 'Thread-861 (_sndrcv_snd)'; Exception = 'OSError: [Errno 9] Bad file descriptor' })
$row = [pscustomobject]@{
    Cycle = 1; Phase = 'Monkey moderate (UIA) (soak) [lap 1]'; Chaos = 'moderate'; Seed = 42
    PlannedSecs = 6780; ActualSecs = 6790; ExitCode = 0; Crashes = 1; Exceptions = 0; AppExceptions = $appExc
    Iters = 2700; FocusStolen = 102; PeakRssMb = 1753.1; PeakMainRssMb = 1500.2; PeakChildRssMb = 253.0
    RssSource = 'summary'; RssSegments = $segs; OutDir = 'C:\out\soak_01_moderate'
    Findings = [pscustomobject]@{ CrashFiles = @(); Tracebacks = @(); Screenshots = @() }; Health = $health
}
$results = New-Object System.Collections.ArrayList
[void]$results.Add($row)
$meta = [pscustomobject]@{ Started = '2026-12-14 11:58:54'; Ended = $null; BudgetLabel = '8h 0m'
    CyclesCompleted = 1; OutRoot = 'C:\out'; Target = 'python app.py (source)'; AppCwd = $env:NS_APP_CWD }
Write-AiReport -ReportPath $env:NS_REPORT -Meta $meta -Results $results
"""


def _write_report(tmp_path, app_cwd: Path) -> str:
    report = tmp_path / "AI_REPORT.md"
    import os
    os.environ["NS_REPORT"] = str(report)
    os.environ["NS_APP_CWD"] = str(app_cwd)
    try:
        _run_ps(tmp_path, _REPORT_DRIVER)
    finally:
        os.environ.pop("NS_REPORT", None)
        os.environ.pop("NS_APP_CWD", None)
    return report.read_text(encoding="utf-8-sig")


def test_report_peak_rss_is_one_labelled_number_with_per_process_segments(tmp_path):
    cwd = tmp_path / "app_cwd"
    cwd.mkdir()
    text = _write_report(tmp_path, cwd)
    assert "| 1753.1 |" in text                      # table column unchanged
    assert "Peak RSS 1352 MB" not in text           # the unlabelled progress-line figure
    assert "Peak RSS 1753.1 MB (health monitor, 2 s samples, main + children" in text
    assert "main 1500.2" in text and "children 253" in text
    assert "#1 pid 111" in text and "#2 pid 222" in text
    assert "iters 1852-2700" in text


def test_report_lists_new_app_exceptions_with_thread_and_exception(tmp_path):
    cwd = tmp_path / "app_cwd"
    cwd.mkdir()
    text = _write_report(tmp_path, cwd)
    assert "| Harness exc | App exc |" in text
    assert "| 0 | 1 |" in text
    assert "App exceptions" in text
    assert "13:13:31  Thread-861 (_sndrcv_snd)  OSError: [Errno 9] Bad file descriptor" in text


def test_report_lists_files_the_app_wrote_into_its_scratch_cwd(tmp_path):
    cwd = tmp_path / "app_cwd"
    stray = cwd / "test@example.com"
    stray.mkdir(parents=True)
    (stray / "NetSentinel_Report.html").write_text("<html></html>", encoding="utf-8")
    text = _write_report(tmp_path, cwd)
    assert "## Files written to the app's working directory" in text
    assert "test@example.com\\NetSentinel_Report.html" in text


def test_report_says_none_when_the_scratch_cwd_stayed_empty(tmp_path):
    cwd = tmp_path / "app_cwd"
    cwd.mkdir()
    text = _write_report(tmp_path, cwd)
    section = text.split("## Files written to the app's working directory", 1)[1]
    assert "None" in section.split("##", 1)[0]


def test_source_launches_pass_the_scratch_cwd():
    src = PS1.read_text(encoding="utf-8")
    assert '"--app-cwd"' in src
    assert 'Join-Path $outRoot "app_cwd"' in src
