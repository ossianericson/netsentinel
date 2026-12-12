# Probe Targets audit: what PR #57 showed, and how to build on it — 2026-12-11

Status: **DRAFT for owner review.** Read-only audit: no code, setting or database row was
changed. It covers the Probe Targets feature contributed by two4i6 in
[PR #57](https://github.com/ossianericson/netsentinel/pull/57) and shipped in v2.6.2 (tag
`v2.6.2` → `ffd69c8`, which contains the merge `ec93374`).

## Status — 2026-12-11

Sprint 1 done (`97bf88e`, local, not pushed). Next: sprint 2.

Owner decisions (§5), recorded 2026-12-11: **D1** apply live · **D2** flag default on ·
**D3** skip presets · **D4** yes to both, with owner bypass · **D5** agent drafts, owner posts.

| Sprint | Items | State |
|---|---|---|
| 1 | D2 (scenario test, RED), A6, A3 characterization tests | ✅ `97bf88e` — A6's "0 open alerts" is checked after the v2.6.3 push |
| 2 | A1, A2, A3, A4, A5, A7 → commit gate → D1 chaos run (owner) → v2.6.3 | ✅ shipped in v2.6.3 (`cecbfa4`, squashed with regional plan R1). CodeQL after the push: 2 new note-level alerts (#1677, #1678), fixed in R2 step 0 — not yet 0 until that is pushed. C5 drafted |
| 3 | C1, C2 (decision), C3, C4, C6; C5 after v2.6.3 is out | not started — owner 2026-12-11: runs alongside regional plan R4; C5 still right after v2.6.3 |
| 4 | D3 split `layer_watch.py`, B1 | ✅ code + tests, uncommitted (regional plan sprint R2; details in its status table) — D4 live check pending |
| 5 | B2 behind a flag, B3a, D4 live check → chaos run → v2.7.0 | in progress as regional plan sprint R2 |
| 6 | Phase E: E1; E2 spike; E3 only on request | not started |

**Sprint 1 notes (carry into later sprints):**

- **D2 test** — `tests/test_blocked_network_scenario.py` (marked `integration`, so the default
  suite deselects it; run it by path). It is a strict xfail. What actually fails today is the
  Network Logger: blocking 8.8.8.8 produces a false Critical "Network uptime only 33.3%" on
  What's Wrong? (`root_cause_correlator._correlate_logger`), and app health raises no
  condition. Correction to F7: availability "went offline" alerts do **not** fire, because
  alert model v3 suppresses HOST_DOWN for internet targets. The connection watch stays healthy
  because quick_ping_host 1.1.1.1 still answers.
- **For B2** — on a blocked network, ISP vs Router says "Partial connectivity … typically a
  routing issue at your ISP" (category `external`). Network Diagnostics' traceroute to
  `ping_hosts[0]` (8.8.8.8) would give a HIGH "likely your ISP" finding through
  `_correlate_isp`. D2 does not cover Diagnostics; decide in sprint 5 whether B2's hint covers
  both.
- **For A3** — the audit missed one whole-profile comparison: `modules/dns_correlator.py:156`
  (`probes == DEFAULTS`). `tests/test_probe_settings_derived.py` pins its targets. The
  "F2 quirk" tests in that file change in the same commit as A3.
- **For A6** — `get_app_data_dir()` now lives in `modules/app_paths.py` (re-exported from
  `modules/utils.py`). Tests that redirect probe_settings' file must patch
  `modules.app_paths.get_app_data_dir`. RULE-LINT5 now records that CodeQL counts
  function-level imports in cycles.

**Sprint 2 results (2026-12-11), deviations from §3:**

- **A3** — `_READS` in `tests/test_probe_settings_derived.py` is the contract: each derived
  value names the fields it reads, and a parametrised test over all 14 fields proves no other
  field moves it. `internet_reference_hosts` (offline banner, TCP 443) now reads `tcp_hosts`
  only; `comparison_domains` reads `dns_name` + `tcp_hosts`; `dns_correlator` reads
  `ping_hosts`. Default-profile values are unchanged. Ping-hosts label is now "Ping hosts
  (comma-separated)".
- **A4** — `ProbeSettingsError(field, message)`; messages quote the bad entry. The card also
  opens Advanced destinations when the named field is there.
- **A2** — `FILE_FORMAT = 2`; unknown keys and any other `format` value are refused (so a
  newer file is reported, not half-read).
- **A1** — `load_probe_settings()` caches by (path, mtime_ns, size) under a lock; Save clears
  the cache. `probe_settings_status()` drives the card's amber note. Wiring:
  `app.py::_wire_probe_settings` (internet availability worker, Hop-by-Hop target, a "Restart
  logger" toast from `ui/tabs_logger.py::_offer_logger_restart`). Dashboard's own
  `_avail_worker` is the per-scan LAN worker and is not touched.
- **A5** — wider than §2.1 listed. The guard (`tests/test_no_public_resolver_advice.py`)
  scans `modules/`, `ui/`, `workers/` string constants, docstrings excluded, and found six
  more advice strings in `modules/` (root-cause remediation, DNS_LATENCY next steps, two
  alert remediations, Service Diagnostics summary, a Network Grade latency tip) plus two in
  `ui/pages/diagnosis_page.py`; all reworded to point at the DNS Benchmark. Allow-listed
  teaching text: `ui/help_tab.py`, `ui/pages/protocol_viz_page.py`, `modules/lab_scenarios.py`
  (Lab Mode answers still name 1.1.1.1/8.8.8.8 — revisit only if asked). Correction to F8:
  `modules/network_benchmark.py` is Network Grade, not the DNS benchmark; its DNS tip now
  names the fastest resolver from the DNS Benchmark rows in `diag_result`, which gained
  `DnsResult.server_ip` (additive field).
- **A7** — the README section had already moved into Features. Done: architecture rule
  (config persistence row), `docs/feature-reference.md`, CHANGELOG `### v2.6.3` block (R1 + S2).

**Sprint 2 queue (original):** A1 (live apply, D1), A2, A3 (per-field derivation; update the pinned quirk
tests), A4, A5, A7 → `/commit-gate` → D1 chaos run (the owner runs it and pastes
AI_REPORT.md; the agent checks `netsentinel_crash.log` growth) → `/bump 2.6.3` → confirm 0
open CodeQL alerts (read-only).

## 0. Summary

PR #57 is the only pull request the repo has ever had from someone other than Dependabot. Its
purpose shows in the card's search keywords, which include "mainland china": where Google,
8.8.8.8 or Cloudflare are blocked, NetSentinel's fixed test addresses fail while the internet
works, and the app reports outages that are not there. The PR made every generic destination
configurable (Settings → Monitoring → Probe Targets), shared by the GUI, CLI, PowerShell
collector and service. It is well built and well tested (13 tests in
`tests/test_probe_settings.py`, plus the follow-ups folded into the merge).

What it does not yet do:

1. **The people who need it cannot find it.** On a blocked network the app still says "The
   internet link keeps dropping (modem or ISP)". Nothing says "this test address does not
   answer here, but websites do".
2. **Saved settings are applied unevenly.** Part of the app reads the file on every call and
   part read it once at startup, so after a Save they disagree until restart.
3. **The settings file itself is fragile.** It saves every field, so defaults freeze. A
   damaged file is ignored without a log line. Changing one field changes unrelated behaviour.

The pipeline that received the PR has gaps too: PR CI runs no tests, the merge added three
open CodeQL alerts, and the review never reached the contributor (0 reviews, 0 comments on
the PR; all follow-ups went into the merge commit).

Ranked findings (§2 has the evidence):

| # | Pri | Finding | Smallest fix |
|---|---|---|---|
| F1 | P1 | After Save, the DNS-latency check and the availability worker use different hosts until restart | One change signal; the worker already has `set_targets()` / `set_jitter_hosts()` |
| F7 | P1 | On a blocked network the app reports false outages and never points to Probe Targets | Detect "blocked here" from evidence already collected; app-health hint with a CTA |
| F4 | P1 | A damaged settings file is ignored without a log line or a visible note | Log once and show an amber note on the card |
| F2 | P2 | Changing any one field changes unrelated derived values (`self == DEFAULTS`) | Each derived value checks only its own field |
| F3 | P2 | Save writes all 14 fields, so later default changes never reach that user | Save only the fields that differ from the defaults |
| F5 | P2 | One error message for 14 fields | Field-named errors |
| F6 | P2 | No way to test targets before saving | "Test these targets" button |
| F8 | P3 | Hardcoded public resolvers left in examples, graph colours and advice text | Use the profile or the user's own benchmark |
| F9 | P1 | PR CI runs no tests | Windows test job on `pull_request` |
| F10 | P2 | Merge added 3 open CodeQL alerts (6 open in total) | Break the import cycle; drop a repeated import |
| F11 | P2 | Review feedback never reached the contributor | Review on the PR, not in the merge commit |
| F12 | P2 | `main` unprotected; RULE-CI2 "owner decision pending" | Decide now that outside PRs arrive |
| F13 | P3 | CONTRIBUTING.md stale; README section after "License"; architecture rule silent on the JSON file | Doc refresh |
| F14 | P2 | Never tested on the network it was built for (the PR's only unchecked box) | Ask the contributor |
| F15 | P1 | No chaos run logged since 2026-12-06/07 (v2.5.0 code); v2.6.0–v2.6.2 shipped since | Owner-run chaos session before v2.6.3 |
| F16 | P3 | `modules/layer_watch.py` is at 700 of 780 lines and F7's fix touches it | Split first |

## 1. Method and limits

Read the PR (`gh pr view 57`), the merge with its folded-in follow-ups (`git show --cc
ec93374`), every call site of `modules/probe_settings.py`, the remaining hardcoded public
destinations in `modules/`, `ui/` and `workers/`, CI workflows, CodeQL alerts, branch
protection, GitHub traffic and release download counts. `/check` baseline: 8,993 tests
collected, ruff 0, structure tests 13/13, tree clean.

Not done: no test run beyond the structure subset, no live-app session, no test on a
filtered network. Finding F1's effect is read from the code (`alert_engine_checks5.py:268`),
not reproduced; sprint 1 reproduces it with a failing test.

Usage signals (GitHub only; Store installs are not visible): 33 stars, 4 forks, about 11,500
installer downloads across 52 releases (winget installs are included), 67 unique visitors and
180 unique cloners in the last 14 days. No issue has ever been filed; Discussions is on and
empty.

## 2. Findings

### 2.1 The shipped feature

**F1 — hosts disagree after Save.** `ui/dashboard.py:1968` `_dns_outage_hosts()` calls
`load_probe_settings()` on every DNS sample. The always-on availability worker is built once
by `app.py:1204` `_internet_availability_worker()`. `alert_engine_checks5.py:268` holds a
DNS_LATENCY alert back only if one of those hosts is in `_host_down_since`. After a Save
without restart, the hosts asked about are not the hosts probed, so a DNS-latency alert can
fire during a real internet outage instead of being held back as its symptom.

**F2 — one field changes unrelated behaviour.** `modules/probe_settings.py:42`
`internet_reference_hosts` compares the whole profile with `DEFAULTS`: blanking the load-test
URL switches the offline banner (`ui/dashboard.py` `_check_lan_connectivity`) from 1.1.1.1 /
8.8.8.8 to the TCP hosts. `comparison_domains` (line 63) depends on three fields together.
`quick_ping_host` (line 33) uses the second ping host with the defaults and the first with a
custom list, while the field label says "first for quick check"
(`ui/pages/settings_page.py:282`).

**F3 — defaults freeze.** `save_probe_settings()` (line 169) writes all 14 fields. A user who
pressed Save once keeps today's endpoints even if a later release changes a default (for
example if the DNS leak service at bash.ws closes). It also flips F2's comparisons for them
on the next default change.

**F4 — damaged file ignored silently.** `load_probe_settings()` (line 162) catches
`OSError`/`ValueError` and returns `DEFAULTS` with no log (RULE-SURF2). The card then shows
the defaults, the user believes the settings were lost, and on a blocked network the false
outages come back. `svc.py` already fails loudly for its own path (`_ProbeSettingsPathError`).
Side effect: the file is read and validated on every call, including on the GUI thread for
every DNS sample.

**F5 — one error for 14 fields.** `parse_probe_settings()` raises a precise `ValueError`; the
card's `save()` discards it and shows a generic message.

**F6 — no test before save.** Picking targets that answer is the point of the card, but
there is no way to try them.

**F7 — false outages, no pointer.** On a network where the probe hosts are blocked:
`modules/layer_watch_findings.py:120` says "The internet link keeps dropping (modem or ISP)",
the Network Logger records failures, and the availability monitor raises "went down" alerts
for hosts that never answered. Nothing names the cause or links to Probe Targets. The only
mentions are the Settings card and a What's New line (`ui/help_tab.py:41`).

**F8 — hardcoded leftovers.**
- `ui/pages/trigger_builder_page.py:148` — example trigger on `8.8.8.8`: no data to evaluate
  on a custom profile.
- `ui/live_graph.py:21` — colours keyed on "1.1.1.1"/"8.8.8.8": custom hosts all draw grey.
- `ui/pages/log_source_panel.py:160` and `modules/network_benchmark.py:217` — advice to switch
  to Cloudflare, Google or Quad9: wrong where those are blocked.
- `ui/tabs_diag_extra.py:54` — Hop-by-Hop Trace target filled when the page is built.

Explanatory teaching text that mentions `google.com` (Protocol Visualizer, explainer panel)
is fine and stays.

### 2.2 The pipeline that received the PR

**F9 — PR CI runs no tests.** `.github/workflows/ci.yml` runs ruff, import lint, mypy and
pip-audit on `pull_request`; CodeQL runs separately. The test suite runs only in release CI.
The contributor ran it on their own fork (linked in the PR); the next contributor may not.

**F10 — CodeQL.** Open since the merge: #1674/#1675 `py/cyclic-import` between
`modules/utils.py:257` (`get_local_ip()` → `probe_settings`) and `modules/probe_settings.py:150`
(`_path()` → `utils.get_app_data_dir`); #1676 `py/repeated-import` at `cli.py:639`. Both cycle
imports are inside functions, which `tools/check_import_lint.py` ignores by design (RULE-LINT5)
and CodeQL does not. Also open from v2.6.2 test changes: #1671–#1673.

**F11 — review not visible.** The PR has 0 reviews and 0 comments. Eight follow-ups are
listed only in the merge commit message.

**F12 — no branch protection.** `gh api .../branches/main/protection` → 404; no rulesets.
RULE-CI2 still reads "owner decision pending".

**F13 — docs.** `CONTRIBUTING.md` shows `bump_version.py 2.1.14` and "12 tracked locations"
and does not mention `tools/run_test_suite.py`. The README "Configure connectivity probe
targets" section sits after "License". The architecture rule lists config persistence as
QSettings/INI only; `probe-settings.json` (Qt-free so the CLI, PowerShell and service can
read it) is not mentioned.

**F14 — not tested where it matters.** The PR's unchecked box: "Additional manual checks on a
physical Windows machine on the affected network."

### 2.3 Stability

**F15 — chaos coverage.** The last logged run in `docs/chaos-testing.md` is 2026-12-06/07 on
v2.5.0 code (HEAD `76031a8`). v2.6.0, v2.6.1 and v2.6.2 shipped since; v2.6.2 changes the
logger, connection watch, diagnostics and availability paths.

**F16 — LOC budget.** `modules/layer_watch.py` is 700 lines (budget 780, RULE-AH1). F7's
fix touches it, so it splits first.

## 3. Plan

### Phase A — fix what shipped (v2.6.3)

**A1 One settings source, applied live** (F1, F4, F8 last bullet).
`load_probe_settings()` caches by file mtime; an unreadable file logs a warning once and is
reported by a new `probe_settings_status()`. After a good Save the Settings card emits
`probe_settings_changed(object)`; `app.py` connects it (RULE-DW2) to the internet availability
worker's `set_targets()` and `set_jitter_hosts()`, and the Hop-by-Hop field refreshes. A
running Network Logger shows "Restart the logger to use the new targets" with a button; no
auto-restart. Check during implementation whether the Settings dialog is built once or per
open, and wire where it is built.
Done when: (1) after Save, the next availability cycle probes the new hosts and
`_dns_outage_hosts()` returns the same hosts (test); (2) a corrupt file writes one warning to
`netsentinel_app.log` and the card shows an amber note (test); (3) one DNS sample causes no
file read when the file is unchanged (test).

**A2 Save only what changed** (F3). Data contract: `probe-settings.json` gains
`"format": 2` and holds only fields that differ from `DEFAULTS`. The reader accepts the v2.6.2
full file unchanged. `NetSentinel-cli probe-targets` still prints the full effective profile,
so `tools/diagnose-network.ps1` and `svc.py` do not change. No forced migration; the next
Save writes the sparse form.
Done when: v1 and v2 files round-trip; a changed default reaches a user who customised only
`ping_hosts` (test).

**A3 Each derived value depends only on its own field** (F2). First pin today's default-profile
values of every derived property in tests (characterization), then replace whole-profile
comparisons with per-field ones and fix the ping-hosts label.
Done when: a parametrised test over all 14 fields shows that changing one field changes only
the derived values that read it.

**A4 Field-named errors** (F5). `ProbeSettingsError(field, message)`, a `ValueError` subclass,
so `svc.py` and existing callers keep working. The card names the field: "Ping hosts:
'goo gle.com' is not a valid hostname."
Done when: each invalid field produces an error naming its own label (RULE-T7 test).

**A5 Remove hardcoded leftovers** (F8). Trigger example uses the first configured internet
probe host; live graph colours by series order from theme tokens; advice names the fastest
resolver from the user's own DNS benchmark, else neutral wording.
Done when: a guard test finds no public resolver IP literal in `ui/` outside an allow-list
for teaching text.

**A6 Clear CodeQL** (F10). Move `get_app_data_dir()` into a leaf module with no first-party
imports and re-export it from `modules/utils.py` so every caller keeps working (RULE-B1:
add it to the three specs' hiddenimports). Drop the repeated `import json` at `cli.py:639`.
Fix #1671–#1673.
Done when: open CodeQL alerts = 0 after the push.

**A7 Docs** (F13 part). Move the README section into the features area; add
`probe-settings.json` to `.apm/instructions/architecture.instructions.md` (never the generated
`.claude/rules/`, RULE-APM1); CHANGELOG entry.

### Phase B — make it work for the people it was built for (v2.7.0)

**B1 "Test these targets" button** (F6). New `modules/probe_check.py` (pure, TDD, reuses the
existing probe functions — no new network code) and `workers/probe_check_worker.py`
(`result_ready`/`error`, RULE 4, RULE-T2). The card shows one ● row per target (RULE 6) with
the response time, for unsaved form values; the button reads "Testing…" while it runs
(RULE-UX2). RULE-B1, RULE-T1, RULE-T4 apply.
Done when: with 8.8.8.8 mocked as timing out, its row is red with "No answer from this
network" and the others are green (test).

**B2 Notice blocked test addresses** (F7) — the main improvement. A target is "blocked here"
when it fails for N consecutive cycles while, at the same moments, something else proves the
internet works (another probe host answers, the HTTP check passes, or system DNS resolves).
The evidence already exists in the availability rows and in `WatchResult` samples. Results:
- app-health condition `probes:target_unreachable` (Warning — "NetSentinel can't see X" is
  app health, not a network alert, RULE-SURF2) with a "Choose other targets" CTA to Settings →
  Monitoring → Probe Targets (RULE-NAV3; Settings is a modal, so the CTA may need a way to open
  it on a category);
- What's Wrong? does not raise "The internet link keeps dropping" for a host that never
  answered while websites did; it raises an Info finding naming the host instead;
- no availability "went down" alert for a host that was never up.
New pure module `modules/probe_reachability.py` (TDD), behind
`experimental/probe_reachability_hint` (RULE-EXP1).
Done when: D2's scenario test passes: zero High/Critical internet findings, one app-health
condition whose CTA opens the card.

**B3 Faster setup.** (a) "Use this network's DNS servers" fills the resolvers from the
system's configured DNS (already read by `get_network_info()`). (b) Region presets only with
endpoints verified on a real network by someone there (decision D3).

### Phase C — make the next outside PR as good, and safer

- **C1** A Windows `tests` job in `ci.yml` on `pull_request` running
  `python tools/run_test_suite.py` (RULE-GATE1), modelled on the release workflow's test step.
- **C2** Decide RULE-CI2 (D4): a ruleset on `main` requiring CI and CodeQL for pull requests,
  with the owner able to bypass so direct pushes keep working — or delete the rule.
- **C3** `tools/check_import_lint.py` also reports cycles through function-level imports, as
  CodeQL does; existing ones are baselined, new ones fail.
- **C4** CONTRIBUTING.md and PR template: fix stale examples, describe
  `tools/run_test_suite.py`, say where the rules live (`.apm/instructions/`), ask "which
  network/OS did you test on". Process note for the owner: leave review feedback on the PR.
- **C5** Close the loop with two4i6 (D5; the owner posts, nothing is posted without approval):
  thanks; ask them to test v2.6.3 on the affected network and report which default addresses
  fail and which work; offer Phase B items as issues. Their answers are the test data for B2/B3.
- **C6** Bug report template: "Network type: home / VPN / corporate / restricted" and "Probe
  Targets customised? yes / no".

### Phase D — prove stability

- **D1** The owner runs a chaos session on the v2.6.3 candidate (RULE-CHAOS1) and it is logged
  in `docs/chaos-testing.md`.
- **D2** Hermetic "blocked network" scenario test (`integration` marker): 8.8.8.8, google.com
  and www.google.com time out; 1.1.1.1 and the HTTP check answer. Drive the availability cycle,
  a logger cycle, the connection watch and ISP vs Router through it. RED today (documents F7),
  GREEN after B2.
- **D3** Split `modules/layer_watch.py` before B2 (RULE-AH1), e.g. the HTTP and DNS probe
  helpers into `modules/layer_watch_probes.py`.
- **D4** Live-app check (RULE-T6) of A1, B1 and B2: save new targets with monitoring running
  and watch the next cycle use them.

### Phase E — later, only after A–D are done

Each item was weighed for value against the stability covenant.

**E1 IPv6 DNS resolvers in Probe Targets — worth doing.** `dns_servers` accepts IPv4 only
(`parse_probe_settings`), and the direct-DNS probes open `AF_INET` sockets
(`modules/layer_watch.py:357`, `modules/network_diagnostics.py:160`). On networks where IPv4
public resolvers are blocked but IPv6 ones answer, or on IPv6-first networks, the user cannot
pick a working resolver. Small and contained: validation, socket family by address, ISP vs
Router labels.
Done when: an IPv6 resolver saves, is probed over `AF_INET6`, and shows in the DNS benchmark
and connection watch (tests with mocked sockets).

**E2 Proxy support — spike first, build only if the spike finds a real gap.** Python's
`urllib` (and `requests`) already use a manually set Windows system proxy (registry), but not
PAC/auto-config scripts. Ping, TCP and DNS probes cannot go through a proxy by design, and an
HTTP check through a proxy measures the proxy. Spike (`docs/spikes/proxy-support.md`): list
every outbound HTTP call, test with a manual proxy and with a PAC script, record which break.
Decide after.

**E3 UI translation — not added.** There is no translation layer (zero `tr()` calls), and
many user-facing sentences are built in `modules/` as plain-English f-strings, so translation
would touch every layer: a large, high-regression project against the stability covenant, with
no user asking for it yet. Revisit only on an explicit request; the first step would then be a
scoping spike that counts user-visible strings per layer.

## 4. Proposed order

| Step | Items | Size | Kind |
|---|---|---|---|
| 1 | D2 (RED), A6, A3 characterization tests | small | tests + alert fixes |
| 2 | A1, A2, A3, A4, A5, A7 → `/commit-gate` → D1 → `/bump 2.6.3` | medium | bug fixes, polish |
| 3 | C1, C3, C4, C6; C2 decision; C5 after v2.6.3 ships | small | no app code |
| 4 | D3, B1 | medium | split + polish |
| 5 | B2 (flag), B3a, D4 → chaos → `/bump 2.7.0` | medium | behaviour behind a flag |
| 6 | E1; E2 spike; E3 only on request | small–medium | later |

## 5. Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| D1 | A1: apply saved targets live, or keep "restart to apply"? | Live — the worker already supports it |
| D2 | B2 flag default in v2.7.0 | On; the old path stays behind the flag |
| D3 | Region presets (B3b) | Skip until someone on that network verifies the endpoints |
| D4 | C1 Windows tests on PRs; C2 ruleset on `main` | Yes to both, with owner bypass |
| D5 | Who posts to the contributor (C5) | Agent drafts, owner posts |

## 6. Not covered

Service-specific endpoints (AbuseIPDB, NVD, ntfy, Telegram and the like) are explicit
integrations and stay hardcoded. The streaming-service and game-service hosts in Service
Diagnostics are named service tests, which the PR deliberately left as explicit targets.
