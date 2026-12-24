# First-run plan — making the first ten minutes excellent — 2026-12-17

Status: **Phases 1–5 are done (2026-12-24)**, Phase 5 by script; real people have not tried it yet.
See the "result" sections under section 4.

**Goal:** a new user gets a fantastic first experience. Not more features: the ones we have,
correct, calm and finished.

**Rule for every item:** fix, remove, merge or reword. Nothing here adds a page, card, pop-up,
setting or dependency. If an item can only be solved by adding something, it goes back to the owner.

## 1. What "fantastic" means

A person who knows nothing about networks installs NetSentinel. Each line below can be checked.

| Moment | What they should experience |
|---|---|
| First screen | One obvious action: scan. One pop-up at most. No figure they did not just measure. |
| During the scan | Plain-English progress, and an honest time estimate. |
| Scan done | They land on their own devices, with a one-line verdict. |
| Back on Home | Home knows the scan happened and suggests one next step. |
| Any screen | The same question has the same answer everywhere: device count, health, alerts. |
| Second launch | No repeated tour. Home shows their network, not a welcome. |

## 2. How this was checked

v2.7.6 source, with an empty database, empty settings and no saved passwords, in the default dark
theme at 1440 x 900. A script clicked Start Scan and every step of the 9-step tour, waited for the
scan to finish, then opened 12 pages. The scan found 19 devices.

Not checked: the installed Store build, a PC without Npcap, the light theme, display scaling, small
screens, no internet, the second launch, and real new users. Phase 5 covers these.

One walk ended by itself after the last tour step, with no crash record in the app or Windows logs.
The same walk then ran to the end. Cause unknown; watch for it in Phase 1.

## 3. What is wrong today

### A. The app says things that are not true

| # | What the user sees | Cause |
|---|---|---|
| A1 | After a scan that found 19 devices, Home still says "Discover your network", with "Run your first scan" unticked. | `HomePage.on_cycle_done` reads `result["devices"]`, but the 60-second ping cycle (`cycle_payload`) never sends it. Every cycle sets Home's device count to 0 and empties `home/last_scan_macs`. **Existing users are affected too.** |
| A2 | "Last scan: just now" when no scan has run. | The same function stamps the scan time on every ping cycle. |
| A3 | "7 days 0 hours uptime (100%)" or "3 days 12 hours (50%)" seconds after first launch. | `weekly_report._uptime_bullet` stretches a few pings over 168 hours. |
| A4 | The Dashboard's device tile went 19, then 2, then 19. | The tile counts whatever the last ping cycle covered, not the known devices. |
| A5 | Dashboard "Scan Status" says Never on all five rows after a device scan, with the logger running. | Not traced yet. |
| A6 | "All clear" in the header while the Dashboard shows 2 devices down, 11% packet loss in red and "Alerts: 0", and the status bar shows 1 alert. | Separate sources, no shared verdict. |
| A7 | "Network healthy" before anything was checked. | It only means a gateway and a local IP were found (`tabs_network.py`). |
| A8 | Notifications: "12 rules active" directly above "All alert rules are disabled by default". | Text is out of date (`notif_channel_panels.py`). |
| A9 | "Takes about 30 seconds". The scan took about 65 s; the devices were listed within about 15 s. | Fixed text. |

### B. Too many things talk at once

| # | What the user sees | Cause |
|---|---|---|
| B1 | Two tours start together, "Step 1 of 9" and "Step 1 of 5". The second stays on top of the first. | `Dashboard._show_welcome_overlay` starts both. |
| B2 | Three of the nine steps are about the Network Logger and two about hardware plugins. None shows Home or "What's Wrong?". | Tour content. |
| B3 | Steps say "Click the Monitor icon" when the tour has already opened it. The last step says "Click 'Finish ✓'", but the button says "Got it". | Tour text. |
| B4 | "Desktop notifications are off" and "New device" messages cover the corner of every page during and after the tour. | Messages do not wait for the tour. |
| B5 | The "Describe your symptom" hint follows the user from What's Wrong? to Security Overview and Speed Test. | The hint belongs to the window, not the page. |
| B6 | The tour ends on Dashboard while the menu still shows Extend. | `_nav_rail_go_to` leaves the menu panel as it was. |
| B7 | The four-slide welcome screen can never appear. | Nothing opens `WelcomeOverlay`. |

### C. The important thing is hard to find

| # | What the user sees |
|---|---|
| C1 | "Scan Network" is the fourth card on Home, below two App Traffic cards with no data. |
| C2 | The scan is announced in technical terms: "STP scan", "Storm analysis running (pid 9512)", "Ping/DNS correlation". |
| C3 | The /22 warning reads like a fault ("Different network detected", "Scan Anyway"), though some home mesh routers use this size. |
| C4 | The Network Grade page is an empty table until a button is pressed. Security Overview is 16 rows of "Never run". |

### D. Finish

| # | What the user sees |
|---|---|
| D1 | "&" is missing: "DNS  Stability", "Uptime  SLA", "TLS  Exposure", "Load  Analyse". Qt reads a single "&" as a shortcut marker. |
| D2 | The first menu item is labelled "Getting". |
| D3 | Network Logger's Log Sources controls are squashed on top of each other when the tips panel is open. |
| D4 | The Network Map is a white page in the dark theme (`topology_cytoscape_html.py` fixes the background to `#F4F4F4`). Its toolbar cuts off "Hierarchy" and "Share". |
| D5 | Colour emoji sit next to line icons (Network Health Report, Network Logger, Security Scan). |
| D6 | The Devices "Verdict" column is cut to "No known ...". |

## 4. The plan

Each phase is one release, useful on its own. The order is deliberate: there is no point in
polishing a screen that shows the wrong number.

### Phase 1 — Tell the truth (A1–A9, plus B1)

- Home takes devices from the last scan, and a ping cycle can no longer change the device count,
  the scan time or the saved device list (A1, A2).
- The weekly card stays hidden until 24 hours have been monitored, then covers only that time (A3).
- One source each for device count and for the health verdict, used by Home, Dashboard, header and
  status bar (A4–A7).
- Correct the two texts (A8, A9).
- Start one tour only. This is a one-line change, so it should not wait for Phase 2 (B1).

Done when: after a first scan, and again two ping cycles later, every screen shows the same device
count and the same verdict.

#### Phase 1 — result (2026-12-17)

Owner's rule for the open questions: no useless warnings; what earns trust comes first. Applied as:
**a warning appears only when the user should act, and then every screen says the same.**

Done:

| Item | What changed |
|---|---|
| A1, A2 | Only a scan (or the restore at startup) sets Home's device count and scan time. A ping cycle updates latency only. The Home tests now use the real `cycle_payload()`. |
| A3 | The weekly card is hidden until 24 hours were monitored, then names that time. Time with the app closed does not count. |
| A4 | One count for Home, Dashboard, status bar and Devices: the last scan plus router/mesh-only devices. Silent devices read "18 responding · 2 not answering" and are not red. They no longer count as packet loss. |
| A5 | Cause: nothing called the tile's `refresh()`. It now follows every scan state change. |
| A6, A7 | One verdict (`network_verdict` in `modules/health_score.py`) for the header, Home, the tray and Quick Check. The alert number is the same everywhere. "Not assessed" until a scan has run. |
| A8, A9 | Texts corrected. |
| B1 | Only the 9-step tour starts. The 5-step one is in Settings. |

Which alerts change the verdict (`needs_attention` in `modules/alert_types.py`): unacknowledged,
unresolved problems with the network, equipment, watched devices, services or security. New devices,
statistics and outages not repeated for a day stay in Alert History only.

Also changed, because the goal could not be met without it:

- The first scan is the starting point: no "19 new devices joined" alert, pop-up or history entry.
- "Changes since last scan" on Home shows new devices only, and only when there are any. It no longer
  calls sleeping phones "missing".
- Home's score (0–100) is no longer shown. Sleeping phones lowered it, so it could contradict "All clear".
- The "Did you know?" tip now wraps. It made Home wider than the window as soon as Home left its
  first-run state.

Verified in the live app, sandboxed, with an empty profile and 20 devices: after the scan, again
2.5 minutes later, and on a second launch, all screens showed 20 devices and "All clear". v2.7.6, run
the same way, showed 0, 2 and 20. `tests/test_one_truth.py` repeats the check with a real Dashboard.

Not done, or not settled:

- **The app closing by itself after the tour** did not happen again in three full tours (one on
  v2.7.6, two on the new code). The failed run left no shutdown log, so it was not a normal quit. Its
  last file writes were the Network Map's, at the moment of the last click. Start there if it returns.
- Five Home sections that Home's own code can no longer reach stay hidden: first-scan banner,
  post-scan sheet, "Explore your results", the 10-scan milestone, and the returning-user layout for
  new users. Phase 3 should use or delete them.
- The Morning Briefing (off by default) still uses the old health text, which can claim 7 healthy
  days on a new install.
- Not tested: the packaged Store build, a PC without Npcap, the light theme (Phase 5).

The owner has looked at the running app and approved it. Next: Phase 2, which needs decisions 1 and 2.

### Phase 2 — One voice (B2–B7)

- One short tour of four steps, built from the existing two: scan, your devices, your Home page,
  "What's Wrong?". It ends on Home. The other tour and its settings entry are merged into it.
- Messages wait until the tour is closed, and a page hint closes when the user leaves the page.
- The menu always matches the page on screen.
- Remove the unused welcome screen and its tests.

Done when: there is never more than one pop-up on screen in the first session.

#### Phase 2 — result (2026-12-17)

Done:

| Item | What changed |
|---|---|
| B2, B3 | One four-step tour (`ui/guided_tour.py`): scan, your devices, your Home page, What's Wrong?. No card is up during the scan. When the devices are listed the app opens Devices, and the tour ends on Home. Either real scan button counts as step 1. × ends it for good; so does cancelling the scan, a scan that fails or finds nothing, or opening another page. Settings has one button that restarts it. |
| B4 | While the tour runs, messages wait; afterwards only errors, warnings and actions are shown. Removed: "Network Logger started" for automatic starts, plain "Scan complete", "Desktop notifications are off", the hardware strip on Home, and "Alerts changed" for new users. A changed grade is still announced. |
| B5 | All four page hints are removed, and with them "Skip all guided hints". |
| B6 | An open menu moves to the section of the page being opened, from anywhere. A closed menu stays closed. |
| B7 | The welcome screen, the old tours, "Run first-time setup", their tests and their settings keys are removed. |

People who finished either old tour do not get the new one.

Found on the way and fixed: "Restart guided tour" did nothing, because it looked for the tour in the
Settings window instead of the main one.

Verified in the live app, sandboxed, with an empty profile and 20 devices: the whole tour, × at step
1, × at step 2, and a second launch after each. A check every 150 ms looked for two pop-ups at once
and for a menu that did not match the page, and found neither. The tour did not return. No crash, no
exception, and a normal shutdown each time. `tests/test_first_session.py` repeats it with a real
Dashboard; RULE-UX8 records why.

Not done, or not settled:

- **Last page is never restored.** At startup `_rebuild_nav_for_mode` overwrites `nav/last_page`
  before reading it, so the app opens the first page of the last section instead. Separate bug.
- **Second launch may open on Devices, not Home,** for someone who stopped the tour there: the app
  reopens the last section used. Section 1 says Home. Decide together with the bug above.
- The app closing by itself after the tour did not happen in these walks (one full tour).
- Not tested: the packaged Store build, a PC without Npcap, the light theme (Phase 5).

Next: Phase 3.

### Phase 3 — Straight to the result (C1–C4)

- Before the first scan, Home shows the scan card first and hides cards that have no data.
- Scan progress is in plain English. The technical name stays available as a tooltip.
- The large-network message explains instead of warning, and gives a realistic time.
- Pages with no data say what they will show and offer the one button that fills them, using the
  empty-state panel App Traffic already has.

Done when: a new user gets from launch to their device list with one decision (two on a large
network), and Home then offers one next step.

#### Phase 3 — result (2026-12-17)

The owner approved the detailed plan and its wording before any code was written.

Done:

| Item | What changed |
|---|---|
| C1 | Before the first scan, Home shows only the scan card. After it, one next step sits directly under the scan card; the next one follows when it is done or snoozed. The checklist starts collapsed. Traffic cards appear once they have data. |
| C2 | The status bar and Home say what the scan is doing in plain words, for example "Looking for devices: 120/254…" and "Testing your connection: 41 seconds left". The technical text is the tooltip, and the module pages still show it. |
| C3 | A large network gets one plain question, "Scan this network?", with a realistic time. No warning icon and no bar on Home. VPN and company networks keep their text and bar, under the same title and buttons. |
| C4 | Security Overview, Network Grade, Devices, Device Risk Score, CVE Lookup, DHCP Rogue Monitor and TLS & Exposure say what they will show and offer one button. OS Detection has plain text. Cancelling the scan, or a scan that fails, brings the panel back. |
| Last page | The app always opens on Home. Pinning a page keeps the user on the page and in the section they were in. |
| Unreachable Home sections | All five are deleted, with the "Did you know?" tip, the Protocol Visualizer advert and the page-visit counter behind two advertising suggestions. |

Messages that were not true, now fixed:

- "Monitoring is off." on Home while the Network Logger was running.
- Security Grade "A, 100" when there was no certificate to check. A check that is running or failed
  no longer counts towards the grade either.
- "Security audit not run" after one had run, and a port scan that never ran called "stale".
- "Risk scorer idle — will populate automatically after network scan". A network scan never did that.

Found on the way and fixed:

- A host added on TLS & Exposure waited up to an hour for its first check and started a full network
  scan instead. It is now checked at once, and no scan starts.
- The Devices page said there were no devices while the scan was already listing them.

Verified in the live app, sandboxed, with an empty profile and 21 devices on a large (/22) network:
the whole tour, × at step 1, × at step 2, the security check, Scan & Grade, every page before and
after a scan, and a second launch after each. One decision on the tour card, one for the large
network, and the devices were listed about ten seconds later. Never two pop-ups at once, never a menu
that did not match the page, no crash and no exception. `tests/test_first_result.py` repeats it with
a real Dashboard.

Not done, or not settled:

- "Run Security Check" gives no grade: neither of its two checks counts towards one. The page says
  "No grade yet. Run a port scan to get one."
- The Security Overview table still cuts off long names, and "&" is missing from some menu labels and
  other buttons. That is Phase 4.
- The app closing by itself after the tour did not happen again.
- Not tested: the packaged Store build, a PC without Npcap, the light theme (Phase 5).

Next: Phase 4. Decision 3 is made: the Network Map gets a dark background in the dark theme.

### Phase 4 — Finish (D1–D6)

- Fix D1–D6, then look at every page once in both themes for the same kinds of fault: cut-off text,
  overlaps, missing "&", emoji, empty tables.
- Add a test for the "&" fault, since it can return with any new label.

Done when: no page has cut-off or overlapping text at the default window size.

#### Phase 4 — result (2026-12-18)

The owner approved the plan and six decisions before any code was written: Tips open only on a
click; the Network Map redraws at once on a theme switch; the map's Export, Share and Reset buttons
move beside the Interactive/Classic tabs; long free text is cut with "…" and shown in full on
hover, while short fixed values get room; emoji go from page surfaces but stay in right-click
menus; faults of the same kind found on the way are fixed in this phase.

Done:

| Item | What changed |
|---|---|
| D1 | Every "&" shows: the menu, the Tips button, pinned pages, and the buttons, tabs and check boxes whose text comes from data. A source test fails on any new button, menu or tab label with a single "&". |
| D2 | The rail says "Start" under Getting Started. |
| D3 | Tips open only when the user clicks them; 14 pages opened them by themselves. Network Logger, Network Info and Lab Mode scroll instead of squashing their controls. The Tips button text was white on white in the light theme. |
| D4 | The Network Map follows the theme, and changes at once when the theme does. Export PNG, Share and Reset Layout sit at the right of the Interactive/Classic tabs, so "Hierarchy" and "Share" are no longer cut. |
| D5 | Colour emoji are gone from buttons, titles, tabs, empty states and the Home speed card. Right-click menus are unchanged. |
| D6 | A device with nothing wrong reads "No known issues", in full. The Devices columns were rebalanced: Verdict was pushed past the table's edge. |

The same kind of fault, found in the check and fixed:

- Cut text: Security Overview scan names, Uptime "DEGRADED", the menu's pin button (it was blank),
  the Home refresh button, IP Calculator (its four small tables also had scroll bars), Threat Intel,
  SNMP "Out Discards", Inventory Changes device types, the History and Inventory zoom buttons,
  App Health, the timeline source chip, and columns on Active Connections, Recon Plugins and IoT
  Behaviour.
- Long free text cut with nothing on hover: vendors, hostnames, adapter names, paths and plugin
  descriptions now show in full on hover.
- A wrapped sentence that lost its last line: the Threat Intel empty panel, and the empty-state card
  on a short page (Dashboard).
- Two code-scanning alerts (an unnecessary lambda). They close when the commit is pushed.

Verified in the live app, sandboxed: a copy of the code, settings under a temporary registry key
deleted afterwards, the database deleted before and after each run. Every page before and after a
scan, in both themes, at 1440 x 900 with the menu open, and every page again with Tips open. No
cut, overlapping or squashed text, no hidden "&", no colour emoji. With Tips open, five pages were
cut at the bottom until the end of this phase: WiFi Heatmap, Home Automation, App Traffic, Network
Health Report and Threat Intel (with feed data). They now scroll. Three automatic finds were
checked on screen and are not faults: a header with its own smaller font, a 4 px measuring margin
on a two-line banner, and a large glyph. Before and after screenshots stay on the developer's
machine: they show the public IP address and Wi-Fi name.

`tests/test_page_text_fit.py` walks every page in a real Dashboard with the app's font loaded.
Windows draws table text about 8% wider than the offscreen test platform, so the sandboxed walk in
the real app stays the final check.

Not done, or not settled:

- 19 tool pages show an empty table with column headers before their tool has run, for example
  Port Scanner, Hop-by-Hop Trace and Windows Shares. Each sits under its own Run button, so a "no
  results yet" line would not ask the user to do anything. Left as they are.
- Found, not fixed (not text faults):
  - The Threat Intel empty panel's "Update Feeds" also starts a full network scan (RULE-UX5).
  - Network Health Report says "run a scan" after a scan; Root Cause Correlator repeats it.
  - Trend Forecasts offers "Start Logger" while the logger runs.
  - MQTT tells the user to run "pip install paho-mqtt".
  - DHCP Leases names a multicast address "LIBREELEC".
  - Some chart titles are dark on the dark theme; the Availability chart axes need work.
  - Custom Triggers has hard line breaks in its text.
  - The stat tiles on Network Logger and Config Snapshots draw a box around each label.
- Not tested: 125% and 150% scaling, a 1366 x 768 screen, the packaged Store build (Phase 5).

Next: Phase 5.

### Phase 5 — Real machines, real people

- Run the first-run check on a clean Windows PC with the Store build: no Npcap, not administrator,
  125% and 150% scaling, a 1366 x 768 screen, light theme, no internet, and a second launch.
- Watch three to five people who have never seen NetSentinel. Give them one task ("find out what is
  on your network") and no help. Write down where they hesitate.
- Fix what that shows before anything else.

Done when: all of them reach their device list unaided and can say whether their network is fine.

#### Phase 5 — result (2026-12-24, session 28)

Walked by script instead of by people: `tools/first_run_walk.py` starts the real app in an empty
profile as an ordinary user (no administrator, no packet capture), clicks through the first ten
minutes and writes down every pop-up, every verdict and every layout fault, twice: first and second
start. Run in the simulated home at 1366 x 728 and 1280 x 672 (Windows at 150 %), light and dark,
with and without internet, and with "Keep it simple".

| Found | Now |
|---|---|
| Without internet the first screen said "All clear", "Offline" and "No internet connection detected" at once; one lost ping read "Offline" | One source (`modules/internet_state.py`), two thorough checks before "down" |
| The strip on Home and both dark bars used text colours made for light pages | Tokens of their own, contrast at least 4.5:1 in both themes |
| At 150 % texts were cut off or squeezed on nine pages, the menu's icons ran out of the window, and the window was larger than the screen | Every page fits 1280 x 672; `tests/test_small_windows.py` and the walk check it |
| 166 widgets kept the old theme until the next start | `ui/theme_change.py` |
| "Browse plugins" showed a raw 404 | It says that no community plugin is published yet |
| Texts named pages that do not exist, a check of two minutes promised 30 seconds, addresses sorted as text | Corrected |
| Help & Reference: 20 of the 21 lines under "I want to…" were cut off, and its walkthrough began with administrator rights and named old buttons | Every line can be read; it begins with the scan |

Start until the window can be used, in the workspace: 5.4 to 6.0 s (was 6.3 to 7.4 s). The Windows
run on GitHub reports it for each push.

Still open: three to five real people who have never seen NetSentinel, and the Store build on a
clean PC.

### Keeping it that way

- Turn the scripted walk used for this plan into `tools/first_run_walk.py`, a developer tool that
  never ships. Run it before each release: it fails if two pop-ups overlap or if screens disagree
  on the device count.
- Any new card, hint or message on Home must replace an existing one.

## 5. Left out on purpose

- **Slow pings counted as downtime.** `query_uptime_table` counts only UP as uptime, so DEGRADED
  lowers the figure. The Uptime page, health score and reports share it, so it needs its own decision.
- **Leftover test registry keys.** `tests/conftest.py` creates one `NetSentinel-test-*` key per test
  and never deletes it (41,880 on the development PC). Separate cleanup.
- New features, translation and a redesign of the navigation.

## 6. Decisions for the owner

1. **Tour:** merge into one four-step tour (recommended), or keep the nine steps with corrected text?
2. **After the first scan:** land on Devices and finish on Home (recommended), or stay on Home?
3. **Network Map in the dark theme:** dark background (recommended), or keep it white for printing
   and export?

Decided 2026-12-17: 1 — one four-step tour; 2 — land on Devices and finish on Home.
Decided 2026-12-18: 3 — dark background in the dark theme.
