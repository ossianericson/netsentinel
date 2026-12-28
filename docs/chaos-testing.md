# Chaos / Monkey Testing

NetSentinel ships with an automated UI chaos tester that drives the real app
through thousands of random interactions to shake out crashes, focus-steal
edge cases, widget-lifecycle bugs, and slow memory leaks that unit tests can't
reach. It is **Windows-only** (uses pywinauto UIA automation) and **developer-run** —
never part of CI or the commit gate.

The output is a single self-contained `AI_REPORT.md` you can paste straight into
a chat with an AI assistant for triage.

---

## One command

```powershell
.\test.ps1 [budget] [-Soak] [-PlanOnly]
```

`test.ps1` (repo root) is a thin shim over `tools\run_all_monkey_tests.ps1`.

| Command | What it does |
|---|---|
| `.\test.ps1` | Runs until you press Ctrl+C. |
| `.\test.ps1 1h` | Runs for a ~1-hour wall-clock budget, then finalizes the report. |
| `.\test.ps1 20h` | Overnight run — one coverage cycle then a long memory soak. |
| `.\test.ps1 8h -Soak` | Skip the coverage cycle; spend the whole budget on the memory soak. |
| `.\test.ps1 20h -PlanOnly` | Print the resolved plan and exit — launches nothing. |

**Budget format:** `1h`, `45m`, `300s`, or a bare number (interpreted as
minutes). Omit it to run until Ctrl+C.

**Prerequisites** (dev extras — see `requirements-dev.txt`):

```powershell
pip install -r requirements-dev.txt   # pywinauto, psutil, Pillow
```

Run from an interactive desktop session. The real-mouse phase moves your actual
cursor, so don't use the PC while a run is in progress.

---

## The two-phase model

A long run is deliberately split into two different kinds of work, because they
catch different classes of bug.

### Phase 1 — coverage cycle (~1 hour, always first)

One systematic sweep of every page, then five weighted chaos phases, then a
closing sweep. This is the broad functional pass — it exercises every control on
every page at increasing randomness.

| Phase | Script | Weight | What it does |
|---|---|---|---|
| Systematic sweep | `systematic_test.py` | — | Visits every page and every control once. Fails if a page could not be reached. |
| Monkey mild | `monkey_test.py` | 1 | Random UIA control clicking, low chaos. Changes page through Ctrl+K since 2026-12-27, so its RSS does not compare with earlier mild runs. |
| Monkey moderate | `monkey_test.py` | 2 | Random UIA control clicking, medium chaos. |
| Monkey wild | `monkey_test.py` | 3 | Random UIA control clicking, high chaos. |
| Monkey wild (real mouse) | `monkey_mouse_test.py` | 2 | Moves the actual cursor over control centres, header, chaos points. |
| Scan / navigate churn | `scan_navigate_test.py` | 1 | Starts a scan, navigates away, checks for damage. Fails (exit 3) if a scan could never be started. |

Each phase is a **fresh app launch** — the app is started and closed inside every
phase. Seeds rotate so different runs walk the UI differently.

### Phase 2 — memory soak (the rest of a long run)

After the coverage cycle, if enough budget remains, the runner switches to a
long-haul soak: **mild → moderate → wild only** (no mouse/scan — those are
one-time coverage extras), each running as a **single, uninterrupted process**
for hours, split roughly **12% / 33% / 55%** of the remaining budget.

Why this exists: the coverage cycle restarts the app every 5–16 minutes, which
resets memory each time and caps how far a slow leak can ever compound before
you'd notice. A soak phase keeps **one process alive for hours**, so a creeping
leak has time to become visible. `--tracemalloc` is on for these phases, so the
report can point at specific allocation sites.

Soak mode is skipped (the runner keeps doing short cycles instead) when under an
hour of budget remains after the coverage cycle — too little time to be worth it.

### `-Soak` — skip straight to the soak

When you specifically want the memory-leak hunt and don't want to wait an hour
for the coverage cycle, `-Soak` goes straight into the soak from the start:

```powershell
.\test.ps1 8h -Soak        # opening sweep -> mild/moderate/wild soak -> closing sweep
.\test.ps1 -Soak           # indefinite: 1h/2.5h/4.5h laps, repeating until Ctrl+C
```

The whole budget is spent on the soak (minus the two bracketing sweeps).

Use `-PlanOnly` with any of these to preview the exact phase durations before
committing hours to a run.

---

## The report

Every run writes to:

```
%USERPROFILE%\Documents\NetSentinel\test_output\run_<timestamp>\AI_REPORT.md
```

`AI_REPORT.md` is **rewritten after every phase**, so a hang, a closed window, or
Ctrl+C still leaves a complete, paste-ready report of everything that finished.

It contains:

- **Phase results table** — cycle, phase, chaos level, seed, planned vs actual
  duration, exit code, crashes, **Harness exc** (exceptions the harness itself
  caught), **App exc** (new entries in `netsentinel_exceptions.log` during the
  phase, against a per-phase size baseline), iterations, focus-steals, Health and
  **Peak RSS (MB)**. Watch the Peak RSS column trend across the `(soak)` rows —
  a steady climb across mild → moderate → wild (or lap-over-lap on an indefinite
  run) is the signature of a leak. Before 2026-12-14 the single "Exceptions"
  column counted harness exceptions only, so app tracebacks never showed in it
  (12-06/07: 38 webhook tracebacks; 12-14: a scapy `OSError`, column 0 both times).
- **Peak RSS** is one number from one sampler: the highest 2 s health-monitor
  sample of the app's main process plus all its children (RULE-DBG4), over every
  app process in the phase (`peak_rss_mb` in `monkey_summary.json`). The Health
  events block repeats it with its source, the main-process and child peaks, and
  the last progress-line value. Before 2026-12-14 that block printed the maximum
  of the every-25-iterations progress lines instead, so the two disagreed
  (moderate soak 1,753.1 vs 1,352 MB).
- **Health events** — hangs, restarts and limit breaches, which do not change the
  exit code. The memory limit (`--mem-limit`, `mem xN`) applies to the **main
  process**; child processes have their own (`--child-mem-limit`, default 1000 MB,
  `child-mem xN`) and a breach names them (`ping.exe x64, conhost.exe x64`). After
  a restart the block lists **RSS per app process** (`rss_segments` in the
  summary): a restart resets RSS, so read the trend within a row.
- **Files written to the app's working directory** — source launches run with
  their CWD at `run_<timestamp>\app_cwd\` (`--app-cwd`), so a relative-path write
  lands there instead of in the repo (2026-12-14: monkey text `test@example.com`
  in a report folder field put two reports in `<repo>\test@example.com\`). Any
  file listed here is an app-side ARCH RULE 23 issue. Not set for `-Store` runs.
- **Findings** — for any phase that crashed or errored, the actual crash-file
  contents and extracted tracebacks are embedded inline, and every new app
  exception is listed as time, thread and exception line. For soak phases, the
  **first and last tracemalloc top-20 snapshots** are embedded so you can compare
  start-of-phase vs end-of-phase allocation sizes and spot the growing site.

Paste the whole file into a chat and ask for a per-phase summary and a
prioritised fix list. Known harmless noise to ignore: pywinauto focus warnings
and `QThreadStorage` teardown warnings.

---

## Running a single phase by hand

The orchestrator just sequences these; you can run any one directly:

```powershell
python tools\systematic_test.py                                  # coverage sweep, every page
python tools\monkey_test.py --source --chaos wild --duration 1800 --seed 99
python tools\monkey_test.py --source --chaos wild --duration 3600 --tracemalloc  # leak hunt
```

`--source` launches the app from source (`python app.py`); omit it to drive an
installed exe instead. `--tracemalloc` writes top-20 allocation snapshots every
60 s to `%LOCALAPPDATA%\NetSentinel\tracemalloc_snapshots.log`. `--app-cwd DIR`
sets the app's working directory (default: the repo root, as before).

**File dialogs are never clicked.** A native file picker is an OS-modal flow the
harness cannot dismiss, so every control that opens `QFileDialog` is in
`_BLACKLIST` (`tools/monkey_test.py`). `tests/test_monkey_file_dialog_blacklist.py`
finds every `QFileDialog` call in `ui/`, resolves the button or menu text that
triggers it, and fails if that text is not blacklisted, so a new import/export
button cannot reopen the Geo Map gap of 2026-12-14.

**The sweep and the churn phase verify navigation.** Both use
`_navigate_via_palette()` in `tools/monkey_test.py`. It waits until the command
palette has the keyboard, types the full page name, checks what the search box holds,
presses Enter and then reads the breadcrumb (`Section  ›  Page`). A page that was
already showing is left first, so it never counts as reached by itself. If the palette
does not open, it presses Esc (an open menu or dropdown swallows Ctrl+K) and tries once
more; each failed attempt is logged with the window that was in front.

- Churn logs `Navigation to … not confirmed` with the reason and skips the scan click
  (`nav_failed`), instead of clicking a scan button on whatever page was showing.
- The sweep reports the page as `[NOT REACHED]` with the reason, tests no controls for it,
  ends as `SYSTEMATIC TEST INCOMPLETE` and exits 1.

To check navigation alone, with the app already open and nothing clicked:

```powershell
python tools\systematic_test.py --connect --nav-only --focus-interval 1.5
```

It tries every page, admin pages included, and names each one it could not reach. It
needs the keyboard, so leave the PC alone while it runs.

---

## When to run it

Per the project's `RULE-CHAOS1`: a clean run is required before every version
bump. The AI agent never launches a chaos run itself — a human starts it and
pastes `AI_REPORT.md` back for triage.

---

## Run log

**Chaos run log** — each entry is a full `tools/run_all_monkey_tests.ps1` result. A run is clean
only if `netsentinel_crash.log` gained **zero bytes** (baseline its size at run start; the log is
append-only and never rotated, so a count means nothing — RULE-CHAOS2). A native SEH fault does
not kill the process, so "no crash" alone is not evidence of a clean run.

**Sweep results up to and including 2026-12-14/15 did not verify navigation.** Until the fix of
2026-12-15 the sweep counted every page as OK without checking that it had arrived, so
"69/69" (and the earlier "62 pages") means 69 navigations were attempted, not that 69 pages
were reached or had their controls tested. In the sweeps checked, the command palette was still
open on 56 to 63 of the 69 pages. The cause was the harness's own focus heartbeat, which put the
main window in front while the page name was being typed (RULE-CHAOS4). The crash, hang and memory
results of those runs are not affected, but their page coverage is unknown.

| Date | Duration | Result |
|---|---|---|
| June 2026 | 9 h overnight | 10,001 interactions, seeds 1/42/99 — clean; the Store-readiness baseline |
| 2026-07-13 | 1 h, 7 phases | 1,230 interactions + 2 full 62-page systematic sweeps — clean, **zero crash-log growth**. First run to survive the UIA warmup fix (RULE-WIN10); every prior run aborted its phase on a new `0x8001010d` entry. Peak RSS 509–574 MB, no upward trend. |
| 2026-07-13/14 | ~7 h overnight (8 h budget, user-interrupted mid-wild) | 9,729 interactions across mild/moderate/wild soak laps (1,291 / 3,397 / 5,041) — clean, **zero crash-log growth** (baseline unchanged at 6,775,780 bytes from before the run to after). Zero exceptions logged at every progress checkpoint. Peak RSS 674 → 775 → 750 MB across the three laps — flat, no leak trend. |
| 2026-07-21/22 (v2.1.39) | ~10 h overnight (15:26–01:23), 1 coverage cycle + soak lap 1 | 13,612 interactions across mild/moderate/wild/real-mouse-wild/scan-navigate + a full mild→moderate→wild soak lap (1,498 / 1,441 / 8,351) + 2 full 62-page systematic sweeps — clean, **zero crash-log growth** (`netsentinel_crash.log` byte-identical, mtime unchanged from before the run to after). Zero exceptions in every phase. One self-healed hang (47 s stall at iter 1535) mid-wild-soak — health monitor auto-restarted the app and the phase continued cleanly to iter 8,351. Three "shutdown hang" flags in the raw phase table were a `monkey_test.py` false positive, not an app defect: the titlebar-X click missed after a Win+Down chaos action resized the window, confirmed via `netsentinel_shutdown.log` showing no `closeEvent` entry at any of those three timestamps (vs. a clean, logged 2.39 s exit for the one phase that closed normally). **Open lead, unlike the flat 07-13/14 run:** Peak RSS rose across the soak ladder — mild 690 → moderate 967 → wild 1,432 MB — and tracemalloc's Python-level snapshots don't account for the growth, so it is very likely a native Qt/matplotlib-side leak (the same invisible-to-tracemalloc class as the already-fixed command-palette/dialog leaks), not yet isolated. |
| 2026-07-23/24 (v2.1.43, RULE-CHAOS1 catch-up for v2.1.42) | ~11.5 h across the day, final 4.5 h wild-soak phase (19:37–00:04) at full 16,200 s budget | Earlier same-day phases (12:46–14:13) hit the already-diagnosed Win+Down/minimized-window false-restart and false-"shutdown hang" patterns — the exact defects fixed mid-run by `0977625`/`a69c7aa`/`c425f9b` in this release, so this run doubled as their validation. Final full-budget wild-soak phase: 9,656 iterations, **0 crashes, 0 exceptions**, **zero growth** in both `netsentinel_crash.log` and `netsentinel_exceptions.log` (mtimes predate the phase), clean titlebar-X shutdown (1.78 s). 2 restarts, both self-healed `[health]` hang-detections (46 s+ stalls), not app faults. **RSS lead still open, unchanged by this release's fixes (none targeted memory):** 549 MB → 1,440.8 MB peak over 4.5 h, same ballpark as the 07-21/22 wild-soak peak (1,432 MB) — not worsened, not resolved. |
| 2026-08-03/04 (v2.2.2) | ~10 h overnight (21:37–07:46, user-interrupted mid soak-lap-2-mild) | 1 coverage cycle + soak lap 1 (mild/moderate/wild, full budget) — clean, **0 crashes, 0 exceptions**, `netsentinel_crash.log` byte-identical since 2026-07-30 (zero growth). 1 self-healed restart (window/process gone at iter 1616, foreground reclaimed in 15 s), 0 hangs. **Peak RSS 1,838 MB (wild soak lap 1)** — the first run confirmed free of the `+ust` instrumentation artifact below; RSS ladder back to the 07-21/22–07-23/24 ballpark (1,432–1,441 MB), not the 2,880–3,798 MB range seen while `+ust` was armed. See closure note below the table. |
| 2026-08-06/07 (v2.2.2, post-Signal-Quality) | ~11 h overnight (21:39–08:34, user-interrupted mid soak-lap-2-moderate) | 1 coverage cycle + soak lap 1 (full budget) + partial lap 2 — clean, **0 crashes, 0 exceptions**, `netsentinel_crash.log` byte-identical to its run-start baseline (6,784,379 bytes, mtime still 2026-07-30). Both systematic sweeps 68/68 pages. The only `netsentinel_exceptions.log` growth is `KeyboardInterrupt` frames timestamped at the user's Ctrl+C — teardown noise, not a defect. 3 restarts, all the foreground-stuck escape hatch (`f2e483b`/`0e1575d`) firing correctly after 20 consecutive focus-reclaim failures — this run is that fix's first live validation. **Read the peak-RSS column with care here:** see the measurement note below the table. |
| 2026-08-11 (v2.2.6 release-readiness) | 12 h 34 min (10:22:34–22:56:33), 12 phases, user-interrupted mid soak-lap-2-moderate | 1 coverage cycle + soak lap 1 (full budget) + partial lap 2, ~27,839 interactions — clean, **0 crashes, 0 exceptions**. `netsentinel_crash.log` byte-identical at 6,784,379 bytes (mtime still 2026-07-30) against the baseline all 12 phases stamped individually; `netsentinel_exceptions.log` mtime 2026-08-07, predating the run entirely — not even Ctrl+C teardown noise this time. Zero tracebacks, zero `0x8001010d`, zero `STATUS_*`. Both systematic sweeps 68/68 pages, `passed=True`, every completed phase ending `real-quit phase PASSED`. **This run tested exactly the release HEAD** — all five v2.2.6 commits landed 10:10–10:12 on a clean tree, ten minutes before launch; rare enough to be worth imitating. **RSS lead stays closed:** medians at or below the previous run — mild 557.5 (vs 556), moderate 1,077 (vs 1,176.5), wild 1,239 (vs 1,436.5) — and the lap-over-lap reset criterion holds (mild lap 1 557.5 → lap 2 565 MB in a fresh process). 2 restarts, both the foreground-stuck escape hatch again (its second live validation) — read the mislabel note below the table before taking them for process deaths. |
| 2026-09-05/06 (v2.3.0 release-readiness) | 12 h 06 min (18:46:29–06:52:18), 12 phases, user-interrupted mid soak-lap-2-moderate | 1 coverage cycle + soak lap 1 (full budget) + mild lap 2, ~24,300 interactions in the phases allowed to complete — clean, **0 crashes, 0 app exceptions**. `netsentinel_crash.log` byte-identical at 6,784,379 bytes (mtime still 2026-07-30); `netsentinel_exceptions.log` mtime 2026-09-05 09:57, predating the 18:46 start entirely. Zero tracebacks, zero `0x8001010d`, zero `STATUS_*`, zero hangs. Both systematic sweeps 68/68 pages, `passed=True`, both ending `real-quit phase PASSED` (1.78 s / 2.28 s exits). **Tested exactly the release HEAD** — `45653e3 release: v2.3.0` committed 18:35 on a clean tree, eleven minutes before launch; second run in a row to get this right. **RSS lead stays closed:** medians statistically identical to 2026-08-11 — mild 526 (vs 557.5), moderate 1,108 (vs 1,077), wild **1,244 (vs 1,239)** — and the lap-over-lap reset criterion holds twice over (mild lap 1 526 → lap 2 536 MB in a fresh process; moderate lap 1 1,108 → lap 2 1,041, i.e. *lower*). The single logged exception is the known-harmless pywinauto `COMError -2147220991`, same one as 2026-08-11. The "restart x1" and `[ERROR] Process died` at 06:52:06 are the user's own Ctrl+C, confirmed by `netsentinel_shutdown.log`: a full `closeEvent: real shutdown path` at 06:52:04 completing in 1,203 ms with 27 workers drained, exit code 0 — the app left through the front door and the harness merely saw its child vanish. |
| 2026-09-20/21 (v2.4.0 release-readiness) | 14 h 54 min (16:56:06–07:50:05), 13 phases, user-interrupted mid soak-lap-2-wild | 1 coverage cycle + soak lap 1 (full budget) + lap 2 (mild/moderate full, wild 1 h 40 m of 4 h 30 m), **34,091 interactions** — the largest run in the project's history, against ~27,839 on 2026-08-11. Clean: **0 crashes, 0 app exceptions**, no `STATUS_*`, no `0x8001010d`, no `Fatal Python` in any phase. Both systematic sweeps **68/68**, `passed=True`. `netsentinel_exceptions.log` byte-identical (58,671 b, mtime 2026-09-05, predating the run). **Tested exactly the release HEAD** — `fa13cea release: v2.4.0` committed 16:54:21 on a clean tree, 105 seconds before launch; third run in a row to get this right. **Read the crash log carefully on this one:** it grew +832 b against the pre-session baseline, but its mtime is **16:46:27 — ten minutes BEFORE the run started**. Four `0x8001010d` entries at `app.py:1609` (`_splash.show()`) came from the agent's own live verification script polling pywinauto `connect()` every second from immediately after `Popen`, racing the UIA warmup eight lines later at 1617 — the RULE-WIN10 mechanism, and its own warning that an SEH traceback names the current frame, not the culprit. The run itself drove UIA for 15 h and added **zero bytes**, which is what proves the warmup healthy. Correct baseline for this run is 6,785,211 b / 16:46:27, unchanged end to end. The one logged exception is pywinauto `NoPatternInterfaceError` on a `CheckBox` (no Toggle pattern), DEBUG level, harness-side. The `restart x1` at 07:50:05 is the user's Ctrl+C — `netsentinel_shutdown.log` has `closeEvent: real shutdown path` at 07:50:03 completing in 1,688 ms with 28 workers drained, two seconds before the harness saw the child vanish; all five phase boundaries exited cleanly (1,078–1,890 ms). **RSS lead stays closed:** medians at or below the v2.3.0 baseline on all three levels — mild 523/513 (vs 526), moderate 808/1,031 (vs 1,108), wild 1,144 (vs 1,244). The moderate 808→1,031 lap-over-lap jump is **not** growth: quartiles show both laps ending at the same plateau (Q4 1,112 vs 1,120, 0.7% apart) — lap 1 starts cold at 519 and climbs through Q1–Q2, lap 2 (seed 142, different page order) warms to the plateau inside Q1. The start point differs, the ceiling does not, and lap 1's low median is the anomaly rather than lap 2's. **First chaos validation of the app-health surface, which S10.2 turned on for this release** — and it did more than survive: `speedtest:scheduled` raised *and resolved* mid-run (`condition resolved: speedtest:scheduled after 1 failure(s)`) then raised again, proving the full cycle live. **4 raises + 1 resolve in 15 h, not thousands** — the transitions-only design holding under exactly the load that produced the IoT alert flood this release fixes (RULE-WIN28). |
| 2026-12-03 (v2.5.0 release-readiness) | 1 h 12 min (15:11:59–16:24:07) of an 8 h budget, user-interrupted mid wild | Pre-sweep + mild/moderate full + wild 13 m 17 s of 16 m 30 s; 957 interactions (131 / 308 / 518) — about 30 min of chaos, the RULE-CHAOS1 minimum, and the shortest release run since July. Clean: **0 crashes, 0 app exceptions** in mild and moderate; systematic sweep **68/68** (`ok=68 crashed=0 skipped=0`), `real-quit phase PASSED` (1.02 s exit). `netsentinel_crash.log` **byte-identical at 6,785,211 b**, mtime still 2026-09-20 16:46, so zero growth. The single new `netsentinel_exceptions.log` entry is a `KeyboardInterrupt` in `drain_workers()` at 16:24:04, the user's Ctrl+C; `netsentinel_shutdown.log` has `closeEvent: real shutdown path` at 16:24:03. Peak RSS 488.5 / 941.7 / 693 MB: too short for the median comparison used above, so it says nothing about the RSS lead either way. **Did not test the release HEAD**, breaking the three-run streak: `6fc6d78 release: v2.5.0` was committed at 18:18, and files in it carry later mtimes (`modules/layer_watch.py`, `modules/root_cause_correlator.py` 16:51, `requirements.txt` 18:16). The pre-sweep also took 42 min against a 5 min plan (~40 s per page via the command palette), which is worth a look next run. |
| 2026-12-05/06 (v2.5.0, post-release HEAD `f3e1f44`) | 12 h 51 min (19:50:49–08:41:51), 12 phases, user-interrupted mid soak-lap-2-moderate | 1 coverage cycle + soak lap 1 (full budget) + mild lap 2, **17,173 interactions**. Clean: **0 crashes, 0 app exceptions**, 0 hangs. `netsentinel_crash.log` **byte-identical at 6,785,211 b**, mtime still 2026-09-20 16:46, so zero growth. The single new `netsentinel_exceptions.log` entry is a `KeyboardInterrupt` at 08:41:41, the user's Ctrl+C; `netsentinel_shutdown.log` has `closeEvent: real shutdown path` at 08:41:37, 25 workers drained in 1,110 ms. Both systematic sweeps **68/68**, `passed=True`. **Tested exactly HEAD:** `f3e1f44` committed 19:50:01 on a clean tree, 48 s before launch. **One harness false positive:** `soak_01_moderate` exited 1 with "shutdown hang: still alive 25.2s after close", but `netsentinel_shutdown.log` has no `closeEvent` between 02:00:38 and 02:01:03, so the close never reached the app. A chaos `snap:left` 28 s earlier had un-maximized the window; same class as the 07-21/22 titlebar-X misses. Every other phase passed its real-quit (1.1–3.1 s exits). **RSS lead stays closed:** medians mild 534/538 (vs 523/513 on v2.4.0), moderate 709 (vs 808), wild **1,063 (vs 1,144)**, and mild resets lap-over-lap. Moderate lap 1 climbs Q1 537 → Q4 1,021 but ends below v2.4.0's ~1,112 plateau. The 1,831.7 MB wild peak and `mem x98` are excursions over the fixed 1,500 MB threshold, not a trend. The pre-sweep took 53 min against a 5 min plan (42 min on 12-03), so that slowness recurs. |
| 2026-12-06/07 (v2.5.0, HEAD `76031a8`) | 12 h 59 min (18:34:48–07:34:05) of a 13 h budget, 11 phases, user-interrupted in the post-soak sweep | 1 coverage cycle + soak lap 1 (full budget), **18,399 interactions**. **0 crashes**, 0 hangs, 0 restarts. `netsentinel_crash.log` **byte-identical at 6,785,211 b**, mtime still 2026-09-20 16:46, so zero growth. Pre and post sweeps **68/68**; the post-soak sweep had reached page 64 of 68 with no failure when the user pressed Ctrl+C at 07:34. Its `KeyboardInterrupt` (in `command_palette.py` `eventFilter`) is the run's only `main` entry in `netsentinel_exceptions.log`, and no `closeEvent` was logged for it. **Tested HEAD `76031a8`**, committed 18:33:02, 106 s before launch. App code is identical to `f3e1f44`'s apart from the `c61c97e` dependency bump; the other commits in between touched only `tools/` and docs. The pre-sweep took 28 m 32 s (53 m on 12-05/06) now that `f06676a` gates the per-control dialog scan. **Found a real bug that no phase counted:** `netsentinel_exceptions.log` has 38 `ValueError: unknown url type: '443'` tracebacks from `_deliver_webhook_tracked` threads (20:08:28 → 07:08:22). The monkey had typed `443` into the webhook URL and each delivery raised in its thread, yet every phase's Exceptions column stayed 0, so read the app's exceptions log as well as the column. Fixed in `db46d9a`. **One harness result, not an app fault:** `c01_mild` exited 1 with "close not delivered after retry". `netsentinel_shutdown.log` has no `closeEvent` between 19:08:51 and 19:09:44, and the phase's last 15 actions were repeated clicks on the native `System` menu item, which the Esc-before-X step from `2ef1a53` did not clear. Every other phase passed its real-quit. **RSS:** soak peaks 964.5 / 1,914.3 / 1,966.8 MB with 0 mem-limit breaches, but against the 1,200 / 2,200 / 2,300 MB limits `55784d5` set, so not comparable with 12-05/06's `mem x237` / `x98`. Medians mild 533 (vs 534), moderate **1,122 (vs 709)**, wild **1,268 (vs 1,063)**; Q4 plateaus 1,217 and 1,423 (vs 1,028 and 1,177). That is within v2.3.0's range (1,108 / 1,244) but above the last two runs, from phases 41% / 31% longer, and with no lap 2 the reset criterion cannot be checked: not reopened, watch the next run. **Churn RSS, closed (workload, not a regression):** the 5 m 30 s scan/navigate churn phase logged `mem x37` against its 800 MB limit (first breach 1,337 MB, falling to 806 MB over ~80 s; column peak 1,647 MB vs 519 MB on 12-05/06). The spike is child processes, not app memory: it starts the second after the phase's first `Start Discovery` click (19:52:06), a button 12-05/06's churn never pressed, and `combined_discovery._icmp_sweep()` runs `icmp_ping()`, a real `ping.exe`, on 64 threads. Measured standalone: 64 concurrent pings add 64 `PING.EXE` + 64 `conhost.exe` = **832 MB** of child RSS, 6.5 MB each, which `_total_rss_mb()` counts (RULE-DBG4); it was gone within 4 s. The phase also sat ~250 MB higher at its first sample (iteration 25, 753 vs 497 MB) while every other phase in both runs started at 470–600 MB. A live replay on 2026-12-07 of the same clicks churn logged (idle, Fingerprint, Lookup CVEs ×2, Start Discovery), sampling main and child RSS separately, did not reproduce it: main 494 → 514 MB at the equivalent point and 526 MB 60 s after Discovery, children back to 4 MB after each action. Fingerprint adds a burst of 21 `PING.EXE` + 22 `conhost.exe` (peak 780 MB total, under 1 s) and Discovery its 64 + 64 (peak 1,389 MB, ~5 s). The offset came from the harness, not the app: the phase's focus-stolen screenshot (19:48:56) shows Network Grade with the About dialog open while the log reads "Navigated to 'Port Scan (TCP)'". `scan_navigate_test._navigate_to_page()` logs success without checking that the page changed, so the typed page names and Enter keys landed on whatever had focus, which explains the run of `button_not_found` iterations and makes the work done before iteration 25 unknown. Follow-up done 2026-12-14: the churn harness verifies navigation from the breadcrumb and logs and limits main and child RSS separately. Not the hardware plugins: the Deco XE75 and ZTE MC889 instances were configured and polling through both runs (17,180 / 40,608 successful polls on record), poll in-process over HTTP, and ran the same library versions both nights (the source launch uses the system Python's `tplinkrouterc6u` 5.36.0, which `c61c97e`'s bump never reached). **Behavioural check, after the run:** the user added a TP-Link Deco XE75 under Extend in the live app, and it showed 21 clients and 5 mesh nodes. |
| 2026-12-14 (v2.7.4 release-readiness, HEAD `0c4477c`) | 4 h 42 min (11:58:54–16:41:19) of an 8 h budget, 9 phases, user-interrupted 19 min into the wild soak | 1 coverage cycle + mild and moderate soak (full budget), **5,349 interactions**. **Not clean under RULE-CHAOS2; released on the user's decision.** `netsentinel_crash.log` grew **+169,820 b** (6,785,627 → 6,955,447, mtime 15:45:56), all `0x8001010e` (`RPC_E_WRONG_THREAD`) dumps in two bursts, each with the main thread in `geo_map_page.py` `_on_import_db` (`QFileDialog.getOpenFileName`): (1) 13:47:11, the post sweep's real-quit with the "Import a .mmdb file…" dialog still open, after which the app exited 0 in 1.5 s (`closeEvent` logged, 29 workers drained in 1,422 ms); (2) 15:45:23–56, moderate soak iteration 1838, where the monkey clicked the button and drove the native dialog for 33 s, after which the harness killed the still-running app on the log growth (`last_exit_code: null`) and relaunched it. **Harness gap, not an app death:** `_BLACKLIST` in `tools/monkey_test.py` skips every other file-dialog button ("import .nspkg", "add integration", "re-import", "save template") but not "Import a .mmdb file…" (added in v2.7.1); the crash log had no `_on_import_db` or `0x8001010e` entry before this run. `netsentinel_exceptions.log` +1,070 b: one scapy-internal `OSError: [Errno 9] Bad file descriptor` in `_sndrcv_snd` → `sniffer.stop` at 13:13:31, right after churn clicked Start Discovery and navigated away; seen before (latest 2026-12-07). **What the release fixed held:** 0 hangs (`run_20261213_231900` had 3, on Threat Intel and Geo Map, fixed by `d104d47`); the run window of `netsentinel_app.log` has zero "must be a top level window", "addChildLayout", "already has a parent" and `'DeviceInfo' object has no attribute 'get'`, and no ERROR or Traceback. Both sweeps **69/69**. **RSS vs `run_20261213_231900`:** soak peaks mild 1,000 (vs 1,125), moderate 1,753 (vs 1,853) MB; medians mild 573 (vs 690), moderate 1,116 (vs 1,174); moderate slope over the first 77 min (before the restart) **+66 MB/h (vs +157)**, mean 1,121 (vs 1,133), max sample 1,352 (vs 1,530). Churn breached its 800 MB limit 25 times (vs 46), the `ping.exe` children pattern from 12-06/07. Wild soak too short to compare (peak 717 MB over 19 min). **Tested exactly HEAD:** `0c4477c release: v2.7.4` committed 11:30:16 on a clean tree, 29 min before launch (released as `a7c6065`, docs-only difference). Follow-up done 2026-12-14: ".mmdb" and 12 more file-dialog openers blacklisted, with a guard test; the Exceptions column split into Harness exc / App exc. |
| 2026-12-14/15 (post-v2.7.4, HEAD `2c8e31b`) | 10 h 36 min (19:54:46–06:30:46) of a 13 h budget, 10 phases, closed by the user 3 h 56 min into the wild soak | 1 coverage cycle + soak lap 1 (mild and moderate full budget, wild 3 h 56 min of 5 h 53 min), **about 15,000 iterations**. **Clean: 0 crashes, 0 app exceptions**, 0 hangs. `netsentinel_crash.log` **byte-identical at 6,955,447 b**, mtime still 2026-12-14 15:45:56, so zero growth and no new `_on_import_db` / `0x8001010e` entry: the file-dialog blacklist from `2917fb2` held. `netsentinel_exceptions.log` byte-identical at 111,636 b; the known scapy `OSError` did not recur. The run window of `netsentinel_app.log` has no ERROR or Traceback. Both sweeps **69/69**, each ending `real-quit phase PASSED`. `app_cwd\` is empty, but the monkey pressed Apply Settings on the report page only once and never triggered the relative-folder refusal (`0d0be66`), so that fix rests on its tests, not on this run. 2 restarts, both the foreground-stuck escape hatch on a healthy app (`c01_mild`). The wild soak has no `monkey_summary.json` and no real-quit check because the user closed it; `AI_REPORT.md` still reads IN PROGRESS for the same reason. **Harness defect, fixed 2026-12-15 (RULE-CHAOS4): churn barely ran.** 45 of its 53 navigations were "not confirmed", so 37 of 45 iterations skipped their scan; only 8 clicked one (Port Scan (TCP) 5, OS Detection 2, Home 1). The breadcrumb read works (it confirmed 8 and otherwise showed the real previous page), which points at the palette typing in `scan_navigate_test._navigate_to_page()`. Treat churn as not covered by this run. **RSS:** soak peaks mild 982 (vs 1,000), moderate 1,727 (vs 1,753) MB with children. Main-process medians mild 549, moderate 754, wild 1,013 MB. Moderate levelled off (+12 MB/h over its second half); **wild was still climbing when it was closed** (quartile medians 879 / 985 / 1,066 / 1,114, +77 MB/h over the second half, last sample 1,188 against the 2,300 MB limit). Its total with children, median 1,279 MB, matches `run_20261213_231900`'s 1,266. Not a breach; watch the next full wild soak. 9 child-limit warnings (1,025–1,222 MB against 1,000), the usual `ping.exe` + `conhost.exe` burst, x32 each. One shutdown (21:15:29, after churn) left `OSFingerprintWorker` running past the 3 s drain; the app still exited 0. **Tested exactly HEAD:** `2c8e31b` committed 19:37:12 on a clean tree, 18 min before launch (squashed into the v2.7.5 release commit; app code differs only in the version and release notes). |
| 2026-12-15/16 (post-v2.7.5, HEAD `e8f279b`) | 7 h 57 min (20:36:54–04:33:28) of an 8 h budget, 11 phases, ran to its end | 1 coverage cycle + soak lap 1 (full), **10,735 iterations**. **Clean: 0 crashes, 0 app exceptions**, 0 hangs, 0 restarts. `netsentinel_crash.log` **byte-identical at 6,955,447 b** (mtime still 2026-12-14 15:45:56) and `netsentinel_exceptions.log` at 111,636 b (mtime 2026-12-14). Every phase exited cleanly. **First run with verified navigation** (`2e1139b`): the pre and post sweeps reached **69 of 69** pages, and churn confirmed all 55 of its navigations. The post-soak sweep reached 68 and exited 1: Ctrl+K did not give the palette focus for IP Calculator, and there was no retry. Harness result, not an app fault; what took the key there is not known. The random phases lost 48 of 255 palette navigations the same way, 16 of them straight after opening a dropdown or the gear menu, which swallows Ctrl+K. Follow-up: one logged retry that presses Esc first, and the report now names the missed page and the right log file. **Two app bugs that no column counted**, both in `netsentinel_app.log` only, so read that file as well: (1) Config Snapshots' Take Snapshot failed on every click (once per sweep, and on 2026-09-20), because `discover()`'s `DiscoveryResult` was emitted through a `pyqtSignal(list)`; (2) the Network Grade panel's "Uptime" link went to `Availability`, which is not a page, and "Device Safety" to `Risk Score`, found by reading the same table. Both date back to at least v2.1.13 and were fixed after the run. **RSS:** soak peaks mild 997 (vs 982), moderate 1,940 (vs 1,727), wild 1,266 MB with children. The moderate peak is children: `msedge.exe` x10 for about 3 min, `child-mem x27`. Main-process medians mild 559 (vs 549), moderate 642 (vs 754), wild **800 (vs 1,013)** MB. **The wild climb from 2026-12-14/15 did not repeat:** quartile medians 728 / 757 / 812 / 834 (vs 879 / 985 / 1,066 / 1,114), last sample 835 (vs 1,188), over 3 h 15 min. Churn logged `mem x60` against its 800 MB main-process limit: a plateau at 800–809 MB, with spikes to 836 and 875 MB right after Update Feeds. `PluginPollingWorker` outlasted the 3 s shutdown drain twice (21:45:05, 00:54:23); the app still exited 0. |
| 2026-12-24 (v2.9.1) | not run | **Released before its run, on the owner's decision**; v2.9.2 followed two days later. Before the release the app was used at random on Linux, in a simulated home: 45 minutes and 20,386 actions, then 76 minutes and 34,000 actions with a PC that refused half of its saves, without a crash. That is not Windows and not this harness, so it does not replace the run. |
| 2026-12-26 (v2.9.2) | not yet run | **Not run when the release commit was made, on the owner's decision**; it follows on this version. On GitHub's Windows the installed app was started, updated from the running v2.9.1 and with the service running, and removed. Nobody clicked at random there, so that does not replace the run. |
| 2026-12-27 (post-v2.9.3, HEAD `43661a06` plus uncommitted harness changes) | 2 h 23 min (10:01:46–12:24:56) of a 3 h budget, closed by the user 31 min into the wild soak | About 3,680 random iterations. **No crash, but not a clean pass: both sweeps reached 23 of 69 pages.** `netsentinel_crash.log` byte-identical at 6,955,447 b, no new entry in `netsentinel_exceptions.log`, no ERROR in `netsentinel_app.log`. Wild soak main-process RSS flat at about 570–617 MB. Ctrl+K was dead from Inventory Changes on: a harness fault, fixed afterwards (RULE-CHAOS4, second thief). The post-soak sweep did not run. Scan churn passed the 800 MB limit 80 times (775 to 825 MB in 3.5 min, peak 901 MB): too short to call a leak, watch it in the next run. |
| 2026-12-27/28 (v2.9.4 release-readiness, HEAD `2421e86b`) | 7 h 56 min (22:18:14–06:14:26) of an 8 h budget, 11 phases, ran to its end | 1 coverage cycle + soak lap 1 (full), **13,609 iterations**. **Clean: 0 crashes, 0 app exceptions**, 0 hangs, 0 restarts, every phase exited 0. `netsentinel_crash.log` **byte-identical at 6,955,447 b** (mtime still 2026-12-14 15:45:56); `netsentinel_exceptions.log` last written 2026-12-27 09:35, before the run. `netsentinel_app.log` has no ERROR; its 42 warnings are 24 Deco requests that the router dropped or timed out, 5 GeoLite2 downloads refused because the monkey had typed junk in the URL field, and 13 Qt lines about a display that was switched off. **All three sweeps reached 69 of 69 pages**, the first full set since navigation is verified; one page of the last sweep (Inventory Changes) needed the Ctrl+K retry, cause not known. Scan churn: every one of its 27 scans started. **RSS:** main-process medians mild 582 (vs 559), moderate 608 (vs 642), wild **657 (vs 800)** MB. Wild climbs slowly and flattens (quartile medians 606 / 642 / 670 / 691, last sample 689, over 3 h 15 min). Peak with children 1,860 MB, in churn; `child-mem x6` against 1,000 MB (1,012–1,033) is the 64 to 66 `ping.exe` of Full Device Discovery, gone afterwards. `MTRWorker` outlasted the 3 s shutdown drain after all three sweeps, because its stop flag cannot interrupt a running `tracert`; the app still exited 0. **Tested `2421e86b`** on a clean tree, committed 71 min before launch and before the version bump: the release commit differs from it only in version strings, docs, pictures and release texts. |

**A reported "restart" is not a crash — check the reason before reading it as one.** Both
2026-08-11 restarts were the foreground-stuck escape hatch firing correctly on a healthy app: a
foreign window held the foreground for 20 consecutive iterations, the hatch forced a restart
rather than stalling the phase, and the *harness* killed the app (exit 15). Confirmed
independently — `netsentinel_shutdown.log` has no `closeEvent` in that window, so the app never
exited on its own. Until `c524856`, `monkey_test.py` logged "Window/process gone" and "App exited
unexpectedly" unconditionally for any falsy `_run_one()`, so a working safety net was reported as
a crash on the one artefact release decisions are read from. The reason is now threaded through;
a restart with no reason attached is a genuine death.

**Three further reading traps from that run.** (1) A phase's Q1 median is depressed when restarts
land in the first quarter — do not read Q1→Q4 there as intra-phase growth. (2) `mem x1731` is one
*fixed* 1,500 MB threshold tripping repeatedly against a plateau sitting above it, not 1,731
distinct events. (3) **A Ctrl+C-interrupted final phase leaves `AI_REPORT.md` stale**: it is
rewritten after each phase, so the 2026-08-11 report (last written 21:08) still said "No crashes
or exceptions" while `soak_02_moderate` had logged one at 22:48 — a known-harmless pywinauto
`COMError -2147220991`. Always check the per-phase logs when the run ended on an interrupt.

**"close not delivered" is a harness result, not an app hang.** The real-quit phase classifies a
still-running app by what `netsentinel_shutdown.log` gained after the titlebar-X click: a
`closeEvent: real shutdown path` line means the app started shutting down and did not finish, a
genuine **shutdown hang**; no such line means the click never reached the app. The phase then
presses Esc, re-clicks once, and only if that also misses fails with "close not delivered after
retry (harness — not an app hang)". Root cause of the 2026-12-05/06 false "shutdown hang",
reproduced live: the last chaos action had opened the header gear's popup menu, and Qt spends the
next click outside an open popup on closing it. The phase now presses Esc before every X click.

**Behavioural verification belongs in the same run.** 2026-08-11 validated v2.2.6's two shipped
changes against the database the run itself wrote (the repo-root DB, per the source-launch quirk):
gateway jitter coverage **14.0% → 99.6%**, and `RTT Anomaly` firing exactly twice as a matched
fire/resolve pair — the first such rows in that database's history, so both paths are proven, at
6 alerts total in 12.57 h. A chaos run proves the app does not fall over; only this kind of check
proves the release did what it claimed.

**Peak RSS is the max of a noisy oscillating signal — compare steady-state medians instead.**
The 2026-08-06/07 run's `AI_REPORT.md` peak column suggested a +38.7% wild-soak regression
(1,838 → 2,550 MB) against the 08-03/04 row. Medians from the same runs' `Progress iter=… rss=…MB`
series tell a much smaller story — mild 556 → 561 MB (noise), moderate 1,086 → 1,218 MB (+12%),
wild 1,237 → 1,488 MB (+20%) — and the *shape* is a sawtooth plateau, not a climb (moderate
oscillates 1,014 → 1,294 → 1,002 → 1,301, nothing like the monotone +556 MB/hr signature of the
lazy-page-timer leak). Decisively, the drift **resets lap-over-lap**: mild lap 1 median 556 MB vs
lap 2 median 554 MB in a fresh process. That is exactly the criterion the closure note below sets
for reopening this lead, and it is not met — so it stays closed. This is the same
peak-vs-plateau trap already recorded for the 2026-07-31 run; prefer medians for any future
run-over-run comparison.

One tempting hypothesis was killed by measurement rather than code reading: that the Signal
Quality workstream's default-on alert rules exploded the unacked backlog, making the Home card's
new per-refresh ranking O(N) over a growing N. Only **9 alerts fired across the entire 11-hour
run**, and the unacked backlog is **128 rows** — ranking 128 rows every 30 s is free. Check the
`alert_fired` table before building on any alert-volume theory.

**The RSS lead carried by the 07-21/22 and 07-23/24 rows is closed as of v2.2.0.** Root cause
was never navigation, native Qt/matplotlib retention, or Network Map: `ui/nav/lazy_page.py`'s
background chunk-builder constructs every lazy page shortly after startup, so a `QTimer` started
in `__init__` ran for the whole session on pages the user never opened — rebuilding
`QTableWidget`s whose `QTableWidgetItem`s are C++ objects, which is why five rounds of
tracemalloc/UMDH/VMMap saw nothing. Measured on an idle Dashboard with a real `MetricStore`:
**+556 MB/hr → −19.6 MB/hr**. Full narrative in
`docs/spikes/idle-rss-leak-lazy-page-timers.md`; invariant captured as RULE-WIN18.

**Chaos-verified and closed as of 2026-08-04.** The bench-only caveat above is resolved: the
2,880 MB (07-27/28) and 3,798 MB (08-02) peaks that briefly reopened this lead after v2.2.0 turned
out to be measured with a stray debugging gflag, `FLG_USER_STACK_TRACE_DB` (`+ust`), armed on
`python.exe` — left set by an unrelated UMDH probing session. `+ust` captures a full native stack
trace on every heap allocation, which inflates both startup time (5.8 s → 99 s measured) and
reported RSS, and is invisible to Python-level tools (tracemalloc), which is why five earlier
diagnostic rounds saw nothing conclusive. `tools/monkey_test.py` and
`tools/run_all_monkey_tests.ps1` now refuse to start (`--allow-gflags` to override) if `+ust` is
armed, so it cannot silently recur. The 2026-08-03/04 row above is the first full soak run
confirmed clear of it, and its peak (1,838 MB) landed back in the pre-`+ust` ballpark instead of
climbing further. A small residual drift remains (~150–200 MB within that one wild-soak lap,
sample floor ~1,520 MB → ~1,700 MB) but is an order of magnitude below what motivated this
investigation and is not being pursued further given the app's established crash-free record;
revisit only if a future run shows the drift compounding lap-over-lap rather than resetting.
