# Alert model audit and redesign plan — 2026-12-07

Status: **APPROVED 2026-12-07** — D1–D5 as recommended; phases merged into three steps
(see §5). Steps 0–2 committed locally; Step 2 verified by end-to-end test (§5), not live.

## 1. Why the current model is being replaced (RULE-REQ2)

### What fails

Measured on the reference network (`NetSentinel.db`, repo root, 5.3-day window ending 2026-12-07):

| | Count |
|---|---|
| Problem alerts | **119** (22.3 a day) |
| … rated Critical | **95** (80 %) |
| … that would pop up under today's routing (every Critical interrupts) | ~18 a day |
| Device-presence alerts (Host Down 23 + Packet Loss 71) | **94** (79 %) |
| … for a device the user marked "Alert on this device" | **0** — no device is marked |
| Packet Loss alerts that ever closed with "responding again" | 0 of 71 |

The devices behind those 94 presence alerts: a Smart TV (.51), a games console (.66), two
tablets (.59, .73), an unidentified device (.63) and a work laptop (.74). Switching a TV off
was reported as **Critical — "has gone offline … check cables and power"**.

The single Trend Forecast alert was Critical at R² = 0.01 ("RTT rising at 2.0ms; projected
to reach 100 ms in ~1 min"). Two defects: the ETA is 3600× too short (the regression works
in hours, `_project_hours_to_threshold` assumes seconds and divides by 3600 again — the real
projection was ~2.5 days), and fit confidence never affects severity. "2.0ms" is the current
value, not a rate; the rate is never shown.

### What was tried

Signal Quality Phases 2–6 (importance tiers, edge-triggered availability, duplicate-outage
suppression), the incident model (`9bc31a3`: one notice per problem, pop-ups for what
matters) and the Packet Loss incident change (working tree). Each reduced *repeats*. None
changed *who the app speaks about*.

### Why replace instead of iterate

The app decides on the user's behalf which devices matter, by inference — vendor, device
type, `inferred_role`, the highest tier of any MAC ever seen at an IP. That inference is
wrong in exactly the cases that matter:

- .59 and .63 inherit "infrastructure" from stale MAC rows at the same IP (RULE-ID1 shape).
- .74 is a laptop recorded as "Router / Gateway" → highest tier.
- The tier gate was ON (`experimental/signal_quality_v2`) when tablet .73 raised a Critical
  Host Down on 2026-12-06 19:06.

No threshold tuning fixes "a TV being switched off is not a problem". The fix is the model
every mainstream home-network app uses: **device presence is opt-in per device.**

### Caveat on the data

The saved rule switches currently read Host Down = off and Packet Loss = off, yet both fired
through 2026-12-07 07:08. The chaos harness drives the Notifications page in the real app,
so the saved switches are **not a reliable record of owner intent** (see decision D3).
2026-12-06 (67 alerts) overlaps the 13-hour chaos run.

## 2. Industry practice

| App | Device online/offline | On by default / offered |
|---|---|---|
| TP-Link Deco | *Known Device Alerts* — user adds specific devices | New Device Alerts toggle |
| Fing | *Notify me when state changes*, per device, with a state-change timeout | Every change recorded in a Timeline, no notification |
| eero | Not documented per device | Opt-in: new device, firmware, weekly security summary, usage report |
| ASUS Router | No documented offline push; offline devices are listed | AiProtection threat alerts |
| UniFi | Connect/disconnect trigger exists; users report 5–10 alerts/min when applied to all clients | Device/WAN alerts with repeat suppression |

Principles drawn from it:

1. Device presence is opt-in per device. Unwatched devices are recorded, never announced.
2. Two outputs: the **record** (everything) and the **interruption** (a small, chosen set).
3. A grace period before "offline" — phones and TVs sleep their Wi-Fi.
4. Slow information (trends, summaries) goes to a digest, not a push.
5. Security events and "new device joined" (as a toggle) are the default interruptions.
6. Plain language; "Critical" is reserved for "the household is affected right now".

Sources: [Deco Connection Alerts](https://www.tp-link.com/us/support/faq/3022),
[Fing device alerts](https://help.fing.com/hc/en-us/articles/26496286563484),
[Fing timeline](https://help.fing.com/hc/en-us/articles/18357551035804),
[eero notifications](https://eero.com/support/articles/how-do-i-manage-notifications-in-the-eero-app),
[ASUS offline devices](https://www.asus.com/us/support/faq/1053747/),
[ASUS AiProtection notifications](https://www.asus.com/support/faq/1054528/),
[UniFi alerts](https://help.ui.com/hc/en-us/articles/27721287753239),
[UniFi all-clients report](https://forums.lawrencesystems.com/t/unifi-alerts-not-working-for-disconnections/11666).

## 3. Target model

### Four classes

| Class | What | Scope | Severity | Interrupts (toast/push) |
|---|---|---|---|---|
| **Network** | Internet/gateway down, mesh node offline, modem signal, slow DNS, several devices down at once | Whole network | Critical when the household is cut off; Warning when degraded | Yes for outages; outage reported on recovery with duration |
| **Watched device** | Went offline / back online, packet loss, high latency | **Only devices the user marked**, plus known network equipment (D1) | Critical for offline; Warning for degraded | Yes for offline |
| **Security** | ARP spoof, rogue DHCP, new internet exposure, new CVE, new device joined | Network-wide | Critical for an active attack; Warning otherwise | Yes (New Device: batched, toggle) |
| **Insight** | Trend forecast, RTT anomaly, grade regression, IoT behaviour, IP churn, device gone, host degraded, baseline speed drop, config drift | — | Info or Warning, never Critical | **Never** — Alert History + Morning Briefing |

Unwatched devices going offline produce **no alert**. Availability History and Network
Timeline already record every cycle, so nothing is lost.

### Severity vocabulary

- **Critical** — the household is affected now, a watched device is down, or an active attack.
- **Warning** — needs attention soon.
- **Info** — for your information.

### Scope source

A device is alert-eligible only by **explicit user intent** (`known_device.alert_opt_in`,
set from Inventory → "Alert on this device") or as **known network equipment** (D1). The
importance-tier inference keeps driving display and sorting but no longer decides who alerts.

## 4. Rule-by-rule audit

"Default" = `DEFAULT_ENABLED_RULES` today. "Observed" = severity in the 5.3-day window.

| Rule | Default today | Observed | Problem today | Target class | Target behaviour |
|---|---|---|---|---|---|
| Host Down | on | Critical ×23 | Fires for TV/console/tablets via inferred tiers | Watched device | Watched + known equipment only; Critical; interrupt |
| Packet Loss | off | Critical ×71, 0 closed | Same scope problem; never closed (fixed in working tree) | Watched device | Same scope; folded into Host Down when fully down; Warning when partial |
| High RTT | off | — | Same scope problem | Watched device | Watched only; Warning; no interrupt |
| Jitter High | off | Warning ×2 | Per-device | Watched device | Watched only; Warning |
| Host Degraded | off | Warning ×2 | Per-device | Insight | Watched only; Info |
| Host Flapping | on | — | Per-device | Watched device | Watched only; Warning |
| Infrastructure Unreachable | off | — | Fine | Network | On; Critical; interrupt |
| Mesh Degraded | on | — | Fine | Network | On; interrupt |
| Modem Signal Drop | on | Warning ×5, 5 closed | Fine after incident model | Network | On; Warning; no interrupt |
| DNS Latency | on | — | Fine | Network | On; Warning |
| Service Down | off | — | User-added targets = already opt-in | Watched device | Unchanged |
| Cert Expiring / Expired | on / off | — | User-added targets | Watched device | Unchanged |
| New Device | on | Warning ×4 | Fine; batched since 9bc31a3 | Security | On (toggle); batched |
| Device Gone | off | Warning ×11 | Presence for unwatched devices | Insight | Watched only; Info |
| IP Churn | off | — | Per-device | Insight | Info |
| RTT Anomaly | on | — | Per-device statistics | Insight | Off by default; Info |
| IoT Behaviour | off | — | Per-device | Insight | Info/Warning; no interrupt |
| Trend Forecast | off | Critical ×1 | ETA bug, ignores confidence, no rate unit | Insight | R² ≥ 0.7 only; max Warning; digest |
| Grade Regression | off | — | — | Insight | Info |
| Baseline Speed Drop | off | — | — | Insight | Warning; no interrupt |
| Config Drift | off | — | — | Insight | Info |
| ARP Spoof | off | — | Security | Security | Critical on gateway hijack; interrupt |
| Rogue DHCP | off | — | Security | Security | Critical; interrupt |
| New Internet Exposure | off | — | Security | Security | Warning; interrupt |
| New CVE | off | — | Security | Security | Critical for Critical/High CVEs |
| New Open Port | off | — | — | Security | Warning; batched; no interrupt |

Default-on changes for security rules depend on whether each needs Npcap/admin; checked in
Phase 5 before flipping anything.

## 5. Implementation — three steps

Merged from nine phases on owner request (2026-12-07): the priority is stopping the flood.
Each step is one commit: TDD for `modules/` (RULE-TDD1/T3), the prevention rule written first
(RULE-TP4), `/commit-gate`, and a commit only on "commit it". No co-author trailer.

- **Step 0 — Packet Loss incident (pending).** Re-run `/commit-gate` on the working tree;
  commit locally on "commit it".
- **Step 1 — Stop the flood** = phases 1–5 below in one commit. Measurement uses a scratch
  script over `NetSentinel.db` (no `alert_replay.py` change), before and after.
- **Step 2 — Wording, verify, ship** = phases 6–8 below in one commit. **Done** — `8782acb`
  (wording, Devices right-click, Home card, RULE-ALERT3, CHANGELOG).
- **Step 2 verification — done 2026-12-07, by end-to-end test, not in the live app.** At the
  owner's request the power-off test (Phase 7) was replaced by
  `tests/test_alert_model_v3_e2e.py`. It drives the real path with only ping and the clock
  faked:
  - `set_device_alert_opt_in()` (the Devices right-click) on a temporary `MetricStore`;
  - `AvailabilityMonitor.run_cycle()` with `confirm_down`;
  - `AlertEngine` wired as `app.py` wires it (v3 plus `signal_quality_v2`);
  - `persist_alert()` into `alert_fired`;
  - `NotificationRouter` class delivery with a toast channel on.

  Measured, with the NAS marked and the NAS and TV both off for 10 cycles of 60 s:

  | Device | `alert_fired` rows | Pop-ups | `device_state` |
  |---|---|---|---|
  | NAS (marked) | CRITICAL "Office NAS (192.168.68.20) went offline and is not answering pings. …" and HEALTHY "Office NAS (192.168.68.20) is back online after 9 min." | 2: offline, then recovery | UP → DOWN → UP |
  | TV (unmarked) | none | none | UP → DOWN → UP |

  "9 min" for a 10-minute outage is by design: DOWN is confirmed after 2 failed checks, so
  the outage clock starts one cycle late.

  The same file also covers:
  - nothing marked → no rows and no pop-ups;
  - a device marked and then unmarked → nothing;
  - the gateway (D1, kept) → Critical without being marked;
  - an unmarked device that is slow, lossy or flapping, with every device rule on → nothing.

  Criteria 2 and 3 hold on this test. Criterion 7 (live app) was waived by the owner for the
  power-off part.
- **Live check of the Home card and marking, 2026-12-07 evening.** `python app.py`, driven over
  UIA (pywinauto), on the real database and settings. The flow was Home → Devices → right-click
  → mark → Home → unmark → Home.
  - Card: shown before marking, gone after, back after unmarking (never dismissed).
  - **Placement:** the card renders about 1.5 screens down Home, below "The three things that
    matter", so it is only seen after scrolling. Not changed; owner to decide.
  - **Bug found:** the first row marked (Android phone, `c2:23:92:d9:55:47`, shown at .71) had
    a `known_device` row with no IP. Enrichment wrote it at 08:40:56, the minute of that
    morning's crash. The engine asks `is_device_watched()` by IP, so the marked phone would
    never have alerted, silently. 2 of 44 rows have no IP.
  - **Fixed:** marking fills a missing IP from the Devices row and never overwrites one
    (`set_device_alert_opt_in(mac, on, ip=)`). RED test first in
    `tests/test_devices_alert_opt_in_menu.py`; e2e case added; RULE-ALERT3 extended.
  - Re-checked live after the fix: the row got .71, the IP lookup found it watched, unmarking
    restored the flag, Ctrl+Q exited cleanly, and the crash and exceptions logs were
    unchanged.

The phase descriptions below are kept as the work breakdown inside those steps.

**Phase 1 — Measure.** Count per class: alerts per day, Critical per day, interrupts per day.
Record the "before" numbers here.

Measured 2026-12-07 over the 5.3-day window, problem alerts only. "After" re-runs the stored
alerts through the shipped v3 code (`DEFAULT_ENABLED_RULES`, `WATCH_SCOPED_RULE_TYPES`,
`MetricStore.is_device_watched()` on a DB copy, `_interrupts(by_class=True)`), no device
marked, equipment = gateway .1 + mesh AP .64:

| Class | Before alerts/day | Before Critical/day | Before interrupts/day | After alerts/day | After Critical/day | After interrupts/day |
|---|---|---|---|---|---|---|
| Network | 0.94 | 0 | 0 | 0.94 | 0 | 0 |
| Watched device | 18.11 | 17.74 | 17.74 | 0 | 0 | 0 |
| Security | 0.75 | 0 | 0 | 0.75 | 0 | 0.75 |
| Insight | 2.64 | 0.19 | 0.19 | 0 | 0 | 0 |
| **Total** | **22.45** | **17.92** | **17.92** | **1.70** | **0** | **0.75** |

What remains: four New Device notices (one pop-up each) and five Modem Signal Drop Warnings
(Alert History only). Acceptance criterion 1 holds on this data.

**Phase 2 — Trend Forecast.** RED tests first:
- 1 ms/h rise from 2 ms → ETA ≈ 98 h.
- R² < 0.7 → no alert.
- Severity at most Warning.
- Message names the rate in ms/h (%/h for loss).

Fix in `trend_analyser.py` (`slope / 3600` into the projection, confidence-aware severity,
summary text) and `alert_engine_checks2.py` (cap at Warning).

**Phase 3 — Watched-device scope.** RED tests first:
- Unmarked device + Host Down/Packet Loss/RTT → no alert.
- Marked device → Critical Host Down.
- Opt-in is read from the device most recently seen at the IP, not any historical row.
- Known network equipment (D1) still alerts.

Add a public MetricStore query, inject it into `_DeviceScopeMixin`, gate
`DEVICE_SCOPED_RULE_TYPES` on it and wire it in `app.py`. Behind a flag per D2.

**Phase 4 — Delivery by class.**
- `INTERRUPT_RULE_TYPES` becomes per class.
- Insight rules can never interrupt, even at Critical.
- Insight alerts flow into the Morning Briefing (`digest_bullets.py` already carries Trend Forecast).
- Network outages are reported on recovery with their duration.

**Phase 5 — Defaults.** Rewrite `DEFAULT_ENABLED_RULES` to the table above. Check which
security guards need Npcap/admin before turning them on. Apply D3.

**Phase 6 — Wording.** Name the device, not the IP ("Living-room TV went offline", "back
online after 34 min"). Make "Alert on this device" discoverable from the device row and the
Home card that explains the change once.

**Phase 7 — Live verification (RULE-T6).**
- Launch from source and mark one device.
- Click Scan once.
- Power the marked device off for ~10 min. Power the TV off too.
- Query `alert_fired` since launch.

**Phase 8 — Docs.** CHANGELOG "Unreleased", RULE-ALERT2 extended (or RULE-ALERT3), `/commit-gate`.

## 6. Acceptance criteria (RULE-REQ1)

1. Replay over the reference DB with no watched devices: zero presence alerts for .51, .66,
   .73, .59 and .63; at most one interrupt per day.
2. Live: a watched device off for ~10 min → exactly one Critical "went offline" (with pop-up)
   and one "back online after N min"; no repeats.
3. Live: the unwatched TV off → no alert row; the outage visible in Availability History.
4. A noisy trend (R² < 0.7) produces no alert; a real one shows its rate with a unit and a
   correct ETA, at most Warning.
5. No alert is Critical unless it is household-wide, a watched device, or an active attack.
6. No INFRA_UNREACHABLE message carries a hex ID or raw exception text.
7. Verified in the live app and stated as such in the session.

## 7. Decisions for the owner

- **D1 — Network equipment.** Does the router/mesh going down alert without being marked?
  *Recommended: yes, but only for equipment we know* — the actual default gateway (routing
  table) and mesh nodes reported by the Deco connection — never by vendor or device-type
  guess (that is how the laptop .74 became "Router / Gateway").
- **D2 — Flag or in place.** *Recommended:* behind `experimental/alert_model_v3`, **default
  ON**, legacy path kept for one release (RULE-EXP1), then removed.
- **D3 — Reset saved rule switches once.** The chaos harness has been flipping them.
  *Recommended:* reset `alert_rules/*/enabled` to the new defaults once, with a What's New
  line.
- **D4 — Unwatched device offline.** *Recommended:* no alert row at all (Timeline/Availability
  History only), rather than an Info row in Alert History.
- **D5 — Phase 6 wording now or later.** *Recommended:* now — it is what the user reads.

## 8. Out of scope (next sessions)

- IP-collision identity in `get_device_importance_tier()` (max tier across every MAC ever seen
  at an IP) and the laptop recorded as "Router / Gateway". Phase 3 stops these deciding who
  alerts; display is still wrong.
- Per-device grace-period setting (Fing's state-change timeout) — new feature, not requested.
- Quiet hours — new feature, not requested.
- The chaos harness writing the developer's real QSettings (it altered the alert switches).
