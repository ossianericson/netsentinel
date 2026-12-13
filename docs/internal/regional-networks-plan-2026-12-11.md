# Regional networks plan — making NetSentinel correct outside Western home networks — 2026-12-11

Status: **DRAFT for owner review.** Read-only investigation: no code, setting or database row
was changed. Scope: Phase 1 (fix what is broken for these users today) and Phase 2 (fit their
networks), built for mainland China first and designed so the same work serves other regions.
Interface translation (Chinese menus) is out of scope here; it is a later, separate plan.

## Status — 2026-12-13

**Sprint R6 ✅ done 2026-12-13** (base `871de20`). Shutdown drain (pre-scan and port sweep stop;
the drain log names workers), the two Threat Intel feed fixes from the NetAPI review, and the R5
live checks, as one local commit (not pushed). The owner skipped the chaos run and the release:
no `/bump 2.7.2` yet. Details in §15. Next: R7 (queue at the end of §15), starting with the chaos
run → `/bump 2.7.2`.

**Sprint R5 ✅ done 2026-12-13** (base `e411598`, v2.7.1 as released: the release commit was
amended to carry the NetAPI feed (#58), CodeQL #1680–#1682 and the macOS test fix, and
force-pushed with its tag). R5 queue items 3, 4, 5 and the Threat Intel wording item are done
as one local commit (not pushed); 6.1 presets not started. Details in §14. Next: the owner's
30-min chaos run (seed 99, RULE-CHAOS1) → `/bump 2.7.2`; then R6 (queue at the end of §14).

**Sprint R4 ✅ done 2026-12-13** (base `46241c3`). The owner's dependency bump was committed
separately as `387026c`; R4's code, the 2b spike and this update follow it as one local commit
(none pushed). Done: the startup privacy fix (online vendor lookup), threat feed cache under
`get_app_data_dir()`, plugin registry errors (RULE-A2), `perf_counter` probe timing, the Threat
Intel status line wrap, and the `0x8001010d` splash race (warmup before `show()`). RULE-SD1 and
the live checks are in §13. Next: the owner's chaos run → `/bump 2.7.1`; then R5 (queue at the
end of §13).

**Sprint R3 ✅ done 2026-12-13** (base `0efada5`). Code committed locally as `44b8600`; the R3
live check, the `https://1.1.1.1` HTTP-check fix (RULE-NET3) and this update as `46241c3`
(neither pushed). RULE-SD1: full
suite `[PASS]` (9388 passed, 7 skipped), `debug_launch` `window.show() called OK`, nav tests 10
passed, live check done (§12). Next: owner's chaos run → `/bump 2.7.1`; then R4 (queue at the
end of §12). Not in R3: 5.3 step 3 (DHCP option 12, LLMNR, IDNA), 6.4 hostname prefixes and
EU/LatAm ISP equipment, issue #58, the ruff F821 gate, the chaos run. Results in §12.

**v2.7.0 shipped** (`f94a622`, 2026-12-12) with all of R2 below.

**v2.6.3 shipped** (`cecbfa4`, tag `v2.6.3`, release published 2026-12-11; R1 + audit sprint
2 squashed into the release commit). After the push, CodeQL showed 2 new note-level alerts
(#1677 unnecessary lambda in a test, #1678 `_BUILDER_OPS`, re-raised when the code beside it
changed); fixed as R2 step 0. C5 drafted for the owner to post.

**Sprint R2 — shipped in v2.7.0** (owner approved the recommended answers, 2026-12-11): B1 tests ping,
IPv6 ping, TCP, DNS and HTTP-check targets, not the data endpoints; the traceroute hint uses
the same run's evidence and says "did not answer in this test", never "blocked"; "blocked"
also requires no answer at any check time in the window; the availability monitor gains an
evidence check that runs only when every internet target failed; the live check may add a
temporary outbound firewall rule for 8.8.8.8, with the owner's go-ahead.

| R2 item | State |
|---|---|
| 0 CodeQL #1677/#1678 | shipped in v2.7.0 |
| D3 split | shipped in v2.7.0 — `modules/layer_watch_probes.py` (606 + 132 lines). Deviation: `_system_dns_ok` stays in `layer_watch`, because it calls `_dns_answers` and tests patch `layer_watch._dns_answers` to control system DNS; three tests in `test_probe_settings.py` now patch `urllib.request` directly |
| B1 Test these targets | shipped in v2.7.0 — `modules/probe_check.py`, `workers/probe_check_worker.py`, `ui/pages/settings_probe_check.py`; live check pending |
| B2 + §5.4 | **shipped in v2.7.0.** Modules: `modules/probe_reachability.py` (`blocked_targets`, `moments_from_log`, `blocked_targets_finding`, `trace_target_unanswered`, `trace_inconclusive_finding`, `internet_evidence`, `ProbeReachabilityWatch`, `FLAG_KEY`); `correlate(..., reachability_hint=True)` covers `_correlate_logger` + `_correlate_isp`; `DiagnosticsResult.trace_target`; `AvailabilityMonitor(evidence_fn=)` + `cycle_payload()`; `NetworkLogger(evidence_fn=)` (in-memory `LogEntry.evidence`, never the CSV); connection watch `_UNTESTABLE_EVIDENCE_HINT` (public ping / TCP failing in ≥3 rounds while the same round's HTTP check passed → not testable); `ConditionSpec/Condition.cta_focus`; catalogue `PROBE_TARGET_UNREACHABLE`. Wiring: one flag reader `workers/probe_check_worker.py::probe_reachability_hint_on()` (read on the GUI thread) used by `app.py` (`_internet_availability_worker` passes `evidence_fn`; `_wire_probe_reachability` feeds `cycle_done` → watch, Probe Targets save → `watch.reset()`), `ui/tabs_analysis.py::_run_correlator`, `DiagnosisWorker` (`run_watch` + `correlate`) and `LoggerWorker` (`evidence_fn`). CTA: `_ConditionRow` emits `open_settings_card(title)` for a "Settings" CTA with `cta_focus` → `AppHealthStrip` → `HomePage` → `_NavBuilderMixin._open_settings_card` (dialog + new `SettingsPage.show_card`); `_on_overview_navigate("Settings")` now opens the dialog (was a silent no-op, also for Home's "Advanced" shortcut). Spec + smoke entry added. Tests: `test_probe_reachability.py` 27, `test_probe_reachability_wiring.py` 10, `test_probe_target_settings_cta.py` 7, D2 + scenario 2 + flag-off in `test_blocked_network_scenario.py`, 4 in `test_layer_watch.py`. Not yet: live-app check (RULE-T6), full suite |
| 5.5a throttle | **shipped in v2.7.0.** `modules/load_burst.py`: per-connection `StreamStat` (time to first byte, bytes, stalled = read timed out after data), `throttle_signature()` (≥2 connections, every first byte ≤ 1 s, every stall at 4–64 KB, sizes within 2×) → `BurstResult.not_testable` + `THROTTLE_REASON`. `layer_watch_findings`: `_load_line` shows "not measured — <reason>" (no Mbit/s); `_load_finding` adds an Info `CAT_LOAD_LIMITED` note pointing to Probe Targets and skips the idle-vs-idle comparison. Only those two places display the load result. 6 new tests in `tests/test_load_burst.py` (16 KB stall → not_testable; slow but flowing → number; stall after 2 MB, slow connect, mixed sizes → not the throttle; timeline/finding text) |
| B3a system DNS | **shipped in v2.7.0.** `modules/probe_check.py::system_dns_servers(net_info)` (IPv4 only, in order, no repeats, at most `MAX_SYSTEM_DNS` = 5, drops 0.0.0.0 and junk); `SystemDnsWorker` in `workers/probe_check_worker.py` (beside `ProbeCheckWorker`, not a new file: no new spec entry) reads `utils_net.get_network_info()` off the GUI thread; the card's "Use this network's DNS servers" button (reads "Reading…" while running) fills the DNS resolvers field **unsaved** and says to test, then Save; no IPv4 server → AMBER note, field unchanged; failure → translated RED text, raw text to the log. Tests: 4 in `test_probe_check.py`, 2 in `test_probe_check_worker.py` (RULE-T2), 3 RULE-T7 in `test_probe_check_card.py` |

**R2 state 2026-12-11 23:35:** all five items built. Verified in live app (8.8.8.8 blocked outbound, temporary firewall rule since removed): Home showed "8.8.8.8 never answers from this network" (header stayed "Network healthy"); "Open Settings" opened App Settings on Monitoring → Probe Targets; "Use this network's DNS servers" filled `1.1.1.1, 8.8.8.8, 192.168.254.1` unsaved; "Test these targets" read "Testing…", then 14 ● rows, 10 of 14 answered. Seen there, not fixed: the default extra HTTP check `https://1.1.1.1` shows "No answer" although 1.1.1.1 answers ping and DNS (check `_http_check`). First full suite: 1 failed (`test_orphan_functions`: the B1 test accessor `probe_check_rows()`, removed; tests read `_probe_rows`), 9254 passed. Owner said "commit it"; commits after a green re-run + debug_launch: (1) CodeQL lint fix, (2) 5.5a, (3) D3+B1+B2+B3a+docs. Then owner chaos run → `/bump 2.7.0`.

**R2 deviations so far (report to owner):** (a) `_system_dns_ok` stays in `layer_watch` (see D3). (b) Evidence rule narrowed for safety: a check time counts only when **another target answered or the HTTP check passed**. System DNS is recorded and named but never counts alone (OS/router answer it from cache during an outage), and the gateway is not evidence (it answers during an ISP outage); counting either would hide a real outage (RULE-SURF1). (c) The sprint 1 note's "Critical uptime on What's Wrong?" is really the Root Cause Correlator page (`ui/tabs_analysis.py`); What's Wrong? never passes the logger summary. (d) Network Grade's uptime score and the ISP report still count blocked hosts (out of scope, R3 candidate). (e) The "Settings" CTA routing fix above.

Sprint R1 committed (`c33221f`, plus the CodeQL import-style follow-up `aebcd67`; local, not
pushed): 5.1 chart fonts, 5.2 CSV for Excel, 5.3 check, 5.5 step 1. Results and deviations
are in §11.

Owner decisions (§8), recorded 2026-12-11: **Q1** v2.6.3 = R1 + audit sprint 2 · **Q2** yes,
presets once verified through §6.1 · **Q3** 2 reports from different ISPs · **Q4** yes, behind
`experimental/reachability_split`, after R2 ships · **Q5** yes, "Import a .mmdb file…" · **Q6**
BOM always (as built in R1) · **Q7** yes, only after B2 has evidence. two4i6: two messages,
agent drafts, owner posts — C5 after v2.6.3 ships, the preset-verification ask when R4's
report tool is released. The audit's sprint 3 (C1–C6) runs alongside R4.

The audit's sprint 2 (A1–A7), the first prerequisite for R2, is committed (`a6d6784`). Next:
the owner's chaos run, then `/bump 2.6.3`; then sprint R2 (D3 split, B1, B2 + §5.4, 5.5a, B3a).
R2 plan approved 2026-12-11, order: D3 (`modules/layer_watch_probes.py`, helpers re-imported so
tests that patch `watch._*` keep working) → B1 (`modules/probe_check.py`,
`workers/probe_check_worker.py`) → B2 (`modules/probe_reachability.py`, flag default on; a
target is "blocked here" after **3** failed moments each with evidence the internet works;
covers the logger uptime finding, the traceroute "likely your ISP" finding, the connection
watch if the all-blocked scenario needs it, and the `probes:target_unreachable` app-health
condition whose CTA opens Settings on Monitoring) → 5.5a throttle → B3a → live check →
commit gate → owner chaos run → `/bump 2.7.0` → C5 draft. Q1 taken as
"v2.6.3 = R1 + A1–A7, one chaos run" (R1 already sits ahead of A1–A7 on `main`). Q2–Q5, Q7
and the two4i6 message are still open; they gate R3–R5, not this sprint.

This plan builds on `docs/internal/probe-targets-audit-2026-12-11.md` (cited below as "the
audit"). It does not repeat the audit's items A1–A7, B1–B3 and C1–C6; it references them,
changes their order where needed, and adds what the audit did not cover.

## 0. Summary

Signs of Chinese users: PR #57 (the only outside pull request) exists so the app works "in
mainland china". On such networks, NetSentinel today:

1. **Reports outages that are not there.** The default test addresses (Google, 8.8.8.8,
   gstatic, Cloudflare) are blocked or tampered with. The audit's D2 test reproduces it: a
   false Critical "Network uptime only 33.3%" on What's Wrong?.
2. **Draws Chinese device names as empty boxes** in every matplotlib chart (verified).
3. **Exports CSVs that Excel garbles** for any non-ASCII text, including Chinese hostnames and
   the owner's own å/ä/ö.
4. **May drop non-ASCII mDNS device names** (an iPhone named "张三的iPhone").
5. **Recognises the vendor but not the device type** for common Chinese network brands (H3C,
   Tenda, Ruijie and others), although the offline vendor database already names them.
6. **Some outside services fail in ways the user cannot read**: the GeoIP database download
   has no "import a file" fallback; the load and download tests measure a throttle, not the
   line, where Cloudflare is throttled (Russia since June 2025).

The same failures occur elsewhere in four repeatable patterns (§3): blocked test addresses,
throttled test servers, forged DNS answers, and "only domestic sites work" shutdowns (Iran
June 2025, Russian mobile networks since 2025). The design (§4) therefore makes the generic
part need no regional knowledge, and keeps regional knowledge as **verified data** that people
on those networks contribute, never as facts an agent assumed.

## 1. Method and limits

Read: `modules/probe_settings.py` and every consumer of its fields, every outbound URL in
`modules/`, `ui/`, `workers/` and the entry points, `modules/device_classifier_rules.py`,
`modules/mac_lookup.py`, `modules/name_resolver.py`, `modules/geo_locator.py`,
`ui/pages/geo_map_page.py`, the update check in `ui/header.py`, every CSV writer and reader.
Ran: a matplotlib render of "小米路由器" (Agg, matplotlib 3.10.9) and the scapy offline OUI
database for Chinese brands. Searched the web for current reports on Russia, Iran and China
(sources in §10).

Not done: no test on a real Chinese, Iranian or Russian network; no test run; no live-app
session. Every region-specific endpoint in this document is a **candidate**, not a fact, until
someone on that network verifies it (the audit's decision D3 stands in spirit; §6.1 makes it
workable).

## 2. Findings

### R1 — false outages where the default test addresses are blocked (P1)

Covered by the audit (F7, D2 test, item B2). New here: B2 must also recognise a **throttled**
test server (R6) and must cover the Network Diagnostics traceroute finding and the Network
Logger uptime finding, which the audit's sprint-1 notes found also go wrong.

### R2 — charts drop CJK and other non-Latin glyphs (P1, verified)

matplotlib's default family is DejaVu Sans, which has no CJK glyphs:

```
UserWarning: Glyph 23567 (\N{CJK UNIFIED IDEOGRAPH-5C0F}) missing from font(s) DejaVu Sans.
```

No `rcParams` font setting exists anywhere in the repo. Affects every chart that draws a device
name, hostname or SSID: matplotlib pages (`ui/live_graph.py`, history, app traffic, live
bandwidth, speed test, Wi-Fi heatmap, geo map, home automation, reports) and the Agg-rendered
`modules/topology_share.py` and `modules/log_chart.py`. Japanese, Korean, Thai and Indic
scripts fail the same way. Qt widgets are **not** affected: Qt falls back to the system's CJK
font (Microsoft YaHei on Chinese Windows) on its own. HTML reports render in a browser engine
and fall back too.

Limit: matplotlib does not shape right-to-left scripts (Arabic, Hebrew). A fallback font makes
the glyphs appear, but joined forms and order may be wrong. Out of scope; noted for the record.

### R3 — CSV exports are garbled in Excel for any non-ASCII text (P2)

Every CSV writer uses `encoding="utf-8"` without a byte-order mark:
`modules/network_logger.py:215,245,355`, `ui/pages/cve_page.py:816`,
`ui/pages/inventory_page.py:2317,2344,2413`, `ui/pages/log_source_panel.py:717,813`,
`ui/pages/notif_alert_history.py:902`. Excel on Windows opens a CSV without a BOM in the
system's legacy codepage (GBK on Chinese Windows, cp1252 on English and Swedish), so
"小米路由器" and "Åsa" both come out garbled. The one in-repo reader,
`modules/network_log_writer.py:82`, opens with `utf-8`; it would see `﻿` glued to the
first column name if a BOM were added without changing it.

### R4 — fallback mDNS parser keeps only ASCII labels (P2, path to confirm)

`modules/name_resolver.py:226` extracts names with `rb"[\x01-\x3f]([\x20-\x7e]{2,})"`, so any
label containing UTF-8 bytes is skipped. `modules/dns_zone_scanner.py:97` decodes DNS labels
properly (`decode(errors="replace")`), so the problem is specific to this parser. To confirm
before fixing: which discovery paths (`combined_discovery`, `passive_observer`,
`rogue_device`) reach this fallback, and how often.

Already correct: NetBIOS names decode with the live OEM codepage (`name_resolver.py:169`; GBK
on Chinese Windows), and Windows console output is parsed by structure with zh-CN fixtures
(RULE-WIN23).

### R5 — Chinese-market device types not recognised (P3)

The offline OUI database (scapy manuf) already names the vendors; verified lookups:
`00:0F:E2` → "Hangzhou H3C Technologies", `C8:3A:35` → "Tenda Technology", `00:74:9C` →
"Ruijie Networks". `modules/device_classifier_rules.py` has rules for Huawei, ZTE and Xiaomi
(router with a web port, line 51; phone, line 328) but none for H3C, Ruijie, Tenda,
FiberHome, Mercury/Fast, Phicomm, Netcore/Netis, nor the Xiaomi smart-home ecosystem (Lumi /
Aqara, Yeelink, Roborock, Dreame, Chuangmi), EZVIZ/Imou cameras or Chinese TV brands
(Skyworth, Changhong, Konka). There is no "fibre modem / ONT" handling; in most Chinese homes
the gateway is an operator-supplied Huawei, ZTE or FiberHome ONT.

### R6 — outside services fail without a readable reason (P2)

Every outbound destination and how it behaves when unreachable, blocked or throttled:

| Destination | Used by | Risk | Today |
|---|---|---|---|
| Probe Targets defaults (8.8.8.8, google.com, gstatic, Cloudflare, ipify…) | monitors, diagnostics | blocked (CN); literal IPv4 unreachable on IPv6-only networks without CLAT | R1 — false outages |
| `speed.cloudflare.com` (`download_url`, `load_url`) | `network_diagnostics.py:204`, `load_burst.py:63` | throttled to ~16 KB per connection in Russia since 2025-06-09 | measures the throttle as "slow line" — to verify |
| `raw.githubusercontent.com` (P3TERX GeoLite mirror) | Geo map download | widely reported DNS-polluted in CN | download fails; no "import a file" option; error shown with `str(exc)` (`geo_map_page.py:158`) |
| `raw.githubusercontent.com` | plugin registry, `hw_detect` | same | to check |
| `bash.ws` | DNS leak test | unknown | to check: must be "could not test", never "no leak" |
| `api.ipify.org`, `icanhazip.com`, `ifconfig.me`, `ipinfo.io` | public IP, exposure | blocked in places | to check: "could not determine", never a wrong IP |
| `ip-api.com` (HTTP) | speed-test server choice | blocked in places | safe: step 3 of a fallback chain |
| `services.nvd.nist.gov` | CVE Lookup | slow from CN | to check |
| `feodotracker.abuse.ch`, `rules.emergingthreats.net`, `api.abuseipdb.com` | Threat Intel | unknown | to check: must be `not_testable`, never "clean" (RULE-SURF1) |
| `api.macvendors.com` | vendor lookup tier 4 | optional | safe: offline tiers first |
| `api.github.com` | update check | blocked/slow in places | safe: silent, 8 s timeout, background thread |
| `cdnjs.cloudflare.com` | Network Map interactive | — | safe: the library ships in `assets/js/`; CDN is dev-only |

### R7 — DNS answers can be forged (P3)

The Great Firewall injects forged DNS answers; measurement work (GFWatch) found its forged
records in the caches of Google, Cloudflare and OpenDNS public resolvers. NetSentinel's DNS
comparison (`modules/dns_correlator.py`) and benchmark advice (`modules/network_benchmark.py`,
audit item A5) assume a resolver that answers fast answers correctly. Whether injected answers
systematically beat the real one on timing was not confirmed by the search; treat as a risk to
test, not a fact.

### R8 — "only domestic sites work" has no correct diagnosis (P2)

Iran's June 2025 shutdown left the domestic National Information Network reachable while
international traffic was cut. Russia has run mobile-internet shutdowns since May 2025, in many
regions with whitelists of Russian sites that stay reachable. In both cases NetSentinel can only
say "the internet is down" or blame the modem/ISP link, which sends the user to restart a
router that is fine.

### R9 — what already works and must not regress

Qt UI font fallback; OEM-codepage NetBIOS decoding; locale-independent console parsing
(RULE-WIN23, zh-CN fixtures); bundled Cytoscape; offline vendor tiers; offline GeoIP lookups;
environment detection and adaptive timing (ARCH RULE 26); the configurable Probe Targets card.

## 3. How regions differ — four patterns

| Pattern | What the user sees today | Where (reported; verify per network) | Generic fix (no regional data) | Regional data helps |
|---|---|---|---|---|
| **P-A Blocked test address** | false outages | mainland China; corporate, school and hotel filters; IPv6-only mobile without CLAT (IPv4 literals) | B2: a target that fails while others prove the internet works is "blocked here", not "down"; B3a: use this network's DNS | preset with working targets |
| **P-B Throttled test server** | "slow internet" from the load/download test | Russia (Cloudflare and some other hosts, ~16 KB per connection since 2025-06-09) | detect the stall signature (§5.5); report "this test server is limited on your network" | preset with an unthrottled download URL |
| **P-C Forged DNS answers** | wrong benchmark advice; possibly wrong "DNS hijack"-style findings | mainland China | do not recommend a resolver whose answers disagree with the system resolver | preset marks foreign resolvers unsuitable |
| **P-D Domestic-only internet** | "internet down" / "ISP link dropping" | Iran during shutdowns; Russian mobile shutdowns with whitelists | none possible without knowing which sites are domestic | **required**: domestic reference hosts |

Plus, for every region where people use non-English names: R2, R3, R4.

**Answer to "does this work for other regions": yes.** The generic fixes (B2, B3a, honest
failures, Unicode, stall detection) need no regional knowledge and help every listed region,
and corporate and travel networks too. Only pattern P-D needs per-region data, and that data
is a JSON file contributed and verified by someone on that network (§6.1).

## 4. Design principles

1. **Never conclude "down" from one fixed foreign address.** An outage needs agreement; a
   single failing target while others answer is "blocked here" (audit B2).
2. **Prefer the network's own resources as the first reference** — the system's DNS
   servers, the gateway, the ISP's first hop. They work everywhere without regional knowledge.
3. **Regional knowledge is data, not code**, and ships only when verified on a real network
   by someone there, with the verification recorded in the data.
4. **Suggest, never switch silently.** The app may suggest a preset; the user picks it, tests
   it and saves it. Local signals only (Windows region setting, which probes failed); no
   telemetry, no IP-to-country lookup sent anywhere.
5. **A blocked outside service is "could not test", never "clean"** (RULE-SURF1), and the
   message says what failed, why it likely failed and what to try (RULE-A2).
6. **Text is Unicode end to end**: decode it, store it, draw it, export it.
7. **Neutral wording.** Findings describe what was measured ("sites outside the country do not
   answer"), never who is assumed to be responsible.

## 5. Phase 1 — fix what is broken today

Each item lists the modules it touches, any data contract, steps, and acceptance criteria
(RULE-REQ1). Every `modules/` change is test-first (RULE-TDD1); every bug fix starts with a
failing regression test (RULE-T3).

### 5.1 Chart text in every script (R2) — small

- **New** `modules/chart_fonts.py` (leaf module, beside `modules/colours.py`; no first-party
  imports, RULE-LINT5). `install()` keeps matplotlib's current first sans-serif family (so Latin
  text is unchanged) and appends, in order, the **installed** fonts from a candidate list:
  - Windows: Microsoft YaHei (zh-Hans), Microsoft JhengHei (zh-Hant), Yu Gothic / Meiryo (ja),
    Malgun Gothic (ko), Leelawadee UI (th), Nirmala UI (Indic), Segoe UI (Arabic, Hebrew,
    Greek, Cyrillic)
  - macOS: PingFang SC, PingFang TC, Hiragino Sans, Apple SD Gothic Neo
  - Linux: Noto Sans CJK SC/TC/JP/KR, Noto Sans
  Only installed fonts are listed (checked through `matplotlib.font_manager`), so matplotlib
  never logs "findfont: Font family not found". matplotlib ≥ 3.6 falls back per glyph;
  pinned version is 3.10.9.
- Called once at startup by `app.py`, `cli.py` and `svc.py` (the RULE-WIN26 pattern), and by
  `modules/topology_share.py` and `modules/log_chart.py` before they render, since those can
  run headless. `install()` is idempotent.
- RULE-B1 (`hiddenimports` in the three specs), RULE-T1, RULE-T4 (smoke test).
- Tests: (1) RED today: render "小米路由器" with warnings as errors, skipped when no CJK font is
  installed (GitHub's Ubuntu runner has none; Windows release CI has YaHei); (2) the first
  family is unchanged; (3) a missing candidate font is not listed; (4) calling `install()`
  twice leaves the same list.

Done when:
1. Rendering CJK, Japanese, Korean and Thai sample text raises no missing-glyph warning on
   Windows.
2. Latin chart text renders with the same font as before (pixel-identical sample chart).
3. Verified in live app: a device renamed "小米路由器" shows correctly on the Network Map
   static view and in a chart; the exported topology PNG shows it too.

### 5.2 CSV files that Excel opens correctly (R3) — small

- **New** helper `open_csv_for_excel(path, mode)` in a leaf module (e.g.
  `modules/csv_export.py`): new files are written as `utf-8-sig` (BOM first); append mode
  writes `utf-8` without a second BOM.
- Change the ten writer sites listed in R3 to the helper. `network_logger.py`: the two
  file-creating writes (215, 245) gain the BOM; the append (355) does not.
- Change every reader to `encoding="utf-8-sig"`, which accepts files with and without a BOM:
  `modules/network_log_writer.py:82` (the only in-repo reader of these files; the `tools/`
  readers parse other data).
- **Data contract change:** CSV files gain a 3-byte BOM. PowerShell `Import-Csv` and Excel
  handle it; Python readers must use `utf-8-sig`. Note it in the CHANGELOG.
- Guard test: an AST scan finds no `csv.writer` over a file opened with `encoding="utf-8"` in
  `modules/` or `ui/` (RULE-ENFORCE1).

Done when:
1. Every exported CSV starts with `EF BB BF` (test per site, or through the guard plus one
   test of the helper).
2. A Network Logger file created by the old build (no BOM), then appended to by the new build,
   still reads back with correct column names (test).
3. Verified in live app: an Inventory export containing "小米路由器" and "Åsa" opens correctly
   in Excel by double-click.

### 5.3 Non-ASCII mDNS names (R4) — small, after one check

1. Check (read-only): trace which discovery paths call the fallback parser at
   `name_resolver.py:226`, and whether a richer mDNS path normally names the device first.
2. If it is reachable: parse DNS names by length-prefixed labels (as
   `dns_zone_scanner._decode_name` already does) and decode UTF-8 with `errors="replace"`;
   keep the `_MDNS_ZONE_LABELS` filter.
3. Same check for other name sources: DHCP option 12 (devices send UTF-8 although the RFC says
   ASCII), LLMNR, and reverse-DNS names in IDNA form (`xn--…` should display decoded).

Done when:
1. A captured mDNS response for "张三的iPhone.local" and one for "Åsas-iPhone.local" resolve
   to those names (test with real packet bytes).
2. ASCII-only responses resolve exactly as before (existing tests stay green).

### 5.4 False outages — move the audit's B-items forward (R1) — medium

The audit plans this as sprints 4–5 (D3 split → B1 → B2 behind
`experimental/probe_reachability_hint` → B3a → v2.7.0). Keep the design; add:

- **Evidence sources that need no regional knowledge:** the system's configured DNS resolving
  `dns_name`, the gateway answering, and the HTTP check, as "the internet works" evidence
  alongside the other probe hosts.
- **Coverage:** B2's hint must also stop (a) the Network Logger's false Critical uptime
  finding (`root_cause_correlator._correlate_logger`) and (b) the Network Diagnostics
  traceroute "likely your ISP" finding (`_correlate_isp`) for a target that never answered.
  The audit left (b) open; this plan says cover both.
- **Throttle awareness:** see 5.5.

Done when: the audit's D2 scenario test passes (zero High/Critical internet findings, one
app-health condition with a CTA to Probe Targets), and a second scenario — every default
target blocked, system DNS and the HTTP check answer — reaches the same result.

### 5.5 Outside services fail honestly (R6, pattern P-B) — medium

Step 1, read-only: for each "to check" row in R6, drive the code path with the destination
(a) refusing, (b) timing out, (c) returning a forged address, (d) stalling after 16 KB.
Record the user-visible result in a table appended to this document.

Step 2, fixes (each with a failing test first):
- **Throttle signature** (`modules/load_burst.py`, `modules/network_diagnostics.py`): when
  every parallel transfer stalls at roughly the same small byte count while the connection
  itself was fast, the result is `not_testable` with "This test server is limited on your
  network, so this test can't measure your line. Choose another download address in Probe
  Targets." — never a throughput number.
- **GeoIP download** (`ui/pages/geo_map_page.py`): translate the failure through the error
  catalogue (RULE-A2; today `error.emit(str(exc))`), name the likely cause (the download
  server can't be reached from this network), and add **"Import a .mmdb file…"** so a user can
  load a file downloaded another way. The import copies into `get_app_data_dir()` (RULE 23)
  and validates the file by opening it before replacing the current one. This is a small new
  control — owner decision Q5.
- **DNS leak test, public IP, Threat Intel feeds, CVE Lookup**: whatever step 1 shows as "clean",
  "no leak" or a wrong value on failure becomes `not_testable` / "could not determine", with a
  reason.

Done when:
1. Every R6 row marked "to check" has a recorded result, and none shows a clean, green or
   wrong value when its destination is blocked (tests per path).
2. A mocked server that stalls every connection at 16 KB yields `not_testable` with the
   throttle message, and a normal slow server still yields a number (test).
3. Verified in live app: with the hosts file sending `raw.githubusercontent.com` to
   `0.0.0.0`, the Geo map download shows the translated message and the import button works.

## 6. Phase 2 — fit regional networks

### 6.1 Verified region presets (pattern P-A, P-B, P-C; prerequisite for 6.2) — medium

Revisits the audit's decision D3 ("skip presets until someone on that network verifies the
endpoints") by building the verification step itself, so presets ship only once verified.

**Data contract** — one file per preset, `assets/probe_presets/<id>.json`, bundled (RULE-B1:
spec `datas`):

```json
{
  "format": 1,
  "id": "cn-mainland",
  "name": "Mainland China",
  "status": "draft",
  "verifications": [
    {"by": "<github handle>", "date": "2026-12-20", "network": "China Telecom fibre, Shanghai",
     "app_version": "2.7.0", "report": "<issue URL>"}
  ],
  "fields": { "<sparse ProbeSettings fields — the audit's A2 format>": "..." },
  "domestic_hosts": ["..."],
  "notes": "..."
}
```

- **New** `modules/probe_presets.py` (pure, TDD): loads and validates presets; `fields` go
  through `parse_probe_settings()`; unknown keys are refused; `status` is `verified` or
  `draft`.
- Settings → Monitoring → Probe Targets gains **"Start from a preset"**: lists `verified`
  presets only (drafts appear behind `experimental/probe_presets_drafts`, for verifiers). It
  fills the form without saving; the user runs **Test these targets** (audit B1), then Save
  writes only the fields that differ from the defaults (audit A2).
- **Suggestion:** when B2 has marked default targets as blocked, the app-health condition's
  CTA names the preset whose id matches the Windows region setting, if a verified one exists
  (principle 4). Without a match it opens the card as in B2.
- **Verification tool:** `NetSentinel-cli probe-targets --test [--preset <id>] --report` runs
  B1's checks against the default and the preset targets and prints a Markdown report with
  one row per target (answered / no answer / forged-looking / stalled, response time). The
  report holds no public IP, MAC or hostname; the network description is typed by the
  person. A GitHub issue template "Preset verification" asks for the pasted report.
- **Verified means:** at least N reports (owner decision Q3) from different ISPs, every
  preset target answering. Updating `status` is a reviewed PR that links those reports.
- **Seed drafts (candidates only, not verified — for contributors to test):**
  - `cn-mainland`: resolvers 223.5.5.5 (AliDNS), 119.29.29.29 (DNSPod), 180.76.76.76 (Baidu),
    114.114.114.114; ping and TCP targets on those resolvers plus `www.baidu.com`,
    `www.qq.com`; `dns_name` `www.baidu.com`; `web_url` the Microsoft connectivity test URL
    (expected to work; verify); public IP, download/load URLs and DNS leak test left empty
    until a working domestic option is verified (empty disables that test with "not set up"
    — never a failure). `domestic_hosts`: `www.baidu.com`, `www.qq.com`, `www.taobao.com`.
  - `ru`: defaults kept except `download_url`/`load_url` (throttled Cloudflare), pending a
    verified replacement; `domestic_hosts` pending a contributor.
  - No other drafts until someone on that network offers one.
- First verifier to ask: two4i6, through the audit's C5 message (agent drafts, owner posts).

Done when:
1. A preset file with an unknown field, an invalid host or a bad status fails loading with a
   field-named error (tests).
2. A `draft` preset is not listed unless the experimental flag is on (test).
3. Choosing a preset fills the form and saves only differing fields (RULE-T7 test).
4. The CLI report for a mocked network has one correct row per target and contains no IP of
   this machine (test).
5. Verified in live app: pick a preset, test, save; the next monitoring cycle uses it.

### 6.2 "Only domestic sites answer" diagnosis (pattern P-D) — medium, new behaviour

New behaviour, so it needs an explicit go (owner decision Q4), and it ships behind
`experimental/reachability_split` (RULE-EXP1).

- **New** `modules/reachability_split.py` (pure, TDD). Input: per-target results tagged
  `domestic` (from the active preset's `domestic_hosts`, or hosts the user adds) or
  `international` (all other probe targets). Output one of: `all_up`, `target_blocked` (B2's
  case: some international targets fail, others answer), `international_down` (every
  international target fails while domestic ones answer, for M consecutive cycles), `all_down`
  (a real outage — existing findings unchanged).
- `modules/root_cause_correlator.py` gains one correlator for `international_down`: a
  **Warning** finding: "Sites inside the country answer; sites outside it do not. Your router
  and connection to your provider are working. This usually means international access is
  restricted or an international link is down — nothing on your network can fix it." Technical
  detail lists every target with its result (RULE-A1). It replaces, for that period, the
  "internet link keeps dropping" and "likely your ISP" findings, and it is never Critical.
- The Network Logger timeline marks the period as "international only", not as an outage, so
  uptime is not counted as lost (it is a different state).

Done when (scenario tests, `integration` marker, extending the audit's D2):
1. Iran-like: all international targets fail, domestic answer → one Warning finding, zero
   High/Critical internet findings.
2. China-like: some international targets fail, others answer → B2's result, not this one.
3. Real outage: everything fails → today's outage findings, unchanged.
4. No preset and no user-added domestic host → behaviour identical to today plus B2.

### 6.3 DNS answers that cannot be trusted (pattern P-C) — small

- `modules/network_benchmark.py` advice (after the audit's A5) never recommends a resolver
  whose answer for the test name disagrees with the system resolver's answer; the row shows
  "answers differ from your network's DNS" (Info). Disagreement alone is not an alarm (CDNs
  return different addresses), so this only removes the recommendation, it raises nothing.
- A preset can mark resolvers `"unsuitable_resolvers"` (extends the 6.1 contract; optional
  field) so they are left out of the benchmark's recommendation.
- Not planned: active forgery detection (querying a host that runs no DNS server and treating
  any answer as injected, the GFWatch method). It works but is a new diagnostic; only on
  explicit request.

Done when: with mocked resolvers where 8.8.8.8 answers fastest but with a different address
than the system resolver, the advice names the system resolver or a consistent one (test).

### 6.4 Device recognition for regional hardware (R5) — small, data only

- `modules/device_classifier_rules.py` (457 lines; budget 780) gains vendor patterns, using
  existing labels so no UI changes:
  - Router / Gateway (with a web port): H3C, Tenda, Mercury, Fast, Phicomm, Netcore, Netis,
    FiberHome, and Huawei/ZTE ONTs. No new "ONT" label (avoids a new UI string and badge);
    the gateway rule already catches them — confirm with real OUIs.
  - Network Switch / Wireless Access Point: H3C, Ruijie (enterprise lines).
  - Smart-home: Lumi United (Aqara), Yeelink, Roborock, Dreame, Chuangmi; cameras: EZVIZ,
    Imou (Hikvision and Dahua already present).
  - TV: Skyworth, Changhong, Konka (Hisense and TCL present). Phones: Honor, Meizu, Nubia.
  - The same pass for European and Latin American ISP equipment: Sercomm, Arcadyan, Askey,
    Nokia / Alcatel-Lucent ONTs, KAON, Vantiva.
- `modules/vendor_hints.py` `vendor_from_hostname()`: hostname prefixes seen on these devices
  (`MiWiFi-`, `HUAWEI-`, `HONOR-`, `Redmi-`). Only patterns confirmed from a real device list;
  SSID-style names (`ChinaNet-`, `CMCC-`) are network names, not hostnames, and need evidence
  before use.
- Rule-order hazard: Huawei, ZTE and Xiaomi make phones and routers; the router rule requires
  a web port. Tests must include a Huawei phone with no open ports (stays a phone) and a Xiaomi
  plug (stays smart-home).

Done when: a parametrised test maps each added vendor string (as the offline OUI database
returns it) plus ports to the expected label, and every existing classifier test is unchanged.

## 7. Order

| Sprint | Items | Size | Ships in |
|---|---|---|---|
| (audit 2, unchanged) | A1–A7 → commit gate → chaos run → v2.6.3 | medium | v2.6.3 |
| R1 | 5.1 fonts, 5.2 CSV, 5.3 check, 5.5 step 1 (read-only) | small | v2.6.4, or v2.6.3 if the owner adds them (Q1) |
| R2 = audit 4 + 5 | D3 split, B1, B2 + 5.4 additions + 5.5 throttle signature, B3a → chaos → v2.7.0 | medium | v2.7.0 |
| R3 | 5.3 fix, 5.5 step 2 rest, 6.4 vendors; RULE-STAB1 slot for v2.7.0 regressions | small–medium | v2.7.1 |
| R4 | 6.1 presets + CLI report + issue template; owner posts C5 to two4i6 | medium | v2.8.0 |
| R5 | 6.2 (if approved), 6.3 → chaos → v2.8.0 | medium | v2.8.0 |

Sprint R4 is gated on a real person verifying `cn-mainland`; until then the preset stays a draft
and the generic fixes (R2) are what Chinese users get.

## 8. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| Q1 | Add 5.1 and 5.2 to the v2.6.3 sprint, or ship them after it? | After it, as v2.6.4 — keeps v2.6.3's chaos-tested scope unchanged |
| Q2 | Revisit D3: presets allowed once verified through the 6.1 protocol? | Yes — the protocol enforces D3's intent |
| Q3 | Reports needed before a preset is `verified` | 2, from different ISPs (blocking in China differs between Telecom, Unicom and Mobile) |
| Q4 | Build 6.2 (domestic-only diagnosis)? It is new behaviour | Yes, behind the flag, after R2 has shipped |
| Q5 | Add "Import a .mmdb file…" to the Geo map (small new control) | Yes — without it a blocked download has no way forward |
| Q6 | CSV BOM always, or a setting? | Always — Excel is the main consumer; Python readers move to `utf-8-sig` |
| Q7 | Preset suggestion keyed on the Windows region setting | Yes, only after B2 has evidence, and only to choose which preset to name |

## 9. Not covered

- Interface translation (Chinese menus): separate plan; the audit's E3 scoping spike is the
  first step.
- Store listing, README and community posts in Chinese: no app code; separate checklist.
- Proxy and PAC support: the audit's E2 spike.
- IPv6 resolvers in Probe Targets: the audit's E1 (also helps IPv6-only networks, pattern P-A).
- Right-to-left text shaping in charts.
- Active DNS-forgery detection (6.3, last bullet).

## 10. Sources

- Cloudflare, "Russian Internet users are unable to access the open Internet" (June 2025):
  https://blog.cloudflare.com/russian-internet-users-are-unable-to-access-the-open-internet/
- Mediazona, "The 16-kilobyte curtain" (2025-06-19):
  https://en.zona.media/article/2025/06/19/cloudflare
- Filter.Watch, "Iran's Stealth Blackout" (2025-10-02):
  https://filter.watch/english/2025/10/02/irans-stealth-blackout-a-multi-stakeholder-analysis-of-the-june-2025-internet-shutdown/
- Internet Society Pulse, "When networks stay up but services disappear":
  https://pulse.internetsociety.org/en/blog/when-networks-stay-up-but-services-disappear/
- Carnegie Endowment, Russia internet restrictions (December 2025):
  https://carnegieendowment.org/russia-eurasia/politika/2025/12/russia-internet-restrictions
- Meduza, white list of services during mobile blackouts (2025-08-07):
  https://meduza.io/en/news/2025/08/07/russia-prepares-white-list-of-essential-services-to-keep-online-during-mobile-internet-blackouts
- Hoang et al., "How Great is the Great Firewall? Measuring China's DNS Censorship" (USENIX
  Security 2021): https://arxiv.org/abs/2106.02167
- Citizen Lab, GFWatch:
  https://citizenlab.ca/2021/11/gfwatch-a-longitudinal-measurement-platform-built-to-monitor-chinas-dns-censorship-at-scale/

## 11. Sprint R1 results — 2026-12-11

### 5.1 Chart fonts — done

- `modules/chart_fonts.py` `install()`: keeps the font matplotlib resolves today first and
  appends the installed fallbacks. Correction to §5.1: the list must go in `font.family`
  itself. Put under `font.sans-serif`, matplotlib uses only the first installed entry
  (measured: still "Glyph missing from font(s) DejaVu Sans").
- Called where matplotlib is already loaded, not at startup. Startup does not import
  matplotlib today, and `install()` costs about 0.14 s. 13 modules build figures; each now
  calls it: `modules/log_chart.py`, `modules/topology_share.py`, `ui/live_graph.py`,
  `ui/tabs_monitors.py`, `ui/topology_widget.py` and eight pages.
- Tests: `tests/test_chart_fonts.py` covers CJK, Korean and Thai rendering, Latin font
  unchanged, uninstalled fonts not listed, idempotence, and an AST guard that every module
  importing `matplotlib.figure`/`pyplot` calls `install()`. Each property test was checked
  against a deliberately broken implementation; one check (`!= primary`) protected nothing and
  was removed. `tests/test_topology_share.py` has a regression test for the exported PNG.
- RULE-B1: added to `NetSentinel.spec` and `NetSentinelCLI.spec` (the service build has no
  chart code). RULE-T4: added to `app.py` `_smoke_test()`.

### 5.2 CSV for Excel — done, smaller than planned

No helper module was needed. Python's `utf-8-sig` encoder writes the BOM only at position 0,
so appending to an existing file never adds a second one, and an old file without a BOM stays
without one (measured). Every writer and reader of these files now uses `utf-8-sig`:
`modules/network_logger.py` (3), `modules/network_log_writer.py` (reader),
`modules/report_exporter.py` (`save_csv_report`), `modules/exporter.py` (the four CSVs in the
data-export ZIP, two sites the plan missed), and seven UI export sites. Guard:
`tests/test_csv_excel_encoding.py`. Test files that read logger output moved to `utf-8-sig`;
`tests/test_inventory_diff_csv_export.py` now also asserts the BOM.

### 5.3 Non-ASCII mDNS names — checked; fix stays in R3, lower priority

`name_resolver._mdns_name()` is not a rarely used fallback: `resolve()` calls it for every
device, and it is the only mDNS *name* source (`combined_discovery._mdns_query` records only
addresses). Its ASCII-only regex returns "" for any hostname containing non-ASCII bytes.
Correction to R4: this is a reverse (PTR) lookup, so it returns the device's **hostname**, not
its display name. Apple devices are understood to transliterate their names to ASCII for the
hostname (not verified here), so "张三的iPhone" usually arrives as an ASCII hostname. The
visible impact is mainly non-Apple devices with non-ASCII hostnames. Fix as planned in R3.

### 5.5 step 1 — outside services, read from code (not reproduced live)

| Path | When the destination is blocked or throttled | Verdict |
|---|---|---|
| CVE Lookup (NVD) | `URLError` → `not_testable` with a reason; other errors → error | OK |
| Threat Intel feeds | each feed falls back to its cache; all failed and no cache → `scan_not_testable` | OK; progress line shows raw exception text (RULE-A2, minor) |
| Exposed to Internet (public IP) | no WAN IP → `not_testable` | OK |
| DNS leak test | "DNS leak test unavailable: <raw exception>" | honest; raw text (RULE-A2, minor) |
| Diagnostics quick download (`_speed_test`) | stall → 20 s timeout → −1 (failure) | honest |
| **Load burst** (What's Wrong? / Connection Watch) | throttled at ~16 KB per stream → "0.0 Mbit/s" in the summary; the under-load comparison runs on an idle line, so `_load_finding` silently raises nothing | **false clean and a misleading number** — the throttle-signature fix in 5.5 step 2 stands; it lives in `modules/load_burst.py` + `modules/layer_watch_findings.py` |
| GeoIP download | `error.emit(str(exc))`; no "import a file" option | fix as planned (Q5) |
| Plugin registry | `error.emit(str(exc))` | RULE-A2, minor |
| `hw_detect` remote list | silent fallback | OK (optional data) |

## 12. Sprint R3 results — 2026-12-13

Base `0efada5`. Owner answers: Q1 base committed first (done in another session); the
`error_text` additions, the speed test "could not test" and the City-type import check as
recommended; Fast, Netcore, Imou, Chuangmi, hostname prefixes and EU/LatAm ISP equipment left
out; the `https://1.1.1.1` HTTP-check "No answer" bug (R2 live check) not in R3.

### 5.5 step 2 — outside services fail honestly

- **`modules/error_text.py`**: two new kinds, `connection_reset` (a connection cut off
  after it opened — what a filter does) and `certificate` (a certificate that does not
  verify — a forged DNS answer or an intercepting proxy; also a wrong PC clock).
  **Correction to the R3 plan:** `explain()` already finds the socket error inside a real
  urllib `URLError`, through `__context__` (urllib raises it inside the `except`); only a
  hand-built `URLError` lacks it. No `URLError.reason` handling was added. The GeoLite page
  lost the cause only because its worker emitted `str(exc)`.
- **Threat feeds** (`modules/threat_intel.py`): `refresh_from_feeds()` now returns
  `FeedRefresh(entries, feeds)`, one `FeedStatus(name, state, reason)` per feed in `FEEDS`
  order (`fresh` / `cache` / `failed`); the progress line reads "<feed>: could not be
  downloaded. <plain reason>", the raw error goes to the log. `feed_summary()` names each
  stale or missing feed. The page: all failed → VIOLET "Could not test: no threat feed could
  be downloaded from this network…"; some failed → the normal line plus the summary in
  AMBER. The worker attaches the states to `ThreatIntelDB.feeds`.
- **GeoLite download**: `_DownloadWorker.error` carries the exception (RULE-A2). New
  `GEOLITE_DOWNLOAD` text: "This network may block the server, or the link was rejected. Get
  the file another way and import it." `_dl_status` now wraps.
- **Speed test**: `SpeedServersUnreachable(RuntimeError)` (`modules/speed_tester_backends.py`)
  when the pure-Python backend cannot fetch a server list or no server answers — the last
  step of the cascade, so it means no backend reached a server. `SpeedTestWorker.not_testable`
  → `SpeedTestPage._on_test_not_testable`: VIOLET "Could not test your speed. No test server
  could be reached. The internet may be down, or this network blocks them.", gauge "NOT
  TESTED", history row "● Not tested", `last_run_not_testable = True`. `test_failed` still
  fires (Network Grade waits on it); `ui/tabs.py` reads the flag and sets the registry to
  `not_testable` instead of `error`. Not covered by a test (needs a Dashboard,
  RULE-TP4-DASH): the `ui/tabs.py` lambda — checked in the live app instead.
- Not changed: the scheduled background speed test path, the plugin registry message.

### Q5 — Import a .mmdb file…

`modules/geo_locator.py::import_db_file(src, dest=None)`: copies to `<dest>.mmdb.import`,
opens it with maxminddb, accepts a database type containing "City" (GeoLite2-City,
GeoIP2-City, DBIP-City-Lite), then replaces `dest`; any failure removes the copy and leaves
`dest` untouched. `DatabaseImportError` (plain text written by the module) for "not a MaxMind
database file" and "a <type> database … needs a City database". Measured: replacing a `.mmdb`
that maxminddb 3.3.0 holds open works on Windows, so no close-first step is needed. Page:
"Import a .mmdb file…" beside "Reload DB", always visible; `_ImportWorker` in the page file
(`done` / `rejected` / `failed`); unreadable file or failed copy → new catalogue entry
`GEOLITE_IMPORT` (opts in to `FILE_KINDS`). Tests build a real tiny MaxMind DB byte by byte
(`tests/_mmdb_fixture.py`), so validation runs the real reader.

### 5.3 — non-ASCII mDNS names

`name_resolver._mdns_ptr_label()` reads the reply by structure (questions skipped, first PTR
answer's target, decoded by `dns_zone_scanner._decode_name`, UTF-8 with `errors="replace"`)
and returns its first label; the old regex stays as the fallback for a reply with no readable
PTR answer. Found while testing: the old regex turned "Åsas-iPhone.local" into **"iPhone"** — a
wrong name, not a blank. A PTR target cut off by a short reply is not half-read (returns "",
then the fallback). Tests use real reply bytes, with and without the echoed question.

### 6.4 — Chinese-market vendors (data only)

Vendor strings checked against the offline OUI database. Added to existing rules:
Router / Gateway (web port) `h3c`, `tenda technology`, `mercury communication`, `phicomm`,
`netis technology`, `fiberhome telecommunication`; Network Switch `h3c`, `ruijie`; Wireless
Access Point `ruijie`; IP Camera `ezviz`; Smart Bulb `yeelink`; Smart Home Hub `lumi united`
(Aqara); IoT Device `roborock`, `dreame`. Corroboration only (rules that also need a
hostname, as Hisense/TCL): Smart TV `skyworth`, `changhong`, `konka`; Android Device `honor`,
`meizu`, `nubia`. Huawei/ZTE ONTs were already "Router / Gateway" with a web port (pinned by a
test). Correction to 6.4: a Xiaomi device with no web port is "Unknown Device" today, not
smart-home; the test pins that it does not become a router. Left out: Fast and Netcore
(ambiguous OUI names), Imou and Chuangmi (no OUI entry), hostname prefixes (no real device
list), EU/LatAm ISP equipment. Seen, not fixed: the existing `zte` pattern also matches
"Aztech …" (it makes routers, so harmless).

### ✅ Live check (RULE-T6) — 2026-12-13

Temporary hosts-file entries (`0.0.0.0` and `::`, owner-approved, admin shell) for
`raw.githubusercontent.com`, `www.speedtest.net`, `feodotracker.abuse.ch`,
`rules.emergingthreats.net`, plus `cli.speedtest.net` (added with the owner's go-ahead: the Ookla
CLI falls back to it for its server list, so blocking `www.speedtest.net` alone let the CLI
measure 228/59 Mbps). Driven through UIA (`python app.py`), colours read from screenshots.
Afterwards the hosts file was restored from its backup (hash matches, no active lines) and all
five names resolve again.

**Verified in live app:**
- **(a) Geolocation Map** — with no database, "Quick Download" shows red "⚠ The GeoLite2
  download failed. This network may block the server, or the link was rejected. Get the file
  another way and import it." (wrapped, no raw text; the raw `URLError` is in the app log).
  "Import a .mmdb file…" with a copy of `GeoLite2-City.mmdb` shows green "Imported.
  GeoLite2-City.mmdb is now in use.", the map plots the threat-intel IPs and the table fills in
  country/city. `notes.txt` and a text file renamed `fake.mmdb` are each refused with "⚠ … is
  not a MaxMind database file. The current database was kept."; the database's hash and mtime
  are unchanged and no `.import` file is left. Quick Download is hidden while a database is
  loaded, so the check moved the live file aside and restarted the app; the file is back
  (same hash).
- **(b) Speed Test** — Run gives violet "⚠ Could not test your speed. No test server could be
  reached. The internet may be down, or this network blocks them. Try again later.", the gauge
  shows NOT TESTED with "—", the new history row's STATUS reads violet "● Not tested", and the
  Speed Test flyout dot and the Getting Started rail dot are both `#A78BFA` (VIOLET,
  `not_testable`), not RED — the `ui/tabs.py` wiring that has no automated test
  (RULE-TP4-DASH). The "Engine: Ookla CLI ✓" chip stays: it says which engine is installed, not
  how the run went.
- **(c) Threat Intel** — Update Feeds with saved copies: AMBER "1603 indicator(s) loaded from
  feeds… Feodo Tracker (Botnet C2) could not be downloaded from this network, so its saved copy
  is used. Emerging Threats Compromised IPs could not be downloaded…, so its saved copy is
  used." With `%APPDATA%\NetSentinel\threat_feeds` renamed away: VIOLET "Could not test: no
  threat feed could be downloaded from this network and none has a saved copy, so no indicators
  are current. The host name could not be found. DNS may be unavailable, or the name is
  misspelled." No raw exception in either. The refresh had recreated an empty `threat_feeds`
  folder; it was removed (checked empty) and the original renamed back (files and mtimes
  unchanged).

**Found during the live check, not fixed (R4 candidates):**
1. ✅ (R4 2a) Threat Intel status line does not wrap: at a 1328 px window the feed names and the reason
   are cut off on screen ("…its saved cc"); the full text is only in the UIA name. Likely
   `setWordWrap(True)` on `_status_lbl` (`ui/pages/threat_intel_page.py`) plus a RULE-T7 check.
2. ✅ (R4 2b) `0x8001010d` startup race (crash log +208 bytes at 12:36:58, main thread, `app.py:1734`
   `_splash.show()`): the splash becomes visible to UIA clients before
   `warm_up_uia_provider()` runs (line 1742), and a client polling the desktop at that moment
   (here the live-check driver; the chaos harness or a screen reader could too) hits the
   RULE-WIN10 fault. Non-fatal — the app ran the whole Speed Test check afterwards. Pre-existing
   (`app.py` untouched this sprint). Candidate: warm UIA on the splash's HWND before `show()`;
   needs a spike (RULE-SPIKE1) and the RULE-WIN10 tests.
3. One app instance exited with code 0 and no log line or crash record at about 10:41 (between
   the Geo and Speed Test checks). The Dashboard's close path ends in `os._exit(0)`; most
   likely the window was closed by hand — owner to confirm.

### ✅ R2 bug: default HTTP check `https://1.1.1.1` read "No answer"

Root cause (reproduced): `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`.
1.1.1.1 chains to an SSL.com root that Windows downloads only when its own code verifies a
certificate; Python's `ssl.create_default_context()` reads just the roots already in the
store, and `network_diagnostics._http_check()` turned the exception into code 0 → "No answer".
With certifi's roots and the app's `NetSentinel/2.0` User-Agent the check gets 301 →
`one.one.one.one` → 200. Fix: `_https_context()` (Windows store + certifi bundle, cached; lazy
`import certifi`, falls back to the store alone) passed to `urlopen`. Verification stays on.
certifi already ships as a `requests` dependency. Also fixes the Health Check's "Cloudflare"
HTTP row (same function). New rule RULE-NET3 (written before the fix, RULE-TP4). Tests in
`tests/test_network_diagnostics.py`: a local HTTPS server on 127.0.0.1 signed by a runtime test
CA, certifi pointed at it — RED (0, same error) before, 200 after; plus a guard that a
certificate from an untrusted CA still fails. Live: `_http_check("https://1.1.1.1")` → 200.
Seen, not fixed: (✅ R4 3c) `_http_check` times with `time.monotonic()` (RULE-WIN29; the Probe Targets rows
time themselves with `perf_counter`); a remaining certificate failure still reads "No answer".

### Next sprint queue (R4)

1. Owner: chaos run → `/bump 2.7.1` (R3 + this fix).
2. ✅ Stabilization slot (RULE-STAB1): the Threat Intel status wrap (finding 1) and the
   `0x8001010d` splash race spike (finding 2).
3. 6.1 presets + CLI report + issue template; owner posts C5 to two4i6 (§7 R4, gated on a real
   `cn-mainland` verification). → deferred to R5: owner kept it out of R4's scope.
4. Carried: ✅ `threat_intel._cache_dir()` writes under `%APPDATA%`, not `get_app_data_dir()`
   (RULE 23); Network Grade uptime and the ISP report still count blocked hosts (R2 deviation d)
   → deferred to R5, out of R4's scope; ✅ the `_http_check` timing; the "certificate" reason
   above → deferred to R5, out of R4's scope.

## 13. Sprint R4 results — 2026-12-13

Base `46241c3`. Owner approved the plan and the recommendations: startup blocking noted only
(below), `_dns_latency` added to 3c, both registry workers in 3b. The owner's dependency bump
(`tplinkrouterc6u ~=5.45`, `apm-cli 0.40.1`) went through its own commit gate and was committed
alone as `387026c`; everything below is the R4 commit after it. Nothing pushed.

**Done (each test watched RED first, then GREEN):**
- **0 — online vendor lookup at startup (privacy).** `reenrich_known_devices(..., allow_online=False)`
  passes it to `lookup_vendor()`; `app.py` reads `privacy/mac_vendor_online_lookup` (default
  True, same key as `ui/scan_wiring.py`) on the GUI thread and passes it. Tests:
  `TestItRespectsTheOnlineLookupSetting` (3, written by another agent, reviewed: sound); the
  `known_vendor` stub now takes `**_kw`. `_REENRICH_GENERATION` stays 1 (no re-run).
- **1 — Status block** says R3 + the 1.1.1.1 fix are committed in `46241c3`.
- **3a — threat feed cache (RULE 23).** `_cache_dir()` = `get_app_data_dir()/threat_feeds`
  (`modules.app_paths`, leaf, no cycle); `_migrate_old_cache()` moves each `FEEDS` file from
  `%APPDATA%\NetSentinel\threat_feeds` with `shutil.move` (keeps mtime), never over an existing
  copy, removes the old folder only when empty. 3 tests in `test_threat_intel.py`.
- **3b — plugin registry (RULE-A2).** `settings_cards._FetchRegistryWorker` and
  `tabs_recon._ScanPluginRegistryFetchThread`: `error = pyqtSignal(object)`, emit the exception;
  the Settings slot now uses `show_worker_error(..., WE.PLUGIN_REGISTRY)` (was raw text plus a
  wrong "check the plugins folder" hint). `tests/test_plugin_registry_errors.py` (3).
- **3c — RULE-WIN29.** `_http_check` and both `_dns_latency` branches use `perf_counter`
  (`_speed_test` keeps `monotonic`: a 2 MB throughput, not a latency). 3 tests in
  `test_probe_timing_precision.py`.
- **2a — Threat Intel status line** on its own full-width row, `setWordWrap(True)`. RULE-T7
  `TestStatusLineShowsItsWholeText` (RED: no wrap).

**Verified in live app (RULE-T6), 13:16:** `python app.py` with `HTTPS_PROXY`/`HTTP_PROXY` =
`http://127.0.0.1:9` (process-scoped, no hosts edit, nothing to restore), window 1312×892
client. Update Feeds → AMBER "1603 indicator(s) loaded from feeds… Feodo Tracker (Botnet C2)
could not be downloaded from this network, so its saved copy is used. Emerging Threats
Compromised IPs could not be downloaded…, so its saved copy is used." shown whole on two lines
(label 925×30, inside the window; screenshot checked). The same launch ran the 3a migration on
the real profile: both files moved to `%LOCALAPPDATA%\NetSentinel\threat_feeds` with the same
hashes (`9CF206B4…`, `EF1C98C8…`) and mtimes (2026-12-09 23:36:57); the old `threat_feeds`
folder is gone (`%APPDATA%\NetSentinel` is left, empty).

**2b evidence — the splash race reproduced again.** First live launch: crash log 6,785,419 →
6,785,627 (+208 bytes), `0x8001010d` at `app.py:1734` (`_splash.show()`), with the UIA driver
scanning the desktop from launch. The second launch, whose driver waited 25 s (past the splash)
before its first UIA scan, added 0 bytes.

**✅ 2b — splash race fixed (RULE-SPIKE1 spike `docs/spikes/splash-uia-warmup-before-show.md`,
approved by the owner).** PoC in a bare PyQt app with a UIA client polling from before launch:
warmup after `show()` (today's order) faulted 6/6 launches, warmup on the hidden splash's HWND
before `show()` 0/6, and the provider was returned before `show()` (`True`, about 6 ms). Change:
`app.py` calls `warm_up_uia_provider(int(_splash.winId()))` before `_splash.show()`, still inside
`if not _start_minimised:` (a tray-only start is unchanged; the second call site after
`window.show()` is unchanged). Tests, RED first: `test_app_py_warms_the_splash_before_showing_it`
(AST order guard, `assert 1742 < 1734`), and the monkey end-to-end test now polls from before
launch; on the real app it logged `0x8001010d` at `app.py:1734` twice before the change and
passed after it. That test also had an older defect, now fixed: it matched the window to
`Popen.pid`, but the venv's `python.exe` is a launcher whose child owns the window, so it failed
with "no UIA window within 90s" on any tree. **Verified in live app:** 3 launches of `app.py`
on the real profile with a UIA client polling from 0.5 s before launch: `netsentinel_crash.log`
6,785,627 → 6,785,627 (+0) each time, and the client read the Dashboard title ("NetSentinel")
about 7.2 s after launch.

**Seen, not fixed:** the startup re-enrichment pass runs on the main thread before the window
shows; with online lookups on (the default), each MAC that misses locally is a blocking HTTP
call (5 s timeout, 1.2 s spacing). Dormant until `_REENRICH_GENERATION` is bumped.

**RULE-SD1:** (1) full suite `[PASS]` — 9403 passed, 6 skipped; (2) `debug_launch` `window.show() called
OK`; (3) no new pages, nav tests not required; (4) RULE-T7: `TestStatusLineShowsItsWholeText`
(2a) and `test_settings_registry_failure_shows_the_catalogue_text_not_the_raw_error` (3b) pass;
(5) verified in live app: 2a + 3a at 13:16 (above) and 2b (above).

### Next sprint queue (R5)

1. Owner: push (CodeQL #1679 then closes; Dependabot #59/#60 should close themselves, else close
   them as superseded); `apm self-update` on the standalone apm before the next APM regen;
   chaos run → `/bump 2.7.1` (R3 + R4).
2. 6.1 presets + CLI report + issue template; owner posts C5 to two4i6 (§7, gated on a real
   `cn-mainland` verification).
3. Network Grade uptime and the ISP report still count blocked hosts (R2 deviation d).
4. A remaining certificate failure in the HTTP check still reads "No answer" (give the reason).
5. Startup re-enrichment blocks the main thread with online lookups on (above); fix before
   `_REENRICH_GENERATION` is next bumped.
6. Still open, owner's call: §5.3 step 3 (DHCP option 12, LLMNR, IDNA), the §6.4 leftovers,
   issue #58, the ruff F821 gate decision, §12 finding 3 (exit code 0 — owner to confirm).

## 14. Sprint R5 results — 2026-12-13

Base `e411598` (v2.7.1). Owner approved the plan with the recommendations: D1 (below 50 reads a
neutral "Listed"), D2(a) (one-shot worker plus `should_stop`), D3 (forum post included). D0 (the
NetAPI/CodeQL work missing from the v2.7.1 tag) resolved itself: the release commit was amended
and force-pushed during planning. Nothing pushed.

**Done (each `modules/` test watched RED first, then GREEN):**
- **1 — Threat Intel lookup wording by confidence.** `threat_intel.lookup_verdict()` →
  `LookupVerdict(level, label, reason)`, the feed table's bands: ≥80 red "THREAT" (categories),
  50–79 amber "Suspicious" worded by source (NetAPI "seen attacking honeypots", Emerging Threats
  "listed as compromised", else "listed on a blocklist"), <50 grey "Listed". Every caller
  reaches it through `ThreatIntelPage.check_ip()` → `_run_lookup()`. Note: Emerging Threats
  (70) also moved from red to amber. RULE-T7 `TestLookupWordingByConfidence` (the NetAPI case
  fails without the page change; the Feodo case guards red "THREAT").
- **3 — certificate failure in the HTTP check.** `network_diagnostics._http_check_detail()`
  returns `(code, ms, exc)`; `_http_check()` keeps its `(code, ms)` contract as a wrapper.
  `probe_check` uses the detail form and, when `error_text.explain(exc).kind == "certificate"`,
  reads "Answered, but its security certificate could not be verified (is the PC clock wrong,
  or is something on this network intercepting it?)". Other failures still read "No answer".
  Tested against the real local TLS server and a real urllib-shaped `URLError`.
- **4 — blocked probe hosts (R2 deviation d).** `probe_reachability.uptime_excluding_blocked()`
  → `UptimeView(uptime_pct, total_pings, outages, blocked)`, lifted unchanged from the
  correlator, which now calls it. `network_benchmark.grade()`, `report_isp`
  (report, complaint, save) and `forum_export.build_isp_forum_markdown()` take
  `reachability_hint=True`; `ui/tabs_analysis.py` and `ui/tabs_analysis_isp.py` pass
  `probe_reachability_hint_on()` (GUI thread). Before: one blocked host gave the complaint
  "50.0% uptime, 1 recorded outage(s)"; after: 100.0%, no outages.
- **2 — startup re-enrichment off the GUI thread.** `reenrich_known_devices(...,
  should_stop=)` checks before each row; a stopped pass sets `result.stopped` and leaves the
  generation marker unset (runs again next startup). New `workers/reenrich_worker.py`
  (`ReenrichWorker(job)`, `BaseWorker`); `app.py` reads the settings on the GUI thread, builds
  the job, starts the worker and registers it for shutdown. Added to `_smoke_test()` and
  `NetSentinel.spec`. AST guards: the pass is called only inside a job that forwards
  `should_stop`, and `_reenrich_worker` is in the registration loop. Behaviour change:
  corrected labels show after the next refresh, not before the first paint.

**Verified in live app (RULE-T6), 19:10:** `python app.py` on the real profile, UIA driver,
AbuseIPDB consent off. Update Feeds downloaded NetAPI for the first time; Check IP on an address
only each feed lists read "Suspicious — found in NetAPI: seen attacking honeypots (confidence:
60%)" (1.0.194.20), "Suspicious — found in Emerging Threats: listed as compromised (confidence:
70%)" (101.32.116.104), "THREAT — found in Feodo Tracker: botnet_c2 (confidence: 90%)"
(162.243.103.246). Crash log 6,785,627 → 6,785,627 (+0). Colours are asserted by the T7 test,
not read live.

**Not verified live:** item 2 (the generation-1 pass already ran on this profile, so the worker
starts and finds nothing; a real pass needs the meta marker cleared), item 3 (needs a
bad-certificate HTTPS target in the real Probe Targets) and item 4 (no probe target is blocked
on this network). Covered by tests only.

**Seen, not fixed:** the 19:03 shutdown left `PreScanWorker` and `ProactiveProbeWorker` running
at exit (3 s drain deadline). Older behaviour, not the new worker.

**RULE-SD1:** (1) full suite `[PASS]` — 9446 passed, 6 skipped; (2) `debug_launch`
`window.show() called OK`; (3) no new pages; (4) RULE-T7 `TestLookupWordingByConfidence` passes;
(5) verified in live app: item 1 (above).

### Next sprint queue (R6)

1. Owner: 30-min chaos run (`python tools/monkey_test.py --source --seed 99 --duration 1800`,
   RULE-CHAOS1; skipped for v2.7.1) → `/bump 2.7.2`, then push.
2. Live checks R5 left to tests: item 3 with a local bad-certificate HTTPS target in Probe
   Targets (restore `probe-settings.json` after); item 2 by clearing
   `identity_reenrich_generation` on a copy of the database.
3. 6.1 presets + CLI report + issue template; owner posts C5 to two4i6 (§7, gated on a real
   `cn-mainland` verification).
4. Shutdown drain: `PreScanWorker` / `ProactiveProbeWorker` still running at exit (above).
5. Still open, owner's call: §5.3 step 3 (DHCP option 12, LLMNR, IDNA), the §6.4 leftovers,
   the ruff F821 gate decision, §12 finding 3 (exit code 0).

## 15. Sprint R6 results — 2026-12-13

Base `871de20` (R5, local). Owner approved the plan with the recommendations (D1 worktree +
scratch `LOCALAPPDATA`, D2 (a) fix the port sweep / (b) record the speed test, D3 record only,
D4 presets not started), then said to skip the chaos run and the release: no `/bump 2.7.2`, no
push. The owner also approved the two Threat Intel fixes from the NetAPI review (item 3b).

**Done (each `modules/` test watched RED first, then GREEN):**
- **3 — shutdown drain.** `PreScanWorker` had no `stop()`, so the drain called `quit()` (no event
  loop: a no-op) and the 254-host ping sweep ran on. `ping_sweep_subnet(..., stop_event=)` skips
  the hosts not yet pinged; `PreScanWorker.stop()` sets it and a stopped pre-scan emits no
  `done`. The drain log names workers by `objectName()` (`ui/shutdown.py::worker_name`), lists
  every still-running worker (no de-duplication) and logs those that got no wait time; `app.py`
  names the eight `ProactiveProbeWorker`s. That named the other overrunner: **`port_sweep` and
  `scheduled_speedtest`**, both started at every launch. D2(a): `run_nightly_port_sweep(store,
  should_stop=)` checks before each device and a stopped sweep stores no snapshot
  (`PortSweepReport.stopped`); `ProactiveProbeWorker.is_stopping()` and a probe that ran into a
  stop is not reported (no `probe_done`/`error`). New RULE-SHUT1.
- **3b — Threat Intel feeds (owner-approved after the NetAPI review).** `ThreatIntelDB.load()`
  keeps the highest-confidence entry per address (was: last feed wins — NetAPI 60 replaced
  Emerging Threats 70 for 905 of 1,801 addresses; a Feodo C2 listed by NetAPI would have read
  amber). A download is parsed before it replaces the saved copy: no usable addresses (unless a
  well-formed empty list, `[]` or comments only) or more than 16 MiB → the saved copy is used,
  state "cache", plain reason. No line may match a non-global address or a range wider than /16
  (/32 IPv6). Real cache: 28,927 of 28,927 entries kept. New RULE-FEED1.

**Verified in live app (RULE-T6), 19:31–19:41:** `python app.py` from a detached worktree of
`871de20` + this diff, on a copy of `NetSentinel.db`, `LOCALAPPDATA` pointed at a scratch folder
(real `probe-settings.json`, database and logs untouched; QSettings are the real registry), UIA
driver. Scratch crash log 0 bytes throughout.
- R5 item 3: Probe Targets with `https://127.0.0.1:8443/` (local server, self-signed
  certificate) → "HTTP check https://127.0.0.1:8443/ — Answered, but its security certificate
  could not be verified (is the PC clock wrong, or is something on this network intercepting
  it?)"; 13 of 15 targets answered, others unchanged.
- R5 item 2: marker cleared on the copy → window visible at 19:39:43 while the pass ran;
  Ctrl+Q at 19:39:49 stopped it and the marker stayed unset; the next launch ran it again
  ("45 rows, 5 vendors and 0 types corrected", 19:40:39) and set the marker to 1.
- Shutdown: before the port-sweep fix a close 60 s after launch logged
  `ProactiveProbeWorker(port_sweep)` still running; after it, a close 4 s after starting a scan
  listed neither `PreScanWorker` nor `port_sweep`.
- Not live: 3b (module-level check against the real feed cache: 101.32.116.104 reads Emerging
  Threats 70, 1.0.194.20 NetAPI 60, 162.243.103.246 Feodo 90).
- Three unexplained quits during the session were the owner's clicks in the driven window, not
  the app (owner confirmed).

**Seen, not fixed:**
- `ProactiveProbeWorker(scheduled_speedtest)` still overruns the drain (D2(b): stopping it means
  killing the speed-test backend mid-run, a `speed_tester` change).
- `AvailabilityWorker` used 2.2 s of the 3 s budget once (60 s ping cycle); `PluginPollingWorker`
  overruns in older logs too.
- D3: every launch runs the scheduled speed test, the full port sweep, the CVE recheck and the
  exposure check immediately when they are enabled (the interval loop probes before its first
  sleep), whatever ran last.
- Each re-enrichment pass on the copy "corrected 5 vendors" again (19:32 and 19:40): check whether
  something writes the old vendor back between passes.
- With a scratch `LOCALAPPDATA` the Ookla CLI printed its usage text and the speed test fell
  back to speedtest-cli (probably an artefact of the redirected profile).

**RULE-SD1:** (1) full suite `[PASS]` — 9464 passed, 6 skipped; (2) `debug_launch` `window.show() called OK`; (3) no new pages;
(4) behavioural tests: `test_prescan_stop_ends_the_sweep_and_emits_no_done`,
`test_a_probe_can_see_the_stop_and_a_stopped_probe_is_not_reported`; (5) verified in live app
(above).

### Next sprint queue (R7)

1. Owner: 30-min chaos run (`python tools/monkey_test.py --source --seed 99 --duration 1800`,
   RULE-CHAOS1; skipped for v2.7.1 and for R6) → `/bump 2.7.2` (R5 + R6), then push.
2. D3 decision: should a scheduled probe wait out its interval since the last run instead of
   running at every launch? (Owner's call; behaviour change.)
3. Scheduled speed test overrunning the shutdown drain (D2(b)): stop path through
   `speed_tester` (kill the Ookla subprocess / stop the threads), only if the owner wants it.
4. Re-enrichment re-correcting the same 5 vendors on every pass (above): find what writes them
   back.
5. 6.1 presets + CLI report + issue template; owner posts C5 to two4i6 (§7, gated on a real
   `cn-mainland` verification).
6. Still open, owner's call: §5.3 step 3 (DHCP option 12, LLMNR, IDNA), the §6.4 leftovers,
   the ruff F821 gate decision, §12 finding 3 (exit code 0).
