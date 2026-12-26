# v2.9.3: what was checked so far, and what was not

**Released on Ossian's word of 2026-12-26 ("do release and send tags").** In it: sessions 3 (what a device is) and 4 (buttons
that can be trusted) of the refinement plan, and point 0 of session 5 (the network log and the background service). Points 1 to 10
of session 5 are written but were not through all checks, so they stay on the branch; 11 to 13 are open. The boxes at the end are
open. Nothing may claim that they were done.

## What was checked

| Check | Result |
|---|---|
| Full test suite, Linux, in one process as the release runs it (`08d99b6`, bumped to 2.9.3 in a copy) | 11,513 passed, 106 skipped, none failed |
| The same with point 0 of session 5 (`fd6da87`, bumped to 2.9.3 in a copy, two processes) | 11,543 passed, 106 skipped, none failed. Its twelve tests of the log and both in the real window fail on v2.9.2 |
| The new tests on the code of v2.9.2 (sessions 3 and 4) | 118 of them fail there, so each one watches something that was wrong |
| Everything on GitHub (run 51962836529, `4fa4919`) | All seven jobs green: the suite on Windows in one process and in parallel, on macOS and on Ubuntu; the CVE database, a public certificate and a PDF through Edge; Setup; the background service |
| 50 typical home devices through a real scan | 50 named right. v2.9.2: 21 right, 21 unknown, 8 wrong |
| Update of a used profile from v2.9.2, with the real app | Nothing lost, nothing overridden, no new alert. The PC with an ASUS board and the iPhone that is a Mac are corrected, the type that the user chose stays |
| Every button of every page in the real window, at 1366 x 728 and 1280 x 672 | None looks the same on and off, no Stop is on at rest, none is twice as high as its neighbours, every start button is on the screen. v2.9.2: 543, 7 and 36 of 641 buttons (hidden ones counted too), and 16 start buttons off the screen |
| Start and Stop with the real background threads (eight tools: by itself, with Stop, twice in a row) | Always in the state that is true |
| Pictures of the changed pages, light and dark, 1366 x 728 and 1280 x 672 | Looked at. The text checks that need Segoe UI ran here too, with a stand-in font |
| Setup in that run | v2.9.2 installed and used, v2.9.3 over it while it runs, with the service, then again, a failed update, uninstall, a fresh install as administrator, Store package: all as before |
| ruff, import lint, mypy (native and win32), app start without a Qt warning | Clean |
| `pip-audit` | Only pillow's CVE-2026-137940, no fixed version; NetSentinel does not use that part |

## Once red, cause not found: the background service

In run 51953584766 the service was "Stopped" three minutes after Setup had started it. Nothing said why. No code of the service had
changed, and the runs before and after it were fine. So the check has a new job: a newly written copy of the program is installed
and started again and again. 68 of 68 starts worked, in 1.5 to 2.2 s, on a busy PC in 6 to 16 s (Windows gives a service 30 s). When
it happens again, the log says what Windows and the service wrote about it (`tools/service_check.py --tell`).

Reading the code for it brought up four real faults, all of them in v2.9.2 too. They are the first point of session 5 in the plan:
the service empties the day's log at every start, writes to a hidden folder after twelve hours, does not end properly when Windows
shuts down, and the logger, also the one in the window, ends for good when its file is open in Excel for a moment.

## What only the PC can tell

- [ ] **1. `Devices` at home, compared with what you know:** every name, type and maker. This decides whether session 3 is done
- [ ] **2. `Speed Test`:** start button, gauge and results on your screens without scrolling, "Last run" right after a test
- [ ] **3. Start and Stop through Npcap:** `Bandwidth Usage`, `ARP Spoof Watch`, `802.11 Monitor`: Stop is on only while it runs
- [ ] **4. `Config Snapshots`:** if you use a baseline with "Config Drift", set it again once
- [ ] **5. The update of a real installation** from v2.9.2: the app opens, history, names and settings are there
- [ ] **6. Chaos run:** `tools\run_all_monkey_tests.ps1 -Duration 1h`. Its row goes into `docs/chaos-testing.md`
- [ ] **7.** The boxes that are still open in `release-readiness-v2.9.2.md` and `-v2.9.0.md`
