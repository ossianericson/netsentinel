# Product surface audit: NetSentinel compared with other apps — 2026-12-08

Status: **DRAFT for owner review.** Read-only audit: no code, setting or database row was
changed. It follows the [alert model audit](alert-model-audit-2026-12-07.md), which compared
how alerts are surfaced with Fing, Deco, eero, ASUS and UniFi and shipped as v2.6.0. This one
applies the same method to the rest of the product: device inventory, Home, the scores, speed
test, troubleshooting, history views, the security audit area and navigation.

## Status — 2026-12-09

Step 3 is **closed**. Steps 4 and 5 wait for the owner's decisions D-A to D-E.

| Step | What shipped | Commits |
|---|---|---|
| 3a | Network Grade and the ISP report quote a Speed Test, never the Health Check's 2 MB probe; the forum post too; Download "Fix this" runs the check it is graded on | `3247c7d`, `b8eef5b`, `c79f6e1` |
| 3b | Download is scored as % of the plan speed, or of the median of the last 10 tests | `d634402` |
| 3c | Plan speed asked once; % of plan on the tile and chart; ISP report, complaint and forum quote it; Settings card "Internet plan: speed and data cap". Also: Run Speed Test no longer starts a full network scan | `51d3ea2`, `daa01f9` |
| 3d | Pinned server shown with Unpin, and named when it is missing from the nearby list; hollow chart markers for other servers, server on hover; rank, monthly average and both speed-drop checks compare against the same server once it has enough tests | `add91e7` |

**Owner decision for 3d, overriding S2 below:** no auto-pin. The server is pinned only by
the user's click; "pin the most-used one" is dropped.

**Finding — the 2 MB probe.** The grade used to read the Health Check's 2 MB download probe,
which reads ~60 Mbps on a ~490 Mbps line. With that fixed, a second problem showed: the
repo-root DB has tests of ~150–300 Mbps on every server since 12-06 (~490 Mbps in September),
so a rolling median follows the line down and calls the slow line "usual". Only a plan speed
catches that, which is why 3b prefers it.

**Open item, left alone on purpose:** `modules/root_cause_correlator.py` (the "Download speed
very low" finding and the `download_mbps` metric, ~lines 362 and 452) still reads the probe.
Its floor is < 5 Mbps, so the probe's under-reading cannot raise a false finding there.
Grade and the ISP report also keep comparing across all servers (`download_reference()`); the
plan speed covers them.

## 0. Summary

NetSentinel can do more than any app it is compared with here. On a home network it gives
**less usable answers** than Fing or a mesh-router app, for three reasons. None of them is a
missing feature:

1. **The device is not the unit of the app; the tool is.** Every comparable app opens a device
   when you click it, and lets you name it and correct its type on that screen.
   NetSentinel opens Port Scan (TCP) on double-click. It has no device page. Rename and "Override
   Device Type…" exist only on *Inventory Changes*, an event log in the Monitor section. On the
   reference network **0 of 46 devices have a name, 0 have a type override, and 0 are watched**.
2. **The summary numbers do not reflect the network.** Network Grade has been **A in all 16
   runs over six months**. One of those runs measured 1 of its 8 checks and still said
   "performing excellently across all measured dimensions". A failed speed test is stored as
   0 Mbps with a 1,800,000 ms ping. History mixes 11 test servers in 5 countries. The
   "promised download speed" the user can enter is used by nothing that judges speed.
3. **74 pages where comparable apps have 3–4 tabs.** At least 6 history views, 5 overview
   surfaces, 2 adjacent symptom pickers, 2 port scanners and 2 CVE pages overlap. There is no
   separation between everyday and expert tools, so a home user's first screens are crowded and
   the expert's tools are hard to find.

Ranked findings (§2 has the evidence for each):

| # | Pri | Finding | Smallest fix |
|---|---|---|---|
| G1 | P1 | Network Grade gives an A on 1 of 8 checks and has never been anything but A | No letter below a coverage floor; count unrun checks against the score |
| S1 | P1 | A failed speed test is saved and charted as a measurement | Store a failure as a failure; exclude it from history and medians |
| D1 | P1 | Double-clicking a device opens Port Scan (TCP), an admin tool | Double-click opens the device (existing popover or new page, D4) |
| D2 | P2 | Devices menu offers Geolocation and AbuseIPDB for LAN addresses | Hide both for private addresses |
| D3 | P1 | Naming and type correction exist only on Inventory Changes; 0 of 46 used | "Rename…" and "Change type…" on the Devices menu; Name column first |
| D4 | P2 | No device page: one device's data is spread over 7 pages | One device view built from existing data (needs go-ahead: new surface) |
| D5 | P2 | `is_authorized` cannot change (setter has no caller); no "new device" review | Decide: wire "Mark as known", or drop the column |
| D6 | P2 | Passive classifier still assigns "Router / Gateway" to consoles and Chromecasts | Continue the identity program; route corrections to D3 |
| S2 | P2 | Speed history mixes servers (169–488 Mbps in 6 minutes on one line) | Pin a default server; mark server changes; compare like with like |
| S3 | P2 | Promised plan speed is stored but judges nothing | Ask once at the first test; show results as % of plan |
| G2 | P2 | Four headline scores answer overlapping questions | One score on Home; name the question each one answers |
| H1 | P2 | Home builds ~30 blocks; the grade and Scan button come after ~20 of them | Fixed order: status → action needed → 3 cards; one slot for one-time notices |
| F1 | P2 | Two symptom pickers side by side (Troubleshoot 8 tiles, What's Wrong? 5) | One entry: What's Wrong? takes Troubleshoot's tiles |
| M1 | P3 | Six overlapping history pages | Timeline as the one history view, with filters; per-device history in D4 |
| A1 | P2 | 74 pages in 9 sections, no everyday/expert split | Progressive disclosure behind a flag (decision D-A) |
| T1 | P3 | First-run tour still promises outage alerts via Notifications (stale since v2.6.0) | Reword steps 3 and 5 |
| SEC1 | P3 | Security audit is 17 pages; comparable apps show one findings list | Security Overview as the single entry; tools under it |

P1 = shows the user something false or sends them somewhere wrong. P2 = a core flow is
materially harder than in comparable apps. P3 = consistency.

## 1. Method and limits

| Source | What it gave |
|---|---|
| **read** | The code at the cited line |
| **DB** | `%LOCALAPPDATA%\NetSentinel\NetSentinel.db`, opened `mode=ro`, data 2026-06-09 → 2026-12-07 |
| **replay** | `python tools/identity_replay.py --days 30` on that DB |
| **web** | Vendor documentation and vendor blog posts, listed per area with dates |

Limits:

- **Page-visit counts were not used.** `usage/visits/*` in the registry is dominated by the chaos
  harness (Protocol Visualizer 2,783, IP Calculator 1,140, Home 13,947), so it cannot show what
  the owner uses. This is the same contamination the alert audit found in the rule switches.
- **Nothing was checked in the running app.** Home layout positions in H1 are from build order
  in `ui/pages/home_page.py`, not a screenshot. The alert audit's live check independently found
  a card "about 1.5 screens down Home", which is consistent with H1 but does not measure it.
- **Competitor evidence is uneven.** `help.fing.com` refuses automated fetches (HTTP 403); Fing
  facts come from Fing's own blog posts (2022–2023) and search-result text of the help pages.
  Product layouts change; each source is dated where the date is known. Claims about a
  competitor are limited to what a cited page says.
- **One network.** Every measurement is from one home network (46 devices, 5G modem, Deco
  mesh). Numbers show that a failure happens, not how often it happens elsewhere.

## 2. Findings by area

### 2.1 Device inventory — the device is not the unit of the app (D1–D6)

**What NetSentinel does**

| Task | Where it is | Evidence |
|---|---|---|
| Click a device | Double-click → fills the SYN scanner host and navigates to **Port Scan (TCP)** (admin required) | read `ui/tabs_scan.py:257-264` |
| Right-click a device | Port Scan · Show on Geolocation Map · Check IP (AbuseIPDB) · Wake-on-LAN · (CVE Tracker) · Alert me if this device goes down · How to Fix · Copy ×3. **No rename, no type change** | read `ui/tabs_scan.py:315-351` |
| Rename a device | "Label Device" on **Inventory Changes** (Monitor section, an event log) | read `ui/pages/inventory_page.py:1215,1266` |
| Correct a device type | "Override Device Type…" on **Inventory Changes** | read `ui/pages/inventory_page.py:1905` |
| See one device's facts | Devices row; `DevicePopover` (only from Connections, Log Hub, CVE, Threat Intel tables); Availability History; Uptime & SLA; Inventory Changes; CVE Tracker; Port Scan | read `ui/widgets/device_popover.py` docstring |
| Approve a new device | Not possible: `set_device_authorized()` has **no caller**; the column defaults to 1 | read `modules/metric_store_writes_device.py:338`, grep |
| Devices table columns | IP Address · Hostname · MAC · Vendor · Risk · Device Type · Node · Band · Verdict — **no Name column, IP first** | read `ui/tabs_scan.py` header labels |

**What the data shows** (DB, `known_device`, 46 rows):

| | Count |
|---|---|
| `custom_name` set | **0** |
| `room`, `notes`, `tags` set | 0, 0, 0 |
| `device_classification_overrides` rows | **0** |
| `alert_opt_in` set (watched) | **0** — the v2.6.0 model alerts on nothing but the gateway and mesh |
| `is_authorized = 1` | 46 of 46 |
| `hostname` empty | 29 of 46 |
| Typed "Router / Gateway" | 6 — a PS4 (.68), a work laptop (.65), a Samsung TV (.63), and three others; the network has one gateway |

Device identity itself has improved a lot since the August baseline
(`docs/spikes/device-identity-baseline.md`):

| Metric (replay) | 2026-08-08 baseline | Last 30 days |
|---|---|---|
| `class_changed` per device-day | 7.08 | **0.017** |
| No-op share | 47.5 % | 0 % |
| Confidence coverage | 0 % | 78.4 % |
| `device_type` agrees with newest event | 23.1 % | 69.8 % |
| IPs claimed by >1 MAC | 7 | 8 |

Of the 13 remaining disagreements, 6 have a newest event of **"Router / Gateway"** for a device
that is not one: three Chromecasts, a PS5, the Deco node and a Games Console→Router event on
12-05 10:49 (source `passive`). The passive classifier is still producing that label. Separately,
`hostname_sync` reset the same six devices to "Unknown Device" and reclassified them three times
between 09:07 and 09:10 on 12-05, so something sets the type back to Unknown between syncs.

**What other apps do**

| App | Click a device | Name / type | New device |
|---|---|---|---|
| Fing Desktop | Opens a Device Detail Page: name, model, OS, icon, online status; quick actions to change icon, flag "important", see the device's "complete timeline of registered events"; sections for network setup (IP, MAC, first seen), device, OS, protocols; tools (open ports, ping, traceroute, Wake-on-LAN, state-change notification with a custom offline timeout) | Edit name and location on the device page; "Did we get it right?" — No → pick the right device or suggest a change | "Confirm the device as yours"; confirmed/unconfirmed devices count in the Security Score |
| Firewalla | Device page per device | Names set in the app; list searchable by name, MAC, IP, local domain | **New Device Quarantine**: new devices land in a Quarantine group, with an optional alarm; "Leave Group" releases them |
| Zenarmor (OPNsense) | — | — | Notification bar on Devices to **acknowledge** new devices; mark trusted/untrusted, singly or in bulk |
| TP-Link Deco | Client management in the Network tab | Unknown devices shown as "unknown"; can be added to a deny list | New Device Alerts toggle (alert audit §2) |

Sources: [Fing — A Redesigned Device Detail Page for Fing Desktop](https://www.fing.com/?p=1359)
(Nov 2022, updated Feb 2023); [Fing — Device Recognition](https://help.fing.com/hc/en-us/articles/26228162005916)
(search-result text; host refuses fetch);
[Fing — Introducing the new Security Score](https://www.fing.com/news/introducing-the-new-security-score/) (May 2022);
[Firewalla — New Device Quarantine](https://help.firewalla.com/hc/en-us/articles/21303115295891-New-Device-Quarantine-Newsletter-Sept-20-2023) (Sep 2023);
[Firewalla — Device Names](https://help.firewalla.com/hc/en-us/community/posts/360014838434-Device-Names);
[Zenarmor — Acknowledging new devices](https://www.zenarmor.com/docs/opnsense/devices/acknowledging-new-devices);
[TP-Link — Unknown device on the Deco app](https://www.tp-link.com/it/support/faq/3405/).

**Principles drawn from it**

1. A click on a device opens that device. Tools (port scan, ping, WoL) are actions *on* the
   device page, not the destination of the click.
2. Naming and type correction are done where the device is listed, and are prompted.
3. The device's own history is on its page.
4. New devices are reviewed once ("is this yours?"), and that answer is kept.

**Gap and proposals**

- **D1 (P1).** Double-click lands a home user on an admin-only security tool. Smallest diff:
  open `DevicePopover.show_for(ip)` (already built, already used on four other pages) instead
  of navigating to Port Scan; keep Port Scan as a menu action.
- **D2 (P2).** "Show on Geolocation Map" and "Check IP (AbuseIPDB)" are always offered, but
  every Devices row is a private address, which neither service can answer for. Hide both when
  `ipaddress.ip_address(ip).is_private`.
- **D3 (P1).** Add "Rename…" and "Change type…" to the Devices menu, calling the existing
  `_DeviceLabelDialog` and `_TypeOverrideDialog`. Show a **Name** column first
  (`get_device_display_name()` already resolves custom name → hostname → type → vendor, RULE-ALERT3).
  This is also the cheapest way to fix D6 for a given user: a correction outranks the classifier.
- **D4 (P2, new surface — needs go-ahead).** One device view (drawer or page) built only from
  data the app already stores: identity and name editing, watch switch, availability sparkline
  (`device_state`), events (`device_events`, `device_event`), IP history, open ports, CVEs,
  actions (ping, port scan, WoL, open in browser). This would let Inventory Changes go back to
  being an event log.
- **D5 (decision D-B).** `is_authorized` is a dead column that the web dashboard still reads
  (`modules/web_dashboard.py:171`). Either wire a "Mark as known" review for new devices (a new
  feature, so it needs an explicit request) or remove the dashboard's use of it.
- **D6.** The "Router / Gateway" mislabels belong to the Device Identity program, not here.
  Recorded so that program can pick them up: 6 of 13 current disagreements, source `passive`.

### 2.2 Scores and grades (G1, G2)

**What NetSentinel does**

Network Grade (`modules/network_benchmark.py`) scores up to 8 dimensions and takes the weighted
mean **of the dimensions it has**. Unrun dimensions are left out of the denominator
(lines 380-470). The A-band verdict is fixed text: "Your network is performing excellently across
all measured dimensions. No action required." A coverage note is prefixed when dimensions are
missing.

`grade_result` (DB), all 16 rows:

| | |
|---|---|
| Grades stored | **A ×16** (scores 96.2–100), 2026-06-23 → 2026-12-05 |
| Runs with 1 of 8 checks | 2 (2026-07-22 01:44 and 08:29) — "A — 1 of 8 checks available (… weren't run). Your network is performing excellently across all measured dimensions" |
| Latest (12-05 10:08) | A, 100, 6 of 8 — Download Speed listed as not run; a speed test ran at 10:09 |

Over the same months the alert audit measured 22 alerts a day and the modem logged ~46 signal
episodes. The grade did not move.

Download is scored on fixed bands: ≥ 100 Mbps scores 100 (lines 228-240), whatever the line is
supposed to deliver. On this line (median 567 Mbps), the 12-05 result of 214 Mbps — 38 % of the
usual speed — would score 100. The Dashboard's explanation of the same dimension says
"Measured download bandwidth compared to your plan speed" (`ui/pages/overview_page.py:393`),
which the code does not do (`network_benchmark.py:224`: "not ISP plan speed").

The user can see four headline scores: **Network Grade** (A–F, Home hero), the **ambient health
score** (0–100, green/amber/red, `modules/health_score.py`, Home health card), the **Security
Overview grade**, and **Device Risk Score** per device. Their names do not say which question
each one answers.

**What other apps do**

- **Fing Security Score**: a scale from "Unsecure" to "Secure". Checks the user has not set up
  **count against the score**: a free account "can only reach less than half" of it. Each part
  of the score is an action (enable new-device notifications, confirm devices, schedule the
  router vulnerability test). [Fing, May 2022](https://www.fing.com/news/introducing-the-new-security-score/)
- **Microsoft Secure Score**: shown as points achieved out of points possible; each action is
  worth ≤ 10 points; a risk you accept earns no points.
  [Microsoft Learn](https://learn.microsoft.com/en-us/defender-xdr/microsoft-secure-score)
- **Fing Overview** shows *one* Security Score card next to devices and last speed test.
  [Fing App 12.0, Mar 2023](https://www.fing.com/news/fing-app-12-0-available-now)

**Principles:** a score shows its coverage; an unmeasured part never raises the grade; the
headline verdict never claims more than was measured; one score per question.

**Proposals**

- **G1 (P1).** (a) No letter grade below a coverage floor (suggest 4 of 8). Show "Not enough
  data — 3 of 8 checks" with buttons that run the missing checks. (b) Count a missing
  dimension as unknown in the headline ("A on 6 of 8 checks"), never "all measured
  dimensions". (c) Score download against the user's plan speed when set (S3), otherwise
  against the user's own 30-day median, not fixed bands. (d) Fix the Dashboard text in
  `overview_page.py:393` to match whichever rule ships. A RULE-SURF1 case: a grade that cannot
  fall reads as "checked and fine".
- **G2 (P2).** Keep the four, but give each a question as its title on screen: "How well is
  the internet working?" (Network Grade), "Is anything wrong right now?" (health),
  "How exposed is the network?" (Security), "Which device is riskiest?" (Risk Score). Home
  shows one headline. Decision D-C picks which.

### 2.3 Speed test and ISP evidence (S1–S3)

**What NetSentinel does** (`speed_test`, 34 rows, DB):

| | |
|---|---|
| Failed test saved as a result | 2026-10-01 19:19 — **0.0 Mbps down, 0.11 up, ping 1,800,000 ms** (30 min), server PVDataNet |
| Validation before saving | None: `_on_result_ready` and `scheduled_speed_test.run` save whatever the backend returns (`ui/pages/speed_test_page.py:1399`, `modules/scheduled_speed_test.py:66`) |
| Servers used | **11**, in Sweden, Italy and Czechia (ORELSOFT.cz: 56 Mbps) |
| Same line, same evening (10-14) | 18:34 Tele2 **169** · 18:39 Obenet **488** · 18:40 Telenor **409** Mbps |
| Per-server medians | Telenor 594 (n=16) · Tele2 510 (n=5) · Telia 534 (n=3) · Obenet 492 (n=2) |
| Promised plan speed | Settings → "Internet Plan" (card described as a data-cap setting) → `traffic/plan_speed_mbps`. **Read only by the weekly report card**, to print "(plan: N Mbps)" (`modules/weekly_report.py:55`). Not read by Speed Test, Network Grade or `modules/report_isp.py`. Unset on this machine |

The stored history is read, unfiltered, by the Baseline Speed Drop alert baseline
(`modules/alert_baseline.py:274`), the scheduled-test comparison
(`modules/scheduled_speed_test.py:57`), the Speed Test page's 60-day rank and chart, Home,
the weekly report, Morning Briefing, the exporter and the REST API `/speed-history` route. The
0-Mbps row reaches all of them. The ISP Accountability Report does **not** read this history:
it takes download speed from the current diagnosis (`modules/report_isp.py:232,324`), so it
quotes one test with no baseline.

**What other apps do**

- **Fing Internet tab**: an "Internet Timeline" lists each test with time, manual/automatic and
  whether it was **above or below the user's own average**; a failed test is shown as a **red
  cross**, not a number. Scheduled tests on a calendar; ISP scoreboard by city.
  [Fing, Jan 2022](https://www.fing.com/news/the-internet-tab-automated-internet-speed-tests-and-more/)
- **eero**: the app tests from the gateway, so the Wi-Fi hop is not in the number; tests run
  automatically every 1–3 days; results in the Activity tab.
  [eero — Understanding your speed tests](https://support.eero.com/hc/articles/209605633-Understanding-your-eero-speed-tests),
  [Activity tab](https://support.eero.com/hc/articles/360036382511)
- **Google Home**: the speed test measures from the router; the guide notes that "any speed test
  is just a snapshot" and that a prioritised device lowers results.
  [Google — Test internet speed](https://support.google.com/googlehome/answer/6246634)
- **Ookla (speedtest.net results)**: history can be filtered by server and date, with a compare
  view by server. [Ookla — View previous results](https://speedtest.zendesk.com/hc/en-us/articles/203845350-How-can-I-view-previous-test-results)
- **PingPlotter** on ISP evidence: "just sending your ISP a graph with red lines isn't very
  convincing"; trace a target you actually use and be specific.
  [PingPlotter — Interpreting results: ISP problems](https://www.pingplotter.com/manual/interpretgraphsisp/)

**Principles:** a failed test is a failure, not a number; compare a result with the user's
own baseline and, if known, the plan; keep the measurement method fixed so results can be
compared over time.

**Proposals**

- **S1 (P1).** A result with download ≤ 0 or ping above a ceiling (e.g. 10 s) is recorded as a
  failed test (row flagged, no throughput), shown as failed in the history table, and excluded
  from every history reader listed above (chart, rank, alert baseline, digests, export, API).
  Simplest at one place: `query_speed_test_history()` skips failed rows unless asked for them.
  Decide whether to mark the existing 10-01 row (D-D). A RULE-SURF1 case: a failure rendered
  as a measurement.
- **S2 (P2).** Default to a pinned server (the most-used one, Telenor here) for scheduled tests.
  Mark a server change in the history chart. Give the ISP report the history it lacks today:
  per-server medians over the period, not one test.
- **S3 (P2).** Ask for the plan speed once, at the first completed test ("Your plan promises …
  Mbps? [skip]"). Show each result as % of plan on Speed Test, use it in G1(c), and quote it in
  the ISP report. Move the field out of the data-cap card, or rename the card "Internet plan:
  speed and data cap".

### 2.4 Home and first run (H1, T1)

**What NetSentinel does**

`HomePage` builds about 30 vertical blocks: 5 strips above the scroll area (hardware nudge,
environment banner, unclean-exit strip, freshness strip, app-health strip) and about 25 inside
it. In build order the hero (grade ring, Scan, Diagnose) is block ~20, after the health,
bandwidth-hog, usage, weekly-report, browser-dashboard, getting-started, setup-complete,
since-last-visit, first-scan, action-needed, delta, milestone, recurring, recurring-intro, scan
center and live-challenge blocks (`ui/pages/home_page.py:432-1175`). Most of these are
conditional; how many render together was not measured (§1).

First-run tour (`ui/guided_tour.py`), 5 steps: welcome → Scan → Devices ("Colour-coded risk
levels … let you spot problems") → Network Logger → Notifications ("You'll be notified the
moment a new device joins **or an outage is detected**"). Since v2.6.0 a device outage
notifies only for a device the user marked on Devices, which the tour never mentions. Naming
devices is not mentioned either.

**What other apps do**

- **Fing Overview** (Fing App 12.0): four cards — online devices, Security Score, last speed test,
  online users — reorderable, with a "See devices" button.
  [Fing, Mar 2023](https://www.fing.com/news/fing-app-12-0-available-now)
- **TP-Link Deco**: four tabs — Network, Security, Parental Controls, More; "More" holds the
  advanced settings. [TP-Link — Introduction of Deco App](https://www.tp-link.com/support/faq/1593/)
- **Nielsen Norman Group, progressive disclosure**: defer advanced features to a secondary
  screen. It works only if the split between primary and secondary features is right and the
  way to the secondary level is obvious.
  [NN/g — Progressive Disclosure](https://www.nngroup.com/articles/progressive-disclosure/)

**Proposals**

- **H1 (P2, behind `experimental/home_v2` per RULE-EXP1).** Fixed order: (1) status line +
  headline score + Scan, (2) Action needed, (3) three cards (devices, internet, security),
  (4) **one** slot for one-time notices (setup checklist, milestones, "since last visit",
  alert-model card, nudges), shown one at a time by priority. Everything else moves to the
  Dashboard page, which already exists to be the configurable tile grid.
- **T1 (P3).** Step 3: "Each row is a device. Right-click to name it, or to get an alert when
  it goes offline." Step 5: say that network outages and security events alert by default, and
  device outages alert for devices you mark. Text-only change.

### 2.5 Troubleshooting entry points (F1)

**What NetSentinel does.** Getting Started holds **What's Wrong?** (5 symptoms: slow, dropping,
can't connect, a service is unreachable, something else — `ui/pages/diagnosis_page.py:468`) and
**Troubleshoot** right next to it, with 8 tiles (`ui/pages/troubleshoot_page.py:28-94`):
3 run What's Wrong? with the same symptom it already offers (slow, can't connect, dropping),
3 navigate to Service Diagnostics (streaming, gaming, a website or app), 1 to App Traffic and
1 to Devices. Diagnosis-related pages elsewhere: Service
Diagnostics, Root Cause Correlator, Hop-by-Hop Trace, DNS & Stability, Tools & Wake-on-LAN.
The Home hero also has a Diagnose button.

**What other apps do.** Windows sends every network problem to one entry, the Network and
Internet troubleshooter in Get Help, which runs diagnostics automatically and tries to fix most
problems; Settings' old troubleshooter entries redirect there.
[Microsoft — Fix Wi-Fi connection issues](https://support.microsoft.com/en-za/help/17220/windows-10-why-cant-i-get-online).
Google's Network Check runs internet, mesh and device tests from one action.
[Google — Network Check tests multiple device connections](https://blog.google/products/google-wifi/google-wifis-network-check-now-tests-multiple-device-connections/)

**Proposal F1 (P2).** What's Wrong? becomes the single symptom picker and takes Troubleshoot's
streaming/gaming/website tiles as symptoms that run Service Diagnostics inside the same flow.
Troubleshoot is retired through RULE-NAV-RENAME (alias first, callers moved, then removed).
Service Diagnostics, Root Cause Correlator and Hop-by-Hop stay, as the "show me the detail"
level (A1).

### 2.6 History and monitoring views (M1)

**What NetSentinel does.** Six pages show "what happened on the network over time":
Network Timeline (device events, alerts, CVE changes, speed tests), Availability History (RTT,
availability, state changes; 1 h–90 d), Inventory Changes (joined/left/down/up events — and, as
§2.1 found, the only place to rename a device), Uptime & SLA (uptime % per device),
Monitor Status (one tile per monitor), and Network Logger (unified log by source). Trend
Forecasts projects the same series forward.

**What other apps do.** Fing: one timeline per device ("complete timeline of registered
events") plus an Internet Timeline for tests. PingPlotter: one timeline graph with a
right-click time range and double-click zoom to a period.
[PingPlotter — Timeline graphs](https://www.pingplotter.com/fix-your-network/getting-started/timeline-graphs/)

**Proposal M1 (P3).** Network Timeline becomes the history view: source filters (it already
has chips), a time range, and links from an event to the device (D4). Availability History and
Uptime & SLA become tabs of one "Availability" page. Inventory Changes becomes a Timeline
filter once D3/D4 move naming out of it. Lower priority than D/G/S; only worth doing with A1.

### 2.7 Security audit area (SEC1)

**What NetSentinel does.** 17 pages under Security Audit, plus Port Scanner, ARP Spoof Watch,
Rogue Bridge and 802.11 Monitor under Analysis. Two port scanners (Analysis → Port Scanner;
Security Audit → Port Scan (TCP)) and two CVE pages (CVE Lookup, CVE Tracker). Security Overview
already aggregates scan state and a grade; the July scan-guidance audit fixed its state
reporting (20/20 checks).

**What other apps do.** Fing: one Security tab with one score and its actions (§2.2). Avast
Wi-Fi/Network Inspector: one results list with panels for this device and the router;
each device's issues open from its panel with "See how to fix", and the scan cannot change the
router for you. [Avast — Wi-Fi Inspector](https://help.avast.com/en/av_free/19/securitynetwork.html)

**Proposal SEC1 (P3).** Security Overview is the single entry: a findings list grouped by
device, each finding with its fix and a "run again" button; the 16 tools remain available
under it as the expert level. Merge Port Scanner into Port Scan (TCP) and CVE Lookup into
CVE Tracker (lookup becomes an action of the tracker). Low priority: the July audit already
made this area truthful; this is about finding things.

### 2.8 Navigation and information architecture (A1)

**What NetSentinel does.** 74 static pages (`NavLabel`) in 9 rail sections, plus one page per
hardware plugin (76 on the reference machine). Section sizes: Getting Started 6, Discover 7,
Monitor 14, Reports 5, Analysis 13, Automation 7, Security Audit 17, Education 4, Extend 1.
Ctrl+K, sidebar search, pinning, a "Recent" flyout and the Feature Guide are all there to help
the user find pages, which says the page count is itself the problem.

Overlap families found in this audit:

| Family | Pages |
|---|---|
| Overview / summary | Home, Dashboard, Monitor Status, Security Overview, Network Grade |
| Troubleshooting | What's Wrong?, Troubleshoot, Service Diagnostics, Root Cause Correlator, DNS & Stability, Hop-by-Hop Trace |
| History | Network Timeline, Availability History, Inventory Changes, Uptime & SLA, Monitor Status, Network Logger |
| Device lists | Devices, DHCP Leases, IPv6 Devices, Full Device Discovery, Home Automation |
| Ports / CVE | Port Scanner, Port Scan (TCP), Port Scan (UDP), Exposed to Internet; CVE Lookup, CVE Tracker |
| Bandwidth | Live Bandwidth, Bandwidth Usage, App Traffic, Active Connections |

**What other apps do.** Fing mobile: Overview, Tools, Account, with Tools split into internet
performance, network security and troubleshooting (Fing App 12.0). Deco: 3–4 tabs with
advanced settings under "More". NN/g: progressive disclosure (§2.4).

**Proposal A1 (P2, decision D-A).** Not a rewrite: a second, smaller rail for everyday use,
behind `experimental/nav_v2`:

- **Home** · **Devices** (D3/D4) · **Internet** (Speed Test, DNS & Stability, ISP report) ·
  **What's Wrong?** (F1) · **Security** (SEC1) · **History** (M1) · **More** (every other
  page, by today's sections).
- Every existing page keeps its label and stays reachable through More, Ctrl+K and links, so
  no `_nav_rail_go_to` caller breaks (RULE-NAV3). The Education goal is untouched: Protocol
  Visualizer, Lab Mode and Help stay one click away under More → Education.
- Measure before deciding to keep it: time-to-first-scan and clicks-to-rename on a clean
  profile, old rail against new.

## 3. Proposed order

Smallest diffs first, matching the stability covenant. Each step is one commit, with TDD for
`modules/` (RULE-TDD1), a failing test first for each bug fix (RULE-T3), `/commit-gate`, and a
commit only on the owner's instruction.

| Step | Contents | Size | Type |
|---|---|---|---|
| 1 | **S1** failed speed test; **G1(a,b,d)** coverage floor, honest verdict, Dashboard text | small | bug fixes (RULE-SURF1) |
| 2 | **D1** double-click → device popover; **D2** hide WAN-only actions for LAN IPs; **D3** Rename / Change type on Devices + Name column; **T1** tour text | small | polish |
| 3 | **S3** ask for plan speed once; % of plan; **G1(c)** download vs plan or own median; **S2** pinned default server, server-change marks | medium | polish on existing data |
| 4 | **H1** Home v2 behind a flag; **F1** merge Troubleshoot into What's Wrong? | medium | redesign behind flag (RULE-EXP1, RULE-REQ2 report = this doc) |
| 5 | **D4** device view; **M1**; **SEC1**; **A1** nav v2 behind a flag | large | needs an explicit go-ahead (new surfaces) |

## 4. Acceptance criteria (RULE-REQ1)

1. Network Grade with fewer than 4 of 8 checks shows no letter, and names the missing checks
   with buttons to run them. The 2026-07-22 runs (1 of 8) would render "Not enough data".
2. No grade verdict says "all measured dimensions" while any dimension is missing.
3. A speed-test result with download ≤ 0 or ping > 10 s is shown as "Failed" in history and
   is absent from the chart, rank, alert baseline, digests, export and API. Replaying the
   10-01 row proves it.
4. Double-clicking a Devices row never navigates to a Security Audit page.
5. Devices right-click on 192.168.x.x shows no Geolocation or AbuseIPDB item; Rename and
   Change type are present and write `custom_name` / `device_classification_overrides`.
6. After renaming a device, its new name appears on Devices, in alerts
   (`get_device_display_name()`) and in the Timeline, without a rescan.
7. With a plan speed set, Speed Test shows each result as % of plan and the ISP report quotes it.
8. Home v2 (flag on, clean profile): the Scan button and headline score are visible without
   scrolling at 1366×768.
9. Each of 1–8 verified in the live app on a reset profile and stated as such (RULE-T6).

## 5. Decisions for the owner

- **D-A — Navigation.** Build nav v2 (A1) behind a flag, or keep one 74-page rail and only
  merge the duplicates (F1, M1, SEC1)? *Recommended:* merge the duplicates first (steps 2–4).
  Decide on nav v2 after measuring clicks-to-task on the merged rail.
- **D-B — New-device review.** Wire "Mark as known" (Firewalla/Zenarmor pattern, a new
  feature) or drop `is_authorized` from the web dashboard? *Recommended:* drop it now. Revisit
  only if users ask; the v2.6.0 New Device alert already covers "something joined".
- **D-C — Home headline.** Which score is the Home headline: Network Grade or the health score?
  *Recommended:* the health score ("is anything wrong right now?") on Home, with Network Grade
  on the Internet page. The grade answers a slower question.
- **D-D — The stored 0-Mbps row.** Mark it failed by migration, or leave history untouched and
  filter on read? *Recommended:* filter on read. No schema change, and the same rule then covers
  any old row.
- **D-E — Device view (D4).** A new surface. Build it, or settle for D1 (popover) + D3 (menu)?
  *Recommended:* D1 + D3 first. Build D4 only if the owner wants Fing-level device pages; it is
  the largest single gap compared with Fing.

## 6. Not covered

- **Network Map, WiFi Heatmap, Education, Automation, REST API/MQTT, Settings in depth,
  resource use.** Not audited. Each could get the same treatment later. The Education pages are
  a differentiator with no direct comparable in this set.
- **Live rendering.** No screenshot or UIA pass this session (§1). H1's block order is from
  code.
- **Device Identity program.** D6 is recorded, not analysed. The `hostname_sync` → Unknown →
  type cycle on 12-05 needs its own look.
- **Chaos harness writing real settings.** Already out of scope in the alert audit. It also
  makes `usage/visits/*` useless as a usage signal, which this audit needed.
