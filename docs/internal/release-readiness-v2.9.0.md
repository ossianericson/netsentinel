# v2.9.0: ready to release?

Checked 2026-12-22 on `wip/not-released` (sessions 22 to 24). **Not yet.** The code is finished; what
stands between the branch and `/bump` is the checks that only a Windows PC can do.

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

**CI has never run on this branch, and no test has run on Windows since v2.8.0.** That is why the first "must" is the test suite on the PC.

## Must before `/bump`

- [x] **Fix first (code):** "Send Test Alert" and alerts to Slack, Teams and Discord: fixed in session 23 (audit, section 4f)
- [x] **Code of session 24:** internet-down alert, `signal_quality_v2` by default, old Store pictures removed (audit, section 4g)
- [ ] **0. Send Test Alert on every channel you use** (Slack, Teams, Discord, ntfy, Telegram, Pushover, email): the message arrives and looks right. Once with a wrong address: "Not sent" and why. The real services could not be reached from the workspace
- [ ] **1. Test suite on Windows:** `python tools/run_test_suite.py` says `[PASS]`, except `test_whats_new_version`, which turns green with the bump
- [ ] **2. Build the installer and start the installed app.** Then connect MQTT / Home Assistant from it: the library is new in the build
- [ ] **3. Port Scan (TCP) on the router and one PC, through Npcap:** only really open ports. Then Device Risk Score, restart, and Security Overview still has its findings
- [ ] **4. Rogue Bridge (STP), Broadcast Storm, ARP Spoof Watch, DHCP Rogue Monitor** on the home network: no alarm. They really detect now, so this is where a false alarm would come from. Once more without admin rights: "could not run"
- [ ] **5. TLS & Exposure** with a public site and the router: dates filled in, no alert for the router
- [ ] **6. CVE Lookup live** with OpenSSH, nginx, dnsmasq and MySQL: results appear, a current version gets few or none. Once with the internet off: it must not say "No CVEs matched"
- [ ] **7. What's Wrong? → "No connection"** with the modem's cable out (names the ISP or line) and with Wi-Fi off (names the router)
- [ ] **8. A few days of normal use with alerts on**, in a fresh profile: silence unless something is really down. In those days: **modem's cable out for 5 minutes** (one Internet Down alert after about 2 minutes, one recovery; with the modem under Hardware, unplugging its *power* also gives its own alert), **router off for 3 minutes** (one alert and one recovery for the router, no Internet Down), and **Wi-Fi off for 10 minutes** (no alert, no device loses uptime)
- [ ] **9. Export PDF, and the ISP report** after a few rounds of Hop-by-Hop Trace: complete and readable
- [ ] **10. A look at every changed page** (UI sign-off has not happened since session 10): DHCP Leases, WiFi Networks, WiFi Heatmap, Uptime & SLA, Monitor Status, Home Automation, App Traffic, Trend Forecasts, Active Connections, Hop-by-Hop Trace, What's Wrong?, Service Diagnostics, Network Health Report, Network Doc, shareable card, TLS & Exposure, OS Detection, Security Overview, Login Test (no password field), Help → What's New, Notifications → Alert Rules (Internet Down is first in the list, and on)
- [ ] **11. `pip-audit` again.** If pillow still has no fix, decide to release with it: the commit gate stops on it
- [ ] **12. Monkey test**, clean, 30 minutes or more. Then `git checkout main`, `git merge --ff-only wip/not-released`, `/bump 2.9.0`

## Nice to have (can follow in a 2.9.1)

**Same day as the release, no code**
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
- [ ] Laptop on another network: no alert
- [ ] DNS Zone Map mDNS through Windows Firewall · whether Windows rescans between heatmap samples
- [ ] SNMP trap receiver with a device that sends informs · IPv6 router flag with an Apple TV or HomePod
- [ ] Security Overview's red menu text in the Everyday menu: a choice to make
