# Rule detail — full text of compacted rules

Engineering-internal (excluded from the docs site). Each section is the full text of a rule
as it stood on 2026-12-06, before it was compacted under RULE-GARDEN1. The binding, current
form lives in `.apm/instructions/`; where the two differ, the instruction file wins. Add new
incident narratives here under the rule's ID rather than growing the rule itself.

## RULE-LINT6 (blocking): No CodeQL py/unused-global-variable in modules/, ui/, or workers/

Ruff's F841 only checks *local* (function-scope) variables — a module-level assignment
never read anywhere is invisible to it. Enforced by `find_unused_global_violations()` in
`tools/check_import_lint.py` (cross-file aware — a name is "used" if read anywhere in its
own file, listed in `__all__`, or imported/attribute-accessed elsewhere) via
`tests/test_import_lint.py` and the RULE-CI1 pre-push hook.

Pre-existing debt is grandfathered in `BASELINE_UNUSED_GLOBALS` — do not add new entries;
fix new violations instead (use the name, delete it, or add it to `__all__`).

**Known blind spot:** like CodeQL itself, this check cannot see a reference made only
through a string literal (`monkeypatch.setattr("mod.NAME", ...)`, `getattr(mod, "NAME")`).
If a new global is flagged but is genuinely consumed that way, verify with a real grep for
the literal name before adding it to the baseline — don't assume "the checker must be wrong."

**Corollary — the local checker is looser than CodeQL in two ways, both live-confirmed.** It
counts a cross-file `from mod import _NAME` as a use; CodeQL counts only same-module reads and
`__all__` membership (so `device_classifier_rules._RULES` needed `__all__ = ["_RULES"]`). And
its "read anywhere in its own file" test is flow-insensitive, where CodeQL is per-definition:
a run-once guard's `_flag = True` store is reported as never-read, because CodeQL cannot model
the *next* call reading it (`mac_registry._validated` → a mutated `dict` guard, which keeps
every access a load). A green local run is not proof the CodeQL scan is green.

## RULE-LINT7 (blocking): An import inside an `if`/`try`/loop makes that name local to the WHOLE function — alias it, or it shadows the module-level name at every other use site

**Mechanism.** Python decides local-vs-global per *function*, statically, from the presence of
a binding anywhere in the body — not per branch and not in execution order. So a bare
`import logging` inside one `if` makes `logging` local across the entire function, and every
*other* use of it raises `UnboundLocalError` whenever that branch is not taken. The
module-level import is invisible from that point on. CodeQL: `py/uninitialized-local-variable`.

It fails silently when the shadowed use sits in a `try`. Live case (v2.2.7, `app.py::main()`):
the conditional import was in the `if not _instance_server.listen(...)` guard, and the shadowed
use — the device re-enrichment log — sat inside `except Exception: pass`. On the normal path
where `listen()` succeeds, that log line raised `UnboundLocalError`, was swallowed, and simply
never printed. No crash, no log, nothing to notice; only the CodeQL scan saw it.

```python
# WRONG — `logging` is now local to the whole function; every other use is unbound
if not server.listen(KEY):
    import logging
    logging.getLogger("x").warning(...)
...
logging.getLogger("x").info(...)        # UnboundLocalError on the normal path

# CORRECT — the alias binds a different name, so the outer one is never shadowed
if not server.listen(KEY):
    import logging as _instance_logging
    _instance_logging.getLogger("x").warning(...)
```

The optional-dependency guard idiom (RULE-AH4) is **not** a violation and is not reported: a
`try: import X / except ImportError: return` closes the fall-through, so code after it is
unreachable unless the import ran — as does a handler that re-binds the name, whether by
re-importing it or by defining a fallback `def`.

Enforced by `find_shadowed_import_violations()` in `tools/check_import_lint.py` via
`tests/test_import_lint.py` and the RULE-CI1 pre-push hook.

## RULE-LINT8 (blocking): Deleting a class constant from a mixin must not leave a `self.<CONSTANT>` read behind

**Live case (v2.7.2, 2026-12-13).** The release commit deleted the pre-rail flat sidebar from
`ui/nav/builder.py` (RULE-NAV2). The "Monitoring state helpers (NAV-2)" block it removed held
`_MONITOR_PAGES` — a three-entry dict (ARP Spoof Watch, DHCP Rogue Monitor, Live Bandwidth →
worker attribute) that the command palette's `_build_palette_items()` still read to show
"● Monitoring" / "Start <page>" entries. Every other name that deletion removed had no remaining
caller; this one did.

**Why nothing caught it.** The full suite passed (9,467 tests): `tests/test_command_palette_leak.py`
binds the real `_open_command_palette` onto a host whose `_build_palette_items()` is a stub, so the
method holding the read never ran under test. Static tools do not resolve attribute reads on
`self` across mixins. The bug shipped tagged.

**How it surfaced.** A chaos run (`monkey_test.py`, 2026-12-13 22:02) died with
`0xC0000409` after 49 iterations and 3 restarts. `netsentinel_exceptions.log` held seven
`AttributeError: 'Dashboard' object has no attribute '_MONITOR_PAGES'` entries, the last in the
second of the final click (the rail search button). The crash log did not grow. `crash_net`'s
excepthook opens a modal "Unhandled Error" dialog from inside the slot; the harness kept clicking
into stacked modals until the process died. A user sees the dialog on every Ctrl+K and no palette.

**The check.** `tests/test_self_constant_reads.py` collects every UPPER_CASE name defined as a
class-body assignment or a `self.`/`cls.` store across `ui/` and the entry points, then fails on
any `self.<UPPER_CASE>` load with no definition. Run against the v2.7.2 `builder.py` it reports
exactly `ui/nav/builder.py:1138: self._MONITOR_PAGES`. It cannot see lowercase attributes or
constants read through `getattr()`; Qt-inherited constants go in its `_EXTERNAL` dict with a reason.

## RULE-LINT9 (blocking): A `getattr()` default is evaluated before the call

**Live case (found 2026-12-14, chaos run `run_20261213_231900`).** `netsentinel_app.log` held
`netsentinel.worker_error.auto_report: The report could not be created: AttributeError:
'DeviceInfo' object has no attribute 'get'` at 00:29:56, in `report_html.py::_module1_html`. The
harness counted 0 exceptions: `_maybe_auto_report()` catches the error, shows a status-bar message
and logs it, so nothing reached `netsentinel_exceptions.log`.

**Mechanism.** Every row field in `_module1_html()` (devices) and `_module2_html()` (BPDUs) was read
as `getattr(d, "x", d.get("x", ...)) if not isinstance(d, dict) else d.get(...)`. The non-dict branch
evaluates `d.get(...)` as the `getattr` default before `getattr` runs, so it raises for every
`DeviceInfo` / `BPDUInfo`. A real scan's `module1_data["devices"]` holds `DeviceInfo` objects, so
Full Report, Export HTML and PDF export (all through `generate_html()`) failed after every scan with
at least one device. The pattern dates from `77c5eb0` (v2.1.13, 2026-06-20).

**Why nothing caught it.** `tests/test_report_html.py` and `tests/test_report_exporter.py` built
module 1 data as dicts only, which take the safe branch.

**The check.** `tests/test_getattr_eager_default.py` walks the AST for a three-argument `getattr(X,
name, D)` whose default D contains a call `X.get(...)`, unless D is itself a conditional expression
(the safe `X.get(...) if isinstance(X, dict) else ...` form in `report_exporter.py`). Run against the
pre-fix `report_html.py` it reports exactly lines 96–101 and 126–131.

## RULE-UI2 (blocking): A fixed-width widget holding word-wrapped text takes its height from `heightForWidth()` — never from `adjustSize()` / `sizeHint()`

**Mechanism.** `sizeHint()` of a layout containing a word-wrapped `QLabel` is computed at the label's
*unconstrained* preferred width, where the text wraps into few lines. `adjustSize()` on a child
widget just applies that hint. Pin the width narrower afterwards (`setFixedWidth`, or a
`setGeometry(..., FIXED_W, hint_h)`) and the same text wraps into more lines than the height
allows — the tail is cut off with no ellipsis, no log and no failing assertion on the text. Qt
already knows the right answer: `widget.heightForWidth(FIXED_W)` (the layout's
`totalHeightForWidth`).

Live case (S6, found 2026-09-18 by rendering): the toast is 300 px wide; S6 gave error toasts an
action button *inline* and explained messages up to 220 chars. The button squeezed the message to
94 px, which needed 195 px of height and got 90 — "…The file may be open in" was all that
showed, so the *what next* half of RULE-A2's message was exactly the part cut.

```python
# WRONG — height from the unconstrained hint, then the width is pinned narrower
t.adjustSize()
t.setGeometry(x, y, _WIDTH, t.height())

# CORRECT — ask the layout what height the fixed width needs
th = t.heightForWidth(_WIDTH) if t.hasHeightForWidth() else t.sizeHint().height()
t.setGeometry(x, y, _WIDTH, th)
```

Put a long message's action button on its own row: inline, it takes the width the text needs.

**The same trap inside a layout** (found 2026-12-09 by rendering). A layout item with an
alignment lays its widget out at `sizeHint()` size instead of filling the cell, and a
word-wrapped `QLabel`'s `sizeHint()` is Qt's narrow guess (about 80 average characters, then
halved or quartered while the text stays short). The vertical layout has meanwhile given the item
the height-for-width of the cell's full width. The new What's Wrong? live-view hint, added with
`addWidget(hint, alignment=AlignCenter)`, came out 195 px wide (319 px offscreen) and two lines
tall: the first two short lines of a much longer text. Without the alignment but with `setMaximumWidth(640)` it sat at the
column's left edge, and offscreen it came out 2 px short: `QBoxLayout`'s total
height-for-width asks each item at the full width, while `setGeometry()` asks at the width
clamped to the item's maximum. Spanning the column with centred text, like its sibling hints,
gives the label the height its width needs.

Known older sites with the same call (2026-12-09), each an empty-state description:
`ui/pages/service_page.py:192` (Service Heartbeat — confirmed on the real page: "…port below
to start" with "monitoring TCP reachability." cut off) and `ui/tabs_scan.py:519`, `:615`,
`:713`, `:840` (clipped to about half their text in an isolated reproduction of the same
text, style and layout call).

Fixed 2026-12-10 by dropping `alignment=` from all five; the buttons below them keep theirs.
Rendered on a 1200 px page before the fix, the descriptions were 396–480 px wide, and the one
that happened to reach 480 px (DNS & Stability) was 26 px tall where its text needed 54. An AST scan
of `ui/` for a label given `setWordWrap(True)` and then added with an alignment in the same
function found exactly these five.

Enforced by `tests/test_toast_fits_message.py` (a long message with and without an action shows
in full through the real `ToastManager` path),
`tests/test_diagnosis_page.py::test_live_view_hint_shows_its_whole_text` and
`tests/test_empty_state_text_fits.py` (the five empty states, rendered through their real
builders).

## RULE-UI4 (blocking): A layout constructed on a widget is already that widget's layout — add the widget, never `addLayout()` the layout

**Mechanism.** A layout constructor that takes a widget (`QFormLayout(addr)`) calls
`addr.setLayout(self)`, so from that line on the layout has a parent. `QLayout::addChildLayout()`
— behind `addLayout()` and `insertLayout()` — returns early for any layout that already has a
parent, after only a `qWarning`. Nothing raises, so the widget that owns the layout is never
added anywhere: it stays an unparented, never-shown widget, and everything in it is missing from
the screen.

Live case (chaos run `run_20261213_231900`, and every run back to 2026-09-20): the Active
Connections detail panel built its Address column (Local / Remote / EXE Path) as
`addr` + `ag = QFormLayout(addr)`, then called `lay.addLayout(ag, 1)`. The panel showed the
Process and Actions columns only; `netsentinel_app.log` carried `QLayout::addChildLayout: layout
QFormLayout "" already has a parent` each time a row was expanded. The Process column right
above it used the correct `lay.addWidget(proc)`.

`QWidget::setLayout()` is not the same case: it takes a layout away from its previous *widget*
parent (`takeLayout()`) and installs it, so `body.setLayout(root)` after `root = QHBoxLayout(self)`
works (`device_detail_panels.py`, `hub_card.py`). Only the `addLayout` / `insertLayout` form
fails, and the guard covers only that form.

Enforced by `tests/test_layout_already_parented.py` (per function: a name bound to a layout
constructed with a parent argument must not be passed to `addLayout` / `insertLayout`) and
`tests/test_connections_page.py::test_connection_detail_shows_the_address_column` (the column's
labels are in the built panel).

## RULE-R1b (blocking): Every version bump needs a CHANGELOG.md entry, a README.md summary update, and a What's New rewrite
Before running `bump_version.py`:
1. Add a `### vX.Y.Z` entry at the **top** of `CHANGELOG.md` — full detail, one bullet per logical change, following the format already in that file. `bump_version.py` promotes this topmost header to the new version number.
2. Update the short `### vX.Y.Z (current)` block under `## Changelog` in `README.md` to a 3–5 bullet plain-English summary of the most important changes. The full history lives in CHANGELOG.md; README.md shows only the current release highlights. `bump_version.py` also promotes this topmost header.
3. Rewrite `_WHATS_NEW_ENTRIES` in `ui/help_tab.py` (the in-app "What's New" section) to describe this release, then set `_WHATS_NEW_VERSION` to the new version.

**Why step 3 needs its own enforcement.** Steps 1 and 2 edit files `bump_version.py`
subsequently rewrites, so a missed edit shows up as a wrong version string. Step 3 is
hand-written *prose* the script deliberately never touches — there is no version string to
check, so nothing structural links it to the release. It was missed on two consecutive
releases while `/bump` already carried a step and a checklist item for it (the exact
RULE-ENFORCE1 failure mode: a documented step is not a gate). The `_WHATS_NEW_VERSION`
constant exists purely to make "did anyone rewrite the bullets?" machine-checkable, and
`bump_version.py` must never auto-bump it — doing so would relabel the previous release's
bullets as the new version, which is the defect itself (v2.1.47 shipped showing v2.1.46's
bullets under a "What's New in v2.1.47" heading).

The heading renders from `_WHATS_NEW_VERSION`, not the live app version, so a bypassed gate
degrades to stale-but-truthful rather than actively mislabelled.

Enforced by `tests/test_version_consistency.py::test_whats_new_version` (constant must equal
`app.py`'s version) plus a `_preflight_whats_new()` abort at the top of `bump_version.py`,
which fails before the first file is written so a stale What's New never leaves a half-bumped
tree. **Known limit:** the gate forces the constant to move, not the prose to change — the
two are kept adjacent at the top of `help_tab.py` so bumping one without the other requires
ignoring the list directly beneath it.

**Test-count figures are no longer hand-maintained.** `bump_version.py` recomputes the total
test count and file count via `pytest --collect-only -q -m ""` (overriding the default marker
deselection so live/benchmark/monkey tests are counted too) and rewrites all four occurrences —
the README badge, the two README prose mentions, and the `docs/architecture.md` "test suite has
N tests across M files" line — every bump. Do not hand-edit these figures; if they drift, the
next bump self-corrects them.

## RULE-REL1 (blocking): An external reputation-scan gate must classify by confidence, not fail on any nonzero hit — and a downstream job gated on the upstream job's bare conclusion inherits whatever that gate decides

**Mechanism.** `scripts/vt_scan.py` submits the release installer's download URL to VirusTotal and
used to fail the step (`sys.exit(1)`) on `malicious > 0 or suspicious > 0` — treating one
heuristic/ML engine's hit on a brand-new, never-seen binary identically to ten engines agreeing on
a known malware family. VT's own model is bulk-vote across ~90+ independent engines specifically
*because* any single engine is noisy on novel binaries; a gate that doesn't distinguish "1 hit" from
"10 hits" isn't a security gate, it's a coin flip on that one engine's heuristics. This shipped a
real incident on v2.1.45: 1 malicious / 92 engines (vs. 0/92 for v2.1.44 two days earlier, identical
pool) — the first flag in ~30 releases, most likely triggered by `modules/single_instance.py`'s
`Global\` named-mutex single-instance guard (RULE-WIN16), which is also a textbook malware
anti-multi-instance technique despite being the correct, deliberate Win32 pattern here.

The second-order failure is structural, not a bug in the gate itself: `.github/workflows/release.yml`'s
`winget` job declares `needs: [release]`, which GitHub Actions resolves against the *upstream job's
overall conclusion* — not any specific step. A VT step with no `continue-on-error` failing the whole
`release` job silently skips **both** the "Prepend security section" step (the release notes lose
their security section with no trace it ever ran) **and** the entire `winget` job (blocking Windows
Package Manager distribution on a signal that was never confidence-checked), with no override path.

**Fix — classify by threshold, not by nonzero:**
```python
# WRONG — any single engine's heuristic hit is treated as confirmed malware
if malicious > 0 or suspicious > 0:
    sys.exit(1)

# CORRECT — scripts/vt_scan.py::classify(); combined-hit threshold, tunable via env
SOFT_FLAG_MAX = int(os.environ.get("VT_SOFT_FLAG_MAX", "2"))
def classify(stats: dict) -> str:            # "clean" | "flagged" | "blocked"
    hits = stats.get("malicious", 0) + stats.get("suspicious", 0)
    if hits == 0:
        return "clean"
    return "blocked" if hits > SOFT_FLAG_MAX else "flagged"
```
Only `"blocked"` exits nonzero (and correctly still fails the job, still blocks `winget` via its
existing `needs: [release]` — real corroborated signals must keep blocking distribution). A
`"flagged"` result exits 0 but is never silent: it prints a `::warning::` Actions annotation, writes
a `$GITHUB_STEP_SUMMARY` block, and renders an explicit "⚠️ Flagged by N/M engines" line (with the
actual flagging engine names, extracted from the same `/analyses/{id}` response's `results` field
the original script already fetched but discarded) in the release notes via
`scripts/update_release_body.py` — visible everywhere a human would look, just not blocking.

`.github/workflows/release.yml`'s "Prepend security section" step also gets `if: always()` so it
runs (and reports the real verdict) regardless of the VT step's outcome, including the rare genuine
`"blocked"` case — a security section that vanishes on exactly the runs where it matters most is
worse than one that always shows the truth.

**Manual-override corollary — do not `gh run rerun` a job whose `needs:` chain includes the failed
one.** Rerunning `winget` (or any job with `needs: [release]`) reruns the *entire* upstream chain —
all build jobs + `release` — because GitHub Actions has no "rerun just this job, trust the
upstream outputs" mode when the dependency itself failed. This re-deletes and recreates the live
GitHub Release and re-submits the identical URL to VirusTotal (returning the same cached verdict) —
pure wasted CI time, confirmed live (~35 minutes, no change in outcome). If a hard `"blocked"` verdict
is later judged a false positive by a human, use the standalone `.github/workflows/winget-submit.yml`
(`workflow_dispatch`, takes a bare `version` input, needs only the Actions-side `WINGET_PAT` — no
local secret, no interactive device-code login) to complete WinGet distribution without touching
builds or VT at all. Full procedure: `docs/internal/vt-false-positive-runbook.md`.

Enforced by `tests/test_vt_scan.py` (`classify()` threshold boundaries, engine-name extraction) and
`tests/test_update_release_body.py` (status-aware release-notes rendering per verdict).

## RULE-W3 (blocking): A submitted winget PR must never sit unwatched — silence is not neutral, it auto-closes the submission

**Mechanism.** `wingetcreate --submit` exits 0 the moment the PR exists, and nothing downstream
of that was ours. When `microsoft/winget-pkgs` applies an error label, its policy service also
applies `Needs-Author-Feedback` and **assigns the PR to us** — so the ball is formally in our
court while no human or automation is looking. `scheduledSearch.markNoRecentActivity` then adds
`No-Recent-Activity` after 5 idle days and `closeNoRecentActivity` closes the PR 3 days later.

Live case, PR #430336 (v2.3.0): `Validation-Defender-Error` at T+30 min, then **64 hours of dead
air**, then a moderator noticed by hand and re-ran validation — and the **identical binary passed
unchanged**. 71.5 h total against a 1.1 h median over the previous 29 submissions. The real
failure was half an hour; the rest was detection latency, and the PR was 2.7 days into the 8-day
auto-close countdown.

**The remedy is a comment, and only the author can send it.** Only listed moderators can run
`@wingetbot run`; we cannot re-trigger validation. But `labelManagement.issueUpdated.yml` does:

```yaml
if:   Issue_Comment AND isActivitySender(issueAuthor) AND hasLabel(Needs-Author-Feedback)
then: removeLabel(Needs-Author-Feedback); addLabel(Needs-Attention)   # assigns the ICM users
```

One author comment moves the PR into the queue their on-call engineers are actually assigned to.

**Scope the auto-comment narrowly.** Only labels whose documented remedy is literally "add a
comment to get the Windows Package Manager engineers to investigate" may be auto-answered
(`AUTO_COMMENT_LABELS`). Everything else notifies a human: `Validation-Unattended-Failed` is the
standing proof that a winget failure can be entirely our bug (RULE-W1), and asking a volunteer
moderator to investigate our own defect spends goodwill we depend on.

**The comment must never claim something we have not done.** WDSI submission is a web form with
no API, so it stays a human step recorded on the notification issue — never asserted in the body.
Likewise: the cosign `.bundle` sidecars are Sigstore signatures over the blob, invisible to
SmartScreen, Defender and winget validation. Nothing we ship is Authenticode-signed; do not write
"the installer is signed" in a winget PR comment.

Enforced by `tests/test_winget_pr_watch.py` (label routing incl. a replay of #430336's real
labels, idempotency marker, and the no-false-claims assertions) with
`.github/workflows/winget-watch.yml` as the runtime gate. Full procedure:
`docs/internal/vt-false-positive-runbook.md` Part 2.

## RULE-W4 (blocking): Ship no unsigned PE without VERSIONINFO, and never UPX-pack one

Every binary in the installer is unsigned, so metadata is the only reputation signal we get for
free. All three exes shipped with **no VERSIONINFO at all** — no CompanyName, ProductName, or
FileVersion. UPX packing is a top-tier AV heuristic trigger, and `NetSentinel-cli.exe` /
`NetSentinel-svc.exe` carried `upx=True` while the GUI was already `upx=False`.

**Be precise about what the UPX setting was costing: nothing, yet.** UPX is not installed on the
build machine and no workflow installs it, and PyInstaller silently skips packing when the binary
is absent. Measured directly — the same spec built at `upx=True` and `upx=False` differs by 2,096
bytes on a 9.79 MB exe, and the `upx=True` build is the *larger* one, so that is build noise, not
compression (real packing takes 50–70% off). The shipped binaries were never packed, and this
setting did **not** contribute to the v2.3.0 Defender flag. It is a latent trap: the day UPX
appears on a builder — a runner image change, someone installing it for an unrelated reason — the
payload binaries silently start shipping packed. Set it false and keep it false.

`packaging/version_info.py` reads the version from `app.py`'s `setApplicationVersion(...)` — the
canonical source — at build time, deliberately **not** as a new `bump_version.py` target: `_sub()`
only *warns* on a no-match, so a 16th target could rot silently and ship a stale FileVersion with
every test green. It raises rather than falling back to a placeholder.

Enforced by `tests/test_version_consistency.py` (`test_version_info_helper_matches_canonical`,
`test_specs_do_not_reenable_upx`, `test_specs_attach_a_version_resource`,
`test_installer_declares_version_metadata`).

## RULE-UX7 (blocking): Every `.setToolTip(...)` call — widget or item-view — must be wrapped in `safe_tooltip()`; Arctic Clean tooltips are illegible otherwise

**Mechanism / trap.** `QToolTip { background: {TOOLTIP_BG}; color: {TOOLTIP_FG}; }` in the
app-level stylesheet (`ui/styles.py::_build_qss()` / `get_app_qss()`) is not reliably honoured
by Qt's tooltip renderer on this platform — verified live with side-by-side screenshots on
**both** a `QPushButton.setToolTip()` (Protocol Visualizer's "NAT Translation" button) and a
`QListWidgetItem.setToolTip()` (the Protocol Visualizer step list): in both cases the tooltip
background renders solid black in Arctic Clean regardless of `TOOLTIP_BG`, while the text colour
still tracks `TOOLTIP_FG`. Midnight Pro's `TOOLTIP_FG` is light (`#E6EDF3`), so black-background +
light-text reads correctly by pure coincidence — Midnight Pro's intended `TOOLTIP_BG`
(`#0D1117`) is itself near-black, so a native black fallback is visually indistinguishable from
the correctly-styled result. Arctic Clean's `TOOLTIP_FG` is dark navy (`#1A1A2E`), so the same
black background renders dark-on-black — illegible. This is why the bug shipped invisibly for
the lifetime of "Midnight Pro is the default theme" — nobody hit it until switching to Arctic
Clean, and it affects every tooltip in the app, not one widget class.

**Correction (2026-08-12): pin the PAIR, not the foreground.** The original remedy forced
`color:{WHITE}` alone, which is correct only while the background really is the assumed black.
Qt's choice of tooltip background is **not uniform across call sites**: a Devices-page row
tooltip in Arctic Clean paints the *themed* near-white `TOOLTIP_BG` (`#EEF4FF`), so the forced
white foreground rendered white-on-near-white — the same illegibility the rule was written to
fix, arrived at from the opposite direction. A remedy that pins one half of a contrast pair
against an assumption about the other half is a coin flip on that assumption; the fix has to
carry its own ground. `safe_tooltip()` now emits `background-color` **and** `color` from the
`TOOLTIP_INK_BG`/`TOOLTIP_INK_FG` token pair — deliberately identical in both themes, because
the span only has to be legible against itself, never against whatever Qt puts behind it.

```python
# WRONG — reads fine in Midnight Pro, illegible black-on-black in Arctic Clean
btn.setToolTip("Layer 3 — Network Address Translation")
item.setToolTip(f"{ip} is at {mac}")

# ALSO WRONG — pins only the ink; white-on-near-white wherever Qt honours TOOLTIP_BG
return f"<span style='color:{WHITE};'>{safe}</span>"

# CORRECT — the span carries its own ground, so the pair cannot mismatch
from ui import styles as _s
btn.setToolTip(_s.safe_tooltip("Layer 3 — Network Address Translation"))
item.setToolTip(_s.safe_tooltip(f"{ip} is at {mac}"))
```

`safe_tooltip()` (`ui/styles.py`) HTML-escapes the text and converts `\n` to `<br>` (plain
newlines have no effect once Qt treats the string as rich text). Every `.setToolTip(...)` call
with non-empty text — `QPushButton`, `QLabel`, `QCheckBox`, `QTableWidgetItem`,
`QListWidgetItem`, header items, all of it — must route through this helper. `setToolTip("")`
(clearing a tooltip) needs no wrap. A round-tripped tooltip (read back via `.toolTip()` from an
already-wrapped item and reassigned elsewhere, e.g. `ui/scan_enrichment.py`'s satellite-grouping
rebuild) must not be wrapped a second time — it is already rich text.

Enforced by `tests/test_item_tooltip_wrap.py` (ratchet: `safe_tooltip` call-site count in `ui/`
may only increase; ratchet floor lowers only if a call site is legitimately removed — plus a
computed WCAG contrast assertion on the emitted pair, which asserts the invariant rather than
re-pinning whichever colour the current remedy happens to use).

## RULE-QSS1 (blocking): Never set a bare (selector-less) stylesheet on a container widget — scope with an objectName selector
**Mechanism / trap:** a stylesheet with no selector — `w.setStyleSheet("background:transparent;")`
— is interpreted by Qt as `* { ... }` and applies to the widget **and every descendant**. Widget
stylesheets always override the application stylesheet regardless of specificity, so a bare
declaration on a page/frame container silently wipes the app-QSS styling of every child (this
shipped the invisible "Run Speed Test" button, July 2026 — a bare `background:transparent;` on
a scroll-content ancestor wiped `btnScan`'s blue background while its white text survived,
leaving white-on-white). This propagation is also why the codebase historically needed
`border:none; background:transparent` sprinkled on nearly every child label.

```python
# WRONG — bare declarations propagate to the whole subtree
content.setStyleSheet("background:transparent;")

# CORRECT — objectName-scoped; matches only the container itself
content.setObjectName("pageContent")
content.setStyleSheet("QWidget#pageContent { background: transparent; }")
```

Type selectors are NOT safe either: `QWidget { ... }` on a container still matches every
descendant. Only `#name`/`QWidget#name` scoping is safe. Bare declarations remain acceptable
on **leaf** widgets (a QLabel with no children).

Enforced by `tests/test_qss_scoping.py`:
- Tier 1 (zero tolerance): global-QSS buttons (`btnScan`, `btnScanHero`, `btnExport`,
  `btnDiag`, `btnNetRefresh`, `btnRouterLink`) under a bare-styled container.
- Tier 2 (ratchet): total bare-styled containers in `ui/` may only decrease.
  Never raise `BARE_CONTAINER_BASELINE`; lower it when you fix sites.

## RULE-QSS2 (blocking): Never append hex alpha to a colour — in QSS or `QColor()` — use `alpha()`, `setAlpha()` or a `*_BG` token
**Mechanism / trap:** Qt Style Sheets parse an 8-digit hex colour as **`#AARRGGBB`** (alpha
first), NOT the CSS `#RRGGBBAA` (alpha last) the syntax visually implies. So
`f"background:{ACCENT}22"` — intended as "~13% opacity" — produces `#0078D422`, which Qt
reads as `alpha=0x00, rgb=(0x78,0xD4,0x22)` → fully transparent (nothing renders). A colour
whose first byte is high renders opaque and wrong: `{AMBER}22` → `alpha=0xF5, rgb=(158,11,34)`
= opaque dark crimson (shipped the home "live challenge" banner bright red instead of
translucent amber, July 2026, and left ~60 hover tints silently invisible).

```python
# WRONG — 8-digit hex; Qt reads it as #AARRGGBB and scrambles the colour
w.setStyleSheet(f"background:{ACCENT}22;")

# CORRECT — alpha() emits a proper rgba() string; or use a named *_BG token
from ui.styles import alpha, AMBER_BG
w.setStyleSheet(f"background:{alpha(ACCENT, 0x22)};")   # translucent accent
w.setStyleSheet(f"background:{AMBER_BG};")              # named translucent amber
```

Sibling trap: a plain-hex token that is **light** in one theme (`SIDEBAR_SECTION_BG` is
near-white in Arctic) draws a harsh white border on the dark header bar — chrome on the dark
nav bar in both themes must use a WHITE-alpha hairline (`alpha(WHITE, 0x22)`), not a
theme-swinging plain-hex token.

**Second incident — the guard's own blind spot (2026-12-11).** The July guard was a line
regex for `{NAME}NN`, so it could not see any other expression shape. Five sites shipped past
it:

| Site | Shape | Rendered as |
|---|---|---|
| `ui/pages/plugin_device_page.py` banner | `{getattr(_s, cn)}22` | Deco "client list incomplete" warning a solid crimson bar (measured rgb(161,20,43) = `#F59E0B22` over the page); errors near-black |
| `ui/pages/log_source_panel.py` source pills | `{getattr(_s, c)}22` / `44` | scrambled or missing tint |
| `ui/widgets/health_status_card.py` CTA border | `{getattr(_s, cn)}88` | invisible (Arctic) / mint (Midnight) |
| `ui/pages/notif_alert_history.py` failed rows | `QColor(_s.RED + "22")` | near-black row behind dark text |
| `ui/widgets/home_widgets.py` mini sparkline | `QColor(self._colour + "88")` | bars invisible (Arctic) / mint (Midnight) |

`QColor("#…")` reads 8 digits as `#AARRGGBB` exactly as QSS does, and cannot parse the
`rgba()` string `alpha()` returns — build the colour and call `setAlpha()` instead:

```python
c = QColor(_s.RED)
c.setAlpha(0x22)
item.setBackground(QBrush(c))
```

The guard is now an AST scan: an f-string value followed by two hex digits (any expression),
`<expr> + "NN"`, a `{TOKEN}NN` template string, and `{c}{a:02x}`. Its self-test feeds one
sample of each shape and fails if any goes unflagged, so a blind spot in the guard fails the
suite instead of hiding. A second, dynamic check builds a full Dashboard, materializes every
page, and asserts no widget's `styleSheet()` holds an 8-digit hex colour in either theme —
it catches shapes no static scan can (an alpha stored in a variable or a dict).

Enforced by `tests/test_qss_hex_alpha.py` (excluding `ui/styles.py`, whose `alpha()` docstring
shows the antipattern as a counter-example) and
`tests/test_theme_switch_deferred.py::test_no_widget_stylesheet_holds_8_digit_hex`.

## RULE-QSS4 (blocking): The global QSS must cover every style-painted SUBCONTROL the app uses, not just the widget class — an unstyled subcontrol silently falls back to Qt's non-theme-aware palette

**Mechanism.** Qt resolves a QSS type selector by class *and its subclasses*, but never its
siblings, and a rule on the class does **not** reach the class's style-painted subcontrols.
`QMenu { background: ... }` styles the popup frame; it says nothing about `QMenu::separator`.
When no rule matches a subcontrol, Qt does not inherit the parent rule's colours — it paints
that subcontrol from the **native palette**, which does not track the active theme. The result
is a widget that is 90% correctly themed with one hard-coded-looking element in it.

This is the exact shape of the Windows Shares (SMB) bug (v2.1.46): `ui/styles.py` styled 20
widget classes but had no `QTabBar` rule at all, so `QTabBar::tab` — a style-painted subcontrol
— rendered dark-on-dark in Midnight Pro on every `QTabWidget` that lacked an inline sheet.

**The trap that makes this class recur: a class-level coverage test cannot see it.** A test that
asks "does `QMenu` have a rule?" passes today, because `get_app_qss()` does define `QMenu`. The
gap is one level down, and a class-level net is *structurally* blind to it — not merely
incomplete. Found live: 19 files call `addSeparator()` while only 4 styled `QMenu::separator`,
so 15 files' menu separators were painted from the native palette in both themes.

```python
# WRONG — the class rule does not reach the subcontrol; separators use the native palette
f"QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; }}"

# CORRECT — every style-painted subcontrol the app actually uses gets its own rule
f"QMenu {{ background:{BG_CARD}; color:{TEXT_PRIMARY}; border:1px solid {BORDER}; }}"
f"QMenu::separator {{ height:1px; background:{BORDER}; margin:3px 6px; }}"
```

Before adding a widget to the global QSS, check which of its subcontrols the app paints
(`::tab`, `::separator`, `::item`, `::handle`, `::chunk`, `::indicator`, `::section`) and give
each one a rule. Inline per-site sheets still override the global rule, so a global default
never removes a deliberate local deviation.

Enforced by `tests/test_qss_widget_coverage.py` — `_STYLING_CRITICAL_SUBCONTROLS` extends the
class-level net one level down; `_EXEMPT` is empty and must stay that way.

## RULE-QSS5 (blocking): A `setFixedSize()` button smaller than its `sizeHint()` must declare `padding` in its own inline sheet — an inline stylesheet MERGES with the global QSS, it does not replace it

**Mechanism.** Qt resolves a widget's effective stylesheet by merging the inline
`setStyleSheet()` declarations *over* the application-level rule for that selector.
Properties the inline sheet does not name are still taken from the global rule — an inline
sheet is an override list, not a reset. `ui/styles.py::MAIN_STYLE` declares
`QPushButton { padding: 5px 14px; }`, so **every** button in the app inherits 28 px of
horizontal padding unless it says otherwise.

That is harmless while a button is free to grow to its `sizeHint()`. It is fatal the moment
the button is pinned smaller: `setFixedSize(22, 18)` against a `sizeHint()` of 40×26 leaves
`22 - 2(border) - 28(padding) = -8 px` of label rect, so Qt elides the text to **nothing**.
The button still paints its background and border, so it looks like a deliberate empty box
rather than a broken control — and `text()` still returns the label, so every property-based
test passes.

This shipped: the Home "Action needed" card's per-alert acknowledge button
(`home_data_mixin.py`) rendered as a bordered empty square. Measured on the real widget under
the real app stylesheet — **0 ink pixels inside the border, byte-identical to `setText("")`**;
11 ink pixels once `padding:0` was pinned. The user reported it as "the box on the right",
having never seen a ✓. Same *visible* failure as the RULE-ENC1 class-2 dismiss buttons, but a
completely different cause — checking the glyph's encoding here finds a perfectly valid
U+2713 and clears the file.

```python
# WRONG — inherits `padding: 5px 14px` from MAIN_STYLE; label rect goes negative
btn.setFixedSize(22, 18)
btn.setStyleSheet(f"QPushButton {{ background:transparent; color:{TEXT_MUTED};"
                  f" border:1px solid {BORDER}; border-radius:3px; font-size:10px; }}")

# CORRECT — the inline sheet names padding, so the global rule cannot apply
btn.setStyleSheet(f"QPushButton {{ background:transparent; color:{TEXT_MUTED};"
                  f" border:1px solid {BORDER}; border-radius:3px;"
                  f" font-size:10px; padding:0; }}")
```

**Two traps when verifying a fix in this class.**
- *A bare pytest `QApplication` has no application stylesheet*, so the bug does not reproduce
  under test unless the test applies `MAIN_STYLE + get_app_qss()` itself (and restores it
  afterward — a stylesheet left applied changes rendering for every later test in the run).
  A render test written without it measures nothing and passes green forever.
- *"Is the render multi-coloured?" and "does it differ from `setText('')`?" do not
  discriminate.* The border and its rounded corners supply several colours either way, and a
  second `grab()` can differ for reasons unrelated to the label. Count interior pixels that
  differ from the modal (background) colour — that separates 0 from 11 unambiguously.

Enforced by `tests/test_home_ack_button_glyph.py` (static: available label width ≥ text
advance; render: non-zero ink under the real app stylesheet).

**Corollary — spin boxes: the same merge, one widget deeper, and `sizeHint()` cannot see it.** A
`QSpinBox` composes an internal `QLineEdit`, and the global `QLineEdit { padding: 4px 8px; }` rule
reaches that child too — on top of the two 21 px windows11 `+`/`−` buttons and
`style_spinbox()`'s text margins. At `SPINBOX_WIDTH_WITH_SUFFIX = 100` that left **33 px** for the
value: Port Scan's rate rendered "500 p" (owner-reported 2026-09-18), and every port box cut
"65535". `sizeHint()` is no guide — under windows11 it returned 158 px for every box measured,
whatever the text. Measure the text area the stylesheet actually lays out
(`SE_LineEditContents` minus `textMargins()`) against the widest value (`maximum()` + suffix),
**on the native platform**: offscreen fonts measure ~2× wider even with windows11 forced, so an
offscreen probe proves nothing either way.

Enforced by `tests/test_spinbox_text_fit.py` (AST sweep of every `setFixedWidth(SPINBOX_WIDTH_*)`
site and its literal range/suffix, measured in a native child process).

## RULE-SURF1 (blocking): A caught failure must never render as clean, empty, never-run or green

**Mechanism.** Every status surface — flyout dot, scan-registry state, Home pill, result list —
shows whatever was written to it last. An error slot that writes nothing leaves the last success
on screen; one that writes the *completion* state or clears the indicator hands the user the
opposite of the truth. Nothing crashes and nothing logs, so no crash net, test or chaos run sees it.

All four shapes were live, reproduced by `docs/spikes/error-surfacing-matrix.py` (2026-09-15):
- `app.py::_wire_arp_watch` / `_wire_dhcp_watch` answer a probe error with
  `_set_flyout_dot(label, "")` — `""` is the never-run colour.
- `ServiceDiagnosticsPage._on_error` emits `scan_complete`, which `app.py` maps to `"fresh"`:
  a failed diagnosis turns the dot green.
- `SpeedTestPage._on_test_error` returns before recording anything while the page is hidden.
- `DecoMeshClient.get_all_clients` drops a failed node's clients and returns a list shaped
  exactly like a complete one.

```python
# WRONG — the failure reads as "never ran" / "done"
worker.error.connect(lambda msg: window._set_flyout_dot(label, ""))
def _on_error(self, msg): self.scan_complete.emit()

# CORRECT — failure is a state of its own; partial results say what is missing
worker.error.connect(lambda msg: window._nav_set_scan_state(label, "error", error=msg))
```

Use `"not_testable"` when the probe was blocked rather than broken. A label that can go
`running`/`fresh` must be able to go `error` or `not_testable`.

**Corollary — the inverse lie: a success must never render as a failure.** A confirmation written
*inside* the `try` that guards the work is guarded by the same handler, so if the confirmation
itself raises, the finished work is reported as failed. Live since v2.1.13–v2.1.25: four call
sites named `ToastManager.instance().show_toast(...)`, a method that never existed. A successful
Export All Data and two clipboard copies each showed a "failed" modal carrying the
`AttributeError`; a successful Network Map PNG save showed nothing.

```python
# WRONG — a broken confirmation is caught as a failure of the work
try:
    export_all_zip(self._store, path)
    ToastManager.instance().show_toast("Saved", "info")   # AttributeError -> "Export Failed"
except Exception as exc:
    QMessageBox.warning(self, "Export Failed", str(exc))

# CORRECT — only the work is guarded; the confirmation runs after it succeeded
try:
    export_all_zip(self._store, path)
except Exception as exc:
    show_error_dialog(self, exc, WE.EXPORT_ALL_DATA, retry=self._on_export_all)
else:
    ToastManager.show(f"Export saved to {path}", "success")
```

**Corollary — show and hide must address the same widget.** `PluginDevicePage` built its
banner as a `QFrame` holding a label and kept `self._banner = self._banner_lbl` "so old code
paths still work". `_show_banner()` showed the frame; the clean-poll branch of `update()` hid
`self._banner` — the label. After one Deco poll with a failed node and one clean poll, the
frame stayed on screen as an empty coloured bar (its height exactly the layout margins plus
border), and because nothing re-showed the label, every later warning or error on that page
rendered with no text. The existing test asserted on the alias, so it passed. Give a banner one
`_show_…()`/`_hide_…()` pair that addresses the container, and drop the alias.

A static "shows one member of a widget group, hides another" scan would NOT have caught it: the
hide went through the alias, and the frame was also hidden on another path, so nothing looked
asymmetric. The alias itself was the only static signal, so the guard bans the alias — a
`self._a = self._b` where `self._b` was built from a widget constructor in the same class.

Enforced by `tests/test_error_surfacing_ratchet.py` (scan labels without an error path,
shrink-only), `tests/test_toast_call_sites.py` (every `ToastManager` attribute a call site names
exists), `tests/test_hub_card_errors.py::test_plugin_device_page_banner_hides_and_reshows_its_text`,
`tests/test_widget_alias_guard.py` and re-running `docs/spikes/error-surfacing-matrix.py`.

## RULE-SURF2 (required): Raise a failure at a loudness proportional to its impact — and a swallow is a decision, not a comment

Loudness ladder, quietest first: **log** (expected and harmless — at least `debug` with
`exc_info`) → **in-place state** (the page/row/pill shows degraded) → **ambient indicator**
(dot, pill, tray — persists while the condition does) → **toast/strip** (deduplicated per
condition, with an action) → **alert** (network facts only, through AlertEngine) → **modal**
(only a user-initiated action that needs a decision).

- "NetSentinel can't see X" — a monitor, listener, channel or credential store failing — is an
  app-health condition, never a network alert.
- A broad `except` must log (≥ `debug` with `exc_info`), mark its result degraded / partial /
  `not_testable`, or surface. `pass  # non-fatal` satisfies RULE-LINT2 but not this rule — the
  comment says why it is silenced, not whether anyone should have been told.
- Anything raised above "log" says what failed, why, and what to do next (RULE-A2); raw
  exception text goes in a tooltip or `QMessageBox.setDetailedText()`, never in the message.
- Never match exception *message text* to decide what to show — Windows localizes it (a bind
  failure arrives in Swedish on sv-SE); key on type, errno or status code (RULE-WIN23).

Enforced by `tests/test_error_surfacing_ratchet.py` (shrink-only ratchets on silent broad
handlers and undefined toast kinds; raw exception text in user-visible sinks is held at zero,
RULE-A2). Plan and baselines: `docs/internal/error-surfacing-audit-2026-09-15.md`.

## RULE-PL1 (blocking): A plugin instance's identity is injected into its own module namespace — never shared through process-wide state
Several instances of one plugin (two Decos, two routers) can poll at the same time. Anything
process-wide — an environment variable, a module-level global in NetSentinel code — is
shared by all of them, so one instance can poll another's IP.

- **Host side.** `workers/plugin_polling_worker.py` and the Hub card's live test
  (`ui/widgets/hub_card.py`) `exec_module()` a fresh module per instance and set
  `mod._NETSENTINEL_INSTANCE_IP` / `mod._NETSENTINEL_INSTANCE_ID` on it. Each exec has its own
  `__dict__`, so concurrent instances cannot see each other's values.
- **Plugin side.** Resolve the host in this order:
  `globals().get("_NETSENTINEL_INSTANCE_IP")` → `os.environ.get("NETSENTINEL_PLUGIN_IP")` →
  `HARDWARE_IP`. `globals()` is the plugin module's own `__dict__`, which is exactly where the
  host wrote the value.
- **The env var is a legacy shim only.** Whoever sets `NETSENTINEL_PLUGIN_IP` must save the
  previous value and restore it in `finally`, as `hub_card.py` does.

Enforced by `tests/test_env_var_isolation.py`, `tests/test_plugin_isolation.py` and
`tests/test_bundled_plugins_behavior.py` (injects the identifiers the same way the worker does).

## RULE-DBG5 (blocking): A fix that adds a preferred path plus a fallback is not shipped until something populates the field the preference branches on — and a test that hand-supplies that field cannot tell you whether anything does

**Mechanism.** The shape is `if <field>: <correct path> else: <legacy fallback>`. It degrades
*silently and totally* when nothing ever fills `<field>`: no exception, no log line, no failing
test — 100% of traffic takes the fallback, and the fallback is the bug the fix was written to
close. Everything downstream of the preference branch dies with it, including guards written
against the same field.

Live case (v2.2.4 → v2.2.5, `ui/scan_enrichment.py::_on_passive_observation()`). Passive
mDNS/SSDP observations were being attributed to devices by IP; the fix added MAC matching with
IP as the fallback, and its docstring stated `PassiveObservation.mac` "is filled by an ARP cache
lookup after capture". The lookup existed — `modules/passive_observer.py::enrich_mac()` — and had
**zero callers outside the test file**. `_record()` built every observation with the dataclass
default `mac=""`, so `obs_mac` was always falsy, the MAC branch was unreachable, and the
`IdentityClass.NOT_A_DEVICE` guard sitting above it (also gated on `obs_mac`) never ran either.
Measured on the reference network: the live ARP cache disagreed with the stored owner on **10 of
15 comparable addresses** because DHCP had rotated the pool, so IP attribution relabelled a
powered-off LG TV as a Router / Gateway and then a Smart Speaker.

**Why the tests were structurally blind, not merely thin.** The regression test for the fix was
`test_passive_observation_matches_by_mac_not_ip_collision` — and it constructed its observation
as `PassiveObservation(ip=..., mac=TARGET_MAC)`. Supplying by hand the exact value production
never produces makes the assertion "the consumer behaves correctly *given* a resolved MAC",
which is true and irrelevant. Same shape as RULE-WIN11's `is_store_app` monkeypatch and RULE-T6's
"tests pass" ≠ "the flow works".

```python
# WRONG — the test hands in the value whose absence is the entire defect
obs = PassiveObservation(ip=SHARED_IP, mac=TARGET_MAC)
consumer._on_passive_observation(obs)
assert target.device_type == "IP Camera"

# CORRECT — drive the real producer and assert the field arrives populated
_record("9.9.9.9", "mdns", "_x._tcp", "IP Camera", "high", "", results.append)
assert results[0].mac == "aa:bb:cc:dd:ee:99"
```

**Checklist when adding a preferred/fallback pair:**
1. `grep` the populating helper for callers *outside* `tests/`. Zero callers means the preferred
   path is dead — finish the wiring before claiming the fix.
2. Assert the field is populated by the real producer, in one test that constructs no part of it
   by hand.
3. Make the fallback safe on its own terms anyway. It will run whenever the preferred input is
   genuinely unavailable, so it needs the same correctness bar — here, refusing to guess on an
   ambiguous or stale IP rather than taking the first row (the v2.2.5 `label_for_host()`
   principle: naming the wrong device is worse than naming none).

Enforced by `tests/test_passive_observer.py` (`test_recorded_observation_carries_the_arp_resolved_mac`
and its replay/lock/burst siblings, all driving the real `_record()`).

## RULE-DBG6 (required): A "was this written by a fixed build?" marker must be a timestamp that ADVANCES on every guarded start — a write-once marker cannot see an older build writing after it

**Mechanism.** A gate that excuses pre-fix history by stamping "the guard is active as of T" and
counting only violations after T assumes every later write came from a guarded build. That
assumption breaks whenever two builds share one database — the Store package auto-starting at
login while a newer build is tested, a downgrade, a portable copy beside an installed one. An
*older* build then writes violating rows *after* T, and the gate reports them as a live
regression against code that cannot produce them.

Observed live: `identity_noop_guard_since` was stamped `INSERT ... ON CONFLICT DO NOTHING`, so it
froze at the first guarded open (2026-08-08 14:58:03). A pre-v2.2.4 Store package went on writing
10 no-op `class_changed` rows the next morning, and `--audit`'s IDENTITY_CHURN failed on immutable
history no code change could fix — the worst outcome for a gate, since it trains the reader to
ignore a red check (RULE-ENFORCE1).

```python
# WRONG — frozen at the first guarded open; blind to any later unguarded writer
"INSERT INTO meta(key, value) VALUES(?, datetime('now')) ON CONFLICT(key) DO NOTHING"

# CORRECT — the window means "since the guarded build currently in charge took over"
"INSERT INTO meta(key, value) VALUES(?, datetime('now')) "
"ON CONFLICT(key) DO UPDATE SET value = excluded.value"
```

This deliberately narrows the live check to the current session, which is the only window it can
honestly attribute. The durable regression gate is the CI ratchet
(`tests/test_identity_churn_ratchet.py`), not the live audit — see the v2.2.5 commit message for
why those two need different shapes. An absent marker must still fall back to the full, stricter
window: never a false PASS.

Enforced by `tests/test_metric_store_schema.py::test_noop_guard_marker_advances_on_every_guarded_open`.

## RULE-ID1 (blocking): An IP address is a lease, not an identity — when a MAC is in hand, never write `ip or mac`; that expression prefers the ambiguous key over the exact one

**Mechanism.** One address routinely maps to several MACs — DHCP lease reuse, iOS/Android
privacy MACs, a device rejoining on a rotated slot. Measured on the reference network: **7 of 20
addresses carry more than one MAC**, all 7 ambiguous for naming. So any structure keyed by IP —
a dict index, a dedup key, an ack key, a snapshot join — silently merges rows belonging to
different physical devices, and which one wins is decided by iteration order.

The recurring code shape is `host = dev.ip or dev.mac`. It reads like a safe fallback and is the
exact inversion of one: `or` returns the **first truthy** operand, so it prefers the ambiguous key
and reaches the exact one only when the IP is missing. In every site found so far the MAC was
*guaranteed* present — `device_tracker._normalise()` returns `None` without one, so every
`TrackedDevice` has a MAC — meaning the precise key was in hand and deliberately passed over.

This is the same defect v2.2.3, v2.2.4 and v2.2.5 each fixed once elsewhere (alert scope gate,
passive-observation matcher, `label_for_host()`, the scan-wiring freshness join) without anyone
sweeping for the rest.

**Why it is worse than a display bug.** In `alert_engine._fire_if_cooled()` the same `host`
string is the cooldown key, the acknowledgement key, and the tier-gate input:

```python
key = f"{rule.name}::{host}"     # cooldown dedup AND self._ack_hold
```

so on a shared address, acknowledging one device's alert **mutes a different device**, and
`get_device_importance_tier()` — which correctly answers with the MAX tier across an ambiguous
IP, since it cannot know which row is meant — hands every co-tenant the highest neighbour's
eligibility. Measured live: 4 device rows alerting above their own tier, 2 of them inheriting the
mesh AP's `critical` from a shared address.

```python
# WRONG — prefers the lease over the identity; `or` takes the FIRST truthy operand
host = dev.ip or dev.mac
self._store.record_device_event(ip=td.ip or td.mac, ...)

# CORRECT — exact key first, address only when there is genuinely no MAC
host = dev.mac or dev.ip
```

**Corollary — the fallback still needs its own correctness bar.** When only an IP is available,
refusing to answer beats guessing: resolve an ambiguous address to the bare address rather than
to one of its claimants (the v2.2.5 `label_for_host()` principle — naming the wrong device is
worse than naming none). A scan-local index built from one ARP snapshot is exempt; the collision
is a property of history, not of a single sweep.

**Corollary — check before "fixing".** Two candidate sites found by grep were already correct:
`config_baseline.diff_snapshots()` matches MAC-first with an explicit reused-lease guard, and
`combined_discovery`'s sweep maps hold `DiscoveredDevice` objects that carry no MAC at all (a
"which IPs answered" set, not an identity map). Measure the collision before changing a keying
decision — the shape is not the defect, the ambiguity is.

Enforced by `tests/test_ip_identity_keying.py` (AST guard: no `X.ip or X.mac` expression in
`modules/`/`ui/`/`workers/`, shrink-only baseline) plus behavioural regressions in
`tests/test_alert_engine.py` (ack on a shared address must not mute a co-tenant).

## RULE-ARP1 (blocking): Classify an ARP packet by the IP→MAC binding it claims, never by its opcode

**Found 2026-12-11**, while reviewing the ARP identity triage (`fc7311b`). `_handle()` handled
op=1 with `psrc == pdst` in its own branch: count the sender MAC, fire `GRAT_FLOOD` at 5, then
`return`. The takeover check sat below it and only ever saw op=2. So a poisoner that announced
the victim's IP with gratuitous ARPs alone — which is what common tools send — raised no
`IP_TAKEOVER` or `GATEWAY_HIJACK`, and the working baseline never learned the new binding.
The only signal was a `GRAT_FLOOD`, and only after 5 packets.

**The trap in the obvious fix.** Letting gratuitous packets fall through makes the first one
rewrite the working baseline to the poisoner's MAC. The flood's `self_announce` flag compared the
*current* baseline with the sender, so the poisoner's 5th packet "matched" and was triaged as
Info "not an attack". The flag must use the binding as it was before the packet, and must be
False for any IP whose owner changed in this window (`_ip_flips`).

**Expected side effect.** A device rejoining at a reused DHCP address now raises `IP_TAKEOVER`
on its announcement, as it already did on a reply. `arp_identity_triage` turns most of these
into Info.

## RULE-ID2 (blocking): A packet that asks for something says what the sender is looking for, not what it is — only announcements and answers are identity evidence

**Found 2026-12-11.** `_parse_ssdp()` scanned every SSDP datagram for the first `NT:` or `ST:`
line and attributed the URN to the sender. An `M-SEARCH * HTTP/1.1` with
`ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1` is a device *looking for* a gateway
(UPnP port mapping: consoles, phones, tablets, Windows PCs all do it), so the searcher got the
gateway's 0.85 "Router / Gateway" claim through `claim_from_passive()` and the passive path in
`ui/scan_enrichment.py`, which writes `known_device`. The reference DB held 1,611 passive writes
of that label across 29 MACs; 6 rows carried it at the time (a Samsung phone, a PS4, a Galaxy
Tab, two Intel PCs, a randomised MAC). Reproduced in-process.

**What it reached.** Not RULE-ALERT3 known equipment (`network_equipment_ids()` uses the routing
table and the mesh API), not the importance tier, not ARP triage. It did reach `risk_scorer`
(+5), the display name of rows with no hostname, and `CONFIG_DRIFT` role-change warnings.

**Fix.** `NOTIFY` → `NT`, `HTTP/1.1 200` → `ST`, anything else dropped. Rows already holding the
label are not repaired by the parser fix; a later, stronger claim may overwrite them, or a
one-time repair may be needed (owner decision after one observed scan).

**Same mechanism elsewhere.** RFC 6762 §7.1 known-answer suppression: an mDNS query carries
records the querier already holds, often other devices' services. `_parse_mdns()` walks the
answer section without checking the QR bit, so those can be credited to the querier.

## RULE-ID5 (blocking): An address range says who made a device, not what it is — what the device calls itself comes before its maker

**Found 2026-12-25, with 50 typical devices** (address, the name the device gives itself, which
answers are right). A real `rogue_device.scan()` in v2.9.2: 21 right, 8 wrong, 21 "Unknown Device".
Since v2.9.3: 50 right.

**Mechanism.** Three guesses stood above what a device says about itself.

1. `mac_registry._OUI_REGISTRY` gave each range the product that was seen in it first (04:d9:f5 =
   "ASUS RT Router", 44:65:0d = "Eero Router (Mesh)") and `claim_from_registry()` made it 0.90.
   ASUS puts the same ranges on motherboards, Amazon on every Echo, Kindle and Ring, TP-Link on
   plugs and on Deco points. 201 of 202 ranges had such a type; 39 have one now.
2. A brand rule came before a name rule, so "Ubiquiti" was a "Router / Firewall" whatever the switch
   or the access point called itself, and every Apple device an "iPhone / iPad".
3. The rules matched parts of words: "Ernest-PC" was a Smart Speaker ("nest") and "github-runner" a
   Smart Home Hub ("hub"). 91,937 first and last names as "X-PC", "Xs-Laptop", "Xs-iPhone" and
   "Xs-MacBook", and 194,211 dictionary words, were tried against the new rules.

A flag, `experimental/identity_stable_arbitration`, had been added in v2.2.7 to hold a stored label
against flips. It was off by default. The flips had two causes, the order in which claims
arrived and several opinions from one source; `arbitrate()` has a total order and `ClaimTracker`
keeps the best-founded opinion of each source, so the flag and its code are gone.

**What stays.** A maker of one kind of thing (Sonos, Nintendo, Sony Interactive Entertainment,
Raspberry Pi) still decides by its range. `device_reenrichment` corrects stored rows once
(`_REENRICH_GENERATION = 3`), only where the stored type is one that v2.9.2 guessed from that
address, maker or word, and never one that the device or the router announced or the user set.

**Vendor text.** The stored maker stays as registered ("TP-LINK TECHNOLOGIES CO.,LTD."), because
rules and lookups read it. `brand_name()` is for the screen only.

## RULE-NET1 (blocking): `net_info["gateway"]`/`["gateway_mac"]` are `Optional[str]` — never chain a string method straight off `.get(key, default)`

**Mechanism.** `get_network_info()` (`modules/utils_net.py`) initializes both
`"gateway"` and `"gateway_mac"` to `None` and only overwrites them after a
successful route/ARP resolution — a legitimate, common runtime state (VPN,
just-flushed ARP cache, DHCP not yet leased), not a data-corruption bug.
`dict.get(key, default)` only substitutes `default` when `key` is **absent**;
when the key is present with an explicit `None` value — exactly the case here
— `.get(key, "")` still returns `None`, so a chained `.strip()`/`.replace()`
raises `AttributeError: 'NoneType' object has no attribute ...`.

This crashed a live 5-hour wild-chaos monkey run (2026-07-21):
`ui/scan_enrichment.py`'s `_norm_mac(self._net_info.get("gateway_mac", ""))`
raised the AttributeError, was caught and shown as an "unhandled error"
`QMessageBox` by the global exception hook, and the process died with
`STATUS_STACK_BUFFER_OVERRUN` 3 seconds later. The identical shape was found
(not yet triggered) in `ui/plugin_page_mixin.py::_check_hw_autodetect()` for
both the `"gateway"` and `"gateway_mac"` keys.

```python
# WRONG — default never applies; an explicit None value passes straight through
gw_mac = self._net_info.get("gateway_mac", "").strip()

# CORRECT — `or ""` catches both "key absent" and "key present but None"
gw_mac = (self._net_info.get("gateway_mac") or "").strip()
```

`modules/deco_client.py::_norm_mac()` now normalizes `None`/falsy input to
`""` internally, so any caller routing a MAC through it is already safe —
prefer routing new gateway-MAC consumers through `_norm_mac()` over
re-deriving the `or ""` guard inline.

Enforced by `tests/test_deco_client_norm_mac.py`, `tests/test_scan_enrichment.py::
test_plugin_enrichment_handles_unresolved_gateway_mac`, and
`tests/test_plugin_page_mixin.py`.

## RULE-NET2 (blocking): Classify "did not answer" vs "rejected" by the exception's CAUSE CHAIN, not its outer type — a library can wrap a transport error in its own exception

**Mechanism.** `deco_client` decided "unreachable" vs "wrong password" with
`except (Timeout, ConnectionError, ...)` and sent everything else to the auth branch.
`tplinkrouterc6u` 5.44 retries a timed-out login and then raises its own `ClientException`
*from* the `Timeout` — so the outer type changed, the transport error moved into
`__cause__`, and a hung Deco was reported as "Check that the password is correct" (which
`hardware_integration_page` treats as *reachable*). Our pin (`~=5.33`) admitted 5.44
silently, and the existing contract test only simulated `ConnectionError`, which the library
still lets escape.

```python
# WRONG — only the outer type is checked
except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
    ...                                   # unreachable
except Exception as exc:
    raise MeshAuthError(...) from exc     # a wrapped Timeout lands here

# CORRECT — walk __cause__/__context__ before calling it an auth failure
except Exception as exc:
    if _transport_failure(exc) is None:
        raise MeshAuthError(...) from exc
    ...                                   # unreachable
```

When a library contract test simulates a failure, simulate **each** transport error the
caller distinguishes (timeout *and* refused), driven through the real library.

Enforced by `tests/test_deco_library_contract.py::
test_a_login_timeout_is_reported_as_unreachable_not_a_wrong_password`.

## RULE-TP4-DASH (blocking): No pytest-collected test may construct a real Dashboard in-process

**Mechanism:** a fully-constructed `Dashboard` cannot be created-and-destroyed in-process on
Windows without a Qt/QThread teardown crash — which is exactly why `Dashboard.closeEvent()`
ends in `os._exit(0)` (RULE-WIN4). Under pytest the autouse `_flush_qt_events` fixture
(`tests/conftest.py`) calls `w.close()` on every top-level widget after each test; on a
Dashboard that reaches `closeEvent()` → **`os._exit(0)` terminates the pytest process itself
with code 0** — no summary, no session-finish. The suite silently truncates and CI goes falsely
green (this hid ~60% of the suite from commit `6d52b36` until mid-2026).

**Correct pattern:** run any Dashboard-constructing test in a subprocess child that owns its
exit code (`tests/_lazy_pages_child.py`): construct the Dashboard, run assertions, then
`dash.close()` on success (drains workers, then `os._exit(0)` cleanly ends the *child*). A
failed assertion raises before `close()` → child exits 1 → parent asserts on the return code.
Keep the child QApplication alive in a module global — a discarded `_ensure_app()` return value
is GC'd and tears down the C++ app under the Dashboard mid-construction.

Enforced by `tests/test_suite_completes.py` (`test_no_collected_test_constructs_dashboard_in_process`
+ the two run-to-completion guards).

## RULE-T8 (blocking): Tests must never reach the developer's real QSettings, files or keyring — every redirect is in place before production code imports, and subprocess children inherit or install them

### Files

**Mechanism.** `conftest.py` meant to point the per-user profile at a per-session temp directory
with `os.environ.setdefault("LOCALAPPDATA", <tmp>)` (and `APPDATA`, `USERPROFILE`, `HOMEDRIVE`,
`HOMEPATH`; `HOME`/`XDG_CONFIG_HOME` on POSIX). Windows always sets those five, and Linux and
macOS always set `HOME`, so `setdefault` changed nothing anywhere the suite runs.
`modules/utils.py::get_app_data_dir()` reads `LOCALAPPDATA` at call time, so during tests it
resolved to the developer's real `%LOCALAPPDATA%\NetSentinel`. `Path.home()` was no better:
conftest's patch reads `HOME` before `USERPROFILE`, and Git Bash exports `HOME=C:\Users\<name>`,
so the Documents writers (`network_log_writer._default_log_dir()`, `iot_baseline`'s baseline
file) reached the real `~/Documents/NetSentinel` too.

**Found 2026-12-09.** `tests/test_notification_fatigue.py` calls
`router.set_snooze("svc-down-8080", now + 3600)` without patching
`NotificationRouter._snooze_path`. A full-suite run wrote that snooze into the developer's real
`notification_snoozes.json`, rewriting the whole registry, and touched the real `NetSentinel.ini`
(`mqtt_page._settings_path()`), `NetSentinel.db-shm` (`scan_guidance_audit` opens
`get_app_data_dir()/NetSentinel.db` read-only, which still maps the WAL index) and several logs.
The reverse direction failed a test: every `NotificationRouter()` restores snoozes from that
file, so while the developer had a timed snooze of their own active,
`test_alert_model_v3_e2e.py::test_watched_device_off_ten_minutes_one_offline_one_back_online`
delivered no toasts. It passed alone, and the full suite passed (8,874) with `LOCALAPPDATA`/
`APPDATA` pointed at a scratch dir by hand.

**Fix.** Assign, don't `setdefault`: `conftest.py` sets every profile variable, `HOME` included on
Windows, before any production import. Subprocess children (`tests/_*_child.py`, the `app.py`
launches in `test_single_instance_race.py` and `test_uia_warmup.py`) never load conftest; they are
hermetic only because every spawner passes `{**os.environ, ...}` built after conftest ran, and
`os.path.expanduser` reads `USERPROFILE` on Windows. The session directory is still shared by the
whole run, so `test_notification_fatigue.py` now points its snooze file at `tmp_path`.

Not covered: Qt's own `QStandardPaths` (and so QtWebEngine's profile cache) resolves Known Folders
through the shell API, not environment variables. No NetSentinel code calls `QStandardPaths`.

**Cleanup (2026-12-10).** `conftest.py` created the session dir with `tempfile.mkdtemp()` and
never deleted it: 887 `netsentinel-test-*` dirs sat in `%TEMP%`, each holding its own matplotlib
font cache (`.matplotlib/`) and a 2.7 MB scapy cache. `conftest._remove_session_dir()` now runs
from `atexit`, so deleting the dir removes both caches. Its rules:
- It deletes only a dir named `netsentinel-test-*` directly under `tempfile.gettempdir()`
  (resolved), so a bad path can never become a recursive delete somewhere else.
- It skips the delete while `psutil` lists a live child process, or cannot list them: a child
  inherited the profile variables and may still be writing there.
- It closes and detaches every logging `FileHandler` whose file is inside the dir. `atexit` runs
  callbacks last-registered-first, and `logging` registered `logging.shutdown` long before
  conftest loaded, so those handlers are still open, and Windows cannot delete an open file.
- It closes `crash_net`'s crash-log fd if that module is loaded. `cli.py` and `svc.py` call
  `crash_net.install()` at import, which arms faulthandler on a raw `os.open()` fd in
  `get_app_data_dir()` and deliberately never closes it, and
  `tests/test_error_surfacing_s9.py` imports `cli` in-process. The first full run with the
  cleanup left the main session's dir holding only that 0-byte file. Closing the fd at exit is
  safe: `pytest_unconfigure` has already called `faulthandler.disable()` (it re-arms only the
  original stderr), so nothing uses the fd any more.
- It runs `gc.collect()` (unreferenced SQLite connections close their files), then
  `shutil.rmtree(ignore_errors=True)`. A file that is still locked (a WAL-mode database some test
  left open) stays behind without an error. The callback never raises.

Enforced by `tests/test_file_isolation.py`: every profile variable, `get_app_data_dir()`,
`Path.home()`, `os.path.expanduser("~")`, the known profile writers, and the same lookups in a
child process all resolve inside the session temp dir. A child pytest session must leave no
session dir behind, and the cleanup must refuse a wrongly named or wrongly placed dir and skip
while a child process is alive.

### QSettings

**Mechanism.** On Windows `QSettings("NetSentinel", "NetSentinel")` — and the no-argument form,
which takes the `QCoreApplication` names — hard-select `NativeFormat`, i.e. the developer's own
registry key. No Qt setting changes that: `setDefaultFormat(IniFormat)` is ignored by the
organisation/application constructor, and `setPath()` has no effect on `NativeFormat`. The
`LOCALAPPDATA` redirect in `conftest.py` covers files only. So every test that drove a page or
module which persists anything wrote straight into the real app's settings — silently, because
the writes succeed. Measured 2026-12-02: fake What's Wrong? history entries, **3,497
`hardware/health/*` values** (a few more after every suite run), and **41,880
`HKCU\Software\NetSentinel-test-<id>` keys** (131 more from a single suite run). Those come from
`isolated_settings`' per-test organisation name: a per-test name is still a real registry key. A
fix that patches one persistence helper per test (RULE-WIN6) cannot keep up: the next page that
persists something leaks again.

**Fix: change which constructor runs.** `tests/_hermetic_qsettings.py::install()` replaces
`PyQt6.QtCore.QSettings` with a subclass that rewrites the organisation/application forms to
`QSettings(IniFormat, scope, org, app)` and points `IniFormat` at a temp directory. File-name
and explicit-format constructors pass through untouched.

```python
# tests/conftest.py — at import time, before any production module is imported
from tests._hermetic_qsettings import install as _install_hermetic_qsettings
_install_hermetic_qsettings(_TMP_APPDATA / "qsettings")

# tests/_*_child.py — children run outside pytest and never load conftest
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests._hermetic_qsettings import install as _install_hermetic_qsettings
_install_hermetic_qsettings()          # BEFORE `from PyQt6.QtCore import QSettings` / `from ui ...`
```

**Order is the whole fix.** Production modules bind the name once, with
`from PyQt6.QtCore import QSettings`, when first imported. A module imported before `install()`
keeps the real class for the rest of the process, and nothing fails. Install first, import after.

Do **not** delete existing `hardware/health/*` keys to "clean up": real ZTE and Deco plugin health
lives under the same prefix and cannot be told apart from test leftovers.

Enforced by `tests/test_qsettings_isolation.py`. It checks that:
- the organisation and no-argument forms resolve to a temp INI file;
- production modules bind the hermetic class;
- a real write leaves the registry untouched (Windows);
- every `tests/_*_child.py` installs the redirect before importing Qt or `ui`.

### Keyring

**Mechanism.** Production code keeps secrets in the OS keyring (RULE 22-A) through the `keyring`
package, which picks Windows Credential Manager (`WinVaultKeyring`) by default. Neither the
profile-variable redirect nor the QSettings swap reaches it, and `conftest.py` did nothing else,
so every test that built or saved a page with a secret field used the developer's real
credential store.

**Measured 2026-12-10.** A full suite run (8,889 passed) with a recording backend in place of the
real one logged 1,225 calls: 530 reads, 695 deletes and no writes (the recorder started empty).
- Deletes: 18 tests in `test_notifications_page.py`, `test_notif_routing_matrix.py` and
  `test_notif_any_rule_enabled_removed.py` call `NotificationsPage._save()`, and
  `notif_channel_panels._save_secret()` deletes a key when its field is empty and calls
  `set_password` otherwise. Patching `_load_secret`, as `test_notif_keyring_restore.py` does,
  leaves `_save_secret` live.
- Reads: `notif/*`, `mqtt/password`, `snmp/community`, `threat/abuseipdb_key` and a hardware
  plugin password, from nine test files and the three Dashboard-building children.

Against the real store, the page loads the developer's secrets and each save writes them back,
or deletes whatever a test cleared. Credential Manager's target names were identical before and
after the recorded run, so every call went through the `keyring` API.

**Fix.** `tests/_hermetic_keyring.py`:

```python
# tests/conftest.py — at import time, beside the QSettings redirect
from tests._hermetic_keyring import install as _install_hermetic_keyring
_install_hermetic_keyring()
```

`install()` exports `PYTHON_KEYRING_BACKEND=tests._hermetic_keyring.MemoryKeyring`, which keyring
reads before its config file and auto-detection and every child inherits through
`{**os.environ, ...}`. It then calls `keyring.set_keyring(MemoryKeyring())` for the test process.
The children call `install()` too, which covers running one by hand. Three details matter:
- **Priority.** With several backends registered, keyring's `ChainerBackend` has priority 10, and
  its `get_password` tries each backend in turn, the real one included. `MemoryKeyring.priority`
  outranks it, so even an in-process `keyring.core.init_backend()` picks memory.
- **Fails closed.** If a child cannot import `tests._hermetic_keyring` (started outside the repo
  root), keyring raises `ModuleNotFoundError` on every call. It never falls back to the real store.
- **Name.** `plugin_device_page._keyring_available()` treats `FailKeyring`, `NullKeyring` and
  `PlaintextKeyring` as "no keyring". `MemoryKeyring` reads as available, so tests still exercise
  the save paths.

**Checking for leaks.** Compare Credential Manager target names before and after a run
(`cmdkey /list`, Target lines only). Never read the values.

Enforced by `tests/test_keyring_isolation.py`. It checks that:
- the in-process backend is `MemoryKeyring`, before anything writes;
- a production secret write and delete land in memory;
- a re-detection with the variable removed still picks memory;
- a `python -c` child resolves memory, and an unimportable name raises;
- every `tests/_*_child.py` installs it before importing Qt, `ui` or `modules`.

## RULE-GATE1 (blocking): A green test suite must be proven by a summary line — an exit code alone cannot distinguish "all passed" from "the process died before finishing"

**Mechanism.** COMMIT GATE Step 2 is the only thing standing between a broken suite and a
commit, and its pass condition used to be "pytest exited 0". Two real, observed failure modes
defeat that check, and they need *different* evidence to detect:

| Mode | Exit code | Summary line | Caught by exit code? |
|---|---|---|---|
| `os._exit(0)` mid-run (RULE-TP4-DASH) | **0** | absent | **No** — reads as success |
| Native abort / double free (`Fatal Python error: Aborted`) | 3 | absent | Yes, *if* you check it |
| Normal failure | 1 | present | Yes |

Both truncation modes are silent: pytest prints the dots it already emitted and stops. The
`os._exit(0)` mode is the dangerous one — it is *indistinguishable from success* by exit code,
which is exactly how it hid ~60% of the suite for months.

**The reporting habit that masks the survivor.** `pytest -q | tail` returns **`tail`'s** exit
code, not pytest's, so the shell sees 0 even for the abort mode that would otherwise be caught
(verified: `python -c 'import sys; sys.exit(3)' | tail` → `$? == 0`). Piping the run through
`tail`/`head` also discards the `Fatal Python error` block and its native stack — the only
evidence of what actually died. Never pipe the gate run; tee it to a file and read the file.

```powershell
# WRONG — tail eats the exit code AND the crash dump; os._exit(0) is invisible either way
python -m pytest tests/ -q | tail -20

# CORRECT — asserts a real summary line exists, counts are clean, and preserves full output
python tools/run_test_suite.py
```

`tools/run_test_suite.py` fails **closed**: any output it cannot parse into a summary line is
treated as failure, never as success. Its diagnosis names which of the three conditions broke
(missing summary / nonzero counts / bad exit code), distinguishes the `os._exit(0)` mask from a
native abort by pairing exit code with the presence of a `Fatal Python error` block, and prints
the log path plus the relevant excerpt so the next step is actionable without a re-run.

**Corollary — this generalizes past pytest.** Any gate whose subject can die mid-run needs a
positive completion signal (a summary line, a sentinel, a written artifact), not just an exit
code. "The process didn't report failure" and "the process finished the work" are different
claims, and only the second one is the gate.

Enforced by `tests/test_run_test_suite.py` (canned-output classification: clean, truncated-exit-0,
aborted, failed, unparseable) and the Step 2 command in `.claude/skills/commit-gate/SKILL.md`.

## RULE-WIN7 (blocking): Never call `.setVisible(...)` / `.show()` on a freshly-constructed widget before it is added to its layout
A widget built with no `parent=` has no parent until `addWidget()`/`insertWidget()` runs —
until then Qt treats it as an independent top-level window, so calling `.setVisible(True)`
(or any truthy expression) on it first flashes it on screen with full native OS chrome
(title bar + min/max/close) for a fraction of a second.

```python
# WRONG — btn is parentless and toggled visible before addWidget; flashes as its own window
btn = QPushButton("...")
btn.setVisible(condition)
layout.addWidget(btn)

# CORRECT — addWidget first, so the widget is already parented when setVisible runs
btn = QPushButton("...")
layout.addWidget(btn)
btn.setVisible(condition)
```
`setVisible(False)` before `addWidget` is harmless (nothing paints) — the risk is only a
non-`False` argument. Enforced by `tests/test_widget_visibility_order.py` (AST guard over `ui/`).

## RULE-WIN8 (blocking): Reassigning the Python handle to a parented widget does NOT free the old one — delete it explicitly before replacing
**Mechanism:** a `QWidget`/`QDialog` created with `parent=self` is owned by its parent in
C++ (Qt's object tree). Dropping the only *Python* reference to it — e.g. `self._x = NewWidget(parent=self)`
overwriting the previous `self._x` — does **not** destroy it: the parent still holds a C++
child pointer, so the widget (and everything it owns: list items, cached query results, child
widgets) lives until the parent is destroyed. In a long-lived window that means "until app
exit." Recreating such a widget on a repeatable user action (open a dialog, rebuild a panel)
leaks one full instance per action. This is unbounded, invisible to Python's GC and to
`tracemalloc` (which only sees the Python-side proxies, not the C++ objects), and surfaces as
steadily climbing RSS → eventual Windows "Not Responding" under memory pressure. The Ctrl+K
command palette leaked this way: every reopen after a close built a fresh `CommandPalette(parent=self)`
without freeing the previous hidden one, driving a moderate soak from ~600 MB past 1.2 GB and
into a 45 s hang.

```python
# WRONG — old palette stays alive as a C++ child of self forever
def _open(self):
    self._palette = CommandPalette(items, parent=self)   # previous one leaks

# CORRECT — delete the stale instance before creating the replacement
def _open(self):
    old = getattr(self, "_palette", None)
    if old is not None:
        try: old.deleteLater()
        except RuntimeError: pass  # already gone
    self._palette = CommandPalette(items, parent=self)
```

Alternative: set `Qt.WidgetAttribute.WA_DeleteOnClose` so the widget self-destructs on close
(then clear the handle in a `destroyed` slot). Either way, a parented widget you recreate on a
repeatable action must have a defined destruction point. Regression coverage for the palette:
`tests/test_command_palette_leak.py`.

**General case — local `dlg = SomeDialog(..., parent=self); dlg.exec()`.** The identical
mechanism applies even when the dialog is never reassigned to `self._x` at all — a plain local
variable that goes out of scope at the end of the handler. The Python wrapper is collected, but
the C++ `QDialog` is still a child of `self` and stays alive regardless. `WA_DeleteOnClose`
does **not** reliably fix this shape: `QDialog.accept()`/`.reject()` (the normal path for an
`OK`/`Cancel` `QDialogButtonBox`) call `done()`, which only `hide()`s the dialog — it does not
call `close()`, so the close-triggered deferred-delete never fires. A live repro (500 opens of a
representative dialog, `docs/spikes/dialog-exec-leak-repro.py`) measured **~521 KB retained per open** with no
cleanup, vs. RSS flat (~noise) when `deleteLater()` follows `exec()`. A sweep of `ui/` found
~47 instances of this exact shape across 26 files, all migrated in the same session that added
this note.

```python
# WRONG — dlg goes out of scope, but stays alive as a C++ child of self forever
def _edit(self):
    dlg = _DeviceLabelDialog(mac, self._store, self)
    if dlg.exec() == QDialog.DialogCode.Accepted:
        self._refresh()

# CORRECT — route every locally-constructed modal dialog through run_dialog()
from ui.dialog_utils import run_dialog

def _edit(self):
    dlg = _DeviceLabelDialog(mac, self._store, self)
    if run_dialog(dlg) == QDialog.DialogCode.Accepted:
        self._refresh()
```

`ui/dialog_utils.py::run_dialog(dlg)` calls `dlg.exec()` in a `try`/`finally` and always
`deleteLater()`s afterward, so cleanup happens regardless of how the dialog closed. Enforced by
`tests/test_dialog_leak_guard.py` (AST guard: no bare `<dlg|box|msg>.exec()` call may exist
anywhere in `ui/` outside `dialog_utils.py` itself) and `tests/test_dialog_utils.py` (behavioral:
`run_dialog()` deletes the dialog on both accept and reject).

## RULE-WIN10 (blocking): UIAutomationCore must be warmed up at startup — and `0x8001010d` is not always a malformed window

**Mechanism.** The *first* `WM_GETOBJECT` a process ever answers makes Qt's windows plugin call
`UiaReturnRawElementProvider`. On that first call — and only the first — UIAutomationCore
lazily initialises itself, and that init needs an **outgoing COM call**:

```
UiaReturnRawElementProvider -> CheckInit -> DoInit -> CUIAutomation7::FinalConstruct
  -> BlockingCoreDispatcher::CreateAndRegisterBlockingCore -> combase!CoCreateInstance
```

`WM_GETOBJECT` is *always* delivered as an input-synchronous, cross-process `SendMessage`, and
COM refuses outgoing calls from a thread dispatching one → `RPC_E_CANTCALLOUT_ININPUTSYNCCALL`
(`0x8001010d`), raised as SEH. `faulthandler` installs a **vectored (first-chance)** handler, so
it logs the exception to `netsentinel_crash.log` and returns `EXCEPTION_CONTINUE_SEARCH`; UIA
then handles the HRESULT and **the process carries on normally**. Nothing crashes — but the
chaos harness fails any run that appends a new crash-log entry (RULE-CHAOS2, correctly), so
every launch aborted its phase.

**The trap that burned three fix attempts.** The fault fires exactly once per process, whenever
the first UIA client happens to connect — and the harness connects during startup, so the Python
traceback always pointed at `_splash_msg`/`processEvents`. That is *where the stack happened to
be*, not the cause. Measured: with no UIA client the app starts perfectly clean; attach a client
15 s **after** `app.exec()` is pumping and the fault fires just the same. The splash, the nested
`processEvents()` pump, the tray icon's `Shell_NotifyIcon`, and native chrome are all innocent —
each was blamed and "fixed" in turn, and the fault survived every time. Reproduced in a bare
40-line PyQt app with none of them present.

**Correct fix:** do the one-time init yourself, from a context where the COM call-out is legal.
A **same-thread** `SendMessage` is a direct WndProc call — the thread is not inside an
input-synchronous call — so the `CoCreateInstance` succeeds:

```python
from ui.uia_warmup import warm_up_uia_provider
warm_up_uia_provider(int(_splash.winId()))   # ~3 ms, once, during startup
```

Warm on the **splash** (two accessible nodes), never the Dashboard (~60 pages of accessible
tree). Only that throwaway window ever receives the synthetic message; the main window's
provider is still built solely from real client requests.

**Corollaries.**
- Do **not** suppress `0x8001010d` in the crash log or the harness. RULE-WIN9 produces the same
  code from a genuinely malformed window — the two are distinguishable only by their native
  stack, so blanket-filtering the code blinds the crash net to a real bug class.
- Never validate an accessibility fix on "the fault stopped" alone. A warmup that registers a
  broken provider silences the fault **and** leaves the app undriveable by UIA. Always assert
  the client can still read the tree, or you will ship a worse regression than the bug.
- A Python traceback for an SEH fault names the thread's current frame, not the culprit. Get the
  native stack (`procdump -e 1 -f <code>` + `cdb -z <dump> -c ".ecxr; kb"`, RULE-DBG2) before
  believing any theory about who raised it.

Enforced by `tests/test_uia_warmup.py` (constants, provider-failure handling, idempotency, an
AST guard that `app.py` still calls the warmup, and a `monkey`-marked end-to-end that launches
the real `app.py` under a redirected `LOCALAPPDATA` and asserts the crash log stays clean).

## RULE-WIN11 (blocking): Declare `restype`/`argtypes` on every ctypes call that passes or returns a HANDLE or pointer

**Mechanism.** ctypes defaults an undeclared return value — and an undeclared
integer argument — to a **32-bit C int**. On Win64 that silently truncates any
64-bit HANDLE or pointer. The call still "succeeds" at the Python level; the API
just receives garbage and fails with a code you then misinterpret.

The canonical victim is a **pseudo-handle**. `GetCurrentProcess()` returns
`(HANDLE)-1`; truncated it becomes `0x00000000FFFFFFFF`, which is not a valid
handle, so the callee returns `ERROR_INVALID_HANDLE (6)` *before* doing any of
its real work:

```python
# WRONG — handle truncated to 32 bits; the API never inspects package identity,
# so this returns 6 forever and `ret == 122` is unreachable on every machine.
ret = ctypes.windll.kernel32.GetPackageFamilyName(
    ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(buf_len), None)

# CORRECT — a LOCAL WinDLL handle with types declared. Never assign argtypes to
# ctypes.windll.<dll>.<Func>: those function objects are cached process-globals
# and mutating them changes behaviour for every other caller.
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.GetCurrentProcess.restype  = ctypes.c_void_p
k32.GetPackageFamilyName.restype  = ctypes.c_long
k32.GetPackageFamilyName.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p]
```

**Why it shipped (v2.1.33 → v2.1.35).** This made `is_store_app()` return `False`
unconditionally, so the Store build advertised a GitHub download and
`winget upgrade` to users who cannot use either. Every test in
`tests/test_store_update_flow.py` monkeypatched `is_store_app` to return `True`
— they asserted the guard's behaviour *given* a correct answer and were
structurally incapable of seeing that the detection itself never worked.

**Corollaries.**
- Real `HWND`/`HANDLE` values are kept 32-bit-significant by Windows for WOW64
  interop, so truncation usually appears harmless — right up until a
  pseudo-handle (`-1`) or a genuine pointer (`LPARAM`, `LRESULT`, `SIZE_T`)
  makes it fatal. Declare types anyway; "it works on my machine" is the failure
  mode, not the defence.
- **A boolean wrapper around a syscall hides the difference between "answered
  no" and "never ran."** Expose the raw return code through a helper and assert
  on it directly, or a permanently-broken probe reads as a legitimate `False`.
- When a rule's whole surface is mockable, at least one test must exercise the
  **unmocked** path. A suite that mocks the only unmockable link tests nothing
  about it (see RULE-T6 — this is its unit-test analogue).

Enforced by `tests/test_store_update_flow.py::test_package_family_name_syscall_receives_an_intact_process_handle`,
which asserts the raw code is `122`/`15700` and never `6` — catching handle
truncation on any Windows machine without needing a packaged process.

## RULE-WIN12 (blocking): A startup native window-placement call must land in the narrow window AFTER showMaximized() and BEFORE _splash.close() — never before, never deferred past the reveal

**Two failure modes bound this window from opposite sides — a fix for one can walk
straight into the other (this happened in the same debugging session: the first
attempt moved the call before `showMaximized()` to fix failure mode 2, and that
caused failure mode 1).**

**Failure mode 1 — calling it before `window.showMaximized()` (or anything that
touches `window.winId()` before Qt's own show() call has run).** Forcing the
native HWND to exist ahead of Qt's own show() call makes Qt re-push its stale
creation-time geometry once it finally does show the window, and **the window
collapses to its minimum size** (documented next to `reapply_geometry_after_chrome()`
in `ui/app_settings.py`, which hit the identical mechanism installing native chrome
too early). The window still *looks* fine to a casual glance because whatever was
last painted stays on screen — but its real on-screen bounds no longer match what
Qt/pywinauto/UIA believe they are. Coordinate-based automation (a chaos/monkey
harness's `Ctrl+K` + type + click sequence) silently lands on nothing from that
point on: no exception, no crash, just every subsequent navigation attempt quietly
failing while the same page stays visible — which reads as "the app is stuck on
one page and never advances," potentially for the rest of a multi-hour run.

**Failure mode 2 — deferring it past `_splash.close()`'s reveal** (e.g.
`QTimer.singleShot(0, ...)` fired after the window is already shown). The startup
sequence deliberately leaves the maximized window's backbuffer unpainted until
`_splash.close()` fires, for an atomic splash→app transition. A native call like
`SetWindowPlacement` is heavier than a plain move/resize — it can force Windows to
re-run frame/NC calculation even when the requested state (`showCmd`) doesn't
actually change. Firing it one event-loop tick after the reveal races Qt's first
paint: on an idle system the gap is sub-frame and invisible, but under CPU
contention (chaos/monkey-test synthetic input, screenshot capture, focus-steal
handling) the gap widens enough for DWM to composite a frame before Qt has painted
anything, exposing whatever the redirection surface defaults to — a solid white or
black flash depending on the rendering backend's clear color.

**Why both are easy to miss:** neither raises an exception or trips an SEH fault
code, so both are invisible to `netsentinel_crash.log` / `netsentinel_exceptions.log`
(unlike RULE-WIN9/RULE-WIN10's faults) and to every chaos-harness health check. Both
only reproduce on a 2nd+ app launch — `window/maximized` only saves `True` after a
prior maximized close, so a fresh install never takes the affected path — and both
need either real CPU load (failure mode 2) or a live automated harness reading window
bounds (failure mode 1) to surface, so a quiet manual dev-machine relaunch may show
neither. The only reliable way to catch either is a live chaos/monkey run watched
end-to-end, or Phase 7 (ghost-window/FOUC diagnosis) of `/debug`.

```python
# WRONG (failure mode 1) — forces the HWND to exist before Qt's own show() call;
# window collapses to minimum size, desyncing all coordinate-based automation
ctypes.windll.user32.SetWindowPlacement(hwnd, wp)   # window.winId() called too early
window.showMaximized()

# WRONG (failure mode 2) — deferred past the reveal; races Qt's first paint under load
window.showMaximized()
...
_splash.close()
QTimer.singleShot(0, lambda: ctypes.windll.user32.SetWindowPlacement(hwnd, wp))

# CORRECT — after showMaximized() creates the HWND as a normal side effect,
# still well before _splash.close()'s later reveal
window.showMaximized()
ctypes.windll.user32.SetWindowPlacement(hwnd, wp)
```

Applies to any `ctypes.windll.user32` call that touches window placement, size, or
Z-order (`SetWindowPlacement`, `SetWindowPos`, `MoveWindow`) made near a
startup/reveal sequence.

Enforced by `tests/test_app_settings.py` (source-order guard: the fix call must
come AFTER `showMaximized()`; asserts `app.py` no longer defers it past
`_splash.close()`).

## RULE-WIN14 (blocking): A native `ShowWindow(SW_RESTORE)` that bypasses Qt's `showNormal()` leaves the QWidget's `isVisible()` stuck False — re-sync in `changeEvent()` or the window comes back blank with no accessibility tree

**Mechanism.** Minimizing a top-level Qt window makes Qt drop the QWidget's visible
flag. Restoring it through Qt (`showNormal()`, taskbar-driven `WM_SYSCOMMAND`) re-sets that
flag. But restoring it with a raw `ctypes` `ShowWindow(hwnd, SW_RESTORE)` — bypassing Qt's own
API — brings the *Win32* window back (visible, `IsWindowVisible==1`, `QWindow.isExposed()==True`)
while **the QWidget's `isVisible()` stays False**. Qt gates *both* client-area painting *and*
the QAccessible tree on QWidget visibility, so a "hidden" widget yields a **blank, unpainted
client rect** (whatever the backend last cleared it to — white or black) and an **empty UIA
tree** (the real control tree collapses to only Windows' own native-frame scaffolding). It will
not recover on `InvalidateRect`+`UpdateWindow` or even a real `SetWindowPos` resize — Qt refuses
to paint a widget it believes is hidden; the problem is the visibility flag, not a missed paint
message, and the thread is not hung (`IsHungAppWindow==0`).

This shipped the "app went 100% black mid-run" chaos report (2026-07-23): the monkey harness's
`win+down` minimized a non-maximized window, then its own focus-reclaim called native
`ShowWindow(SW_RESTORE)`. The QWebEngineView `WinIdChange` path is unrelated here — the HWND
never changes (confirmed live), so nothing re-syncs visibility. Some OS window-management flows
(Win+D, task-view, session reconnect) can drive the same native restore.

```python
# CORRECT — in AppHeaderMixin.changeEvent(), on the minimized -> not-minimized edge
if was_minimized and not is_minimized_now and not self.isVisible():
    self.show()   # re-sync Qt's visibility to the already-restored Win32 window
```

The `not self.isVisible()` guard keeps it off every normal (Qt-driven) restore, where the flag
is already True. Validate any change to this against the live repro
(`docs/spikes/minimize-restore-black-window-repro.py`) on **both** axes — client brightness AND
UIA descendant count — never "the symptom stopped" alone (RULE-WIN10). Enforced by
`tests/test_window_chrome.py::test_changeevent_reshows_window_when_native_restore_leaves_it_hidden`.

## RULE-WIN15 (blocking): Every page that starts a background worker/timer on `showEvent()` must stop it in `hideEvent()` — a `QStackedWidget` page switch does not free anything on its own

**Mechanism.** `QStackedWidget.setCurrentWidget()` delivers a real `hideEvent()` to the outgoing
page, but Qt does nothing else automatically — any `QThread`/`QTimer` the page started on
`showEvent()` (or defaulted on) keeps running exactly as before, because it is parented to the
long-lived page widget, not to "being the visible stack member." `history_page.py`,
`speed_test_page.py`, `geo_map_page.py`, `overview_tile.py`, and `page_header.py` all implement
`hideEvent()` for exactly this reason — it is an established codebase convention, not an
optional nicety.

`ui/pages/network_map_page.py` violated it: `showEvent()` defaults "Traffic Overlay" to CHECKED
the first time the page is ever shown, starting a `BandwidthOverlayWorker` (a Scapy
`AsyncSniffer` QThread) that emits a snapshot every 5s **forever** — no `hideEvent()` existed to
stop it. Confirmed live (`docs/spikes/network-map-bandwidth-worker-leak-repro.py`, RULE-DBG3):
the worker was still `isRunning()==True` after the page was hidden. Every snapshot pushes a
`runJavaScript()` update into the embedded `QWebEngineView`, and — separately confirmed in the
same repro — that call is not free: 2,400 simulated background pushes while the page was hidden
grew the WebEngine renderer's own process by +107.72 MB with no plateau (~46 KB/push,
unbounded across the whole run, unlike a one-time cache warm-up). So a single visit to Network
Map left a packet sniffer running and a Chromium process growing for the rest of the app
session, regardless of what page the user was actually looking at.

```python
# WRONG — network_map_page.py had no hideEvent() at all; _bw_worker survives every navigation away
def showEvent(self, event) -> None:
    ...
    if not self._traffic_overlay_defaulted:
        self._traffic_overlay_defaulted = True
        self._btn_traffic.setChecked(True)   # starts _bw_worker, nothing ever stops it

# CORRECT — mirrors speed_test_page.py's existing hideEvent() convention
def hideEvent(self, event) -> None:
    if self._bw_worker is not None and self._bw_worker.isRunning():
        self._bw_worker.stop()
        self._bw_worker.wait(300)
    super().hideEvent(event)
```

Enforced by `tests/test_network_map_page.py::test_hide_stops_bandwidth_worker`.

**`hideEvent()` alone does not cover a page that is never shown** — a widget constructed but
never made visible receives no `hideEvent`, so a timer started in `__init__` runs forever. See
RULE-WIN18, which is the same rule at the other end of the widget's lifecycle.

## RULE-WIN16 (blocking): A single-instance guard must use an atomic OS primitive as the gate — a client-probe-then-become-server dance has a TOCTOU race

**Mechanism.** The original guard (`app.py`, shipped v2.1.13) worked by having each launch probe
a `QLocalSocket` for a running `QLocalServer`; if nothing answered within 500ms, it assumed no
instance was running and tried to become the server itself:

```python
# WRONG — the gap between "nobody answered the probe" and "I bound the server"
# is not atomic across processes
_probe.connectToServer(_INSTANCE_KEY)
if _probe.waitForConnected(500):
    sys.exit(0)                                # someone answered — bail out
_instance_server = QLocalServer()
if not _instance_server.listen(_INSTANCE_KEY):
    _instance_server = None                     # "run without instance guard rather than crashing"
```

Two processes launched close together can both pass the "nobody answered" probe before either
calls `.listen()`. Whichever process loses the ensuing `.listen()` race hit the fallback
comment's stated intent literally — it kept running as a **fully independent second instance**,
with no retry and no exit. Live-reported: a user could open five separate NetSentinel windows by
clicking the Start-menu tile five times (MS Store / MSIX build) — cold-start latency on a
packaged build is exactly the condition that invites repeated impatient clicks within the race
window, but the race itself is timing-dependent, not packaging-specific, and reproduces from
source with two `python app.py` launches issued back-to-back.

**Fix.** A named OS mutex (`CreateMutexW`) is atomic — the kernel resolves "who got here first"
with no client/server handshake required, so there is no TOCTOU gap to lose. Make the mutex the
sole, authoritative gate, checked **before** any GUI subsystem is touched (before `QApplication`
is even constructed) so a losing process pays almost no startup cost:

```python
# CORRECT — modules/single_instance.py; RULE-WIN11 explicit restype/argtypes,
# Global\ namespace so the check isn't sensitive to any per-session/per-package
# object-namespace redirection a packaged build might be subject to
is_first_instance, handle = acquire_instance_mutex("NetSentinel_SingleInstance_v1")
if not is_first_instance:
    # signal the running instance best-effort (QLocalSocket), then exit —
    # unconditionally, regardless of whether the signal was delivered
    sys.exit(0)
```

`QLocalServer`/`QLocalSocket` are still used, but demoted to a pure courtesy signal ("bring the
running window to the front") sent *after* the mutex has already decided the outcome — never
again the thing deciding whether a duplicate is allowed to run. The mutex handle is never closed;
Windows releases it automatically on process exit, including a crash, which is the desired
self-healing behaviour for a prior instance that died without cleaning up.

**Corollary — a graceful-degradation fallback can silently become the vulnerability.** "If
`listen()` fails, run without the guard rather than crashing" reads like defensive coding, but
when `.listen()` failure is the *expected* outcome of losing a legitimate race (not a rare
permissions edge case), the fallback path becomes the normal path for the loser. Prefer an
atomic primitive that cannot "fail" from a race in the first place over a fallback that quietly
accepts the failure mode you were trying to prevent.

Enforced by `tests/test_single_instance.py` (real, unmocked `CreateMutexW` double-acquire
round-trip) and `tests/test_single_instance_race.py::
test_app_exits_promptly_when_instance_mutex_already_held` (RED before the fix — the old code let
`app.py` boot fully even with the mutex pre-held; GREEN after).

## RULE-WIN17 (blocking): A reusable animated widget must own its own hideEvent/showEvent pair — embedding it in a second page does not double up review of the first page's lifecycle handling

**Mechanism.** `ui/widgets/protocol_canvas.py`'s `ProtocolCanvas` starts a `QTimer` at 30fps
the first time `play()` or `enter_live()` is called, and — unlike every other page-level
worker/timer covered by RULE-WIN15 — had no `hideEvent()` at all. It is embedded in two
places: directly on the Protocol Visualizer page (`ui/pages/protocol_viz_page.py`) and, one
level deeper, inside `LabCanvasCard` (`ui/widgets/lab_canvas_card.py`), which Lab Mode
(`ui/pages/lab_mode_page.py`) embeds in turn — and also explicitly `setVisible(False)`'s that
card mid-session, between lab steps that don't have a scene. Neither page had a `hideEvent()`
of its own either, so a `QStackedWidget` page switch away from either page left the canvas
ticking at 30fps forever, running its full bezier/gradient/antialiasing paint path on a widget
nobody could see. A live check (real `QStackedWidget.setCurrentWidget()` switch, not a
synthetic `.hide()` call, in `tests/test_protocol_canvas.py::
test_hide_show_propagates_through_nested_stacked_widget`) confirmed Qt *does* propagate a real
`hideEvent()`/`showEvent()` down through nested child widgets when an ancestor is hidden — so
the fix belongs on the shared widget class itself, not duplicated onto every page that happens
to embed it.

This is the mechanism the wild-soak RSS bisect (`docs/spikes/wild-soak-rss-leak-investigation.md`)
localized to v2.1.32-v2.1.36 (`ProtocolCanvas` landed in v2.1.34; its second embedding via
`LabCanvasCard` landed in v2.1.36, the first run confirmed leaking) after five earlier rounds
of tracemalloc/UMDH/VMMap diagnostics found nothing — because the leak is native paint/timer
overhead, invisible to Python-level allocation tracing, exactly like the already-fixed Network
Map and Live Bandwidth cases in RULE-WIN15.

```python
# WRONG — no hideEvent anywhere in the class; _timer ticks forever once started
class ProtocolCanvas(QWidget):
    def __init__(self, parent=None):
        ...
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
    # (no hideEvent -- timer survives every navigation away)

# CORRECT — the widget stops/resumes its own timer; no page-level code needed.
# Resume is gated on the widget's OWN existing intent flags (_playing /
# _live_mode), not a separate "was it ticking" snapshot -- pause()/exit_live()
# already use those flags to mean "stopped on purpose", so a show() right
# after a deliberate pause can't accidentally resurrect playback, and a
# set_scene() call made while still hidden self-corrects on the next show().
def hideEvent(self, event) -> None:
    self._timer.stop()
    super().hideEvent(event)

def showEvent(self, event) -> None:
    super().showEvent(event)
    if (self._playing or self._live_mode) and not self._timer.isActive():
        self._timer.start()
```

Fixing the shared widget once covers both embedding sites — and any future one — without
requiring every page author to remember RULE-WIN15's page-level pattern for a widget they
didn't write.

Enforced by `tests/test_protocol_canvas.py` (timer stop/resume on hide/show, both step and
live mode, plus the nested-`QStackedWidget` propagation case).

## RULE-WIN18 (blocking): Never start a repeating `QTimer` from a page's `__init__` — every lazy page is constructed at startup whether or not the user ever opens it, and a never-shown widget receives no `hideEvent`

**Mechanism.** `ui/nav/lazy_page.py`'s background chunk-builder (`_lazy_build_tick`, 2 pages per
150 ms) materialises **every** registered page a few seconds after startup, regardless of
navigation. A `QTimer` started in a page constructor therefore begins ticking for the entire app
session on a page nobody has looked at — and, critically, **`hideEvent()` cannot save you**: Qt
delivers a `hideEvent` only to a widget that was previously *shown*, so a page that is
constructed and never made visible never gets one. RULE-WIN15 closes the "user navigated away"
case; this rule closes the "user never went there at all" case, which under lazy construction is
the *common* case.

The cost is native and therefore invisible to the usual diagnostics. Both offenders found live
rebuilt a `QTableWidget` every tick, and `QTableWidgetItem` is a C++ object — so `tracemalloc`
saw only the small Python wrapper (~512 KB/interval) while the actual mass was unattributable
C++ allocation. Measured on a real Dashboard idling on Home with a real `MetricStore`:
main-process RSS **+556 MB/hr before, −19.6 MB/hr (dead flat) after**. This is the true root
cause of the long-running wild-soak RSS growth that five prior rounds of
tracemalloc/UMDH/VMMap diagnostics failed to find — full narrative in
`docs/spikes/idle-rss-leak-lazy-page-timers.md`.

```python
# WRONG — ticks forever on a page the user may never open
self._timer = QTimer(self)
self._timer.setInterval(60_000)
self._timer.timeout.connect(self._reload)
self._timer.start()                      # <-- in __init__

# WRONG, and harder to spot — the start is INDIRECT, through a Qt signal.
# setChecked(True) fires `toggled` -> _on_auto_toggled -> _auto_timer.start().
self._chk_auto.toggled.connect(self._on_auto_toggled)
self._chk_auto.setChecked(True)

# CORRECT — construct the timer, but let visibility drive it
self._timer = QTimer(self)
self._timer.setInterval(60_000)
self._timer.timeout.connect(self._reload)

def showEvent(self, event) -> None:
    super().showEvent(event)
    if not self._timer.isActive():
        self._timer.start()

def hideEvent(self, event) -> None:
    self._timer.stop()
    super().hideEvent(event)

# CORRECT — keep a checkbox's visible default without starting the timer
self._chk_auto.blockSignals(True)
self._chk_auto.setChecked(True)
self._chk_auto.blockSignals(False)
```

Resume gated on the widget's own intent flag (`isChecked()`), never a separate "was it ticking"
snapshot — same reasoning as RULE-WIN17.

**Corollary — a soak harness that samples on an event cannot attribute cost to that event.**
`tools/page_isolation_soak.py` samples RSS after each navigation, so wall-clock growth from
these always-on timers was misread as a per-page navigation cost, producing a coherent and
entirely wrong "Network Map is the driver at ~2×" conclusion that survived four attempted fixes.
Any per-event attribution needs a **do-nothing control phase of equal duration**; without one,
"this event costs memory" and "memory grows with time and this event is how often I look" are
indistinguishable. Also **split main-process from child-process RSS** before concluding anything:
`QtWebEngineProcess` oscillates ~97→123 MB in a bounded sawtooth (Chromium GC), which adds ±25 MB
of noise to the combined RULE-DBG4 number and masked a flat main process with small periodic steps.

Enforced by `tests/test_page_timer_lifecycle.py` (constructed-but-never-shown page must have zero
active timers; timer must start on a real `QStackedWidget` show and stop on hide). Runtime rather
than AST, deliberately — no realistic static check follows the signal-driven start above.

**The runtime check needs a page instance, so its factory list is only as good as whoever
maintained it.** That list was hand-curated for its first year and four pages
(`cert_page`, `uptime_page`, `service_page`, `maintenance_page`) sat in the tree starting
repeating timers straight from `__init__` with nothing to catch them — the rule was enforced
only on pages someone had remembered to add. `test_every_page_with_a_repeating_timer_is_covered`
closes that loop statically: it flags any `ui/pages/*.py` that connects to a `QTimer.timeout`
without `setSingleShot(True)` and has no factory, against a shrink-only baseline. The AST pass
cannot verify lifecycle *correctness* (that is still the runtime test's job) — it verifies
*coverage*, which is the half that silently rots.

**Corollary — a shared widget can carry this defect into pages that look clean.**
`ui/widgets/skeleton.py` started a 650 ms pulse `QTimer` inside `insert_skeleton_rows()`, stopped
only by `clear_skeleton_rows()` on the caller's refresh path. `ServicePage.__init__` inserts
skeleton rows and then calls `_refresh()`, which returns early on `not self.isVisible()` — so on
a never-opened page the rows were never cleared and the pulse ran all session, allocating a
`QBrush` + `QColor` per skeleton cell per tick. The page's own timers were irrelevant; the leak
came in through a helper. Fixed in the widget (a `_PulseController` event filter that pulses only
while the table is visible), which covers all four call sites at once — the RULE-WIN17 precedent.

## RULE-WIN19 (blocking): A last-resort error handler must name its encoding and catch `Exception` — `UnicodeEncodeError` is a `ValueError`, so an `OSError`-only guard lets it escape

**Mechanism.** `open()` with no `encoding=` uses `locale.getpreferredencoding(False)` — the
Windows **ANSI** codepage (cp1252 on hi-IN, sv-SE, es-BO and en-AU alike). A formatted traceback
carries the *source line of every frame*, exception `str()` values, and file paths, so it
routinely holds characters cp1252 cannot represent: this repo's own `→`/`✅`/`ℹ` string literals,
and `%LOCALAPPDATA%` paths containing a non-Latin Windows username.

`app.py::_fatal()` guarded that write with `except OSError`. `UnicodeEncodeError` derives from
`ValueError`, so it escaped, `sys.exit(1)` on the next line never ran, and control returned to Qt
in an undefined state with **no crash report written at all** — the forensic trail vanished on
exactly the machines that could not be reached to debug them.

```python
# WRONG — inherits the ANSI codepage; UnicodeEncodeError is not an OSError
with open(log_path, "w") as f:
    f.write(message)
except OSError:

# CORRECT — a handler of last resort must never raise, for any reason
with open(log_path, "w", encoding="utf-8", errors="replace") as f:
    f.write(message)
except Exception:
```

Enforced by `tests/test_crash_handler_encoding.py`.

## RULE-WIN20 (blocking): Never construct a QWidget from `sys.excepthook` — PyQt routes worker-thread exceptions through it, and building a dialog there is undefined behaviour

**Mechanism.** PyQt6 routes an exception escaping `QThread.run()` through `sys.excepthook`. When
the app installs a custom hook, PyQt does *not* take its default `qFatal` path — the hook runs
**on the worker thread**. `app.py::_fatal()` then constructed and `exec()`-ed a `QMessageBox`
there. Qt requires all `QWidget` construction on the GUI thread; PyQt6 wheels are release builds,
so the `Q_ASSERT_X` that would catch this is compiled out and the behaviour is simply undefined.
Observed outcomes: a native access violation, a deadlocked nested event loop, or a Windows
Not-Responding hang.

The result is inverted responsibility — the crash *handler* is what turns a containable worker
error into a hard kill. Off the GUI thread, log and return instead; the app stays alive and
`netsentinel_exceptions.log` still has the full traceback.

```python
# CORRECT — decide by thread affinity before touching any widget
from PyQt6.QtCore import QThread
inst = QApplication.instance()
on_gui_thread = inst is None or QThread.currentThread() == inst.thread()
```

Corollary: this rule is why every `QThread.run()` body needs its own `except Exception` (the
`BaseWorker` pattern). A `finally` with no `except` does **not** count — the exception still
escapes. Enforced by `tests/test_crash_handler_encoding.py`.

## RULE-WIN21 (blocking): `subprocess(text=True)` decodes with the ANSI codepage while console tools emit the OEM codepage — always name `encoding=`

**Mechanism.** `text=True` decodes using `locale.getpreferredencoding(False)` (the **ANSI**
codepage) with `errors='strict'`. But `netsh`, `ipconfig`, `arp`, `ping`, `net` and friends write
in the **OEM console** codepage. The two differ on every Windows install — cp1252/cp437 on en-US
and hi-IN, cp1252/cp850 on sv-SE and es-BO. cp1252 leaves `0x81 0x8D 0x8F 0x90 0x9D` *undefined*
while cp437/cp850 use them as real characters, so a strict decode raises `UnicodeDecodeError` the
moment output carries an accented adapter name, SSID, or share name.

Zero of ~85 call sites in this repo passed `encoding=` or `errors=`. The failure is
locale-*probabilistic*, not locale-specific: it fires wherever the environment supplies non-ASCII
text, which is why it reads as a regional crash cluster.

```python
# CORRECT — "oem" resolves to the live GetOEMCP(), so it is right on 437/850/65001
subprocess.run(cmd, text=True, encoding="oem", errors="replace")
```

`modules/console_codec.py::apply_console_decoding()` injects this centrally for frozen builds
(via `SilentPopen`, which `app.py` installs at startup with `console_codec.install()`). Two constraints it
encodes, both load-bearing: inject **only** when the caller already asked for text mode (adding
`encoding` to a bytes-mode call silently flips it to text and breaks callers that read only
`returncode`), and **never** override a caller's own choice — Ookla (`--format=jsonl`) and winget
emit UTF-8, not OEM. Enforced by `tests/test_subprocess_decoding.py`.

## RULE-WIN22 (blocking): A loop increment read from QSettings must be clamped positive before it is used — on the GUI thread an unclamped one is a hang, not a slow function

**Mechanism.** `while nxt <= now: nxt += timedelta(hours=hours)` cannot terminate when `hours <= 0`,
because the increment never carries the candidate past `now`. On the GUI thread that is an
unrecoverable "Not Responding" hang. QSettings round-trips through untyped INI text on Windows, so
`int(qs.value(...))` can also receive `""`, `None`, or garbage from an unrelated writer and raise
`ValueError` inside a `QTimer` slot.

A second defect travelled with it: the *writer* (`settings_cards`) advanced once with `if` while
the *consumer* (`dashboard`) looped with `while`, so a schedule several intervals in the past was
saved still in the past and fired on the next 60 s tick. Two copies of one computation that
disagree is the defect — collapse them onto a single tested helper
(`modules/scheduler.py::next_scheduled_run`) rather than fixing one copy.

Enforced by `tests/test_scheduled_scan_next_run.py`.

## RULE-WIN23 (blocking): Parse Windows console output by untranslated STRUCTURE, never by English labels — and a default that means "bad" must not be reachable by a parse miss

**Mechanism.** Windows translates the *labels* in `ping`, `ipconfig`, `netsh` and `net` output but
not their structure. `%`, `=`, `<`, `TTL=`, `SSID N :`, the dashed table separator and
column alignment are identical on every locale; `Default Gateway`, `Signal`, `Channel`,
`Authentication`, `Rule Name:`, `Disk|Print|Other`, `Lease Expires` and `time=` are not.

**`ms` is NOT in the untranslated set — this rule used to claim it was.** Cyrillic locales
translate the *unit*: ru/uk/bg `ping` emits `время=44мс`, and `tracert` emits `<1 мс`. Four
parsers hard-required the ASCII literal, so `reply_rtts()` returned `[]` — reaching the user as
`icmp_ping() == -1.0`, "unreachable", for every host that answered — and all three tracert
parsers produced no hops at all. Use `modules/utils_net.RTT_UNIT`, the one shared definition.

Every one of these misses was swallowed by an `except Exception` fallback, so the features
**failed silently and produced no telemetry** — which is why they survived undetected for the
life of the product on every non-English install.

The sharpest form is a parse miss that lands on a pessimistic default. `IcmpProbeResult` defaults
to `loss_pct=100.0`, and the reset guard was `elif result.avg_ms >= 0`; when the English-only
summary regex missed, `avg_ms` stayed `-1.0`, the guard never fired, and **every reachable host on
a Swedish or Spanish machine was reported as 100% packet loss with no error message** —
indistinguishable from a total outage.

```python
# WRONG — the label is translated; the miss then reads as "totally broken"
m = re.search(r"Minimum\s*=\s*(\d+)ms.*Average\s*=\s*(\d+)ms", output)
loss = re.search(r"(\d+)%\s+loss", output)

# CORRECT — "TTL=", "=" / "<" and "(N%" are untranslated; the UNIT is enumerated
rtts = reply_rtts(output)            # modules/utils_net.py, shared
loss = re.search(r"\((\d+(?:\.\d+)?)\s*%", output)
```

Prefer a typed, locale-free source over text whenever one exists — this is RULE-WIN1's reasoning
applied to correctness rather than crash-safety. Gateway and DHCP lease data both have one:
`winreg` (`DhcpServer`; `LeaseTerminatesTime` is a REG_DWORD **epoch**, so there is no date format
to get wrong — and localized month names defeat `strptime` in *any* format string, so text parsing
could never have worked there). Firewall rule existence has one too: netsh's **return code**.

**Corollary — check the English case still passes.** A structural matcher is easy to make so loose
it matches the header row or a trailing status sentence. `net view`'s status line is single-spaced
prose while its rows are column-aligned, so splitting on runs of 2+ spaces separates them without
matching any English word.

**Corollary — when the translated token is a *value* and not a label, enumerate it; do not
generalise its shape.** The instinct on finding `мс` is to match "a short letter run after the
number". Measured against real output, that reads `bytes=32 time<1ms TTL=64` — plain en-US, the
shape every LAN ping produces — as **32**, because `time` is followed by `<` rather than `=`. A
generalisation that breaks the case you already had a sample for is not a widening. `RTT_UNIT`
is `(?:ms|мс)`: add a spelling when a real sample turns one up.

**Corollary — an ambiguous separator must fail visibly, not resolve to a plausible wrong number.**
`1,234` is a decimal in de/fr/ru and a thousands grouping in en-US. Reading a grouped `1,234ms`
as 1.234 would report a badly-latent link as excellent — strictly worse than the miss it
replaced, because -1.0 is visibly wrong and 1.234 is not. The comma is accepted only with a 1-2
digit fraction, which no grouping produces; the ambiguous form falls through to no match.

**Corollary — a matcher's field ORDER is as locale-independent as its tokens, and just as easy to
get wrong.** `service_diagnostics_probes._parse_traceroute` carried its Windows field order
(`rtt … ms … ip`) into the POSIX branch, where real `traceroute` prints `ip` first — so the
optional RTT group never matched and index arithmetic over `m.lastindex` handed back `None` as
the address, on a stock Linux box in the C locale. Name the groups; index arithmetic across two
patterns with different shapes is a coin flip on which one matched.

Enforced by `tests/test_locale_independent_parsing.py` (sv-SE / es-BO / ru-RU / zh-CN / en-US
fixtures for ping, tracert, netsh wlan, net view, and the IPv6 interface header — the tracert
and POSIX-traceroute fixtures are verbatim captured output, not hand-written).

## RULE-WIN24 (blocking): A replacement for `sys.stderr`/`sys.stdout` must name `encoding=` and `errors=` — it is process-lifetime, and the ANSI codepage cannot represent the characters that appear in its own paths

**Mechanism.** In a frozen *windowed* build `sys.stderr` and `sys.stdout` are `None`, so `app.py`
opens a real file and binds it for the life of the process. `open()` with no `encoding=` uses
`locale.getpreferredencoding(False)` — the Windows **ANSI** codepage — with `errors='strict'`.
Every `traceback.print_exc()`, every `_qt_message_handler` write, and every stray library `print()`
then routes through that one strict stream.

This is RULE-WIN19's defect one step **earlier in the same chain**, and it is worse in two ways.
RULE-WIN19 covered a single write inside `_fatal()`; this is *every* write for the whole session.
And where RULE-WIN19's failure is probabilistic, this one can be **deterministic**: `hi-IN` Windows
uses **cp1252** as its ANSI codepage, which cannot represent Devanagari at all. On a machine whose
user account name is in Devanagari, `%LOCALAPPDATA%` expands to a path containing unrepresentable
characters — and that path appears in almost every traceback the app would ever write. So the
error-reporting stream raises `UnicodeEncodeError` on precisely the input it exists to record, and
the diagnostic vanishes on exactly the machines that cannot be reached to debug them.

```python
# WRONG — inherits the ANSI codepage under errors='strict', for the whole process
sys.stderr = open(str(get_app_data_dir() / "netsentinel_stderr.log"), "a")

# CORRECT — a stream of last resort must never raise, whatever it is handed
sys.stderr = open(str(get_app_data_dir() / "netsentinel_stderr.log"), "a",
                  encoding="utf-8", errors="replace")
```

`errors="replace"` is load-bearing, not belt-and-braces: `encoding="utf-8"` alone still raises on
an unpaired surrogate, which is exactly what a Windows path read through `os.fsdecode` can contain.

Does **not** apply to a handle passed to `faulthandler.enable(file=...)` — that writes bytes to the
raw fd and never touches the text codec. Enforced by `tests/test_crash_handler_encoding.py`.

## RULE-WIN25 (blocking): A long-lived UDP receive loop must treat `ConnectionResetError` as a per-iteration event — an `except` outside the `while` turns one stray ICMP into a permanent silent outage

**Mechanism.** On Windows a UDP `recvfrom()` raises `ConnectionResetError` (WSAECONNRESET) when a
*previously sent* datagram drew an ICMP port-unreachable back. It is not a socket-level failure and
the socket remains perfectly usable — it is routine traffic noise, and it is far more common on
networks with aggressive ISP CPE than on a quiet developer LAN.

Two shapes turn that routine event into a dead listener, and both were live in this codebase:

1. **A narrow `except socket.timeout` in the receive helper.** The reset is not a timeout, so it
   propagates to the caller.
2. **A `try` wrapped around the `while` instead of inside it.** `workers/syslog_worker.py` and
   `workers/snmp_trap_worker.py` both had `try: while self._running: receive_one() … except
   Exception: … finally: receiver.close()`. One reset exits the loop, `finally` closes the socket,
   the thread ends — and nothing restarts it. The page simply stops updating, with no error, for
   the rest of the session.

The same reasoning covers a daemon thread that ends its loop on the exception:
`except OSError: break` is a violation, because `ConnectionResetError` **is** an `OSError`.

```python
# WRONG — a reset is not a timeout, so it escapes and kills the caller's loop
try:
    data, addr = self._sock.recvfrom(MAX_PACKET)
except socket.timeout:
    return None

# WRONG — ConnectionResetError is an OSError; the daemon thread exits silently
except OSError:
    break

# CORRECT — the reset is noise about a PRIOR datagram; the socket is still usable
except (socket.timeout, ConnectionResetError):
    return None
```

Keep a genuine `except OSError: break` as the socket-closed exit where `stop()` relies on it to
unblock the thread — the fix is to handle the reset *before* that branch, not to remove it.

**Corollary — put the `try` inside the loop.** A per-cycle `while: try: … except Exception:` (the
pattern `workers/health_worker.py` and `workers/service_worker.py` already use correctly) survives
any unexpected exception type, not just the one you predicted. A loop-level handler is a
single-point-of-failure for the whole listener.

Enforced by `tests/test_receiver_reset_resilience.py`.

## RULE-WIN26 (blocking): Every entry point must install the console codec AND harden its own stdio — a fix defined at one entry point's module scope protects only that binary

**Mechanism, two directions of one defect.**

*Input.* `subprocess(text=True)` decodes with the **ANSI** codepage under
`errors='strict'` while console tools emit the **OEM** codepage (RULE-WIN21).
*Output.* A console app's own `sys.stdout`/`sys.stderr` encode with the console
codepage, also under `errors='strict'`, and cp1252 cannot represent `U+2192` — a
character this repo's own `cli.py` `--help` text contains.

**Why this needs its own rule: placement, not logic.** The input fix was correct and
tested, and lived at `app.py` module scope — so only `NetSentinel.exe` ever ran it.
`NetSentinelCLI.spec` and `NetSentinelSvc.spec` have `cli.py` / `svc.py` as their entry
points and neither imports `app`, while both reach `netsh` / `tracert` / `icmp_ping`
through `modules.*` with `text=True`. Two shipped binaries carried the exact defect
RULE-WIN21 exists to prevent, one of them running **unattended as a Windows service**,
where an unhandled `UnicodeDecodeError` has no user present to see it — the service
simply stops logging.

The output half was found the same way and reproduces on **stock en-US Windows**, not
only a localized one: `python cli.py --help | tail` raised `UnicodeEncodeError` before
the fix. Every non-ASCII hostname, SSID or vendor name the CLI prints is the same crash
waiting for a different machine.

```python
# CORRECT — at module scope in app.py, cli.py and svc.py alike
from modules.console_codec import harden_stdio as _harden_stdio
from modules.console_codec import install as _install_console_codec

_install_console_codec()
_harden_stdio()
```

`harden_stdio()` replaces only the **error handler**, never the encoding: forcing UTF-8
onto a genuinely cp1252 console trades a crash for mojibake in the terminal, whereas
replacing just the unrepresentable characters keeps every other byte correct.

**Corollary — a shared fix belongs in `modules/`, not in whichever entry point needed it
first.** `install()` is idempotent precisely because all three call it; a wrapper whose
base class is itself a wrapper applies the console-hiding and the codec twice per spawn.

**The same rule covers the crash net**, which had the identical shape: `faulthandler`,
`sys.excepthook` and `threading.excepthook` were all installed inside `app.py::main()`,
so `cli.py` and `svc.py` recorded *nothing* — no traceback, no native fault, no record
at all. It now lives in `modules/crash_net.py` and every entry point calls
`crash_net.install()`. Two constraints there are load-bearing:

- `modules/` cannot import PyQt (ARCH RULE 1), so the user-facing dialog is a
  caller-supplied `on_unhandled` callback, invoked **after** the record is written and
  wrapped in its own `except` — a notifier that raises must not destroy the evidence.
- `threading.excepthook` must ignore `SystemExit`: that is how a thread is asked to
  stop, and logging it buries real tracebacks in routine shutdown noise.

Enforced by `tests/test_subprocess_decoding.py` (AST guard: every entry point in
`_ENTRY_POINTS` calls both functions at module scope), `tests/test_console_codec.py`
(behavioural, including a child process whose stdout is a real redirected cp1252 pipe),
and `tests/test_crash_net.py` (behavioural + its own per-entry-point wiring guard).

## RULE-WIN27 (blocking): A plain `threading.Thread` in `ui/` may touch Qt only by emitting a signal — and a callback handed to a `modules/` function runs on the thread that calls it

**Mechanism.** Qt widgets are GUI-thread-only. PyQt6 wheels are release builds, so the
`Q_ASSERT_X` that would catch a cross-thread widget write is compiled out: a `setText()` or
`insertRow()` from a background thread usually works, and occasionally corrupts the heap and
surfaces as an access violation far from the site — the RULE-WIN20 class, reached by ordinary
code instead of a crash handler.

The shape that hides it is a **callback parameter**. `modules/` functions take plain callables
(`progress_cb`, `on_error`) and call them on whatever thread called *them*. A lambda that writes a
label looks GUI-side at the call site, but once the module function runs inside a
`threading.Thread` target, so does the lambda. IoT Behaviour shipped exactly this: `learn()`'s
`progress_cb`, `IoTMonitor(on_error=...)` and the baseline table fill all ran on a
`threading.Thread` — in the same function whose drain-timer comment names the crash, because
only the *alert* path had been routed through a queue.

Two lifecycle defects travel with it, because the thread also ends up *owning* state:
- **A failure reads as still running** (RULE-SURF1): an exception escapes the thread to
  `threading.excepthook`, and the page keeps its "Learning…" text forever.
- **Stop cannot reach what the thread has not yet built.** An object the thread assigns to
  `self._x` after a long call is invisible to a Stop pressed during that call, and a second
  Start overwrites the handle of a first that is still running.

```python
# WRONG — both callbacks and the table fill run on the background thread
def _do():
    baselines = learn(devices, progress_cb=lambda m: self._status.setText(m))
    self._populate_table(baselines)
threading.Thread(target=_do, daemon=True).start()

# CORRECT — the thread only emits; the GUI-thread slot builds and owns everything
def _do():
    try:
        baselines = learn(devices, progress_cb=lambda m: self._iot_progress.emit(run, m))
    except Exception as exc:
        self._iot_failed.emit(run, exc)
    else:
        self._iot_ready.emit(run, baselines)
```

A signal emitted from another thread to a receiver living on the GUI thread is queued
automatically. Tag each run (`run`, a counter bumped on every Start *and* Stop) so a stopped or
superseded run's late signals are dropped instead of overwriting the current state.

Enforced by `tests/test_ui_thread_affinity.py` (AST guard over every `threading.Thread`/`Timer`
target in `ui/`, including the lambdas it hands on, one level into same-class methods) and
`tests/test_iot_thread_affinity.py` (every IoT widget write lands on the GUI thread; a failure,
a Stop mid-learn and a second Start each end in the right state).

## RULE-WIN28 (blocking): A GUI-thread drain of a cross-thread queue takes a bounded batch per tick — and a per-packet producer must deduplicate at the source

**Mechanism.** RULE-WIN27's hand-off (a background thread `put`s, a `QTimer` slot on the GUI thread
drains) is only safe while the drain *returns*. `while True: q.get_nowait()` empties the whole
queue in one tick, so the event loop runs again only when the queue is empty. When the producer
outpaces the per-item cost, that never happens: no repaint, no input, Windows marks the window
Not Responding. Nothing raises and nothing is logged — the crash and exception logs stay flat, so
it reads as "the app crashed" to the user and as nothing at all to every log.

Live case (2026-09-18, source run, found during S2.4): IoT Behaviour's anomaly monitor raised
`NEW_PORT` for **every TCP packet** to a port absent from the baseline — no dedup, no SYN check —
so a device *answering* clients produced one alert per client ephemeral port. Each alert cost an
`insertRow` + a `QPushButton` cell widget + `scrollToBottom` + an AlertEngine pass; py-spy showed
the GUI thread pinned in `_drain_iot_alerts` at 9,788 → 9,910 rows in 5 s, one core at 100 %,
+88 MB in 2½ minutes. The two defects needed each other: a flood with a bounded drain is a busy
table; a bounded producer with an unbounded drain is fine until the day the producer isn't.

```python
# WRONG — one tick drains everything; a fast producer means the tick never ends
def _drain():
    try:
        while True:
            item = q.get_nowait()
            ...                       # widget work per item
    except queue.Empty:
        pass

# CORRECT — a fixed batch per tick; the timer comes back for the rest
_DRAIN_PER_TICK = 50
def _drain():
    for _ in range(_DRAIN_PER_TICK):
        try:
            item = q.get_nowait()
        except queue.Empty:
            break
        ...
```

A table that grows by one row per event needs a cap too (keep the newest rows, report the total).
And fix the producer, not only the consumer: an alert that can fire per packet must key on the
event it means (an outbound SYN is "the device opened a connection") and fire once per
(device, subject).

Enforced by `tests/test_iot_thread_affinity.py` (AST guard: no `while True` around `get_nowait()`
in `ui/`; one drain tick takes a bounded batch; the alert table keeps the newest rows and the
count reports the total) and `tests/test_iot_baseline.py` (replies to client ephemeral ports
raise no `NEW_PORT`; repeated SYNs to one new port raise one).

## RULE-WIN29 (blocking): Time a network probe with `time.perf_counter()` — `time.monotonic()` ticks every ~15.6 ms on Windows

**Mechanism.** On Windows `time.monotonic()` reads `GetTickCount64`, whose resolution is the
system timer interval — ~15.6 ms by default (`time.get_clock_info("monotonic").resolution`
reports `0.015625`). A duration measured with it is quantised to 0, 15.6, 31.2, 46.9 ms…, so any
LAN probe (a gateway connect, a DNS answer from the router, a loopback test) reads "0 ms" most of
the time and jumps a full tick at random. `time.perf_counter()` is QueryPerformanceCounter,
sub-microsecond.

Live case (2026-12-02): the connection watch's ladder showed DNS "0 ms" and the modem at
"15 ms" every round, because `utils_net.tcp_probe()` and `layer_watch._timed_job()` timed with
`monotonic`. Linux/macOS hide this — there `monotonic` is already nanosecond — so it only shows on
the platform most users run.

```python
# WRONG — 15.6 ms steps on Windows
t0 = time.monotonic(); connect(); ms = (time.monotonic() - t0) * 1000

# CORRECT — use monotonic for deadlines and schedules, perf_counter for measuring a duration
t0 = time.perf_counter(); connect(); ms = (time.perf_counter() - t0) * 1000
```

`monotonic` stays right for deadlines, timeouts and "every N seconds" loops, where a 16 ms error
is irrelevant. Anything shown or compared as a latency uses `perf_counter`.

Enforced by `tests/test_probe_timing_precision.py` (a real loopback connect must measure between
0 and 5 ms — impossible on the 15.6 ms tick).

## RULE-WIN30 (blocking): A widget made `WA_NativeWindow` must sit alone in a plain wrapper and carry `WA_DontCreateNativeAncestors` — otherwise Qt makes every ancestor native, and every ancestor's children with it

**Mechanism.** Setting `WA_NativeWindow` on a created widget does two things that spread:

1. `QWidgetPrivate::createWinId()` sets `WA_NativeWindow` on the parent too, unless the widget has
   `WA_DontCreateNativeAncestors`, and so on up to the top-level.
2. `setAttribute(WA_NativeWindow)` calls `enforceNativeChildren()` on the widget's parent, unless
   the application has `AA_DontCreateNativeWidgetSiblings`: every sibling gets `WA_NativeWindow`,
   and a created sibling then runs route 1 itself, without the flag.

So `WA_DontCreateNativeAncestors` alone is not enough: a sibling climbs instead. With the widget
alone in a plain wrapper, route 2 only reaches the widget itself, and route 1 stops at the flag.
Both conditions only bite for a widget that is already created (shown at least once, or a child of
a shown widget that is not hidden); a widget created later goes native without climbing.

Popups then misbehave: `QMenu` takes the nearest native ancestor of its parent (itself included)
as its transient parent, and `QWindow::setTransientParent()` rejects any window that is not
top-level with `qWarning() << parent << "must be a top level window."`. The menu still opens,
without an owner window.

Live case (every chaos run in the log since 2026-09-20, last `run_20261213_231900`): Network
Map's `_try_init_webengine()` marks `_interactive_container` native before building the
`QWebEngineView`, as the HWND-recreation fix requires (`docs/spikes/webengine-hwnd-recreation.md`,
v2.1.35). The page builds on the Classic tab (WebEngine is not loaded at construction), so with
map content on screen the Classic `TopologyWidget` was created; made native as the container's
sibling, it climbed through the inner tab widget and the page into the Dashboard's `_stack`, and
every page became a native child window. The Network Logger's `_logging_container` is a plain,
unnamed `QTabWidget`, so its window is `"QTabWidgetClassWindow"`. Each harness click on the
Activity Log's `+` button (`_open_source_picker()`: `QMenu(self).exec()`) logged the warning at
the exact second of the click (02:36:21, 02:38:20, 06:47:27, 06:51:23); the log also carries
`OverviewPageClassWindow`, `SpeedTestPageClassWindow` and `QWidgetClassWindow` from menus on
other pages.

A first spike forced the Interactive tab current, which left the Classic widget never created,
and so showed `WA_DontCreateNativeAncestors` alone as sufficient. The subprocess test, built in
the page's real starting state, showed the Classic route. Test the state the app is really in.

**Measured (Qt 6.11, real Windows platform, real `QWebEngineView`, `NetworkMapPage` with map
content in a stack beside a `QTabWidget` page; fixed code, both tab states at init):**

| | before | after |
|---|---|---|
| top-level HWND recreated | no | no |
| native besides the container | Classic view, inner tab, page, stack, sibling page | none |
| `QMenu` on the sibling page | warning | none |
| web view on screen | renders | renders (identical pixels) |
| container HWND hidden on a page switch | yes | yes |
| container HWND follows a move + resize | yes | yes |

The offscreen platform plugin never makes ancestors native, so an in-process pytest check passes
on broken code. The test runs `tests/_native_ancestors_child.py` on the native plugin with
`WA_DontShowOnScreen`, and skips where the native plugin is unavailable.

Enforced by `tests/test_network_map_page.py::test_native_web_container_leaves_its_ancestors_and_sibling_pages_alien`
(the real `_try_init_webengine()` with a stand-in WebEngine module, Classic and Interactive tab
current: the container is native; the wrapper, the Classic view, the sibling page and every
ancestor below the top-level are not).

## RULE-QS3 (blocking): A restore that falls back must not save the fallback — and a choice deferred until a capability loads must be re-applied when it loads

**Mechanism.** `NetworkMapPage.__init__` connects `_inner_tab.currentChanged` to
`_on_view_tab_changed()`, which writes `network_map/active_view`. Forty lines later it restores
that key, and since STARTUP-PERF made WebEngine lazy (`_try_init_webengine()` runs on the first
`showEvent()`), `_web_available` is always `False` there, so it always falls back to
`setCurrentIndex(1)` (Classic). That call fires `currentChanged`, and the fallback is saved as the
user's choice. `ui/nav/lazy_page.py` builds every page a few seconds after startup, so the
overwrite happened on every launch whether or not the user opened the page. The second half: once
`_try_init_webengine()` succeeded, nothing read the key again, so even a preserved `interactive`
would have opened on Classic.

Each half hides the other. A fix in `showEvent()` alone reads a value the constructor already
overwrote; a fix in `__init__` alone keeps the value and still shows Classic.

**Live case (2026-12-14, v2.7.3 + 4 local commits).** Registry `active_view` set to `interactive`,
`app.py` launched: the value read `classic` 7.2 s into startup, before any user input. Network Map
opened via Ctrl+K showed `◇ Classic` selected. The top-level HWND did not change.

**Correct pattern.** Show the fallback with the widget's signals blocked, so it is never saved.
Where the deferred capability becomes available, read the saved value and apply it, also with
signals blocked when the caller already does the work the slot would repeat (here, the
`_refresh_web_view()` replay in `showEvent()`). Without the capability, the page stays on the
fallback and the saved preference survives for a later launch.

Enforced by `tests/test_network_map_page.py::test_construction_keeps_a_saved_interactive_view`
(saved `interactive` survives construction) and
`::test_first_show_restores_the_saved_interactive_view` (first show with WebEngine available
lands on the Interactive tab).

## RULE-STARTUP1 (blocking): Startup show sequence — showMaximized() during construction, geometry fix after, atomic reveal at splash close

Superseded description — an earlier version of this rule described an
"off-screen move" technique (`window.move(-width-200, ...)`) that no longer
exists in the code; this is the current mechanism, in `ui/app_settings.py::
restore_settings()` + `app.py`'s post-`_restore_cached_scan()` show sequence:

```python
# ui/app_settings.py :: restore_settings() — runs during Dashboard.__init__()
if was_maximized:
    window.resize(nw_i, nh_i)
    window._pending_show_maximized = True                       # always recorded
    if nx is not None and ny is not None:
        window._pending_maximize_restore_rect = (nx, ny, nw_i, nh_i)
    if window._start_minimised:
        return                                                   # tray-only: leave unshown
    window.showMaximized()                 # HWND created here, backbuffer unpainted
    window._pending_show_maximized = False
    fix_maximized_restore_rect(window, nx, ny, nw_i, nh_i)   # AFTER, see RULE-WIN12
elif geom_b64:
    window.restoreGeometry(...)
    apply_exact_geometry(window, s)

# app.py :: main() — much later, after the rest of Dashboard() + _restore_cached_scan()
if not _start_minimised:
    if not window.isVisible():
        window.show()
    _splash.close()   # atomic reveal: first real paint lands in the same DWM frame
else:
    _splash.close()   # no splash was ever shown in this mode (app.py never calls
                       # _splash.show() when _start_minimised)

# ui/header.py :: AppHeaderMixin.show_main_window() — first reveal on a
# tray-only launch (tray "Show NetSentinel" or a second-instance relaunch).
# Replays showMaximized() + the restore-rect fixup in the same order
# restore_settings() would have used, honouring _pending_show_maximized.
```

WHY: on a maximized 2nd+ launch, `showMaximized()` runs during construction
with no prior `setGeometry()` call, so there is no "animate-from-normal" rect
Windows could animate through the splash — the backbuffer stays deliberately
unpainted until `_splash.close()` fires far later, giving an atomic
splash→app transition in one DWM frame. The `window/normal_x/y` restore-rect
correction (`fix_maximized_restore_rect()`) must land after `showMaximized()`
but is still applied long before that later `_splash.close()` reveal — see
RULE-WIN12 for why both boundaries of that window matter.

**Three-way invariant (extended, Phase 5.5 — tray-only startup).** The show
sequence has exactly three outcomes, and every path must leave
`_pending_show_maximized` in the state `AppHeaderMixin.show_main_window()`
needs to replay the deferred case faithfully:

1. **maximized-visible** — `was_maximized` and not `_start_minimised`:
   `showMaximized()` then the restore-rect fix run immediately, in that order
   (RULE-WIN12); `_pending_show_maximized` is cleared back to `False` once done.
2. **non-maximized-visible** — `geom_b64` and not `_start_minimised`:
   `restoreGeometry()`/`apply_exact_geometry()` run immediately;
   `_pending_show_maximized` stays `False` (this path was never maximized).
3. **tray-only** — `_start_minimised` is `True`, independent of `was_maximized`:
   the window is never shown, `window.winId()` is never forced (RULE-WIN12
   failure mode 1 — forcing the HWND to exist before Qt's own `show()` call
   collapses the window to minimum size once it is finally shown later), and
   no splash is shown either. `_pending_show_maximized`/
   `_pending_maximize_restore_rect` carry the deferred intent forward to
   whichever call site first reveals the window — `show_main_window()`
   replays it in the exact RULE-WIN12 order. A tray-only launch also needs
   its own tray icon shown independent of `showEvent()` (which never fires
   when the window is never shown) — see the `show_tray_icon()` QTimer site
   in `app.py main()`, guarded by `tests/test_tray_icon_always_shown.py`.

Enforced by `tests/test_startup_show_sequence.py` (subprocess Dashboard cases,
RULE-TP4-DASH) and `tests/test_tray_icon_always_shown.py` (AST guard on the
tray-icon call sites).

## RULE-STARTUP2 (blocking): Every QApplication.setStyleSheet() call must be wrapped in _suspend_repaints()

**Mechanism (theoretical risk this guards against — see correction below).**
`QApplication.setStyleSheet()` forces Qt to recursively re-polish every
top-level widget in the process — including a `QSplashScreen`, which is a bare
`QWidget` and therefore matches any selector-less rule (`MAIN_STYLE` opens with
`QWidget { background-color: ... }`). The re-polish queues a repaint that Qt
does not flush immediately; it is flushed by whatever `processEvents()` call
happens to run next. `ui/dashboard.py`'s app-level `setStyleSheet(MAIN_STYLE +
get_app_qss())` — needed instead of a widget-level call so a later theme switch
re-polishes every top-level widget, not just the Dashboard (see the comment
above that call) — runs while the splash may still be on screen, which could in
principle flush a stale-styled repaint after `showMaximized()` has already
revealed the window.

**Correction (live-verified):** a real, user-reported startup flash was traced
and root-caused to a *different* bug — a RULE-WIN7 parentless-widget flash
(`ui/pages/home_page.py`'s `protovizNudgeCard`, see RULE-WIN7's own history for
the fix) — not this mechanism. `_suspend_repaints()` wrapping alone did **not**
make the observed flash go away; only the RULE-WIN7 fix did. This rule and its
guard remain in place as cheap, still-legitimate protection against the
mechanism described above, which has not been disproven in general — but do not
cite this rule as an explanation for a startup flash without first checking for
a RULE-WIN7 violation via `python app.py --trace-windows`, which is the faster
and more direct diagnostic for that whole bug class.

`ui/styles.py::_suspend_repaints()` disables `setUpdatesEnabled()` on every
top-level widget for the duration of a `with` block, which prevents the queued
repaint from landing regardless of what the stylesheet actually contains — cheap,
content-agnostic protection. Wrap **every** `QApplication`-instance
`setStyleSheet()` call in it, with no "this one's content is harmless today"
exceptions — a future edit to the QSS string could add a matching selector
without anyone revisiting the call site.

```python
# WRONG — re-polish queues a repaint that can flush after the window is shown
QApplication.instance().setStyleSheet(MAIN_STYLE + get_app_qss())

# CORRECT
from ui.styles import _suspend_repaints
with _suspend_repaints():
    QApplication.instance().setStyleSheet(MAIN_STYLE + get_app_qss())
```

Enforced by `tests/test_startup_repaint_guard.py` (AST scan of `ui/` + `app.py`:
every `QApplication`-instance `.setStyleSheet(` call must be a lexical descendant
of a `with _suspend_repaints():` block).

## RULE-CHAOS2 (blocking): A control may be excluded from the monkey test ONLY for an app-lifecycle reason — never because clicking it crashed

`tools/monkey_test.py`'s `_BLACKLIST` and the spatial filters in `_enabled_controls()` are the
only things standing between a UI regression and the user. Every exclusion is a permanent hole
in that net, so the bar is: **the control ends the run by design** — it terminates the app
(close, quit), hides it from UIA (minimize), or triggers an OS-modal/external flow the harness
cannot dismiss (file pickers, winget, shutdown).

"Clicking it crashed the app" is **never** a valid reason. A crash is the harness doing its job;
the fix is to fix the app.

This is not hypothetical. Every window-chrome button was blacklisted (with comments citing a
"confirmed crash cause from seed=99") *and* `_enabled_controls()` spatially skipped every
`Button` in the top 60px of the window — the whole header. Not one chaos iteration in the
project's history ever clicked the maximize button, which is exactly how a maximize button that
actually called `showFullScreen()` (covering the taskbar) shipped to users.

Two further consequences worth knowing:
- **An empty string in `_BLACKLIST` disables the entire run.** `_is_blacklisted()` does
  `any(pat in combined for pat in _BLACKLIST)`, and `""` is a substring of every name — one
  blank entry skips every control while the run still reports success.
- **A native SEH fault (e.g. `0x8001010d`, RULE-WIN9) does not kill the process**, so neither
  the liveness check nor the hang check sees it. `faulthandler` writing to
  `netsentinel_crash.log` is the only record; the harness must fail a run on any *new* entry
  (the log is append-only and never rotated — baseline its size at run start, never `grep -c`).

Enforced by `tests/test_monkey_chrome_coverage.py`.

## RULE-CHAOS4 (blocking): The harness never takes focus from the app's own windows, and a navigation counts only once the breadcrumb confirms it

**Symptom.** In `run_20261214_195446`, 45 of 53 churn navigations were "not confirmed", and the
palette was still open on 60 and 63 of the 69 sweep pages. The search box always held a clean
prefix of what was typed ("Da", "Speed Te"), which fits one focus switch, not dropped keys.

**Live measurement (2026-12-15, v2.7.5, the harness's own unmodified functions, six pages):**

| Condition | Pages reached |
|---|---|
| Sweep navigation, heartbeat off | 12 of 12 |
| Sweep navigation, heartbeat 1.5 s | 0 of 12 |
| Churn navigation, heartbeat off | 12 of 12 |
| Churn navigation, heartbeat 1.5 s | 3 of 12 |
| No heartbeat, one `_force_foreground(main)` after letter 4 | 0 of 6, the box held exactly 4 letters |

One Ctrl+K, type, Enter sequence lasts about 1.4 s and the runner passes `--focus-interval 1.5`,
so nearly every navigation met a heartbeat. The recovery Esc was sent with the default
`set_foreground=True`, so it went to the main window and left the palette open; Ctrl+K toggles, so
the next navigation closed it instead of opening one.

**Why the first fix missed it.** `ec43f3b` (July 2026) fixed the same symptom by passing
`set_foreground=False` to `type_keys()`. That removed one thief and left the heartbeat thread. No
test could show it: the fake window accepted every key, whichever window was in front.

**Keys sent too early are lost as well.** The palette takes focus about 35 ms after Ctrl+K, and a
letter sent before that goes to the main window. The helper waits for focus, not for a fixed time.

**Second thief: a focus grab while a dropdown is open (2026-12-26/27).** In four sweeps Ctrl+K was
dead from the page after Availability History to the end: 46 of 69 pages lost, with the main window
enabled, in front and holding the keyboard. The sweep opens the "?" help panel and then the Host
dropdown, and its Esc was a plain `type_keys()`, which takes the foreground first. Qt ignores an
activation that arrives while a popup is open, so `QApplication.activeWindow()` stayed on the help
panel and no main-window shortcut matched. Measured with real mouse and keyboard input in a small
Qt window with the same parts:

| Sequence, help panel open | Ctrl+K dead |
|---|---|
| User opens the dropdown with a click, Esc | 0 of 4 |
| User clicks the panel, then the dropdown, Esc | 0 of 4 |
| Main window forced forward while the list is open, Esc | 5 of 5 |
| Same, through `_type_to_main()` | 0 of 5 |
| Forced, then `_reactivate_main()` | 0 of 5 |

So it is a harness fault, not an app fault. `_force_foreground()` now closes an open popup first, and
`_type_to_main()` is the only way to send the window a key. The palette retry also reactivates the
window; a page reached that way is listed as RECOVERED in the report, because a user whose shortcuts
die has no harness to bring them back.
