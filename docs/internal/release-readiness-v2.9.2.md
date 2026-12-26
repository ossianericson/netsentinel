# v2.9.2: what was checked before the release, and what was not

**Released on 2026-12-26, 08:50 UTC** (`c192d7c`), on Ossian's word, with sessions 1 and 2 of the refinement plan. As with v2.9.1, the 30 minutes of random
use (RULE-CHAOS1) and his checks on the PC come after it. The boxes below were open at the release. Nothing may claim that they
were done.

## What was checked

| Check | Result |
|---|---|
| Full test suite, Linux, in one process as the release runs it | 11,316 passed, 106 skipped, none failed |
| Full test suite on GitHub (run 51871380059, `5309b2b`, bumped to 2.9.2 in the runner) | Windows in one process and in parallel, macOS (11,315 passed) and Ubuntu: none failed |
| All of this once more on the bumped code | Run 51908508632, `35fbda6`: all six jobs green |
| Setup on GitHub's Windows | v2.9.1 installed and used, v2.9.2 installed over it while it runs, then again with the background service running: nothing lost, no crash, no new alert, the service is back. An update that cannot replace the program leaves the version before working. Uninstall leaves nothing in the program folder |
| Setup with a service that holds its file for three seconds (Wine) | First install, update, update while running, failed update, uninstall: the service is stopped, started again and removed |
| Size and start, same machine, v2.9.1 and v2.9.2 | Setup 439 and 158 MB. Start picture after 13.0 and 1.8 to 2.3 s, window open after 21.8 and 9.5 to 11.2 s. On a faster machine 19.5 and 7.4 to 9.4 s |
| Store package | Builds with the script that the release uses, 220 MB |
| macOS | The app starts out of its zip file, both maps draw, 192 MB to download |
| Router integrations | The packed Linux program showed the devices of all eight that Ossian does not own, each from a simulated router on its usual port and through its real library. **No real router** |
| The release run (51915066245) | Passed and built on all three systems. The Mac build needed a second attempt, because GitHub had no machine free. Ten files published, VirusTotal: 0 of 93, winget pull request microsoft/winget-pkgs#517884. Setup, Store package, Mac and Linux files downloaded: checksums right. The Linux programs start and say 2.9.2, the Store package is 2.9.2.0 |
| ruff, import lint, mypy (native and win32), app start | Clean |
| `pip-audit` | Only pillow's CVE-2026-137940, no fixed version; NetSentinel does not use that part |

## What only the PC can tell

- [ ] **1. Chaos run:** `tools\run_all_monkey_tests.ps1 -Duration 1h`. Its row goes into `docs/chaos-testing.md`
- [ ] **2. The update of a real installation** from v2.9.1: the app opens, history, names and settings are there
- [ ] **3. Shut the PC down with the app in the tray:** no "closed unexpectedly" at the next start
- [ ] **4. Deco and ZTE cards:** the same values as before. Then on each card once a wrong password, Save, copy what the card says,
  and within a minute "Re-enter Password" with the right one. These two still try a refused password every few minutes, because
  their exact answer is not known here
- [ ] **5.** The boxes that are still open in `release-readiness-v2.9.0.md`
