# v2.9.0, released as v2.9.1: ready to release?

**Released on 2026-12-24 as v2.9.1** (`94686ba`).

Checked 2026-12-22 to 24 on `wip/not-released` (sessions 22 to 28). **Yes, by Ossian's decision of 2026-12-24:** release without
waiting for the PC, and run the 30 minutes of random use (RULE-CHAOS1) afterwards. The boxes without a tick below were open at the
release. They are the first thing to do after it, on the released version.

## What was checked here

| Check | Result |
|---|---|
| `main` can take the branch without conflicts | Yes, `main` is still at v2.8.0 |
| Rehearsal of `bump_version.py 2.9.0` in a throwaway copy | Passes: 17 of 17 version tests, every version file updated |
| Full test suite on that copy (Linux) | 10,072 passed, 103 skipped, **none failed**, `test_whats_new_version` included |
| Full test suite again after session 24, before the bump (Linux) | 10,196 passed, 103 skipped. `test_whats_new_version` red as expected; one outdated copy of the privacy policy found by the suite and fixed after it |
| Internet Down in a small real network (real pings: line cut, router off, this PC unplugged) | One alert and one recovery for each, never two, and none for this PC's own cable |
| ruff, import lint, mypy (both runs), docs site with `--strict` | Clean |
| App start (`--smoke`, `debug_launch.py`, offscreen) | OK |
| `pip-audit` | **1 open:** pillow 13.0.0, CVE-2026-137940, no fixed version listed. It is in `ImageMath`, which NetSentinel's own code does not use |
| CHANGELOG, README summary, in-app What's New, Store text | Rewritten for users, within the Store's limits |
| Text of the release page | Was wrong (ran on into "About" and "License"), fixed |
| Full test suite on Windows, on GitHub (session 25), bumped to 2.9.0 | `tools/run_test_suite.py` says `[PASS]`: 10,267 passed, none failed |
| Installer on Windows, on GitHub | Builds. The released v2.8.0 installed and used, 2.9.0 installed over it: window opens, no crash, no row, name or setting lost, no new alert. Uninstall removes the app |
| Update from v2.8.0 in a small real network (phone away, internet cut for 4 minutes) | One Internet Down and one recovery, nothing else. Four faults found and fixed (audit, section 4h) |
| Real CVE database, public certificate, PDF through Edge (Windows, on GitHub) | All work. One wrong CVE for new OpenSSH versions fixed |
| A week of normal life in a simulated home, real app, clock 120 times faster (session 26) | 7 alerts and 5 recoveries, all true: the watched phone left five times and came back, and two guests' phones were new. Nothing while this PC slept, was off Wi-Fi, the switch restarted or the internet hiccupped |
| The same week again, all fixes in (session 26) | Two false "went offline" for a sleeping phone, now fixed: in 6 simulated weeks, 42 alerts for 42 real departures |
| The week once more, with the Linux fix (session 27), and three days of it on the final code | 12 of 12 scans complete. Five departures and five returns of the watched phone, two guests' phones new, no crash, closed in 0.3 seconds. One alert too many: a phone that took a new private address and got the same IP was called an ARP spoof. That is possible only in the minute in which this PC still remembers the old address; at 120 times the speed that minute lasts two hours, so on a real network it is rare (audit, section 4j, "Left as it is") |
| A year of data in a home with 33 devices: every page, every time range, both versions (session 27) | Two pages froze v2.8.0 for half a minute to two minutes, and every page for a second once a minute. The longest is 3.5 seconds now, once, for 5,276 rows |
| Memory of an app that only sits in the tray (session 27) | Grew by 19 MB a day without end, in v2.8.0 too. Now 466 MB after one day and 473 MB after three |
| The Linux download, built here and started in the simulated home (session 27) | Starts, scans, finds all 15 devices, no crash. A Linux-only fault made some scans find the router and nothing else; fixed |
| Alerts without a scan (session 27, real app, simulated home) | A watched NAS off for 30 minutes and nobody pressed Scan: one alert, one recovery. v2.8.0 and the branch before session 27: nothing. A scan while it was off: the recovery still comes. The PC on another network with the same addresses: silence, and at home again it works without a scan |
| Random clicking for hours (session 27) | 45 minutes and 20,386 actions without a safety net: no crash, no unhandled error, closed in 3 seconds. Five ways to end the app by accident found and fixed, all in v2.8.0 too (audit, section 4j) |
| The same with a PC that refuses (session 27): full disk, password store, saves, missing programs | 76 minutes and 34,000 actions in three runs, no crash; the last two without one unhandled error. Many more ways to close the app by accident found and fixed, and data that a full disk destroyed |
| Does every setting survive a restart? (session 27) | 282 controls changed, app started twice, compared. Three groups of settings were undone by every start, the AbuseIPDB key was even deleted; fixed |
| One real fault of each kind in the same home (session 26) | One alert each, and one recovery where there is one: internet, router, watched NAS, watched mesh point, watched phone, unknown device, second DHCP server. The ARP attack is one ARP alert (three before session 26); because the attacker drops the traffic, the router really comes and goes, and Host Down says so each time |
| Every page in both themes: empty, filled, failed (session 26) | Pictures signed off by Ossian on 2026-12-23. 20 faults found and fixed (audit, section 4i) |
| Everything on Windows once more, on GitHub (session 27, `2fadaa0`) | All four jobs green: 10,971 passed, none failed, in one process and in parallel; installer, update from the released v2.8.0 with nothing lost, a fresh install started as administrator, uninstall, CVE database, certificate, PDF through Edge |
| Full test suite after session 27 (Linux) | 10,919 passed, 104 skipped; only `test_whats_new_version` red, as expected before the bump |
| `pip-audit`, 2026-12-23 | Unchanged: only pillow, no fixed version |
| The first ten minutes of a new user, by script, at 1366 x 728 and at 150 %, light and dark, with and without internet (session 28) | No wrong verdict, no cut-off text, no second pop-up. What it found is fixed (audit, section 4k) |
| A year of data: does every page and report give the same answer? (session 28) | It does now. Before, one home had four different numbers of devices and four of uptime |
| What's Wrong? with the internet cut (session 28) | One answer after 44 s (three after 107 s before) |
| The first start on GitHub's Windows, by script, on its real screen of 1024 x 720 (session 28) | 75 pages opened, no error in any log, window usable after 6 to 7.5 s, five tour cards and one question. One button 7 px too short at that width |
| Everything on GitHub on the bumped code (session 28, run 51570051715, `e3e7d68`) | Windows, in one process: 11,170 passed, none failed. Installer, update from v2.8.0, uninstall, CVE database, certificate, PDF through Edge: passed. The release's own steps on macOS and Ubuntu, build included: passed. In parallel: one of 11,170 failed, a test that looked at the very moment its stand-in ended. After this run only three test files and this folder changed |
| The same suite in shuffled order, and with four times more test processes than cores (session 28, Linux) | 11,111 passed, 106 skipped. Under that load only tests that measure a few milliseconds fail |
| The first release run of v2.9.0 (run 51579571024, `301eb96`) | **Published nothing.** Linux was built. On Windows one test of 11,170 failed: its helper prints a "✓", and the release leaves Windows' own character set as it is, while the branch check had set UTF-8. So the check was not the same as the release, and this table said that it was. macOS got no machine at GitHub. The test is fixed, and the check now uses the release's own command and settings. The corrected release has the number 2.9.1, because the tag v2.9.0 could not be moved: the workspace may push branches only, and Ossian had only his phone |
| The release run of v2.9.1 (51599339324, `94686ba`) | Passed and built on all three systems: Windows 11,170 tests, macOS and Linux 11,110 each, none failed. The Mac build needed four attempts, because GitHub had no machine free. Ten files published; VirusTotal: 0 of 93. The two Linux programs downloaded again: checksums right, they say 2.9.1, the app starts. winget: microsoft/winget-pkgs pull request 516409. The branch check on the same code (51612336736): all six jobs green |
| Dependabot | No open security alert. Pull requests 61, 62, 64 and 65 are in this branch; 63 (`apm-cli`) waits, see below |

The Windows check runs by itself on every push to this branch: Actions → "Branch check (Windows)". It has no Npcap, no Wi-Fi, no home network and no screen to judge by; those stay on the PC.

## What only the PC can tell

- [x] **Fix first (code):** "Send Test Alert" and alerts to Slack, Teams and Discord: fixed in session 23 (audit, section 4f)
- [x] **Code of session 24:** internet-down alert, `signal_quality_v2` by default, old Store pictures removed (audit, section 4g)
- [ ] **0. Send Test Alert on every channel you use** (Slack, Teams, Discord, ntfy, Telegram, Pushover, email): the message arrives and looks right. Once with a wrong address: "Not sent" and why. The real services could not be reached from the workspace
- [x] **1. Test suite on Windows:** done on GitHub in session 25, `[PASS]`
- [ ] **2. MQTT / Home Assistant from an installed app: connect once.** Done on GitHub: the installer builds, the installed app starts, the MQTT library is in it, and the update from v2.8.0 keeps everything
- [ ] **3. Port Scan (TCP) on the router and one PC, through Npcap:** only really open ports. Then Device Risk Score, restart, and Security Overview still has its findings
- [ ] **4. Rogue Bridge (STP), Broadcast Storm, ARP Spoof Watch, DHCP Rogue Monitor** on the home network: no alarm. They really detect now, so this is where a false alarm would come from. Once more without admin rights: "could not run"
- [ ] **5. TLS & Exposure with the router:** dates filled in, no alert. (A public site: done on GitHub)
- [x] **6. CVE Lookup live** with OpenSSH, nginx, dnsmasq and MySQL: done on GitHub, the known CVE is found for each. New versions get 2 to 30, none from before mid-2025 but one that was never fixed. "Internet off" is covered by `tests/test_error_states_golden.py`
- [ ] **7. What's Wrong? → "No connection"** with the modem's cable out (names the ISP or line) and with Wi-Fi off (names the router)
- [ ] **Scheduled full scan** (Settings → Scheduled Scan): set it a few minutes ahead once; a scan starts by itself. It never did in v2.8.0 and earlier
- [ ] **An alert without a scan:** start the app, do not press Scan, wait two minutes, switch off a device you watch ("Alert me if this device goes down"; not a phone, it gets ten minutes). One alert after two to three minutes. Then press Scan while it is off, and switch it on: "back online". With a phone: about ten minutes after it left
- [ ] **Start as administrator** (right-click → Run as administrator), after a normal start: the same devices, names and history. If they differ, v2.8.0 has made a second database: look for `NetSentinel.db` in `C:\Program Files\NetSentinel`. Each start keeps its own then; to use one, close the app and delete (or rename) that file and `NetSentinel.ini` next to it
- [ ] **8. A few days of normal use with alerts on**, in a fresh profile: silence unless something is really down. In those days: **modem's cable out for 5 minutes** (one Internet Down alert after about 2 minutes, one recovery; with the modem under Hardware, unplugging its *power* also gives its own alert), **router off for 3 minutes** (one alert and one recovery for the router, no Internet Down), and **Wi-Fi off for 10 minutes** (no alert, no device loses uptime)
- [ ] **9. Read one Export PDF** (the window stays usable while it is made)**, and the ISP report** after a few rounds of Hop-by-Hop Trace: complete and readable. (That Edge prints the PDF: done on GitHub)
- [ ] **10. A look at every changed page**: the pictures of session 26 cover text, numbers and layout in both themes. They are signed off (2026-12-23). Glance at these on the PC (real fonts and Wi-Fi data): DHCP Leases, WiFi Networks, WiFi Heatmap, Uptime & SLA, Monitor Status, Home Automation, App Traffic, Trend Forecasts, Active Connections, Hop-by-Hop Trace, What's Wrong?, Service Diagnostics, Network Health Report, Network Doc, shareable card, TLS & Exposure, OS Detection, Security Overview, Login Test (no password field), Help → What's New, Notifications → Alert Rules (Internet Down is first in the list, and on)
- [ ] **Is the plugin list public?** Settings → Community Plugins, Hardware → Browse and Recon Plugins → Get Plugins read it from `github.com/netsentinel/netsentinel-plugins`. The account is Ossian's (confirmed 2026-12-23), but the repository could not be found from outside it. Open `https://raw.githubusercontent.com/netsentinel/netsentinel-plugins/main/registry.json` in a private browser window: text means fine, "404" means that every user gets an error there
- [x] **11. `pip-audit` again:** 2026-12-24, still only pillow without a fixed version. Decided: release with it. `ci.yml` and the commit gate leave out this one number (`--ignore-vuln CVE-2026-137940`) until there is a fix
- [ ] **CodeQL:** GitHub → Security → Code scanning. The list could not be read from the workspace, and CodeQL runs on `main` only, so this code gets its first scan with the release
- [ ] **12. Monkey test**, clean, 30 minutes or more (`tools/run_all_monkey_tests.ps1`). Not run before the release; the random clicking of session 27 in the workspace (34,000 actions without a crash) does not replace it, because it was not Windows

## Nice to have (can follow in a later version)

**Same day as the release, no code**
- [ ] Dependabot closes pull requests 61, 62, 64 and 65 by itself once the branch is on `main`. 63 (`apm-cli` 0.42.0): update the standalone `apm` on the PC to the same version first (`apm self-update`), or every bump rewrites `apm.lock.yaml` back and forth
- [ ] New screenshots and GIF (`screenshot-shot-list.md`), GitHub "About" text, social preview, Store art
- [ ] Post three or four good first issues

**Pages with fewer users, or a small effect if wrong**
- [ ] Exposed to Internet on the real router · Windows Shares against a Windows PC and a NAS · Login Test with a key against Linux and Windows
- [ ] App Traffic with a video playing: downloads on the right device, QUIC named
- [ ] WiFi Networks with Windows location access off, and with a 6 GHz network · Network Info WiFi Signal and SSID
- [ ] Network Info gateway with a disconnected dock, Wi-Fi or VPN · DNS Benchmark on a VPN
- [ ] CVE Tracker → Import from Scan: the window stays usable
- [ ] Automation Hook on "device left" with a phone · Custom Trigger with `loss%`
- [ ] Restart the app: no port sweep or speed test before it is due
- [ ] Laptop on another network: no alert, also where that network uses the same addresses as home. At home again: a watched device that goes off is reported without a new scan
- [ ] AbuseIPDB key, weekly digest time and report schedule: set once, restart, still there
- [ ] Hardware → New Plugin → Open in editor: an editor opens, no black window flashes by
- [ ] Home → "Your Network Last Week" → Email me this report, with your mail account: a readable page arrives, and the window does not stand still. The card shows once a week
- [ ] Port Scan (TCP), full range, then Stop: it stops within seconds and keeps what it found
- [ ] A switch or mesh point off, with several devices behind it: one message, not one for each device
- [ ] A scheduled scan that came due while the PC slept: it starts once the network is back, and reports no device as gone
- [ ] DNS Zone Map mDNS through Windows Firewall · whether Windows rescans between heatmap samples
- [ ] SNMP trap receiver with a device that sends informs · IPv6 router flag with an Apple TV or HomePod
- [ ] Security Overview's red menu text in the Everyday menu: a choice to make
