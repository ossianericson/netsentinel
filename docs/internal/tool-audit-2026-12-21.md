# Tool audit — trust week, session 2

Baseline: v2.8.0 (commit 8d694e8), audited 2026-12-21 on Linux (Python 3.13, headless Qt).
Purpose: every number, label and verdict a user sees must be true, findable, and not
contradicted by another page. This file is the work list for sessions 3–8.

## 1. Test baseline (Linux, offline)

`QT_QPA_PLATFORM=offscreen pytest -m "not live and not benchmark and not monkey" -n 2 --timeout=60`

| Collected | Passed | Skipped | Failed | Deselected | Time |
|---|---|---|---|---|---|
| 9,772 | 9,555 | 103 | 1 | 115 | 7 min 18 s |

- The one failure, `test_import_lint.py::test_baseline_unused_globals_entries_are_current`,
  **passes when run alone**, so it depends on test order or parallel runs. Make it independent of order (session 9).
- `test_history_page.py::test_history_refresh_worker_error_still_emits_result` failed once in
  a parallel run (session 3) and passes 3 of 3 runs alone. It's timing-sensitive, so make it deterministic.
- **Session 9, network hygiene (done):** a spy that records sockets, HTTP and ping subprocesses found unit tests
  reaching feodotracker/emergingthreats/netapi (feed downloads; `test_worker_lifecycle` patched the wrong name),
  api.abuseipdb.com, api.macvendors.com, www.google.com DNS and real pings. All are stubbed now. Every subprocess
  Dashboard child fetched Ookla's server list (the speedtest.net ×20 seen in each run); `tests/_hermetic_network.py`
  now stops it in all nine children. **Still open:** the children run the real network logger, connectivity
  check and (lazy-pages child) update check — 1.1.1.1, www.google.com, msftconnecttest, api.github.com.
- **Unmarked network calls:** while the offline set ran, tests reached `www.speedtest.net` (19×) and
  `api.macvendors.com`. Tests that are not marked `live` still make real outbound calls.
  CI has internet, so this is hidden. Mock them or mark them `live` (session 9).
- README badge says **9,785** tests. Linux collects **9,772**. Confirm on Windows CI before
  session 8 changes the badge.

## 2. Verified correctness defects (fix with golden-fixture tests)

Severity: **S1** = a wrong verdict about the user's own network/device; **S2** = a wrong
number or unit; **S3** = wrong text or documentation.

### D1 (S1, fixed in session 3): offenders.json flags common devices as "Google Nest, HIGH risk"
*Session 3:* 23 wrong OUIs and the multicast one removed from offenders.json, 27 from
data/catalogue.json (same defect: `hw_detect` suggested plugins from the gateway OUI). OUIs held by
a brand's owner or contract maker (Cisco/Belkin for Linksys, Pegatron/Sagemcom for Netgear,
Arcadyan/Sercomm/Liteon/Zioncom, Routerboard for MikroTik) are kept and documented in
`tests/test_oui_data_matches_ieee.py`, which now fails on any new mismatch. A golden scan
test proves v2.8.0 rated a real MacBook (`3c:22:fb`, from the repo's own fixtures) HIGH.
OUIs with no IEEE record (e.g. Deco `3c:64:cf`, `60:83:e7`) are kept: absence is not
contradiction, the same rule `mac_registry` uses. Stored wrong vendors self-correct: the
next scan writes the right vendor (`COALESCE(excluded.vendor, vendor)`).
Open for Ossian: the Google entry is HIGH for every Google OUI, including Wi-Fi-only speakers,
displays and cameras that can't inject BPDUs on the wired LAN. An OUI can't tell them apart.

Original finding:
`modules/rogue_device.py` (OUI match, ~line 418) **overwrites** the registry vendor with the
offenders.json vendor and sets its risk level. Checked with the app's own `vendors_agree()`
against scapy's IEEE manuf DB: **31 of 115 OUIs disagree** and 6 have no IEEE record.
Examples of OUIs listed under *Google Nest, HIGH*: Apple `3c:22:fb`, Intel `b8:9a:2a`,
Samsung `4c:bc:a5`, Nintendo `a4:c0:e1`, Sony `9c:5c:f9`, LG `b4:f1:da`/`cc:fa:00`,
Xiaomi `70:3a:51`, HP `70:5a:0f`, D-Link `28:3b:82`, Espressif `34:5f:45` (the chip in
very many smart plugs). Under *Amazon, MEDIUM*: Sagemcom, Cisco, TP-Link and Intel OUIs.
`c3:0e:c4` (Netgear) has the multicast bit set, so it can't be a real OUI.
Consequence: a user's MacBook, Switch or Intel laptop can show as "Google Nest" with
"STP BPDU injection … Risk: HIGH". This is the most damaging defect in the audit.
**Fix (session 3):** correct the list against IEEE data. Belkin and Cisco-Linksys are legitimate for
Linksys, so extend `vendors_agree` aliases rather than dropping those. Then add a test that
fails when any offenders OUI disagrees with IEEE, and validate at load time the way
`mac_registry._validate_against_ieee` already does.

### D2 (S2, fixed in session 4): Bandwidth Usage shows bytes per second labelled as kbps/Mbps (8× too low)
*Session 4:* fixed at the source (`BandwidthSniffer.snapshot` × 8), which also corrects the Network Map overlay (`topology_cytoscape._bw_class/_bw_label` expect bits). Each window is now divided by the measured elapsed time. Golden test: 1,250,000 B in 1 s = 10.0 Mbps, the same as the Live Bandwidth formula.

Original finding:
`modules/bandwidth_monitor.py:131`: `tx_bps = tx_b / window_s`, where `tx_b` is
`len(pkt)` bytes. `ui/tabs_monitors.py:424` heads the columns "TX (kbps)" … "Total (Mbps)" and
divides by 1000 / 1,000,000. The HIGH/MEDIUM thresholds (5000/500 "kbps") are really kB/s.
Live Bandwidth (`workers/iface_bw_worker.py:96`) multiplies by 8 correctly, so **the two
bandwidth pages disagree by 8× for the same traffic.**
**Fix (session 4):** store bits per second, or rename to `*_Bps` and convert in one place. Add a test:
1,250,000 bytes in 1 s → 10.000 Mbps on both pages.

### D3 (S1/S2, fixed in session 5): CVE keyword is built from the whole banner and contradicts its docstring
*Session 5:* the keyword is `m.expand()` of the product+version only, and 7 of 10 golden real-banner cases failed on v2.8.0. Results are worded "possible". **Follow-up (needs a PC with NVD access):** switch from `keywordSearch` to CPE matching (`virtualMatchString` with a product to CPE map), which matches version *ranges* ("before 9.3p2") that keyword search can't. It isn't done here because NVD is blocked in this workspace and the change can't be verified.

Original finding:
`modules/cve_lookup.py::_normalise_service_version` substitutes inside the full string, so
`"SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10"` → `"SSH-2.0-OpenSSH 8.9p1 Ubuntu-3ubuntu0.10"`
(the docstring promises `"OpenSSH 8.9"`), and `"Apache/2.4.54 (Debian)"` keeps `(Debian)`.
NVD `keywordSearch` requires every word, so the most common real banners very
likely return **zero CVEs, shown as clean**. Separately, keyword search can't tell a patched
distro build (Ubuntu backports) from an affected one, so any hit is "possible", never
"confirmed". *Verify on PC with one live NVD query; NVD is blocked from this workspace.*
**Fix (session 5):** return only the product and version capture (`OpenSSH 8.9`). Add golden tests for
the docstring examples plus real banners. Label results "possibly affected, check your vendor's patch
level".

### D4 (S3, corrected in session 3): Full Device Discovery and Devices can show different counts
First version of this finding overstated it. Re-checked:
- Devices is **not** ARP-only. Before each scan `PreScanWorker` pings the local /24 so every
  live IPv4 device gets an ARP entry (it must answer ARP even if it drops ping). Router,
  AP and mesh **hardware plugins** then add display-only rows for clients ARP missed
  (`_apply_mesh_enrichment`: "Mesh-only — not visible to ARP scan"), and the header count
  includes them (`_m1_refresh_scan_summary`).
- Full Discovery assumes the same /24 (`combined_discovery._get_local_cidr`), so the two
  normally agree on a home LAN. They can still differ: timing, devices that sleep, or a CIDR
  the user typed.
- Full Discovery results are never written to the inventory. That is **correct by design**:
  `DeviceTracker.process_scan` is the single writer (`metric_store.py` invariant), and
  `_m1_result["devices"]` is kept "ARP-truth" for ping targets, port-scan targets and reports.
  Merging would break that.
**Fix (done, session 3):** no merge. Full Discovery gets an "In Devices" column (Yes / Only found
here, compared with the Devices table by MAC or IP) and one status sentence when some devices
are missing. It makes no claim before a Devices scan has run.

### D5 (WITHDRAWN in session 5): Network Grade calls downtime "packet loss"
*Session 5:* wrong finding. `network_log_writer._compute_summary` sets `uptime_pct` = non-failed pings ÷ total pings (one ping per entry), so 100 − uptime_pct **is** probe packet loss. No change.

Original finding:
`modules/network_benchmark.py::_score_uptime`: the verdict says
`f"{100 - uptime_pct:.1f} % packet loss"`, but the input is the logger's uptime %, not loss.
**Fix (session 5):** say "offline X % of the monitored time". Test the verdict text.

### D6 (S2, fixed in session 4): "Uptime" counts DEGRADED (slow but reachable) as down
*Session 4:* the queries, REST `/uptime` and the `uptime%[]` trigger now share `metric_store_schema.REACHABLE_STATES`. This **reverses** `tests/test_metric_store.py::test_degraded_not_counted_as_up` (it had no written rationale). The reason is that power-save phones and IoT devices answer in over 150 ms. Still open: alert *resolution* (`alert_engine_cycle`) clears a DOWN alert only on UP, not DEGRADED, while availability_monitor emits RECOVERED on DOWN→DEGRADED.

Original finding:
`metric_store_queries_uptime.query_uptime_pct/query_uptime_table` count only `state='UP'`,
while `availability_monitor` treats `UP` and `DEGRADED` as reachable (`_REACHABLE_STATES`). A
device that answered every ping slowly shows 0 % uptime. Uptime is also counted per sample, not
weighted by time; this is fine at a fixed interval, so confirm the interval is fixed.
**Fix (session 4):** count reachable as up, report slow time separately, and test UP/DEGRADED/DOWN mixes.

### Review items (likely, not yet proven)
- **R1 (done, session 5)** IPv6 "Rogue Router" false positives. Now MEDIUM "IPv6 router (not your main router)". Evidence: the repo's own en-US netsh fixture flags both Deco nodes "(Router)". Follow-up for a PC: escalate to HIGH only when the device is this PC's IPv6 default-route next hop. (`rogue_device._get_ipv6_routers`): any
  non-gateway, non-offenders device whose RA set the neighbour router flag becomes HIGH with
  "Disconnect its Ethernet cable immediately". Thread border routers (Apple TV, HomePod
  mini, Nest Hub) send RAs, often with router lifetime 0. *VERIFY ON PC* with `netsh int ipv6
  show neighbors` on a home with an Apple TV. Likely fix: soften the wording, and treat it as HIGH only when
  the device also hands out a default route.
- **R2 Link-local = HIGH** (`rogue_device`, `169.254.*`): one device that failed DHCP is
  usually a symptom, not a rogue. Suggest MEDIUM and the wording "this device couldn't get an address".
- **R3 (done, session 4)** Bandwidth Usage on a switched network sees mostly this PC's own traffic plus
  broadcasts. The page should say so instead of implying per-device totals for the whole network.
- **R4 Raw worker text**: `"Module 1 error: {exc}"` etc. in `workers/scan_worker.py`. Check that
  every one passes through `worker_error_catalogue` before reaching the screen.

### D7 (S1, found and fixed in session 5): Network Grade averages away a failing check
`network_benchmark.grade` used only the weighted mean, and STP weighs 0.10. Reproduced with the real
function: a rogue STP root bridge with everything else healthy → **A, 90.6, "No action required"**; a
broadcast storm → A 94.4; both together → "B … Good network health. Minor improvement possible".
Now any F caps the score at 79.9 (C) and the verdict leads with "Needs attention: <failed checks>".

### Scores: mostly consistent already
`health_score.network_verdict` is the single "is my network OK?" answer (header, Home card, tray).
The Home card shows that verdict, not the 0–100 health number (that only feeds the sparkline).
Network Grade and the Security Overview grade answer different questions (performance+safety vs
security posture). D7 was the real contradiction.

## 3. Overlapping tools (checked in code)

**Rule from Ossian (2026-12-21):** don't break what works. The overlapping tools are mostly
advanced ones that few users open, so nothing is removed unless the code shows the other tool
does the same job (same inputs, same outputs, same permissions). The default is a cross-link
or a clearer name. A merge keeps every capability and redirects the old nav entry.

| Cluster | What the code actually does | Verdict | Proposal (session 6) |
|---|---|---|---|
| Port Scanner (Analysis) / Port Scan (TCP) (Security) | `PortScanWorker`: TCP connect, no admin / `SYNScanWorker`: SYN, admin | **Duplicate job**, different method; results can differ for the same host | One "Port Scan" page with a mode choice: Standard (no admin) / Stealth SYN (admin). UDP stays separate |
| Devices / Full Device Discovery / IPv6 Devices | ping-sweep + ARP + plugin rows / ARP+ICMP+TCP+mDNS sweep (own table, D4) / NDP | Overlap; differences now explained (D4) | Keep all three; cross-link. Do not merge: Devices list feeds ping, port-scan and report targets |
| Inventory Changes / Network Timeline | device JOIN/LEFT events / the same events + alerts + CVE + speed tests | Inventory Changes ⊂ Timeline | Keep Inventory Changes (it has device filters), cross-link both ways |
| Inventory Changes / Config Snapshots | event log / manual snapshot + diff | **Not** duplicates; the docs describe Inventory Changes as snapshots (wrong) | Fix the docs (S3) |
| Network Logger / Syslog Viewer / SNMP Trap Receiver | Logger includes Syslog and SNMP as sources | Partial overlap | Keep the receivers (they have config), add "also in Network Logger" links |
| Availability History / Uptime & SLA / Monitor Status / Service Heartbeat | per-device RTT+state charts / uptime % table / overview of all monitors / service probes | Availability and Uptime show the same data | Merge Uptime & SLA as a tab of Availability History, or cross-link; decide in session 6 |
| Network Grade / Health Report / Home health card / Security Overview grade / Device Risk Score | `network_benchmark` A–F / `health_score` 0–100 + `NetworkVerdict` / … | Up to **four different scores** for "is my network OK?" | Session 5: one test that builds bad states and asserts no page says "good" while another says "bad" |
| What's Wrong? / Troubleshoot / Root Cause Correlator / Hop-by-Hop Trace / Service Diagnostics | symptom wizard / guided / findings from scan data / MTR / per-service probes | Different entry points, similar output | Make What's Wrong? the front door; others named as its drill-downs |
| Live Bandwidth / Bandwidth Usage / App Traffic | per interface / per device (D2) / per app | Distinct after D2 | Fix units, cross-link |
| Home / Dashboard | landing + next step / tile dashboard | Fine for technical users | Simple view (session 7) leads with Home only |

**Session 6 outcome:** nothing was removed or renamed. Saved pins are keyed by page label, and every overlapping pair turned out to differ in method, permissions or scope:
- Port Scanner (connect scan, 27 ports, no admin) vs Port Scan (TCP) (SYN scan, 229 ports, admin). Results can differ, so both stay, linked both ways. Its range labels were untrue ("Top 1000" = 229, "Common 26" = 27) and now state the real counts.
- Uptime & SLA (percentages) vs Availability History (charts): same data, two views, linked both ways.
- Inventory Changes (device events, filters, Compare Scans, CSV diff) vs Network Timeline (all event sources): linked both ways.
- Syslog Viewer / SNMP Trap Receiver: the help already pointed to the Network Logger.
- CVE Lookup / CVE Tracker: the help already linked them.
- Full Device Discovery help claimed it finds ping-blocking devices the regular scan misses. That's wrong (they answer ARP), so it's corrected.
- Findability: palette word matching + `ui/nav/synonyms.py` took plain-language questions from 7/28 to 28/28 (top three). The IP Calculator / Notifications section moves were **not done**: the palette now finds them, and moving them would change where existing users look.

Original note: Findability: IP Calculator and Notifications sit under *Reports*. Suggested moves: IP Calculator to
*Analysis → Tools*, Notifications to *Automation*. Command palette synonyms come in session 6.

## 4. Public claims vs code (fixed in session 8)

*Session 8 outcome:* every row below is fixed. `tests/test_docs_feature_claims.py` now fails if a menu page has no
feature-reference row under its real name, or if the README tool count differs from the menu. The test badge
is recomputed by `bump_version.py` at release, so it is left to the bump. Checked and found accurate: "no
telemetry" (only local logs use the word), PRIVACY.md's outbound table (Active Connections' ip-api geo
lookup is unreachable, since no caller sets `geo_enrich`; the Network Map's CDN script is a dev-only fallback,
because builds bundle `assets/js`), release verification (SHA256SUMS, cosign bundles, VirusTotal scan in
`release.yml`), REST API off and bound to 127.0.0.1, passwords in the OS keychain. Corrected beyond the table:
README "exact" per-device bandwidth, the Store listing's discovery wording (ARP finds devices; mDNS, NetBIOS
and DHCP name them), and Npcap badges for App Traffic and Bandwidth Usage.

| Claim | Where | Code says |
|---|---|---|
| "68 tools in one app" | README | **75** nav pages (`NavLabel`); feature-reference says Feature Guide has **89 features** |
| "~175,000 lines of Python" | README | 175,554 non-test lines ✔ |
| "9,785 tests" | README badge | 9,772 collected on Linux (check Windows) |
| "Security Audit: all features require Administrator" | feature-reference | Only 6 of 17 are `admin_required` in the nav |
| App Traffic needs Npcap; IoT Behaviour doesn't | feature-reference | Nav flags the opposite (`npcap_required` on IoT, not on App Traffic). Check which is true |
| Network Grade module `risk_scorer.py` | feature-reference | It's `modules/network_benchmark.py` |
| Page names "Overview", "Active Monitors", "Wi-Fi", "Risk Score", … | feature-reference | Nav says Dashboard, Monitor Status, WiFi Networks, Device Risk Score, … |

## 4b. Phase A: correctness of the remaining tools

Every fix has a golden test that fails on the previous code. Severity as in section 2.

### A1 Discover (done, session 10; `tests/test_discover_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A1.1 | S1 | DNS Zone Map | mDNS query header was 24 bytes, not 12 (`b"..." b"..." * 3` repeats the joined literal), so no device could answer. Always "0 services" |
| A1.2 | S1 | Home Automation | 11 OUIs filed under the wrong product, all "high": TP-Link = eero, Samsung = HomePod, Xiaomi = Ring, eQ-3 = Hue, every Apple = HomePod, every Espressif = Shelly. The IEEE guard test now covers this table too |
| A1.3 | S1 | Home Automation | After the first match only listed devices were rescanned. An unconfirmed open port, or the last of several services, renamed the device; an OUI match moved `last_seen` |
| A1.4 | S1 | Network Info (gateway used app-wide) | Windows gateway, DNS and DHCP lease came from the first registry adapter, including disconnected ones |
| A1.5 | S1 | DHCP Leases | Every ARP neighbour carried this PC's lease expiry and DHCP server. dhclient expiry never parsed; unknown was shown as "Permanent" |
| A1.6 | S1 | WiFi Networks | A neighbour's hidden network was called mesh backhaul, "safe to ignore". Same-brand neighbours were left out of co-channel detection. 6 GHz was labelled 2.4 or 5 GHz. "nest" matched "Ernest" |
| A1.7 | S1 | WiFi Networks (Linux, macOS) | nmcli and airport columns misread; own network never known, so "no interference" was unchecked |
| A1.8 | S2 | WiFi Heatmap | Default view averaged every network in range, neighbours included. Reverses `test_interpolate_all_aps_averages` (no written rationale) |
| A1.9 | S2 | 802.11 Monitor | Stop waited for the next frame. Found by the baseline run: `test_wifi_monitor_worker` fails where the process may capture |

### A2 Monitor I (done, session 11; `tests/test_monitor_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A2.1 | S2 | Network Logger (also ISP report, Timeline) | Outage length = failed checks × *mean* interval, so one night asleep multiplied every outage |
| A2.2 | S2 | Network Logger | One interruption counted once per target; "simultaneously" did not look at the time |
| A2.3 | S1 | Uptime & SLA | Row details came from the unsorted list: clicking one device showed another |
| A2.4 | S2 | Uptime & SLA, Service Heartbeat | Text sorting ("9.5%" above "100.0%"), 99.96 % shown as 100.0 %, no hint how much time was monitored |
| A2.5 | S1 | Monitor Status | All tiles drew the same device up/down counts as if they were their own events |
| A2.6 | S2 | Network Logger | Jitter 0 ms from one answer; DNS timed with the 15.6 ms Windows clock; an unreadable file read as 100 % uptime |

Checked and correct: uptime windows are epoch-based, so time zones and DST do not shift them; the DOWN confirmation
state machine; retention (30 days) covers the 30-day window; service status keeps only configured targets.

### A3 Monitor II (done, session 12; `tests/test_monitor2_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A3.1 | S1 | App Traffic | Only the destination port was read, so every download was "Other / Port 5xxxx" on the router's MAC. QUIC, DHCP and IPv6 missing. A device that went quiet kept its last window in the totals all session |
| A3.2 | S1 | Trend Forecasts | Packet loss read a column nothing writes: always "stable at 0.0%". One slow ping = CRITICAL; three samples = "high confidence" |
| A3.3 | S1 | Home "since you were away" | Same column: always "no issues". It also looked at whichever host came first, a sleeping phone included |
| A3.4 | S2 | Syslog Viewer | `Z`/offset dropped (1-2 h off in Europe); any parse failure turned the severity into INFO; app name read as hostname when the sender leaves it out; structured data with spaces, multi-line text and New Year misread |
| A3.5 | S2 | SNMP Trap Receiver | v2c type was the last OID number; trap OID taken by position; MAC addresses as garbage; OIDs from 2.40 up wrong |
| A3.6 | S2 | IPv6 Devices | Multicast groups listed as devices; "Stale (Router)" shown as "(Router)", Linux state "router"; nothing on macOS |
| A3.7 | S3 | Active Connections | UDP filter gave an empty list; Country "…" forever; `fe80::5:443` unreadable |

Loss in A3.2 follows the outage decision: only a miss with an answer on both sides is loss, per hour with at least 10 checks.
None of these tables can be sorted, and their row menus look rows up by key, so nothing to fix there.

### A4 Diagnose (done, session 13; `tests/test_diagnose_tools_golden.py`, `tests/test_traceroute_parse.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A4.1 | S1 | What's Wrong?, Root Cause Correlator | Both `tracert` parsers dropped hops that did not answer, so "likely your ISP" could never fire. Internet down with a working router was reported as "DNS lookup failed on: …" |
| A4.2 | S1 | What's Wrong? | The rule behind it would have blamed the ISP on healthy lines (half the hops silent) and the router whenever it ignores traceroute. Now decided by what answered |
| A4.3 | S1 | Hop-by-Hop Trace | Loss was 0 % on every hop |
| A4.4 | S2 | What's Wrong? | One blocked public resolver = HIGH "cannot resolve domain names" while the PC's own DNS worked |
| A4.5 | S2 | What's Wrong? | With an ISP finding the summary said local hardware "is working correctly" even when a rogue bridge was found |
| A4.6 | S2 | ISP or router test | Router or ISP DNS that ignores ping = fault, with the internet answering. Gateway guessed as .1 |
| A4.7 | S2 | Service Diagnostics | No connection = "check your router's DNS settings"; slow DNS = "failed"; one lost ping of four = "ISP congestion"; hosts under 1 ms or ignoring ping = failed latency; HTTP 503 = "responding normally"; the target answering twice = "routing loop" |
| A4.8 | S2 | DNS Benchmark | System DNS timed from the PC's cache (~0 ms); one packet decided; SERVFAIL/REFUSED counted as fast; alias answers showed no address |

Checked and correct: severity order of findings; recovered alerts are downgraded; the DNS leak verdict compares companies, not addresses.
Tests changed because they pinned the old behaviour: hop lists without the silent hop (`test_locale_independent_parsing.py`),
"keeps the ISP finding" on a line that works (`test_probe_reachability.py`), DNS blamed when plain addresses fail too (`test_service_diagnostics.py`).

### A5 Reports (done, session 14; `tests/test_reports_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A5.1 | S1 | Shareable card | Read `dns_leak.entries`, which does not exist: always fell back to the public IP address, on a card made to be posted |
| A5.2 | S1 | Network Health Report | Export PDF was called without data: "Module not run" in every section under a green verdict |
| A5.3 | S1 | ISP report, complaint, forum post | Outages counted per test address (3 for 1); one silent address or the user's own router counted against the ISP; nothing monitored = "no outages recorded"; "0/100, grade N/A" |
| A5.4 | S2 | ISP report | "First loss at hop 2+ = ISP" (against the A4 rule), `-1.0 ms`, and no caller ever passed loss figures. Now uses Hop-by-Hop Trace's own figures (`hop_loss_rows`) |
| A5.5 | S2 | Network Health Report | Grade chart called a store method that does not exist; Copy Summary copied HTML; Generate Now hung with the schedule off; a report at every start; footer v1.2.0; claimed to email |
| A5.6 | S2 | Network Doc | OS, Role and Last Seen read fields a scanned device lacks; ports of a host never went away |
| A5.7 | S2 | Speed Test | Latency for one server only; averages and time-of-day hint mixed servers, one test made a "pattern" |
| A5.8 | S2 | Shareable card | "No issues detected" when nothing was graded, and after real issues |
| A5.9 | S3 | Scan report export | The 2 MB probe labelled "Download speed" |

Checked and correct: Mbps arithmetic in all three backends; failed tests stay out of history; plan share; server fallback; weekly summary.

### A6 Security I (done, session 15; `tests/test_security1_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A6.1 | S1 | Port Scan (TCP) | `flags & 0x12` is true for RST+ACK: every closed port reported open (confirmed with a real scan: 1 listening, 4 "open"). Fed Risk Score, Security Overview, CVE counts, Network Doc |
| A6.2 | S1 | TLS & Exposure, certificate monitor | `getpeercert()` is empty with `CERT_NONE`: no certificate was ever read (confirmed against a real server) |
| A6.3 | S1 | Login Test | Without paramiko (not in `requirements.txt`) a rejected login was retried per command, up to 17 times, and read as a finished scan |
| A6.4 | S1 | Security Overview | A UDP scan or an untestable host cleared the TCP findings; a failed scan was "fresh" |
| A6.5 | S2 | OS Detection | High confidence for guesses; RST+ACK of a closed port taken as the fingerprint |
| A6.6 | S2 | Port Scanner | A silent device had "No open ports found"; Dropbear named OpenSSH |
| A6.7 | S2 | Login Test | Windows never detected, macOS called Linux, OS version never found, kernel = host name, commented sudo rules flagged, uid 0 filtered before the uid 0 check, dates 1-9 never matched, updates = failed logins |
| A6.8 | S2 | TLS status | Failed checks counted as "expiring soon"; expiring today not counted in the menu badge |

Certificates being readable means new alerts are possible, so factory self-signed certificates on the own network are left out of alerts and findings.
Login Test was run against a real sshd here (right and wrong password, right and wrong key, port closed). None of these tables can be sorted.

### A7 Security II (done, session 16; `tests/test_security2_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A7.1 | S1 | Rogue Bridge (STP) | BPDUs are 802.3 frames (scapy `Dot3`); the detector asked for `Ether` and dropped every one. Its rule would also have called any managed switch "CONFIRMED THREAT". Rogue now = two roots at once, each in 2 or more frames |
| A7.2 | S1 | STP, Storm, ARP, DHCP | `AsyncSniffer.start()` never raises: a capture without driver or rights read as a clean result and as a passed check in Network Grade. `utils_net.capture_failure()` |
| A7.3 | S1 | DHCP Rogue Monitor and watch | No caller passed the expected server, so `is_rogue` was always False and the alert could never fire |
| A7.4 | S1 | Device Risk Score | Nothing fills `DeviceInfo.open_ports`: no open port was ever scored. Primary Finding and Remediation belonged to different findings |
| A7.5 | S1 | Security Overview | "Scan done" was saved without the findings: after a restart 0 findings, grade A |
| A7.6 | S1 | Exposed to Internet | PPPoE and IGD2 routers read as "no rules"; CGNAT was looked for in the public address, where it cannot show; a failed read was an empty list; hand-made forwards were promised away |
| A7.7 | S1 | Weekly exposure check | First port of a device = added device, which the diff ignored; an offline week was saved as "no ports" |
| A7.8 | S1 | Windows Shares (SMB) | Negotiate message declared 144 bytes and sent 104: no host could answer. An answer would have meant "null session allowed". `net localgroup` listed this PC's groups |
| A7.9 | S1 | Cloud Metadata Probe | A token was taken for "IMDSv2 enforced"; one answer marked every device HIGH |
| A7.10 | S2 | Broadcast Storm | "CONFIRMED SABOTAGE" for a brand-flagged device in the top five of a quiet network; own scan counted |
| A7.11 | S2 | ARP Spoof Watch | Empty baseline on Linux and macOS; a new lease during the window was a MAC clone warning |
| A7.12 | S2 | Private Endpoint Check | Expired, wrong name and private CA were all one raw OpenSSL line; platform hint shown as the verdict |
| A7.13 | S2 | Login Test | A login with the user's own key: +35 points, "rotate this password immediately" |
| A7.14 | S2 | Port lists | One list now: `port_scanner.HIGH_RISK_PORTS`; a test keeps every port on it scored |

Checked and correct: threat feed matching (public addresses only, no range wider than /16, strongest feed wins); ARP vetoes for gateway, dual claim and flip-flop.
Live checks: SMB against Samba 4.19; DHCP against dnsmasq, STP and storm frames over a virtual cable (veth) with libpcap.
Tests changed because they pinned the old behaviour: +35 for a login, `net localgroup` in the call list, high-risk ports all in the quick scan.

### A8 Automation (done, session 17; `tests/test_automation_tools_golden.py`)
| # | Sev | Page | v2.8.0 behaviour |
|---|---|---|---|
| A8.1 | S1 | Custom Triggers | `loss%` read the `loss_pct` column, which availability checks never fill: always 0 |
| A8.2 | S1 | Custom Triggers | No data = `uptime%` 0, state "UNKNOWN", and `NOT` of nothing = true: fired for hosts that are not monitored. Ignored maintenance windows |
| A8.3 | S1 | Automation Hooks | Joined/left depended on the alert rules (DEVICE_GONE is off by default) and carried only the MAC. A device that came back never "joined" |
| A8.4 | S1 | MQTT | A second Connect left the first client running under the same client ID: the broker threw them out in turn (confirmed with mosquitto: disconnected at once, for ever) |
| A8.5 | S1 | MQTT / Home Assistant | Only never-seen devices got an entity; after "left" a device stayed off for good. No availability topic. Only new-device alerts were published |
| A8.6 | S1 | Scheduled Scans | Empty baseline at each start: every device "new", plus HIGH RISK |
| A8.7 | S2 | Automation Hooks | Variables were filled in before the arguments were split, so a hostname could add arguments |
| A8.8 | S2 | REST API | `/dashboard` (holds the API key) answered to any host name: DNS rebinding. 99.996 % = 100 |
| A8.9 | S2 | Background checks | One that hit a maintenance window waited its whole interval again (up to a week) |

Checked and correct: maintenance windows are saved from local time correctly (the docstring described the wrong way and is fixed); next run of a daily scan over DST; report schedule and uptime figures; failed speed tests stay out of the API.

### Open from A7/A8
- **MQTT does not work in the installed app**: `paho-mqtt` is in neither `requirements.txt` nor the build. Decided 2026-12-22: added (`paho-mqtt~=2.1` in `requirements.txt` and `NetSentinel.spec`).
- Security Overview: each check costs at most 30 points, so ten open Telnet ports alone still give a C. (done, 4d)
- Nightly and weekly background checks also run at every start of the app.

### Open from A5/A6
- Password login: decided 2026-12-22, key-only. No paramiko in the build, no password asked for or stored.
- Scores and findings stored from wrong port lists correct themselves at the next scan only.
- Nmap XML export states a fixed list of scanned ports. (done, 4d)

### Open from A3/A4
- SNMP informs (v2c) are shown but not acknowledged, so the sender repeats them. (done, 4d)
- `process_monitor.geo_lookup` (ip-api.com over HTTP) has no caller. Remove it, or it may get wired up by mistake. (done, 4d)
- IPv6 Devices has no active sweep on macOS (reads the neighbour table only).
- IPv6 traffic between two global addresses on unknown ports is booked by the lower port, which can pick the router.

### Open from A1/A2
- Decided by Ossian 2026-12-21 and done: an outage takes two misses in a row; a setup SSID never changes the overall verdict.
- Network Info's "Signal" and "SSID" adapter columns are never filled on any platform. Fill or remove (B2).
- After the Devices page clears co-channel flags for mesh units, `plain_verdict` still counts them.
- NetworkManager's percent-to-dBm mapping varies by version; the app uses Windows' formula there, so Linux dBm is approximate.
- `airport` is gone from macOS 14.4 on: WiFi Networks finds nothing there and says to check that WiFi is on.
- No table in `ui/` sorted by number before `SortKeyItem` (`ui/expanding_table.py`). Check the other sortable tables in A5-A8.
- `test_import_lint` needs about 150 s here, so the 180 s limit makes it time out under load: that is the "flaky"
  `test_baseline_unused_globals_entries_are_current`.

## 4c. Phase B: noise and error states

### B1 Alert noise (done, session 18; `tests/test_noise_golden.py`)
- S1: a new install alerted on ONE lost ping. The confirmation (signal quality v2) is behind a flag that is off by default, so only a profile with the flag on had it. The router is always watched, so this hit everyone.
- S1: a router that never answers ping was "went offline", Critical, for every user of such a router.
- S1: UP/DEGRADED changes counted as flapping, and a flapping device's real outage is held back.
- S2: a group outage was never closed (its recovery was dropped by the watch scope) and always blamed the internet. S2: this PC off its network blamed every watched device.
- S2: acknowledging a rogue DHCP server or ARP finding did nothing (different key) and it alerted again every 15-30 minutes.
- S2: nightly/weekly checks and speed tests ran at every start.
- S3: one mesh point down was two alerts; one weak reading or a restart was an alert.
- Kept loud on purpose: every other ping lost still raises "keeps going online and offline"; unreadable history or adapter state never hides an outage.

### B2 Error and empty states (done, session 19; `tests/test_error_states_golden.py`)
- S1: a failed scan read as clean on six pages (CVE Lookup, WiFi Networks, Login Test, Windows Shares, Exposed to Internet, Full Device Discovery). `ui/tabs_helpers.py::scan_failure()` is now asked first by each handler.
- S2: raw exception text reached the user from 12 modules; `modules/error_text.py::reason()` gives the words and logs the original.
- S2: WiFi Networks blamed the WiFi for a missing permission (Windows location access) or a removed tool (macOS 14.4+).
- S3: Network Info's Signal and SSID columns were never filled.

### Open from B1/B2
- An internet outage raises no alert by itself (the router answers, 8.8.8.8 is not a watched device). (done, 4g)
- Availability records every device as DOWN while this PC is off its network, which lowers Uptime & SLA. Only the alerts are fixed. (done, 4d)
- The experimental flag `signal_quality_v2` still differs from what a new user gets. Decide whether it becomes the default or goes. (done, 4g)

## 4d. Phase C: follow-ups (done, session 20; `tests/test_followups_golden.py`)

### C1 Tests, logger, uptime off the network
- S2: every device was stored as DOWN while this PC was off its network, which lowered Uptime & SLA. Such a cycle is not stored at all now (`AvailabilityMonitor(lan_check=…)`), checked before and after the pings because of resume from sleep. Rows from before are not corrected: they cannot be told from a real outage.
- Dashboard children (`tests/_*_child.py`) see a PC that is offline and start no Network Logger (`tests/_hermetic_network.py`, guarded by `tests/test_network_isolation.py`).
- The "flaky" UDP-filter test and the history-page error test were not timing: a thread destroyed while still running aborts the test process (reproduced for the history page; by the code for the UDP page).
- Scaling guard for `missing_from_device_list`. The one in `test_layer_watch.py` was red now and then from noise: both use CPU time and the fastest run, limit 30x (O(n²) is 100x).

### C2 CVE matching
- S1: NVD gives affected versions as ranges, and a keyword search finds only CVEs whose text names the version. `modules/cve_cpe.py` names the product as NVD does and evaluates the ranges on this PC. NVD is asked for a product's CVEs without a version, so nothing depends on how its server reads one, and one request serves every version.
- A product name that finds no CVE at all falls back to the keyword: a wrong name must not read as clean. Vendor names confirmed on NVD pages: openbsd, dropbear_ssh_project, thekelleys, vsftpd_project, f5 (nginx and nginx_open_source), apache is assumed, as are the rest of the table.
- S2: the scheduled re-check got cached answers for as long as the app ran, and read an unreachable NVD as "0 new". S2: CVE Tracker's import blocked the window and did the same.
- Limit: CVEs NVD has not analysed yet carry no ranges and are not listed.
- **VERIFY ON PC:** one live lookup of OpenSSH, nginx, dnsmasq and MySQL (the largest answer).

### Still open
- IPv6 Devices has no active sweep on macOS (needs a Mac to check).
- IPv6 traffic between two global addresses on unknown ports is booked by the lower port.

## 4e. Phase D: first impression (done, session 22; docs, store art and release script)

- **Release page:** the notes ran on into README's "About", donation links and "License" (`scripts/extract_changelog.py`). Fixed, with a test.
- **Store art:** box and poster art had see-through pixels, so the white app name vanished on a light page. Fixed in `generate_store_assets.py`; the app icons made by `generate_icons.py` have the same fault in their thin rings only (not changed: it is the app's own icon).
- **winget text** still promised login tests over SMB, FTP and Telnet. Corrected, and the winget manifest is now part of the retired-claims test.
- README: "latest" chaos run was not the latest; IoT Behaviour and rogue DHCP were not marked as needing admin or Npcap; "contacts outside services only for a feature you use" contradicted the privacy policy.

### Found in Phase D, fixed in session 23 (section 4f)
- **S1: "Send Test Alert" always says "✓ Sent".** The five senders in `modules/notification_channels.py` (webhook, email, Pushover, ntfy, Telegram) catch the error and only log it at debug level, so `_run_test()` never sees a failure. Checked with a server that answers 400, a closed port and an address that is not a URL: "Sent" each time.
- **S1: alerts to Slack do not arrive.** The Notifications page says "Compatible with Slack Incoming Webhooks, Microsoft Teams connectors", but the message has no `text` field, which Slack requires (it answers 400 `no_text`). Discord needs `content`; Teams needs its own format. `ui/help.py` says the opposite of the page.

## 4f. Phase E1: notifications (done, session 23)

Tests in `tests/test_notifications_golden.py`, against real local servers that refuse what the service refuses.

- **S1: "Send Test Alert" always said "Sent".** The page had its own five senders that swallowed the error. They are removed; the buttons use the senders of the router.
- **S1: Slack, Discord and Teams refused every alert.** The format now follows the address (`_webhook_body()`); any other address gets the same JSON as before. A Teams workflow and a private Logic App share one kind of address, so that message carries the card and the plain fields.
- **S1: no ntfy alert was ever delivered.** "—" in the `Title` header raises `UnicodeEncodeError` before anything is sent. Hidden by mocks of `urlopen`.
- **S2: Telegram answered 400** to a message with one "_" or "*" (Markdown). Now HTML, escaped.
- **S2: after a restart the test buttons used an empty password**, because the field shows dots for a secret in the keychain. With honest results this would have read as "not sent" for a channel that works.
- **S2: http:// redirected to https:// counted as delivered**, although the redirect is followed with a GET and no message.
- S3: an earlier success could wipe a later failure from the page after 5 seconds.

Not verified: the real services (no access from the workspace). If an email has several recipients and the server refuses some of them, it still counts as sent.

## 4g. Phase E2: internet-down alert, signal_quality_v2 by default (done, session 24)

Tests: `tests/test_alert_engine_internet.py` (every outage with the setting on and off, through the real monitor, payload, engine and store) and `tests/test_signal_quality_default_golden.py`.

- **New rule `INTERNET_DOWN`** (`modules/alert_engine_internet.py`). The internet monitor reports whether the router answers when every test address failed (`probe_reachability.router_answers`). Asked at that moment instead of read from the home monitor, whose cycle can be a minute behind.
- Silent for: this PC off its network · blocked addresses (web check works) · addresses that never answered · a router that Host Down reports, plus 5 minutes to reconnect · a gap in the checks (sleep) does not count as the second failure.
- It does speak when Host Down cannot: rule off, or no scan yet. The text then says that the router does not answer either.
- After sleep or a restart during the outage the recovery gives no length, because it was not measured.
- **`signal_quality_v2` had lost alerts, found while making it the default:**
  - S1: the edge gate admits one check per outage. If that check fell in a flapping episode, a maintenance window, a cooldown or the first seconds after start, the outage was never told. Now remembered until it is told or over.
  - S2: a connection that loses every other ping raised nothing, because the monitor reported UP for each single loss.
  - S2: one lost ping at the very first check of a device was a Critical alert.
  - S3: no daily reminder, so an outage older than 25 hours no longer counted as an open problem on Home.
- Old Store pictures removed; nothing in the repo used them.

Known and left: a modem that is registered under Hardware and loses power gives its own alert (Infrastructure Unreachable) next to Internet Down. Those are two facts, cause and effect, so both stay.

## 4h. Phase F1 and F2: Windows on GitHub, and the update from v2.8.0 (done, session 25)

**F1** `.github/workflows/branch-windows.yml`, only on `wip/not-released`: read-only token, no secrets, no artifacts, guarded by
`tests/test_branch_windows_check.py`. It rehearses the bump to 2.9.0 in the runner's checkout and runs the suite twice (one process, and four), builds the three
executables and the installer, installs the released v2.8.0, fills in a profile, installs 2.9.0 over it, and starts the installed app
(`tools/installed_app_check.py`, `tools/upgrade_check.py`). A fourth job runs `tests/test_live_services.py`: the real NVD, a public certificate, a PDF through Edge.
- The first run on Windows since v2.8.0: 10,251 passed, 4 failed. All four were tests that assumed Linux. One (Export PDF) opened a real error dialog and waited
  for a click, so in one process the suite never ended. `release.yml` runs it that way: the release build would have stood still there.
- With the four fixed: the commit gate's own command says `[PASS]` on Windows, 10,267 passed. The update from the released v2.8.0 lost nothing and raised no alert.
- The real NVD found the known CVE for old OpenSSH, nginx, dnsmasq and MySQL. For OpenSSH 10.2 it also gave CVE-2008-3844, an entry without a version range: fixed (`tests/test_cve_cpe.py`).
- Edge on Windows printed the report correctly, from a temp folder with `#` in its name.
- Two more tests failed only on a busy machine (a fixed 300 ms wait, a real ping of 254 addresses): fixed.

**F2** `tests/test_upgrade_from_v280_golden.py`. The real v2.8.0 app made the profile in a small home of network namespaces (router, NAS, TV, phone, printer), then the branch
started on it, once with the phone away and once with the internet cut for 4 minutes. Kept: every history row, names, rooms, notes, pins, marks, acknowledgements, rule switches,
passwords, hooks, triggers, windows. Alerts: one Internet Down and one recovery, nothing else. Found and fixed:
- HIGH: `_REENRICH_GENERATION` was not raised with the corrected vendor data, so stored devices kept the wrong brand, role and importance until they were scanned.
- HIGH: channels narrowed in Advanced Routing never got the new Internet Down alert.
- MEDIUM: an old group outage was announced as over, hours late (v2.8.0 never closed one).
- MEDIUM (older): "no rules" for a channel turned into "all rules" at the next start.

**Known and left**
- Device scans on Linux read the `arp` command (package `net-tools`), which newer distributions do not install. Without it a scan finds no device and does not say why.
- When NetSentinel runs as administrator, its database is in the program folder; without admin rights it is in AppData. Someone who switches sees two histories. Same in v2.8.0. (Fixed in session 27, see 4j.)

## 4i. Phase F3 and F4: false alarms in a simulated home, and pictures of every page (done, session 26)

**F3** The real app in a home of network namespaces (router with DHCP and DNS, switch and mesh point sending STP, NAS, TV, printer, camera, plugs, phones that come and go, guests), its clock 120 times
faster: Monday to Sunday (7 alerts and 5 recoveries, all true), then one real fault of each kind. Next to it the real monitor and engine in one process at one check a minute. Golden tests: `tests/test_simulated_home_golden.py`.
- CRITICAL, only in this branch (session 18): every scheduled check (port sweep, CVE re-check, exposure check, speed test) threw its result away with "name 'QSettings' is not defined". `tests/test_undefined_names.py` now looks for such names in the whole program.
- HIGH, also in v2.8.0: the scheduled full scan in Settings never ran (`_start_scan` does not exist; the tests had a stand-in with the same wrong name).
- HIGH: a watched phone "went offline" about 34 times a day while it slept. Phones, tablets and watches now need ten failed checks, any other device is asked three more times before it is called offline, and "back after" counts from the first missed check.
- HIGH: one ARP attack was three alerts, and with a poisoned cache the Critical one accused the real router.
- MEDIUM: Trend Forecasts rated sleeping phones CRITICAL · Settings said "Stopped" for two monitors that run · a scan on Linux without `net-tools` found nothing.
- The same week again with all fixes in: two false "went offline" for the sleeping phone, at night. The three extra pings came only at the first missed check; now at each of the first ten. In 6 simulated weeks per version (in one process, rough Wi-Fi) the phone left 42 times: 45 alerts before, 42 after, and no more alerts for other devices.
- MEDIUM, a fault of the F3 fix itself, never released: those extra pings ran one after the other, so a round with 40 devices gone took 320 s (80 s in v2.8.0) and the alerts came as late. They run side by side now.

**F4** Every page at 1366 x 860 in both themes, empty, filled and failed, with a font of the same widths as Segoe UI. Golden tests: `tests/test_page_faults_golden.py`.
- HIGH: Availability History drew each check 24 minutes wide, which covered short outages, and its uptime was the average of six hosts.
- MEDIUM: Service Diagnostics showed no OK or Failed (all dots in the text colour) · Broadcast Storm and Rogue Bridge said "No storms detected" under a check that had failed · a failed trend analysis read as "No trend data yet" · OS Detection counted devices it could not read.
- LOW: chart titles that could not be read in the dark theme, framed texts in cards, cut-off texts and column titles, -1 ms, an alert text that made the page scroll sideways, a start card below the edge of the window.
- Settings (added afterwards, light and dark). LOW: the keyboard shortcuts were too dim in the dark theme (3.0 to 1), a text named an "Alerts" tab that does not exist, "Start time (today)" for a time that counts every day. The pictures also showed a fault of F4 itself, never released: labels without a frame painted over the line under a card's title.
- 25 golden test files were run on the code from just before their own fix. Only counter-examples pass there (what must stay as it was). Tests of functions that did not exist yet fail there by nature, which proves less.

**Known and left**
- A mesh point is watched only when it is registered under Hardware or marked "Alert on this device"; found by a scan alone it gives no alert (RULE-ALERT3).
- A second STP root raises no alert by itself; Rogue Bridge (STP) and the overall verdict show it at the next scan.
- During an ARP attack that drops the traffic, Host Down for the router comes and goes next to the ARP alert.
- A click in the side menu opens its page after 120 ms. If the app is frozen for that long and the user opens something else meanwhile, the older click still wins. Seen only in a test on a starved event loop.
- The strip at the top of Home is dark in the light theme too, on purpose (`tests/test_home_session_widgets.py`), but its small monitor names are hard to read there. Same in v2.8.0; a choice for Ossian.
- The first nightly port sweep on a new install can run before the first scan, with no device to sweep; the next one is a day later.

## 4j. Phase F5 and F6: random use for hours, and a review of everything changed (session 27)
Tests: `test_long_run_golden.py`, `test_lost_worker_golden.py`, `test_home_monitor_golden.py`, `test_wiring_golden.py`,
`test_one_place_for_data_golden.py`, `test_failed_saves_golden.py`, `test_refused_secrets_golden.py`,
`test_full_disk_golden.py`, `test_plugin_wizards_golden.py`, `test_settings_survive_a_restart_golden.py`,
`test_capture_process_golden.py`, `test_report_email_worker.py`, additions to `test_error_states_golden.py`, `test_palette_plain_language.py` and `test_utils_net.py`.

A script inside the real app clicks, types, opens menus and dialogs, switches themes and answers questions, in the
simulated home with devices that come and go. It records unhandled errors, freezes with the place where the app was stuck,
memory, threads and handles. At first it kept every thread alive to go on after a fault; the crash on Availability History
came to light only when that safety net was taken away.

| Run on the finished code | Time | Actions | Crashes | Memory at the end | Closing the app |
|---|---|---|---|---|---|
| Before the last fixes, with the net | 2 h 18 min | 24,244 | 0 | 1.45 GB | |
| Seed 9 | 30 min | 8,227 | 0 | 943 MB | 3.8 s |
| v2.8.0, seed 9, "Get Plugins" left out (with it: gone after 325 s) | 29 min | 2,534 | 0 | 1,199 MB | 1 thread left at the 3 s limit |
| Seed 33, without the net | 14 min | 6,381 | **1** | | |
| Seed 41, without the net, crash fixed | 45 min | 20,386 | 0 | 1.19 GB | 3.0 s |
| A PC that refuses half of the time (below), seed 91 | 30 min | 12,900 | 0, two unhandled errors, fixed | 1,059 MB | 3.0 s |
| The same, seed 101 | 25 min | 10,604 | 0 | 988 MB | 3.0 s |
| The same on the final code, seed 117 | 21 min | 10,359 | 0 | 958 MB | 1.9 s |

Memory grows by about 10 MB a minute at 450 actions a minute, less than in v2.8.0. An app that only runs in the tray grew by
19 MB a day, without end; since the last leak was found (below) it stays level after the first day (466 MB on Tuesday
morning, 473 MB on Thursday morning).

**Found and fixed**
- HIGH, also in v2.8.0: **no alert without a scan.** The monitor for the home devices started after the first scan of a
  session and checked only what that scan had found. A known home, a watched NAS, nobody presses Scan, NAS off for 30
  minutes: not a word, in both versions. And a scan while a watched device was off dropped it, so "back online" never came.
  The router, the mesh points and the watched devices are now checked from the start and after any scan. To add no false
  alarm, a device counts only where a stored scan saw it together with the router this PC is behind now. Checked in the real
  app: one alert and one recovery without a scan, a recovery after a scan while the NAS was off, silence during a visit to
  another network with the same addresses, and an alert again back at home.
- HIGH, also in v2.8.0: the app ended without a word when a background thread was deleted while it ran. Five places:
  Refresh on Availability History, Verify this fix on What's Wrong?, the follow-up check when a monitored service goes down,
  and the plugin list and the device login window closed too early. (Measured: a thread without a parent survives when its
  last reference goes, once its first line has run. Deleting it, or the window that owns it, is what ends the app.)
- MEDIUM, also in v2.8.0: a cancelled run answered the next one. On What's Wrong? the old check stopped the new one and went
  back to the start page (and Cancel froze the window for 3 seconds); in Lab Mode, Hop-by-Hop Trace and Port Scanner the old
  result landed in the new exercise or table.
- MEDIUM, also in v2.8.0: green tiles on Monitor Status after a check that could not run; the WiFi name and signal columns of
  Network Info always empty; Port Scanner silent about a name it cannot look up.
- MEDIUM, also in v2.8.0, macOS: one device in three missing from every scan (hardware addresses without leading zeros).
- MEDIUM, also in v2.8.0: Stop on Port Scan (TCP) did nothing. A capture stopped in its first second ran on until the app was
  closed.
- MEDIUM, faults of the F3 fix itself, never released: a watched phone split a total outage into one message per device,
  and a second batch of devices a minute later replaced the group before it, so its devices came back one message each.
- MEDIUM: the scheduled scan (which works since session 26) started at wake-up before the network was back.
- LOW: Ctrl+K found nothing for a question with a question mark or with "Wi-Fi".

**When the PC says no.** The clicker's disk, password store and helper programs had always said yes. In a second round they
refused half of the time, and errors were collected instead of ending the run.
- HIGH, also in v2.8.0: **a second, empty database.** The app keeps its files next to the program when it can write there.
  An administrator can write to Program Files, so one start as administrator made a new database and settings file there,
  and from then on the two kinds of start showed two histories. (Known since session 25 and left, because moving data is
  risky.) Nothing is moved now either: an installed app never starts such a file there, and one that is there stays in use.
  Same for scan plugins, which a normal start could not add after one start as administrator. In the macOS app the
  database was inside the app itself, so every update threw it away.
- HIGH, also in v2.8.0: **the app closed itself when something was refused.** Saving a lab report, the card or the network
  document to a folder that is gone; opening a report that no program opens; a report folder that cannot be made; a Windows
  settings page that is blocked; a password store that refuses (none on a small Linux desktop, locked, or a text too long
  for Windows) when a notification token, the AbuseIPDB key or the REST API key is saved or shown; a full disk with App
  Traffic, a logged hardware plugin or an alert escalation running, or at one of six edits by the user; a very long name for
  a scan plugin. Four more saves failed without a word. All say what happened now, and a refused secret works until the app
  is closed.
- HIGH, also in v2.8.0: **a full disk emptied what the user made.** Custom Triggers, Automation Hooks, map positions and
  heatmap surveys were written over the old file. Measured on a full disk of 128 KB: one more trigger, and 0 of 12 were left
  after a restart; 12 of 12 now. The new text goes to a file beside it, which then takes its place.
- MEDIUM, also in v2.8.0: a password store that was locked at the start counted as empty, and the next change on
  Notifications or Threat Intel deleted the password in it.
- MEDIUM, also in v2.8.0: the wizard for a hardware plugin wrote over a finished plugin of the same name, a quote in a name
  made a file that Python cannot read, and "Open in editor" ran the file on a Windows PC with Python.
- LOW, also in v2.8.0: "2 alerts acknowledged" after a write that failed; the lab report was offered in the program's own
  folder; Settings told everybody to copy the database from one Windows folder, while the app was running.

**Does a setting survive the next start?** Every switch, list, number and text field in the app was changed (282), with a note
of what each one stores; then the app was started twice and compared.
- HIGH, also in v2.8.0: with AbuseIPDB switched on, every start **deleted the stored key**: the page ticked the box first,
  and ticking it saved the key field, which was still empty.
- MEDIUM, also in v2.8.0: the time of the weekly digest and the hour of the daily briefing went back to the default at every
  start, for the same reason. (The third card of that page had been repaired earlier, with a comment that explains it.)
- MEDIUM, also in v2.8.0: "Apply Settings" of the automatic reports lasted until the app was closed. Reports that had been
  switched off were written again, every day, into the default folder.
The rest holds. Of 979 buttons and all menu entries, none that can be seen is without a function.

**Linux only: a scan that found the router and nothing else.** The last simulated week missed the two guests on Saturday.
The scan at that hour had found one device, like 4 of the 12 scans of that week, and one or two in each week before it.
- HIGH on Linux, also in v2.8.0: every scan starts two captures (STP, broadcast traffic) in a process of their own. On Linux
  that process was a copy of the running app, with a copy of every pipe that another thread had just opened to start a
  command. Such a command could not end before the capture did: `arp` ran into its 10 s limit, and pings waited 5 or 10 s.
  The captures start as a fresh process now, as they always did on Windows and macOS. 15 scans in a row with a new phone
  before every third one: before, 13 were held up and 2 found only the router; now none. The packed Linux program was
  built and scanned with the same result.
- MEDIUM on Linux, also in v2.8.0: the app has two settings files there, because its name is written once in small letters.
  Eight places read from one what is stored in the other: logging of the 5G modem, the mesh router and hardware plugins
  never ran, and What's Wrong? always said that the logger had never been started. A test now holds each setting to one file.

**Slow places.** Every freeze over 0.8 seconds of the last click runs was read, and the program was searched for network
calls, programs and waits on the window's own thread.
- HIGH, also in v2.8.0: **Inventory Changes froze the app.** The table was built row by row, and each new row moved the
  status dot of every row below it. The simulated week (15 devices) writes 1,173 changes; 936 took 1.4 seconds and 3,000
  took 36, at every refresh, 15 seconds apart. Built in one go: 1.2 seconds for 3,000. And only when something changed:
  every refresh also went back to the top of the list and closed the details the user had open.
- MEDIUM, also in v2.8.0: **a second of standstill every minute** in a home with 30 devices: Uptime & SLA added up 30 days
  after every check, also while it was closed. Only while it is open now.
- MEDIUM, also in v2.8.0: **"Email me this report" was useless.** The report is a web page and was sent as plain text, so the
  reader got its source. And it was sent by the window's own thread: a mail server that does not answer froze the app. Since
  nobody could read it, nobody had checked its numbers: recoveries counted as alerts, solved CVEs as CVEs. All corrected.
- MEDIUM, also in v2.8.0: **the app in the tray needed 19 MB more every day.** The internet check every 30 seconds made a
  new thread object, and a new class for it, and the window kept them all: 20,000 a week. One object does it now.
- LOW, also in v2.8.0: running a service check again while one was running froze the window for 3 seconds.

The click runs always had a young database, so every page was opened once more with a year of data (33 devices, 30 days of
measurements, 235 MB) and every time range on it, in both versions. Freezes of half a second or more, on this slow PC:

| | v2.8.0 | now |
|---|---|---|
| Inventory Changes, 30 days (5,276 changes) | 51 s, and again at every refresh (up to 109 s) | 3.5 s, once |
| Availability History, 7 days / 24 hours / 12 hours | 29 s / 4.9 s / 3.0 s | 3.3 s / 0.5 s / under 0.5 s |
| Any page, once a minute | 1.0 to 1.3 s | none |
| Uptime & SLA, when opened | (always up to date) | 1.4 s |

Five tests read the whole program for the refusals: every save dialog reports a failure, and no file, program, password-store or
database call that the window makes, through any number of module functions, is unprotected.

**Review of the diff since v2.8.0**: all 158 changed app files, 6,316 added lines. Of 3,732 changed statements, 402 (11 %)
were run by no test, 300 (8 %) after a click run was added; that list was read, and the risky ones were driven with known
data on the real window. Old trigger expressions were tried in both versions: no difference. No page costs more processor
time than in v2.8.0.

**Do the tests notice?** One thing at a time was turned around, 462 times, on lines changed since v2.8.0, and the tests of
that module were run. The alert engine is well guarded. Unguarded were the final lines of the DHCP and STP checks, the
decision between router and provider, hidden networks on macOS and Linux, and "no data" in an OR trigger: tests added, the
code was right. What is left are constants in tables and text limits.

**The tests among each other**: run in two random orders, 10,810 passed each time. Three tests depended on what an earlier
file had left in the settings or had imported first, two compared single calls of a few microseconds, and one ended a thread
by force, which made a later test crash. All could turn the parallel Windows job red for no reason, and one did. They stand
on their own now.

**Left as it is**: the menus behind a right-click are kept until the app is closed (a few KB each); scapy writes
"Bad file descriptor" to the exceptions log when a capture ends at the wrong moment, without effect; a theme change takes
about a second after the start, and 7 to 10 seconds in this workspace once every page has been opened, in v2.8.0 too;
Export PDF keeps the window waiting while Edge prints (2 to 4 seconds; the button says "Generating…"); `Port Scan (UDP)`
cannot be stopped, but takes under a minute. While nothing can
be written to the disk, the app says that monitoring is failing and raises no alert for a device. LLDP switch discovery
never starts, because it waits for an adapter name that nothing sets (no text promises it). A laptop that gets the very same
address in another network with the same range is not noticed as moved. A phone that takes a new private address and gets
the same IP can be called an ARP spoof, if the watch listens in the minute in which this PC still remembers the old one: a
known owner and an unknown newcomer is what an attack looks like (`test_owner_seen_recently_stays_uncertain_warning`).

## 4k. Phase G1 and G2: the first ten minutes, and everyday use (session 28)
Tests: `test_first_ten_minutes_golden.py`, `test_first_run_walk.py`, `test_internet_state.py`, `test_small_windows.py`,
`test_theme_change.py`, `test_startup_profile.py`, `test_everyday_golden.py`, `test_uptime_summary.py`, `test_https_trust.py`,
`test_report_pdf_worker.py`. New tools: `tools/first_run_walk.py`, `tools/startup_profile.py`, `tools/sandbox_app.py`.

**G1, the first ten minutes.** A script starts the real app in an empty profile, as an ordinary user, and presses what a new
user presses: tour, first scan, Devices, What's Wrong?, theme, Settings, second start. It writes down every pop-up, every
verdict and every layout fault. Findings and start times: `first-run-plan-2026-12-17.md`, "Phase 5 — result".

**G2, one question and one answer.** A database with a year of a home (33 devices ever seen, 15 there today) was opened on
every page and in every report, and every number was compared:

| The same home, the same moment | Before, also in v2.8.0 | Now |
|---|---|---|
| Devices | 19 on Uptime & SLA, 15 on Availability History, 21 in the status report, 33 on the card, in the weekly summary and on the browser dashboard | One count each for "on the network" and "checked today", the same everywhere |
| Average uptime | 92.4, 91.8, 93.3 and 93.9 % | One figure, from one function |

- MEDIUM, also in v2.8.0: sleeping phones read a red "DEGRADED", and "Critical" in every weekly report. They read "SLEEPS" and
  are not rated; their figures stay.
- MEDIUM, also in v2.8.0: **`Inventory Changes` was a list of noise** (its first page: slow answers and missed pings). It opens
  with who joined and who left, and says how many other events it holds back (Ossian's choice between three pictures).
- MEDIUM, also in v2.8.0: "View" on an alert did nothing in `Inventory Changes` for every device that has a name.
- MEDIUM, since v2.6.0: the first start after an update from before that version reported every guest of the past year as
  gone, all on one day.
- MEDIUM, also in v2.8.0: the daily "all quiet" message said "0 devices". It called a method that the store does not have, and
  the test's stand-in had the same wrong name.
- MEDIUM, also in v2.8.0: Help & Reference, the page for a newcomer: 20 of 21 lines under "I want to…" ended in "…", the
  walkthrough began with "Run as Administrator" and named buttons and pages that do not exist.
- LOW, also in v2.8.0: Export PDF kept the window waiting while Edge printed; events were shown as "192.168.1.30 LEFT".

**G2, What's Wrong? read by a newcomer.** Every symptom was run in the simulated home with a real fault behind it.

| Internet cut | Before | Now |
|---|---|---|
| "I can't connect at all" | 107 s, three findings for one fault | 44 s, one answer that names the line or the router |
| "Everything is slow" | 174 s | 112 s |

- MEDIUM, also in v2.8.0: "no broadcast storms, no network loops" after a check that looks for neither. It lists what it checked.
- MEDIUM, also in v2.8.0: one lost ping in two minutes was "the internet link keeps dropping", also while web pages opened.
- MEDIUM, also in v2.8.0: a dead DNS server was called "no internet connectivity".
- **HIGH on some PCs, also in v2.8.0: public sites that Python does not trust yet.** Windows fetches a root certificate only
  when its own code needs it. Until then threat lists, the update check, the download test, a mail server and other web
  requests failed on a certificate, and What's Wrong? called it lost packets and sent the user to the ISP. (Known since
  session 1 of this release, but fixed for one check only.) Every verified connection trusts certifi's list as well now.

A busy day (60 times faster, one phone new, router off once) gave three messages, all true: router off, router back, one new device.

**What only Windows showed.** On a PC without threat lists, `Threat Intel` asked for the time stamp of the first day of 1970, which
Windows refuses: an unfinished page and an error in the log for every new user. And `Devices` fitted its columns to the window once, on a
fast machine before the menu and the scroll bar had taken their room, so the verdict could be out of sight at 1280 px; it was so on every
machine for a user who opened `Devices` while the first scan ran. Both were written in this session and found by the check on GitHub
before the release. The scripted walk now also reads the app's logs, and runs on GitHub's Windows, on its real screen with its own
fonts: 75 pages opened, no error, five tour cards and one question ("Scan this network?", because GitHub's network is a large one).
In that window, 1024 px wide, `Uptime & SLA` lost the end of a sentence; it is shorter now.

**Left as it is**: the dots in the side menu keep the green of the old theme until the page behind them reports again; "WORST DEVICE"
names a device also when all are at 100 %; laptops and TVs that are switched off read "DEGRADED", because the app cannot know that
they were; What's Wrong? does not mention a device that is known to disturb the network; Copy Summary, and opening Uptime & SLA,
take about a second with a year of data; a change of theme takes 7.5 to 9.4 s on GitHub's Windows once every page is built, about as
long as in the workspace, where v2.8.0 needs it too. "Changing the theme…" is shown meanwhile.

## 5. Can't be tested in this workspace (VERIFY ON PC)
Npcap capture pages (Broadcast Storm, STP, 802.11, ARP Spoof, IoT, Bandwidth Usage capture),
netsh firewall block, WLAN API scans, toasts, the Windows service, Store/MSIX startup task,
live NVD/macvendors/speedtest calls. From A1/A2: gateway, DNS and DHCP lease on a PC with a disconnected adapter or
VPN; mDNS discovery through Windows Firewall; a 6 GHz network in `netsh`; whether Windows rescans between heatmap samples
(the page warns when every signal is identical). Every patch notes which of its changes need a PC check.
