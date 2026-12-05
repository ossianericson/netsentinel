---
applyTo: "**/*.py"
description: "Development rules, commit gates, and architectural constraints for NetSentinel. All RULE-* entries are blocking unless marked 'required'."
---

# NetSentinel — Development Rules for AI Agents

---

## COMMIT GATE — Mandatory Before Every Commit or Push

Invoke `/commit-gate` before every commit or push. The skill runs all 5 steps with hard gates:
ruff + mypy + pip-audit → full test suite → debug_launch → UI sign-off → explicit commit instruction.

**Step 5 reminder:** `git commit`, `git push`, and `git tag` require the user to say one of:
"commit to repo" · "push to repo" · "go ahead and commit" · "push it" · "commit it".
"looks good" or "lgtm" from the UI sign-off do **not** grant permission to commit.

### RULE-GIT1 (blocking): Never add a Co-Authored-By or co-author trailer
Git commits must carry the message only — no `Co-Authored-By:` line and no other
co-author/attribution trailer. The user runs multiple coding agents and does not
want any single agent credited in history.

---

## Non-Negotiable Rules

### RULE-LINT1 (blocking): No unused imports or unused local variables
Every `.py` file must have no unused imports (F401) and no unused local variables (F841).
Enforce with: `ruff check . --select=F401,F811,F841` (install via `pip install ruff`).
When `ruff` is available locally, run it as part of the commit gate before Step 1.

### RULE-LINT2 (blocking): Silent except blocks must have an explanatory comment
Every `except` block whose body is only `pass` must have an inline comment on the
`pass` line explaining WHY the exception is silenced.

```python
# WRONG — CodeQL py/empty-except
except Exception:
    pass

# CORRECT
except Exception:
    pass  # non-fatal — widget may have already been closed
```

Automated enforcement: `tests/test_no_bare_pass.py` (runs in standard pytest suite).

### RULE-LINT3 (blocking): No class may define the same method name twice
Defining a method twice in the same class body (even intentionally) is a silent bug —
Python uses the last definition, discarding the first. Always remove the redundant copy.

Automated enforcement: `tests/test_no_duplicate_methods.py` (runs in standard pytest suite).

### RULE-LINT4 (blocking): Inside methods that need runtime theme values, use `from ui import styles as _s`
Methods that read theme globals at call time (e.g. for `refresh_theme()`) must import
the module object as `from ui import styles as _s`, NOT as `import ui.styles as _s`.
The `import ui.styles` form conflicts with top-level `from ui.styles import (...)` and
triggers CodeQL `py/import-and-import-from`.

```python
# WRONG
def refresh_theme(self):
    import ui.styles as _s   # conflicts with top-level from ui.styles import ...

# CORRECT
def refresh_theme(self):
    from ui import styles as _s   # imports from the ui package; no conflict
```

### RULE-LINT5 (blocking): No CodeQL py/import-and-import-from or py/cyclic-import anywhere in the repo

Ruff's F401/F811/F841 (RULE-LINT1) does not catch either alert class. Enforced by
`tools/check_import_lint.py` (plain `ast`, no CodeQL dep) via `tests/test_import_lint.py`
and the RULE-CI1 pre-push hook.

- `py/import-and-import-from` — any module imported both as `import X` and `from X import Y`
  in the same file (RULE-LINT4 is the specific ui/styles case).
- `py/cyclic-import` — two or more first-party `modules/`/`ui/`/`workers/` modules whose
  *module-level* imports mutually depend on each other (deferred/`TYPE_CHECKING` imports
  don't count — they can't cause a load-time cycle).

Pre-existing debt is grandfathered in `BASELINE_IMPORT_AND_IMPORT_FROM` — do not add new
entries; fix new violations instead (rename to `from <parent-package> import <leaf>`).

### RULE-LINT6 (blocking): No CodeQL py/unused-global-variable in modules/, ui/, or workers/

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

### RULE-LINT7 (blocking): An import inside an `if`/`try`/loop makes that name local to the WHOLE function — alias it, or it shadows the module-level name at every other use site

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

### RULE 1: Single colour source
Never hardcode a hex colour string in any UI file. Every colour must be imported from `ui/styles.py`.
If a colour you need does not exist there, add it to `styles.py` first.

```python
# WRONG
label.setStyleSheet("color: #D93025;")

# CORRECT
from ui.styles import RED
label.setStyleSheet(f"color: {RED};")
```

### RULE 2: No QTabWidget for primary navigation
The application uses a permanent 48 px activity rail + 280 px animated flyout (`_FlyoutPanel`) + `QStackedWidget` (`_stack`). Do not add new `QTabWidget` instances to the main navigation flow.

### RULE 3: Table row height is 24px
All tables must keep `verticalHeader().setDefaultSectionSize(24)`. Information density is a design value.

### RULE 4: No blocking I/O on the main thread
All network operations must run in a `QThread` worker. Signals `result_ready` and `error` communicate back to the UI thread.

### RULE 5: Card wrapper for all data sections
Any new page must wrap content in at least one card widget (white background, `1px solid #D4D4D4` border, `0px` radius, 32px title bar).

### RULE 6: Status indicators must be coloured circles, not just text
Status columns use coloured `●` labels. Never use text-only status.

### RULE 9: New pages register in the correct rail section
- Discovery / inventory → "Discover" section
- Real-time monitoring → "Monitor" section
- Reports / export → "Reports" section
- Protocol analysis / deep-dive tools → "Analysis" section
- Scheduling / automation → "Automation" section
- Active probes / elevated-privilege → "Security Audit" section (`audit_item=True`; `admin_required=True` if root/admin needed)
- Student-facing educational tools → "Education" section
- Hardware integrations / physical device management → "Extend" section

Use `self._nav_add_rail_item(label, widget)` (or with `admin_required`/`audit_item` kwargs) inside `_build_pro_nav()` after the correct `_nav_begin_section()` call. Do not call `_nav_add_page()` — that method is legacy dead code.

### RULE 10: matplotlib charts use theme constants — no raw hex
Charts must use style constants from `ui/styles.py`, not raw hex literals (RULE-AH3).

**Critical — `BORDER` is QSS-only:** `BORDER` may be `rgba(255,255,255,0.08)` in the dark theme.
Qt stylesheets parse it, but **non-QSS consumers reject it**, so `BORDER` must never reach:
- **matplotlib** — `ax.spines[...].set_color`, `ec=`/`edgecolor=` (incl. inside `annotate(bbox=dict(...))`)
  → raises `ValueError: Invalid RGBA argument`.
- **`QColor(...)`** — `QColor("rgba(...)")` is *invalid* and silently renders opaque **black**
  (QPen/QBrush/QPainter pens, list-item backgrounds).
- **QSS alpha-append** — `f"background:{BORDER}22"` yields `rgba(...)22`, an invalid value Qt drops.

Use the plain-hex `CHART_SPINE` (matplotlib/QColor-safe, defined in both theme dicts) for any
spine, edge, divider, or pen colour that is not set through a Qt stylesheet string.

```python
from ui.styles import CHART_BG, CHART_PLOT_BG, CHART_GRID, CHART_SPINE, TEXT_SECONDARY

fig = Figure(facecolor=CHART_BG)
ax = fig.add_subplot(111)
ax.set_facecolor(CHART_PLOT_BG)
ax.spines["top"].set_visible(False)
ax.spines["right"].set_visible(False)
ax.spines["bottom"].set_color(CHART_SPINE)
ax.spines["left"].set_color(CHART_SPINE)
ax.tick_params(colors=TEXT_SECONDARY, labelsize=9)
ax.grid(True, color=CHART_GRID, linewidth=0.8, linestyle="-")
```

### RULE 11 (a.k.a. RULE-R1): Version bump checklist
Every version bump touches `app.py`, `cli.py`, `apm.yml`, `installer.iss`, `build.bat`/`build.sh`,
`README.md`, `modules/rest_api.py`, `tools/debug_launch.py`, and all 3 winget manifests.
`bump_version.py` updates all of them automatically — never hand-edit. Invoke `/bump`
(RULE-BUMP1); `tests/test_version_consistency.py` enforces consistency and must never be
bypassed.

### RULE 12: No Unicode replacement characters in README
Never paste text containing `?` (U+FFFD). Use actual Unicode: `—` not `-`, `→` not `->`.

### RULE 19: Semver comparison for update check
```python
# CORRECT — fires only when remote is strictly newer
def _ver(s):
    try:
        return tuple(int(x) for x in s.split("."))
    except ValueError:
        return (0,)
if latest and _ver(latest) > _ver(current):
    self._show_update_bar(latest)
```

### RULE 20: Winget CI job structure
The winget submission job must live in `release.yml` as `needs: [release]`. Never use a separate workflow triggered by `workflow_run`.

### RULE 22-A: Secrets in OS keychain
API keys, passwords, SMTP credentials, SNMP community strings, and tokens must be stored via `keyring`. Never write secrets to `QSettings`, `NetSentinel.ini`, or any file.

```python
import keyring
keyring.set_password("NetSentinel", "service/key_name", value)
value = keyring.get_password("NetSentinel", "service/key_name")
```

### RULE 23: All file writes use get_app_data_dir()
**This is the most critical path rule.** The exe may be installed in `C:\Program Files\NetSentinel\` which is read-only for standard users. Every file write must go through `get_app_data_dir()`.

```python
from modules.utils import get_app_data_dir

# WRONG — PermissionError in Program Files
log_path = os.path.join(os.path.dirname(sys.executable), "crash.log")

# CORRECT — always writable, per-user
log_path = get_app_data_dir() / "crash.log"
```

`get_app_data_dir()` returns:
- Windows: `%LOCALAPPDATA%\NetSentinel\`
- macOS: `~/Library/Application Support/NetSentinel/`
- Linux: `$XDG_CONFIG_HOME/NetSentinel/` (default `~/.config/NetSentinel/`)

`MetricStore._default_path()` uses a three-tier strategy: exe dir (portable) → `get_app_data_dir()` (installed) → `~/.config` (fallback). Never use only tier 1.

**sys.stdout/stderr guard in main():** At the very top of `main()` in `app.py`, before anything else:
```python
if sys.stderr is None:
    try:
        sys.stderr = open(str(get_app_data_dir() / "netsentinel_stderr.log"), "a")
    except Exception:
        import io
        sys.stderr = io.StringIO()
if sys.stdout is None:
    import io
    sys.stdout = io.StringIO()
```

### RULE 24: Speed tester backend cascade
`modules/speed_tester.py` must always try backends in this order:

1. **Ookla CLI** (`_find_ookla_cli()`) — searches 7 paths including `%LOCALAPPDATA%\Microsoft\WinGet\Links\`
2. **speedtest-cli library** — 8 download / 4 upload threads; `pre_allocate=False`; SSL-patched for Python 3.12
3. **Pure-Python HTTP** — 16 download / 8 upload `ThreadPoolExecutor` streams; no extra dependencies

The `SpeedTestResult` return type is identical for all three backends.
The frontend (`speed_test_page.py`, `speed_test_worker.py`) must never know which backend ran.

`ui/pages/ookla_cli_banner.py` shows a dismissible install strip when the CLI is absent.
The banner uses `winget install Ookla.Speedtest.CLI` in a background thread.

**Never bundle `speedtest.exe` inside the installer** — Ookla's EULA prohibits redistribution.
The Ookla CLI stays optional: the Inno Setup `installookla` task (skipped on silent installs,
RULE-W1) or this banner installs it. Never declare it as a winget `PackageDependencies` entry (RULE-R3).

### RULE-UI1: Verify PyQt6 API signatures — never assume kwarg names match PyQt5
PyQt6 method signatures differ from PyQt5 and documentation examples. Incorrect
kwargs pass syntax checks but raise TypeError at runtime.

Critical difference to memorise:
```python
# WRONG — TypeError at runtime ("alignment" is not a valid kwarg for addLayout)
evl.addLayout(form_row, alignment=Qt.AlignmentFlag.AlignCenter)

# CORRECT — wrap in a QHBoxLayout with stretches instead
center = QHBoxLayout()
center.addStretch()
center.addLayout(form_row)
center.addStretch()
evl.addLayout(center)
```

Rule: after **any** UI change — including single-line layout tweaks — run
`python tools/debug_launch.py` and verify `window.show() called OK` before
declaring the work done. This is COMMIT GATE Step 3 and is a hard gate.

### RULE-UI2 (blocking): A fixed-width widget holding word-wrapped text takes its height from `heightForWidth()` — never from `adjustSize()` / `sizeHint()`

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

Enforced by `tests/test_toast_fits_message.py` (a long message with and without an action shows
in full through the real `ToastManager` path).

### RULE 25: Rail section icon standard
Rail section icons (the 48 px icon on the permanent left rail, set via `_nav_begin_section()`) must be **Lucide SVG names** from the `_LUCIDE` dict in `ui/nav/rail.py` — not Unicode symbols or photo-emoji.

✓ Correct: `_nav_begin_section("Monitor", "monitor")`
✗ Wrong:   `_nav_begin_section("Monitor", "📊")` or `_nav_begin_section("Monitor", "◉")`

If no existing Lucide name fits, add a new SVG entry to `_LUCIDE` before using it. Available names are listed in `architecture.instructions.md` under "Rail icon standard". Lucide icons render as clean SVG at any size and colour; Unicode and emoji do not.

This rule covers **rail section buttons only**. Flyout item prefix characters are governed by RULE-I4 (geometric Unicode).

---

## Adding a New Scan Module

1. Create `modules/<name>.py` — pure Python, no PyQt imports
2. Create `workers/<name>_worker.py` — QThread, emits `result_ready(object)` and `error(str)`
3. Create `ui/pages/<name>_page.py` — receives `store: MetricStore` as constructor parameter
4. Register in `dashboard._build_pro_nav()` via `_nav_add_rail_item(label, widget)` inside the correct section block
5. Add result cache `self._<name>_result = None` in Dashboard `__init__`
6. Wire `result_ready` signal to a `_on_<name>_result()` slot; inside that handler call:
   - `self._nav_set_scan_state("Nav Label", "fresh", ts=time.time(), verdict=<one-line summary>)`
   - At scan start: `self._nav_set_scan_state("Nav Label", "running")`
   - In the error slot: `self._nav_set_scan_state("Nav Label", "error", error=str(e))`
   - If the page is a Security Audit scan, add `"Nav Label"` to `_AUDIT_SCAN_LABELS` in `security_overview_page.py`
7. All colours must come from `ui/styles.py`
8. Add `tests/test_<name>.py` with at least one passing test
9. Update architecture.instructions.md layout table
10. If the worker exposes `set_targets()`: follow RULE-FW1 — add inline target
    management UI on the page, persist via QSettings, emit a `<thing>_changed`
    pyqtSignal, and wire startup loading + signal connection in app.py
11. **Do NOT manually update `_ALL_PAGES` in `tools/systematic_test.py`** — it is
    auto-derived from `ui/nav/builder.py` at runtime via `_discover_pages()`. The new
    page is covered automatically once step 4 is done. Run
    `python -m pytest tests/test_systematic_coverage.py -v` to confirm.

## Naming Conventions

| Element | Pattern |
|---|---|
| Table variables | `self._<module>_table` |
| Status label | `self._<module>_status` |
| Worker reference | `self._<module>_worker` |
| Result cache | `self._<module>_result` |
| Nav label (rail) | string passed to `_nav_add_rail_item(label, ...)` |

---

## Testing Enforcement

### RULE-TDD1 (blocking): New modules/ code must be written test-first via RED-GREEN-REFACTOR
No implementation code in `modules/` without a failing test first. The Iron Law: if you didn't watch the test fail, you don't know if it tests the right thing.

Invoke `/test-driven-development` at the start of any session that will add or change `modules/` files. The skill enforces hard gates (paste failing output before writing implementation; paste passing output before refactoring).

This rule does NOT apply to `ui/pages/` — PyQt6 widget lifecycle constraints make strict test-first impractical there. Use RULE-T7 for UI pages instead.

### RULE-T1 (blocking): Every new module must be built test-first; test file ships in the same PR
Every new file under `modules/` must have a corresponding `tests/test_<name>.py` covering at minimum one import test and one behavioural test. The test file must be written **before** the implementation (RED-GREEN-REFACTOR per RULE-TDD1), not added after the fact.

### RULE-T2 (blocking): Every new worker must have a start/stop lifecycle test
Every new file under `workers/` must have a test that (1) imports the worker, (2) instantiates it, (3) calls `start()`, waits briefly, calls `stop()`, and asserts `isRunning()` is `False`.

### RULE-T3 (blocking): Every bug fix starts with a failing regression test
Before writing any fix code, write a test that reproduces the original failure and watch it fail (RED). Then write the minimum fix to make it pass (GREEN). The failing test output must be observed — a test added after the fix cannot verify it catches the original bug.

### RULE-T4 (blocking): Smoke test list must stay current
`app.py _smoke_test()` must be updated whenever a new module or worker is added.

### RULE-T5 (blocking): Signal-to-slot chains that cross an animation or async gap must have an integration test covering the full sequence
Unit tests on each part in isolation are insufficient. Any `signal → slot` chain where:
- the slot calls `_nav_rail_go_to()` (160ms crossfade) AND THEN reads `currentWidget()`, OR
- the slot triggers a `QTimer.singleShot()` and the next step depends on state set by that timer

must have a test that exercises the FULL call sequence, not just individual methods.

Pattern to test:
```python
# Test the wiring, not just the existence of the method
dash._on_welcome_scan()                          # trigger the full chain
assert getattr(dash, "_scan_from_home", False)   # assert downstream state
```

Unit tests for each method in isolation cannot detect this failure: each method works correctly on
its own, but `currentWidget()` returns the wrong widget when read before the 160ms crossfade
completes. Only an integration test that drives the full call sequence catches it.

### Pytest markers (pyproject.toml addopts)
All markers are declared in `pyproject.toml`. The default `addopts` excludes these markers from every `pytest tests/` run:

| Marker | Excluded by default | When to run |
|---|---|---|
| `live` | Yes | `pytest -m live` — requires real network / device |
| `benchmark` | Yes | `pytest -m benchmark` — performance / scaling tests |
| `monkey` | Yes | `pytest -m monkey` — chaos tests; requires `pywinauto` (dev-only) |
| `slow` | No | Long-running; skip with `-m "not slow"` |
| `integration` | No | Multi-module end-to-end; always runs in CI |

**`monkey` marker specifics:** `tests/test_monkey_test.py` tests `tools/monkey_test.py`, which requires `pywinauto` and `psutil` (listed in `requirements-dev.txt`). These tests are **local-only** — never run in GitHub Actions.

**CRITICAL — Do NOT run monkey tests as part of any commit gate, build, or automated check.** The full monkey/chaos test takes tens of minutes. It is a human-initiated exploratory session — the user starts it manually when they want to run extended chaos coverage. Do not add it to CI, do not suggest running it before committing, and do not include it in any automated pipeline. The commit gate is ONLY Steps 1–4 above.

To run a monkey session manually (user-initiated only):
```powershell
python tools/monkey_test.py --source
python tools/systematic_test.py
```
`tools/monkey_test.py` raises `ImportError` (not `sys.exit`) when imported without `pywinauto`, so the `_import_monkey()` helper in the test file calls `pytest.skip()` gracefully if the dep is missing locally.

### RULE-T6 (blocking): Do not claim a feature works unless it was exercised in the running app
Screenshot automation and unit tests do NOT substitute for a real-user flow test. Before marking
a first-run, onboarding, or post-scan flow as complete:
1. Delete the QSettings key (`ui/first_run_done` or `tour/v1_done`) to simulate a clean install.
2. Launch the app and walk the actual flow (welcome overlay → Scan → tour bar → each step).
3. Confirm each step navigates to the correct page and the tour completes without errors.
State this explicitly in the session: "Verified in live app: [what was observed]." Do NOT
substitute "tests pass" or "screenshots show" for an actual walk-through of user-facing flows.

---

## Release Integrity

### RULE-BUMP1 (blocking): "version bump" always means invoke /bump
When the user says "version bump", "bump version", "bump to X.Y.Z", "ship it", "release", or
any variation, invoke `/bump X.Y.Z`. Never edit version strings across files by hand —
`bump_version.py` handles all of them. The skill handles the full workflow: CHANGELOG →
README → What's New → `bump_version.py` → monkey test (user-run, RULE-CHAOS1) →
`git push origin main` → tag → `git push origin vX.Y.Z`.

Key constraints the skill enforces:
- CHANGELOG.md entry must precede `bump_version.py` (the script promotes the topmost header)
- Branch push must precede the tag push — CI won't run on tag-only push
- Plain semver only — non-semver tags (e.g. `v1.9.52-codeql`) break `AppxManifest.xml`
- A clean monkey-test run is required before every version bump

### RULE-BUMP2 (blocking): Never pass --help or any flag to bump_version.py
`bump_version.py` takes the version positionally (`python bump_version.py X.Y.Z`) — it does
not parse flags. Passing `--help` or any other flag is treated as the version string and the
script rewrites every tracked file's version to that literal text (this happened once with
`--help`). Always invoke it with a bare semver argument, and prefer `/bump` (RULE-BUMP1) so the
skill supplies the argument correctly.

### RULE-R1b (blocking): Every version bump needs a CHANGELOG.md entry, a README.md summary update, and a What's New rewrite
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

### RULE-R2 (blocking): Winget locale manifest must be full — never minimal
Every winget submission must include all locale fields: Description, Tags, Moniker, PublisherUrl, PublisherSupportUrl, PackageUrl, LicenseUrl, ReleaseNotesUrl.

### RULE-R3 (blocking): Ookla.Speedtest.CLI must never be a winget PackageDependencies entry
Using `PackageDependencies` blocks install when the package is not in the official winget index.
The manifests in `.github/winget/` declare no dependency at all — the Ookla CLI is optional, and
the speedtest-cli backend is the default on a fresh install. If a declaration is ever added, it
must be `ExternalDependencies`.

### RULE-R4 (blocking): MSIX Version format must be exactly 4 parts (X.Y.Z.0)
`AppxManifest.xml` Version must be `X.Y.Z.0`. `bump_version.py` generates this automatically. `test_version_consistency.py::test_appxmanifest_msix_version_format()` validates it.

### RULE-R5 (blocking): MSIX staging must copy the onefile exe — never glob a directory
```powershell
# CORRECT
Copy-Item "dist\NetSentinel.exe" "$stage\NetSentinel\NetSentinel.exe"
# WRONG — dist\NetSentinel\ does not exist
Copy-Item -Recurse "dist\NetSentinel\*" "$stage\NetSentinel\"
```

### RULE-R6 (blocking): AppxManifest.xml Version= patch must be line-anchored — never unanchored
The PowerShell `-replace` in `release.yml` and the regex in `bump_version.py` **must** anchor to the
start of the line so they only replace the `<Identity>` element's `Version=` attribute.

An unanchored pattern like `Version="[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"` also matches `Version="` as a
substring of `MinVersion="10.0.17763.0"` and `MaxVersionTested="10.0.22621.0"`, overwriting the
Windows build numbers with the app version and breaking
`test_appxmanifest_target_device_family_minversion` in CI.

**`release.yml` (PowerShell) — correct pattern:**
```powershell
# CORRECT — ^ anchors to start of each line; only matches Identity element's Version= line
(Get-Content "packaging\AppxManifest.xml") -replace '^\s+Version="[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"', "    Version=`"$ver.0`"" |
  Set-Content "packaging\AppxManifest.xml"

# WRONG — unanchored; matches MinVersion= and MaxVersionTested= as substrings
(Get-Content "packaging\AppxManifest.xml") -replace 'Version="[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"', "Version=`"$ver.0`"" |
  Set-Content "packaging\AppxManifest.xml"
```

**`bump_version.py` (Python) — correct pattern:**
```python
# CORRECT — ^\s+ + re.MULTILINE anchors to lines starting with whitespace then Version=
_sub(ROOT / "packaging" / "AppxManifest.xml",
     rf'(^\s+Version="){_VER4}(")',
     rf'\g<1>{ver}.0\g<2>',
     flags=re.MULTILINE)
```

Validated by `tests/test_version_consistency.py::test_appxmanifest_target_device_family_minversion`.

### RULE-TAG1 (blocking): Before re-pushing a tag, always move it to HEAD first
"Re-push the tag" / "retrigger CI" / "send tags again" (without a version bump) means `/bump`
Mode B, not a manual `git push origin --delete` + `git push`. GitHub Actions uses the workflow
file from the commit the tag points to — deleting and re-pushing without first moving the
local tag to HEAD (`git tag -d` + `git tag vX.Y.Z HEAD`) silently re-runs CI against the OLD
commit. Does not apply to normal version bumps (RULE-BUMP1) — those always tag the
just-committed HEAD. Full sequence: `/bump` Mode B.

### RULE-REL1 (blocking): An external reputation-scan gate must classify by confidence, not fail on any nonzero hit — and a downstream job gated on the upstream job's bare conclusion inherits whatever that gate decides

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

---

## Winget Submission

### RULE-W1 (blocking): Silent installs must never run nested winget calls
Winget validation sandboxes run with `/VERYSILENT`; a nested `winget install` hangs → E_ABORT. Three-layer defence must remain:
1. `installer.iss` `[Run]` Ookla entry: `Check: ShouldInstallOokla;` where `ShouldInstallOokla()` returns `not WizardSilent()`.
2. `installer.iss` `[Setup]`: `PrivilegesRequiredOverridesAllowed = dialog commandline`.
3. All winget manifests: Silent/SilentWithProgress switches include `/TASKS="!installookla"`.

### RULE-W2 (blocking): PrivilegesRequiredOverridesAllowed must include `commandline`
Without `commandline`, Inno Setup attempts `ShellExecuteEx "runas"` in headless environments → E_ABORT.

### RULE-W3 (blocking): A submitted winget PR must never sit unwatched — silence is not neutral, it auto-closes the submission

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

### RULE-W4 (blocking): Ship no unsigned PE without VERSIONINFO, and never UPX-pack one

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

---

## PyInstaller Bundle

### RULE-B1 (blocking): Every new ui/pages/, workers/, modules/ file must be added to hiddenimports in NetSentinel.spec
```
ui/pages/foo_page.py   → add "ui.pages.foo_page"   to hiddenimports
workers/foo_worker.py  → add "workers.foo_worker"   to hiddenimports
modules/foo.py         → add "modules.foo"          to hiddenimports
```
Omitting an entry produces a build that passes CI but crashes at runtime with `ModuleNotFoundError` — only reproducible from the installed package, not from source.

---

## UX Baseline

### RULE-UX1 (required): New pages must show content within 200 ms
Display cached data, last-known state, or a skeleton placeholder within 200 ms of navigation. Use MetricStore cache as initial render source.

### RULE-UX2 (required): Destructive and slow actions must have a visible loading state
Any action >500 ms must show a spinner, progress bar, or disabled "Running…" button before it starts.

### RULE-UX3 (required): Every scan result row must have a right-click context menu
Minimum: "Copy" and "How to Fix". Use `customContextMenuRequested` signal.

### RULE-UX4 (required): Ctrl+F must always focus the sidebar search
Never intercept or consume Ctrl+F in a page widget.

### RULE-UX5 (blocking): Pages requiring scan data must show an empty state with an inline CTA
Static "Run a scan first" text with no action button is a blocking UX violation.

Required pattern:
1. Add `scan_requested = pyqtSignal()` to the page.
2. Build a `QStackedWidget`: page 0 = empty state + primary `QPushButton` emitting `scan_requested`; page 1 = normal content.
3. Default to page 0. Switch to page 1 when data arrives.
4. Wire signal in `app.py`: `window._my_page.scan_requested.connect(window._start_full_scan)`.

Button label conventions: "Scan & Grade", "Scan & Document", "Start Monitoring", "Run Diagnostics", "Run Scan".
DO NOT auto-trigger scans on navigation.

### RULE-UX6 (blocking): Every `item:selected` and `QMenu::item:selected` QSS rule must set both background AND color using theme tokens
```python
# WRONG — white-on-white on dark themes
QTableWidget::item:selected { background: #CCE4F7; }
# CORRECT
QTableWidget::item:selected { background: {TABLE_SEL}; color: {TEXT_PRIMARY}; }
QMenu::item:selected        { background: {BG_HOVER};  color: {TEXT_PRIMARY}; }
```

### RULE-UX7 (blocking): Every `.setToolTip(...)` call — widget or item-view — must be wrapped in `safe_tooltip()`; Arctic Clean tooltips are illegible otherwise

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

### RULE-AX1 (blocking): Inline QPushButton stylesheets that set base `color:` must also set `color:` in explicit `:pressed` (and `:hover`) rules
An inline `setStyleSheet()` overrides the global QSS, so the base `color:` leaks
into the pressed state. **Mechanism / trap:** in Arctic Clean `WHITE == BG_CARD ==
#FFFFFF`, so `color:{WHITE}` with no explicit `:pressed { color: ... }` renders
white-on-white (invisible) when pressed. Always add `:pressed` (and `:hover`) rules
with `color:`, using `ui/styles.py` tokens (RULE-AH3).
Enforced by `tests/test_interactive_states.py` (AST scan of `ui/**/*.py`) — its
failure message gives the exact fix.

### RULE-QSS1 (blocking): Never set a bare (selector-less) stylesheet on a container widget — scope with an objectName selector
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

### RULE-QSS2 (blocking): Never append hex alpha to a colour in QSS — use `alpha()` or a `*_BG` token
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

Enforced by `tests/test_qss_hex_alpha.py` (zero tolerance across `ui/`, excluding `ui/styles.py`
whose `alpha()` docstring shows the antipattern as a counter-example).

### RULE-QSS3 (required): Use the `qss_*` recipe functions instead of hand-typing common inline QSS shapes
`ui/styles.py` exposes `qss_label()`/`qss_muted_label()`, `qss_frame()` (card/banner wrapper),
`qss_chip()` (pill badge), and `qss_dismiss_button()` (flat "X" close). Use these instead of
composing the f-string from scratch; don't reintroduce the raw literal shape in a file that
already migrated onto them.

Enforced by `tests/test_qss_recipe_adoption.py` (ratchet, scoped to `home_page.py`,
`overview_tile.py`, `settings_cards.py`).

### RULE-QSS4 (blocking): The global QSS must cover every style-painted SUBCONTROL the app uses, not just the widget class — an unstyled subcontrol silently falls back to Qt's non-theme-aware palette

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

### RULE-QSS5 (blocking): A `setFixedSize()` button smaller than its `sizeHint()` must declare `padding` in its own inline sheet — an inline stylesheet MERGES with the global QSS, it does not replace it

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

### RULE-PERF1 (blocking): Never set `QHeaderView.ResizeMode.ResizeToContents` as a table's default column resize mode
**Mechanism:** the single-argument `setSectionResizeMode(ResizeToContents)` (applied to all
columns) tells Qt to recompute every column's ideal width — a full `sizeHintForColumn()` pass,
calling `QStyledItemDelegate::sizeHint()` per cell, which for text cells calls into DirectWrite
font-metrics/glyph-layout — on **every** relevant model change: row insert, `dataChanged`, and
critically `sortByColumn()`. For a table with hundreds-to-thousands of rows this is multiple
seconds of synchronous main-thread work during which Qt's event loop cannot process input or
repaint — Windows reports the app as "Not Responding" (`IsHungAppWindow` true), indistinguishable
from a real crash to the user, though it always recovers once the recalculation finishes.

```python
# WRONG — recomputes every column's width via per-cell sizeHint() on every model change
t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

# CORRECT — computed once per section, no recurring recalculation
t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
```

`Interactive` still gives Qt's normal default column width and lets the user drag-resize; it
just stops recomputing width from cell contents on every data change. For a content-fitted
initial width, call `resizeColumnsToContents()` **once** right after populating the table —
never leave `ResizeToContents` active as the ongoing mode.

Check with `grep -rn "ResizeMode.ResizeToContents" ui/` before adding any table that can hold
more than ~50 rows or is ever re-sorted.

---

## Dual-Audience Rules

### RULE-A1 (required): Every feature must have a plain-English summary and a technical detail view
Plain-English summary visible by default; full technical detail accessible via collapsible section or "Details" button.

### RULE-A2 (blocking): Error messages must be translated — no raw exceptions shown to users
Every failure a user sees reads what failed, why it likely failed, what to try next; the raw text goes
in a tooltip, `setDetailedText()` or the app log. Use `ui/error_display.py` with an entry from
`ui/worker_error_catalogue.py`, passing a caught exception itself (`show_worker_error(lbl, exc, WE.X)`,
never `str(exc)`). Enforced by `tests/test_error_surfacing_ratchet.py` (raw sinks and stringified
exceptions held at zero) and `tests/test_worker_error_catalogue.py` (wording, every reference resolves).

### RULE-A3 (required): Severity labels must use the canonical set only
Only: `Info`, `Warning`, `High`, `Critical`. Never invent new severity strings.

### RULE-SURF1 (blocking): A caught failure must never render as clean, empty, never-run or green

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

Enforced by `tests/test_error_surfacing_ratchet.py` (scan labels without an error path,
shrink-only), `tests/test_toast_call_sites.py` (every `ToastManager` attribute a call site names
exists) and re-running `docs/spikes/error-surfacing-matrix.py`.

### RULE-SURF2 (required): Raise a failure at a loudness proportional to its impact — and a swallow is a decision, not a comment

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

---

## Architecture Health

### RULE-AH1 (required): Module files must not exceed 780 lines
Split at 780 lines. Measure: `wc -l modules/<name>.py`.

Budget raised from 600 to 780 (+30%) by owner decision, 2026-07-18. The intent is
unchanged — split when a file stops being one coherent unit; the threshold was
simply forcing splits earlier than the codebase's real cohesion boundaries.

### RULE-AH2 (required): Workers must not block their thread >5 seconds without a progress signal
Emit `progress(str)` or `status(str)` at least every 5 s. Use `msleep()` + `_running` flag check in loops.

### RULE-AH3 (blocking): No raw hex colour strings outside ui/styles.py and modules/colours.py
CI failure condition. All UI colours → `ui/styles.py`. Chart/report colours → `modules/colours.py`.

### RULE-AH6 (blocking): After adding a new key to any theme dict in styles.py, update all consumer imports
`ui/styles.py` injects theme dict keys into module globals via `globals().update()`. Static analysers
cannot see them. When you add a new key to `_ARCTIC_CLEAN` / `_DARK_PRO`:

1. Add the same key to **both** theme dicts.
2. Run `python -m pytest tests/test_style_imports.py -v` — this catches any UI file that references
   the new name as a bare variable without importing it.
3. Add the name to the explicit `from ui.styles import (...)` block in every file that uses it.

Conversely, when **renaming or removing** a theme dict key, find every file that imports the old name
and update the import before committing:
```powershell
python -c "
import ast; from pathlib import Path
for f in Path('ui').rglob('*.py'):
    src = f.read_text(encoding='utf-8')
    try: tree = ast.parse(src)
    except: continue
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == 'ui.styles':
            if any(a.name == 'OLD_NAME' for a in n.names): print(f)
"
```

### RULE-AH4 (required): Optional dependencies must be lazy-imported with a graceful fallback
Wrap in `try/except ImportError` inside the function that needs them. Never at module level.

### RULE-AH5 (blocking): User-visible names in code must match the names used in docs and UI
Theme names, page labels, feature names must be identical in code, docstrings, README, and apm.yml.

---

## Navigation Wiring

### RULE-NAV1 (blocking): Every registered page must be reachable from _build_pro_nav()
One nav builder: `_build_pro_nav()`. Do not recreate `_build_home_nav()` or `_build_standard_nav()`.
- Add page widget in `_init_pages()`.
- Add `_nav_add_rail_item("Label", self._new_page)` in `_build_pro_nav()` under the correct section.
- Run `python -m pytest tests/test_nav_completeness.py -v` before merging.

### RULE-NAV2 (blocking): There is one nav mode — do not add new nav builders
All pages go into `_build_pro_nav()` only.

### RULE-NAV3 (blocking): Every nav route must target a registered label — a label that routes nowhere fails silently
Route through `self._nav_rail_go_to(label)` (`_nav_go_to()` is a thin alias for it) and pass a
`ui.nav.labels.NavLabel` member, not a string literal. A label with no registered page is a
no-op with no error — a "Fix this" button or CTA that silently does nothing. Enforced by
`tests/test_nav_label_registry.py` (every literal handed to a nav router or `navigate_to.emit`
must resolve to a `NavLabel` / `SPECIAL_LABELS` entry) and `tests/test_app_health_catalogue.py`
(every app-health CTA label). Originally written against `_nav_goto_label()`, which failed in the
since-removed "home" nav mode; that method no longer exists.

---

## Discoverability

### RULE-D1 (required): Every new page must have a _PAGE_HELP entry in dashboard.py
```python
_PAGE_HELP["My Page Label"] = (
    "Short title (≤ 60 chars)",
    "One or two sentences explaining what the page does and how to start."
)
```
Add in the same commit that creates the page.

### RULE-D2 (required): Every new page must have a _FEATURES entry in discover_page.py
Required fields (all six mandatory — missing any crashes on startup):
```python
{"group": "Monitoring", "icon": "⬡", "name": "...", "desc": "...", "page": "Nav Label", "requires": None}
```
`group` must be one of the groups currently defined in `ui/pages/discover_data.py`:
`"Start here"`, `"New in this version"`, `"Monitoring"`, `"Diagnostics"`, `"Security"`, `"Automation"`, `"Learning"`, `"Extend"`, `"Hidden features"`.

Note casing: `"Hidden features"` (lowercase 'f'), not `"Hidden Features"`.
Groups appear in the Feature Guide in the order entries are listed in `_FEATURES` — no separate ordering constant exists.

**Group → nav section mapping (canonical):**

| Feature Guide group | Corresponding nav section | When to use |
|---|---|---|
| `"Start here"` | Getting Started | Core daily-use tools (Overview, Speed Test, DNS, What's Wrong?) |
| `"Monitoring"` | Monitor | Passive background monitors, live data streams, infrastructure (Syslog, SNMP, Trends) |
| `"Diagnostics"` | Discover, Reports, Analysis (utilities) | Network inventory, health reports, visualization tools, network utilities |
| `"Security"` | Security Audit + Analysis (threat detection) | ALL threat-detection features regardless of nav section — admin probes, Npcap monitors, rogue detection |
| `"Automation"` | Automation | Scheduling, hooks, integrations, API (REST API, MQTT, Automation Hooks, Custom Triggers, Scheduled Scans, Config Snapshots, Maintenance Windows) |
| `"Learning"` | Education | Protocol visualizer, lab mode, feature guide, help |
| `"Extend"` | Extend | Hardware integrations and plugin ecosystem |
| `"Hidden features"` | — | Discoverability tips for features that are not full pages |
| `"New in this version"` | — | Entries highlighted as recently added |

**Key rules:**
- Group by **user purpose**, not by nav placement. A threat-detection tool belongs in `"Security"` even if its page lives in the Analysis nav section (e.g. ARP Spoof Watch, IoT Behaviour, 802.11 Monitor, Broadcast Storm, Rogue Bridge).
- `"Automation"` maps directly to the Automation nav section. All scheduling, hook, and integration features go here.
- `"Diagnostics"` covers network inventory (Discover nav), health/report tools (Reports nav), and network utility tools.
- A feature already in `"Start here"` may also appear in `"Security"` for discoverability — having it in both is intentional (e.g. ARP Spoof Watch).

---

## Dashboard Data Feed Wiring

### RULE-DW1 (blocking): Every page data-feed method must be explicitly wired from the correct result handler
Two canonical wiring locations:
- `dashboard.py _on_*_result` handlers — for scan workers started by the user.
- `app.py` closures after `window = Dashboard(...)` — for always-on background workers.

To find the full feed-point map, grep `app.py` for `window._` (always-on workers)
and `dashboard.py` for `_on_*_result` (user-triggered scans) — those two call
sites are the authoritative wiring; do not rely on a hand-maintained list.

### RULE-DW2 (blocking): Always-on worker signals must be wired in app.py, not inside Dashboard
Workers started before Dashboard exists must be connected in `app.py` immediately after `window = Dashboard(...)`.

### RULE-DW3 (blocking): Never call internal tile or subwidget methods directly on a page object
Call the page's public proxy methods only:
```python
# WRONG
window._overview_page.update_services(results)   # tile method, not on page
# CORRECT
window._overview_page.on_svc_done(results)        # proxy method
```

### RULE-DW4 (blocking): Post-scan enrichment must sync DeviceInfo objects and refresh all dependent views
When mesh/mDNS/DHCP/NetBIOS enrichment updates hostnames: (1) update `DeviceInfo.hostname` in-place in `_m1_result["devices"]`, (2) rebuild `_net_devices_table`, (3) call `_avail_worker.set_targets()` with fresh labels, (4) re-render topology last.

---

## Feature Wiring

### RULE-FW1 (blocking): Workers with set_targets() require inline target management UI, QSettings persistence, and app.py wiring
1. Inline add/remove form on the page (RULE-UX5 stack pattern).
2. Persist targets via QSettings key `"<feature>/targets"` as JSON array.
3. A `<thing>_changed = pyqtSignal(list)` signal on the page (e.g. `certs_changed`, `services_changed`).
4. In `app.py`: load saved targets on startup → `worker.set_targets()`; connect `<thing>_changed` → `worker.set_targets`.

### RULE-FW2 (blocking): Every REST API route must appear in rest_api_page endpoint reference in the same session
Add to `_ENDPOINTS` in `RestApiPage._update_endpoint_ref()` in the same session that adds the route to `modules/rest_api.py`.

---

## Hardware Plugins

> Written down 2026-12-05. These IDs have been cited in code since v2.1.13 but never had rule text.
> The rule bodies below describe what that code already does.

### RULE-PL1 (blocking): A plugin instance's identity is injected into its own module namespace — never shared through process-wide state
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

### RULE-PL3 (required): Adding or removing a plugin instance refreshes the Extend flyout immediately
When a plugin page is registered or removed, call `_reload_section("Extend", ...)` in the same
handler (`ui/plugin_page_mixin.py`). Without it the new item appears, or the removed one
disappears, only after the user closes and reopens the flyout. A just-added device looks like
it failed to register.

Enforced by `tests/test_plugin_page_mixin.py` (add, remove with Extend open, and remove with
another section open, asserted on the items the real `_FlyoutPanel` rendered).

### RULE-PL4 (blocking): Device-table enrichment must not depend on the mesh router being present
`ui/scan_enrichment.py::_apply_mesh_enrichment()` merges two independent sources: Deco/mesh
clients and plugin-reported clients. Its only precondition is a scan result. Never early-return
because the mesh map is empty: on a network with a plugin router and no Deco, that drops every
plugin-only row's vendor, device type and hostname. Build the merged plugin map before any guard.

Enforced by `tests/test_scan_enrichment.py::test_plugin_only_row_gets_vendor_and_device_type_from_oui`.

---

## Sprint Planning

### RULE-SPRINT1 (blocking): Use /sprint when starting or closing a sprint
When the user says "start sprint", "work on next sprint", or any variation: invoke `/sprint start`.
The skill runs `git log` first (hard gate), finds the active plan doc, and states the sprint scope.

When a sprint's work is complete: invoke `/sprint end`.
The skill confirms the RULE-SD1 5-item done checklist and updates the plan document
(mark ✅, add deferred notes, record next queue) before closing the session.

---

## Debugging & Troubleshooting

### RULE-DBG (blocking): Use /debug when investigating any crash or unexpected behaviour
Invoke `/debug` at the start of any debugging session. The skill enforces:
git diff first (hard gate) → stated hypothesis with mechanism → fix 1 → fix 2 →
two-attempt isolation if both fail → ghost window event filter for FOUC symptoms.

Never patch code before reading the diff. Never apply fix 2 if it is materially the same as fix 1.

### RULE-DBG2 (required): For "app is unresponsive" bugs, reach for `procdump -h` before writing custom instrumentation
When a bug's symptom is "the app hangs / freezes / stops responding" (as opposed to a crash
or a wrong-output bug), the fastest path to a real answer is a full memory dump captured at
the exact moment of the hang, analyzed with a real debugger — not a bespoke Python watcher
script reinvented per session.

**Preferred tool: Sysinternals ProcDump, hang-detection mode.**
```powershell
# Installs the whole Sysinternals suite (includes procdump) via winget, one-time:
winget install --id Microsoft.Sysinternals.Suite --accept-source-agreements --accept-package-agreements

# -h = use the OS's own IsHungAppWindow signal to trigger a dump automatically.
# -ma = full memory dump. -n 5 = capture up to 5 dumps (in case the hang recurs/oscillates).
procdump64.exe -accepteula -ma -h -n 5 <pid> <dump_folder>
```
Then reproduce the bug normally. ProcDump captures a full dump the instant Windows marks
the window as hung — no custom polling loop, no manual timing, no race to catch it in time.

**Analyze with `cdb.exe`** (Windows Debugging Tools, often already present at
`C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe` if Windows SDK / WDK is
installed):
```powershell
cdb.exe -z <dump_file> -c "~*kb;q"     # stack trace for every thread
```
Even without Python-level debug symbols, the native call chain is usually enough to identify
the real blocking mechanism — e.g. distinguishing a kernel wait/socket read from expensive
synchronous Qt layout work from a COM call. Compare the stack across 2+ dumps: an identical
repeating pattern is strong confirmation you've found the real mechanism, not a one-off artifact.

**Why this beats a custom watcher+signal approach:** a hand-rolled watcher polling
`IsHungAppWindow` that fires `GenerateConsoleCtrlEvent` to force a `KeyboardInterrupt` does
**not** work reliably for PyQt6 apps — Qt's native C++ event loop (`QCoreApplication::exec()`)
doesn't regularly yield back to Python's signal-checking mechanism, so the interrupt never
lands on a catchable frame. Lead with the well-tested system tool; don't reinvent the
diagnostic every time a new hang is reported.

This generalizes beyond hangs: for crash-type bugs, `procdump -e` (dump on unhandled
exception) or the app's own `faulthandler` output is the equivalent move instead of custom
exception-hook instrumentation.

### RULE-DBG3 (required): Prefer live reproduction over static/log-only archaeology
When investigating a bug, launch the app, drive the actual flow, and watch it break before
reaching for logs, code reading, or static analysis alone. Static archaeology is a fallback
when live reproduction is genuinely not possible (e.g. CI-only failure), not the default
starting point.

### RULE-DBG4 (required): A memory-soak RSS metric must include every child process, not just the main PID — a single-process sample is structurally blind to any multi-process leak

**Mechanism.** `QWebEngineView` (Network Map's Interactive view) spawns a genuinely separate OS
process, `QtWebEngineProcess.exe` — confirmed live even under a headless/offscreen QPA
platform, for a trivial page with no real content. `tools/monkey_test.py` samples memory via
`self._proc.memory_info().rss` on the single main PID only (no `.children()` call anywhere in
the sampling code). A live repro
(`docs/spikes/network-map-bandwidth-worker-leak-repro.py`) drove 2,400 background updates into
a real `QWebEngineView` and measured **+107.72 MB in the child renderer process against only
+0.71 MB in the main process** — a real, unbounded, ~46 KB/push leak that every wild-soak
number collected to date was structurally incapable of seeing, because the harness never looks
past the main PID.

This is not specific to WebEngine — any future subprocess-based worker (a helper `.exe`, a
sandboxed plugin process, anything spawned rather than threaded) would be equally invisible to
the current sampling. A soak run reporting a flat/clean RSS trend proves only that the **main
process** stayed flat; it says nothing about children.

```python
# WRONG — blind to any leak inside a child process (tools/monkey_test.py, pre-fix)
rss = self._proc.memory_info().rss / (1024 * 1024)

# CORRECT — sums the main process and every descendant
def _total_rss_mb(proc: psutil.Process) -> float:
    total = proc.memory_info().rss
    for child in proc.children(recursive=True):
        try:
            total += child.memory_info().rss
        except psutil.NoSuchProcess:
            pass  # child exited between children() and memory_info() — skip, not fatal
    return total / (1024 * 1024)
```

Applies to any future memory-soak or leak-repro script, not only `monkey_test.py` — check
`proc.children(recursive=True)` before trusting a single-PID RSS number as "the app's memory."

### RULE-DBG5 (blocking): A fix that adds a preferred path plus a fallback is not shipped until something populates the field the preference branches on — and a test that hand-supplies that field cannot tell you whether anything does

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

### RULE-DBG6 (required): A "was this written by a fixed build?" marker must be a timestamp that ADVANCES on every guarded start — a write-once marker cannot see an older build writing after it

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

---

### RULE-ID1 (blocking): An IP address is a lease, not an identity — when a MAC is in hand, never write `ip or mac`; that expression prefers the ambiguous key over the exact one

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

### RULE-ALERT1 (blocking): A "newest alert per rule" pick over alert history must skip resolution alerts

**Mechanism.** A resolution ("back to normal") is stored under the *same* `rule_name` as the
problem it closes, marked `is_resolution=1` / severity `HEALTHY`. Picking the newest row per rule
across both returns the recovery as if it were the problem: What's Wrong? showed
"HIGH — Radio signal issue: Your modem's signal is back to normal." (2026-12-02). Pick the newest
non-resolution alert; use a *later* resolution only to mark that problem recovered.

```python
if alert.get("is_resolution") or alert.get("severity") == "HEALTHY":
    resolved_ts[rule] = max(resolved_ts.get(rule, 0), ts)   # context, never the problem
```

Enforced by `tests/test_root_cause_correlator_alerts.py` (recovery-alert regressions).

---

## Network Info Contracts

### RULE-NET1 (blocking): `net_info["gateway"]`/`["gateway_mac"]` are `Optional[str]` — never chain a string method straight off `.get(key, default)`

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

### RULE-NET2 (blocking): Classify "did not answer" vs "rejected" by the exception's CAUSE CHAIN, not its outer type — a library can wrap a transport error in its own exception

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

## Windows Platform Rules

### RULE-WIN1 (blocking): No subprocess with PIPE on Windows startup paths
`subprocess.check_output()` / `capture_output=True` on startup causes `STATUS_ACCESS_VIOLATION` (Win32 HANDLE race in `_readerthread`).

Required alternatives:
- Local IPs/masks/speed → `psutil.net_if_addrs()` + `psutil.net_if_stats()`
- Gateway/DNS/DHCP → `winreg HKLM\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\{GUID}`
- Gateway MAC → `ctypes.windll.iphlpapi.SendARP()`

Never reintroduce subprocess PIPE in `get_network_info()`, `get_dhcp_info()`, or `get_interface_details()`.

### RULE-WIN2 (blocking): Claiming HTMAXBUTTON means owning the full NC message set
Returning `HTMAXBUTTON` from `WM_NCHITTEST` while leaving Windows to handle the button's
mouse messages leaves it half-driving a caption button we draw ourselves. Intercept
`WM_NCMOUSEMOVE`, `WM_NCLBUTTONDOWN` and `WM_NCLBUTTONUP` (`wParam == HTMAXBUTTON`) and
`WM_NCMOUSELEAVE` too — never a partial implementation covering only `WM_NCHITTEST`.

The window must also actually *have* a caption before you claim one (RULE-WIN9): on the
frameless `WS_POPUP` this crashed with `STATUS_ACCESS_VIOLATION` / `0x8001010d`. The correct
window shape is `ui/native_chrome.py`.

Enforced by `tests/test_native_chrome.py` (handled-message-set completeness + an AST guard
that the native callback touches zero Qt objects).

### RULE-WIN3 (blocking): Qt test files must never create QApplication at module level
Creating `QApplication` at module import time (collection phase) bypasses conftest.py's session fixture and can cause cumulative C-level heap/stack corruption (`STATUS_STACK_BUFFER_OVERRUN`) that surfaces hundreds of tests later.

```python
# WRONG — runs at import time before any fixture
_app = QApplication.instance() or QApplication(sys.argv + ["-platform", "offscreen"])

# CORRECT — conftest.py owns the session QApplication; just import the class
try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    pytest.skip("PyQt6 not available", allow_module_level=True)
```

`conftest.py` provides a session-scoped `qt_app` fixture (autouse=True). All test files that need `QApplication` must use `QApplication.instance()` at call time, not store it at module level.

### RULE-WIN4 (blocking): Qt widgets in tests must use deleteLater() — never rely on Python GC
When a Qt widget goes out of scope at test end, Python's refcounting calls the C++ destructor
*immediately and synchronously*. On Windows this can corrupt the Qt event loop's internal
state, causing `STATUS_STACK_BUFFER_OVERRUN` 400+ tests later.

```python
@pytest.fixture
def my_widget():
    w = MyWidget()
    yield w
    try:
        w.deleteLater()
    except RuntimeError:
        pass
    app = QApplication.instance()
    if app:
        for _ in range(3):
            app.processEvents()
```

For widgets with `QFileSystemWatcher`, `QTimer`, or OS-level background threads: stop those
resources BEFORE `deleteLater()` (e.g. `w._tick_timer.stop()`; mock `QFileSystemWatcher` in
test setup to prevent real file-watching threads).

**Never** delete Qt widgets by letting them go out of scope or calling the C++ destructor
directly. **Always** `deleteLater()` followed by `processEvents()`.

### RULE-TP4-DASH (blocking): No pytest-collected test may construct a real Dashboard in-process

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

### RULE-T8 (blocking): Tests must never reach the developer's real QSettings — the redirect is installed before production code imports, and subprocess children install it themselves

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

### RULE-GATE1 (blocking): A green test suite must be proven by a summary line — an exit code alone cannot distinguish "all passed" from "the process died before finishing"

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

### RULE-WIN5 (blocking): Never use unparented QTimer.singleShot(n, self.method) anywhere in a widget — use a parented QTimer
`QTimer.singleShot(n, slot)` creates a standalone timer with **no Qt parent**. If the widget is
deleted before the timer fires (fixture teardown, rapid navigation, or test cleanup faster than
`n` ms), the timer fires on a zombie C++ object, raises uncaught `RuntimeError` through the
Qt C++ timer callback machinery, and corrupts the heap. The crash surfaces as
`STATUS_STACK_BUFFER_OVERRUN` hundreds of tests later — not at the callsite. This rule applies
to every method in a widget class, not only `__init__`.

```python
# WRONG — unparented; fires on zombie if widget is deleted within n ms
def _set_status(self, msg):
    self._status_label.setText(msg)
    QTimer.singleShot(5000, lambda: self._status_label.setText(""))  # fires on zombie!

# CORRECT — parented QTimer is auto-destroyed when the widget is deleted
def _set_status(self, msg):
    self._status_label.setText(msg)
    _t = QTimer(self)
    _t.setSingleShot(True)
    _t.timeout.connect(lambda: self._status_label.setText(""))
    _t.start(5000)
```

This rule applies to **any delay**, including 0 ms. `QTimer.singleShot(0, slot)` is equally
dangerous because `processEvents()` in test teardown can fire it before the `deleteLater()`
deferred-delete event is processed.

`QTimer.singleShot(n, slot)` **is safe** in:
- `showEvent` / `closeEvent` handlers (widget is alive when shown; timer is short-lived)
- Transient UI feedback slots (e.g., reset a button label after 2 s) where the lambda
  captures only local widget references and uses a defensive `try/except RuntimeError`

**Enforcement:** grep-check before committing to catch any new violations:
```powershell
# Flag any QTimer.singleShot that binds to self — all must be parented QTimer(self)
Select-String -Path ui -Include "*.py" -Recurse -Pattern "QTimer\.singleShot\(.*self\."
```
Any hit outside a `showEvent`/`closeEvent` body must be converted to a parented `QTimer(self)`.

### RULE-WIN6 (blocking): Test fixtures must patch ALL persistent-storage readers for the page under test
When monkeypatching a page's storage functions, patch **every** function that reads from
QSettings, the filesystem, or any other persistent store — not only the ones the test body
obviously exercises. A missed reader can silently pull in real device data from the developer's
machine, causing `__init__` to spawn timers/workers that outlive fixture teardown and corrupt
the heap during unrelated tests.

**Checklist:** search `__init__` and everything it calls at construction time for any
`_load_`/`_read_`/`_fetch_`/`get_` function touching QSettings or the filesystem; patch each
to a safe empty value; also patch `QFileSystemWatcher` and any auto-started `QThread`/worker.

```python
# WRONG — _load_instances not patched; real QSettings data spawns 3-second timers
monkeypatch.setattr("ui.pages.hardware_integration_page._load_paths", lambda: [])

# CORRECT — all readers patched; __init__ constructs with a clean slate
monkeypatch.setattr("ui.pages.hardware_integration_page._load_paths",     lambda: [])
monkeypatch.setattr("ui.pages.hardware_integration_page._load_instances", lambda: [])
monkeypatch.setattr("ui.pages.hardware_integration_page._load_last_result", lambda _: None)
```

QObject subclasses that are **not** QWidget (e.g. `QThread`, `GuidedTour`) are invisible to
`topLevelWidgets()` and escape `conftest._flush_qt_events` — track them explicitly and call
`deleteLater()` + 3× `processEvents()` in `teardown_method` or the fixture finaliser.

### RULE-WIN7 (blocking): Never call `.setVisible(...)` / `.show()` on a freshly-constructed widget before it is added to its layout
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

### RULE-WIN8 (blocking): Reassigning the Python handle to a parented widget does NOT free the old one — delete it explicitly before replacing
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

### RULE-WIN9 (blocking): Never claim a native window capability the window's Win32 style does not actually have

**Mechanism / trap:** `Qt.FramelessWindowHint` does not produce "a normal window without
decoration" — it produces a bare **`WS_POPUP`** with **no `WS_CAPTION`, no `WS_SYSMENU`, no
`WS_THICKFRAME`, no `WS_MIN/MAXIMIZEBOX`** (measured on the live app,
`docs/spikes/window-snap-subclass.md`). Windows then genuinely does not consider it a
maximizable, snappable, caption-bearing window — even `showMaximized()` leaves
`GetWindowPlacement().showCmd == SW_SHOWNORMAL` and `IsZoomed() == False`, because Qt fakes
maximize by *resizing the popup to the work area*.

Answering a native hit-test with a value that asserts a capability the style lacks — the
canonical case is returning **`HTMAXBUTTON`** (i.e. "the cursor is over a *caption button*")
from `WM_NCHITTEST` on a captionless `WS_POPUP` — drives Windows' caption-button / Snap-Layout
machinery against a window that has no caption. That is an invalid state inside DWM/Shell, and
it surfaces as a **native SEH fault** (`0x8001010d RPC_E_CANTCALLOUT_ININPUTSYNCCALL`) when it
happens inside an input-synchronous `SendMessage`. No Python `try/except` can catch it; it is
not a Python exception. Hardening the *callback* cannot fix it — the callback is not the bug,
the **window** is malformed.

```python
# WRONG — HTMAXBUTTON on a window whose style has no WS_CAPTION/WS_SYSMENU
self.setWindowFlags(Qt.WindowType.FramelessWindowHint)   # -> WS_POPUP
...
if msg == WM_NCHITTEST and over_max_button():
    return HTMAXBUTTON          # lies to DWM; Snap Layouts faults

# CORRECT — keep a REAL window, just stop Windows painting the frame
# (what VS Code/Electron, Windows Terminal and Chrome all do)
#   keep WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MIN/MAXIMIZEBOX
#   handle WM_NCCALCSIZE (wParam=TRUE -> return 0) so the client area covers
#   the whole window: the frame stops being DRAWN but every native behaviour
#   it carries (snap, drag, resize, Alt+Space, shake) is preserved.
```

Corollary: the native callback must touch **zero Qt objects**. Cache any needed widget
geometry on `resizeEvent`/`moveEvent` and use `GetCursorPos`, not `QCursor.pos()` — a ctypes
callback that blocks acquiring the GIL inside a synchronous `SendMessage` is its own route to
`IsHungAppWindow`.

Before asserting any native capability, verify the style actually carries it:
`GetWindowLongW(hwnd, GWL_STYLE)` and check the bit. Related: RULE-WIN2 (never ship a partial
NC-message implementation).

### RULE-WIN10 (blocking): UIAutomationCore must be warmed up at startup — and `0x8001010d` is not always a malformed window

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

### RULE-WIN11 (blocking): Declare `restype`/`argtypes` on every ctypes call that passes or returns a HANDLE or pointer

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

### RULE-WIN12 (blocking): A startup native window-placement call must land in the narrow window AFTER showMaximized() and BEFORE _splash.close() — never before, never deferred past the reveal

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

### RULE-WIN13 (blocking): A stored QThread handle must guard every post-finish call with try/except RuntimeError — `finished.connect(deleteLater)` destroys the C++ object out from under it

**Mechanism.** Wiring `worker.finished.connect(worker.deleteLater)` is the standard one-shot
worker cleanup pattern (used by `AutostartWorker` and others) — but `deleteLater()` destroys
the C++ `QThread` object as soon as the event loop next processes its deferred-delete event,
which can be well before the widget that started the worker does anything else. If that widget
cached the worker on `self` (`self._autostart_worker = worker`) and never clears the attribute
once `finished` fires, the Python wrapper survives as a **dangling handle** — `self._x is not
None` stays true forever, but any method call on it (`isRunning()`, `wait()`, any slot) raises
`RuntimeError: wrapped C/C++ object of type X has been deleted` the moment the user re-triggers
the same action.

This shipped live in a Microsoft Store build: `ui/pages/settings_cards.py`'s
`_start_autostart_worker()` guarded re-entry with `if existing is not None and
existing.isRunning(): return`, correct in shape but missing the deletion guard — toggling
"Start NetSentinel automatically" a second time (any time after the first worker's `finished`
had already run) crashed with an unhandled-error dialog on every subsequent toggle.

```python
# WRONG — existing may be a dangling handle; isRunning() dereferences dead C++ state
existing = getattr(self, "_autostart_worker", None)
if existing is not None and existing.isRunning():
    return  # a query/set is already in flight; let it finish

# CORRECT — mirrors the existing settings_page.py::_flash_saved() convention
# for the identical mechanism on a QTimer handle
existing = getattr(self, "_autostart_worker", None)
if existing is not None:
    try:
        if existing.isRunning():
            return  # a query/set is already in flight; let it finish
    except RuntimeError:
        pass  # prior worker's C++ object already deleted via finished -> deleteLater()
```

Applies to any `self._x = worker` pattern where `worker.finished.connect(worker.deleteLater)`
(or an equivalent auto-cleanup) is wired and the handle is read again later without first
re-assigning it. Regression coverage: `tests/test_settings_startup_card.py::
test_toggle_after_prior_worker_deleted_does_not_raise`.

### RULE-WIN14 (blocking): A native `ShowWindow(SW_RESTORE)` that bypasses Qt's `showNormal()` leaves the QWidget's `isVisible()` stuck False — re-sync in `changeEvent()` or the window comes back blank with no accessibility tree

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

---

### RULE-WIN15 (blocking): Every page that starts a background worker/timer on `showEvent()` must stop it in `hideEvent()` — a `QStackedWidget` page switch does not free anything on its own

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

---

### RULE-WIN16 (blocking): A single-instance guard must use an atomic OS primitive as the gate — a client-probe-then-become-server dance has a TOCTOU race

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

---

### RULE-WIN17 (blocking): A reusable animated widget must own its own hideEvent/showEvent pair — embedding it in a second page does not double up review of the first page's lifecycle handling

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

---

### RULE-WIN18 (blocking): Never start a repeating `QTimer` from a page's `__init__` — every lazy page is constructed at startup whether or not the user ever opens it, and a never-shown widget receives no `hideEvent`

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

---

### RULE-WIN19 (blocking): A last-resort error handler must name its encoding and catch `Exception` — `UnicodeEncodeError` is a `ValueError`, so an `OSError`-only guard lets it escape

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

### RULE-WIN20 (blocking): Never construct a QWidget from `sys.excepthook` — PyQt routes worker-thread exceptions through it, and building a dialog there is undefined behaviour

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

### RULE-WIN21 (blocking): `subprocess(text=True)` decodes with the ANSI codepage while console tools emit the OEM codepage — always name `encoding=`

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

### RULE-WIN22 (blocking): A loop increment read from QSettings must be clamped positive before it is used — on the GUI thread an unclamped one is a hang, not a slow function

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

### RULE-WIN23 (blocking): Parse Windows console output by untranslated STRUCTURE, never by English labels — and a default that means "bad" must not be reachable by a parse miss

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

### RULE-WIN24 (blocking): A replacement for `sys.stderr`/`sys.stdout` must name `encoding=` and `errors=` — it is process-lifetime, and the ANSI codepage cannot represent the characters that appear in its own paths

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

### RULE-WIN25 (blocking): A long-lived UDP receive loop must treat `ConnectionResetError` as a per-iteration event — an `except` outside the `while` turns one stray ICMP into a permanent silent outage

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

---

### RULE-WIN26 (blocking): Every entry point must install the console codec AND harden its own stdio — a fix defined at one entry point's module scope protects only that binary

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

---

### RULE-WIN27 (blocking): A plain `threading.Thread` in `ui/` may touch Qt only by emitting a signal — and a callback handed to a `modules/` function runs on the thread that calls it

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

---

### RULE-WIN28 (blocking): A GUI-thread drain of a cross-thread queue takes a bounded batch per tick — and a per-packet producer must deduplicate at the source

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

### RULE-WIN29 (blocking): Time a network probe with `time.perf_counter()` — `time.monotonic()` ticks every ~15.6 ms on Windows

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

---

## QSettings State Hygiene

### RULE-QS1 (blocking): Never gate data access on QSettings-persisted mode — use always-populated sources
Code that branches on a QSettings-restored value to decide which data source to read silently misbehaves on fresh installs. Use `_nav_item_labels` (always populated) rather than `_nav_sections` (mode-dependent).

### RULE-QS2 (required): Works in winget release but fails locally = QSettings state divergence
Diagnostic: `Remove-Item "HKCU:\Software\NetSentinel" -Recurse -Force` to reproduce clean-install state. If bug disappears, apply RULE-QS1.

---

## Startup / DWM Compositing

### RULE-STARTUP1 (blocking): Startup show sequence — showMaximized() during construction, geometry fix after, atomic reveal at splash close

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

### RULE-STARTUP2 (blocking): Every QApplication.setStyleSheet() call must be wrapped in _suspend_repaints()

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

### RULE-TM1 (blocking): tracemalloc must trace 1 frame and be activated inside the event loop, never inline before app.exec()

The `NETSENTINEL_TRACEMALLOC=1` path in `app.py main()` (set by `tools/monkey_test.py
--tracemalloc` for the multi-hour memory soak) must obey two constraints:

1. **`tracemalloc.start(1)` — 1 frame only.** `start(N)` captures an N-frame Python
   traceback on *every* allocation; cost scales with N. The snapshot loop groups by
   `"lineno"` (`statistics("lineno")` / `compare_to(..., "lineno")`), which uses only the
   TOP frame — so extra frames are pure overhead with an identical leak report. The old
   `start(25)` slowed the process ~7×.
2. **Activate via `QTimer.singleShot(3000, _activate)` — never inline.** The window's first
   paint/layout storm runs once `app.exec()` starts pumping events. Starting tracemalloc
   *before* `app.exec()` means that whole storm runs under allocation tracing. With `start(25)`
   this dragged window-appear time from ~11 s to ~78 s — **past `monkey_test.py`'s 60 s connect
   timeout**, so every `--tracemalloc` soak phase died at launch with exit 2 ("Timed out waiting
   for window") and the hours-long soak never ran. The snapshot loop's own 60 s warmup means a
   3 s deferral loses no leak data.

Symptom to recognise: soak phases exit 2 with an empty `monkey_summary.json` while the
non-tracemalloc coverage sweep connects fine. Verify a fix by launching with
`NETSENTINEL_TRACEMALLOC=1` and confirming the window appears in ~11 s (not ~78 s) and CPU
settles to idle after it shows.

---

## Icon & Brand Assets

### RULE-I1 (blocking): Never hand-edit PNG or ICO icon files — regenerate via generate_icons.py
```powershell
python generate_icons.py
```
All assets in `assets/icons/` are programmatically generated. Hand edits are overwritten on next build.

### RULE-I2 (required): Icon design language must stay consistent — hexagon, shield, blue/cyan palette
Pointy-top hexagon · white shield inside · `#0078D4` fill · `#005A9E` border · `#00B4D8` cyan ripples at ≥48 px · transparent background for tiles · no gradients, no shadows, no emoji.

### RULE-I3 (required): Top-bar brand icon must use netsentinel.png — never a letter fallback in production
Use PyInstaller-aware path: `Path(sys._MEIPASS) if frozen else Path(__file__).parent.parent`.

### RULE-I4 (blocking): Flyout item prefix icons must be geometric Unicode — never emoji
The prefix character in each flyout item label (the string passed to `_nav_add_rail_item()`) must be a geometric Unicode symbol. Emoji render inconsistently across Windows versions.

Use: `■ □ ▲ △ ● ○ ◆ ◇ ▶ ▷ ⬡ ⬢ ≡ ⌕ ⊕` etc.

This rule covers **flyout item labels only**. Rail section icons (the 48 px permanent-rail buttons) are governed by RULE-25 (Lucide SVG).

---

## Source File Encoding

### RULE-ENC1 (blocking): Python source files must be saved as UTF-8 — never open and resave in Windows-1252
Mojibake occurs when a UTF-8 file is opened by an editor that defaults to Windows-1252/Latin-1,
misreads the multi-byte sequences as individual characters, and resaves — turning —, →, ·, ⚠,
emoji, etc. into garbled sequences (`â€"`, `â†'`, `ðŸŒ™`...).

**Two classes, and only one is recoverable.**

1. **Reversible (double-encoded).** The bytes survive, merely reinterpreted: `—` → `â€"`. The
   original is recoverable, and the garbled form carries a *signature* a pattern matcher can
   detect (`Ã…`, `â€`, `ðŸ` prefixes).
2. **Lossy (destroyed).** A conversion that cannot represent the character replaces it with
   **U+FFFD REPLACEMENT CHARACTER** (`�`, bytes `EF BF BD`). The original byte is **gone** —
   unrecoverable from the file *or from git if the file was committed already corrupted*. The
   file stays valid UTF-8, so it imports, parses, lints, and tests clean.

**Why class 2 needs its own detector:** U+FFFD has no signature to match — the information that
would form one is exactly what was destroyed. A pattern list tuned for class 1 is *structurally
blind* to class 2, not merely incomplete. This shipped three `QPushButton("�")` dismiss
buttons on the Home page for 20 releases (v2.1.13 → v2.1.33): the file was born corrupted, and
`test_source_encoding.py` passed green the whole time. The buttons were styled via
`qss_dismiss_button()` — transparent, borderless — so the glyph was their *only* affordance, and
each sat on a `setVisible(False)` strip that UIA chaos runs can never reach.

**Corollary — never "repair" U+FFFD by guessing silently.** There is no round-trip. Restore from
in-file convention (sibling widgets, RULE-I4) and say in the session that the value is an
inference, not a recovery.

**Prevention:**
- Always save `.py` files as UTF-8 (VS Code default `"files.encoding": "utf8"`)
- Never open source files in Notepad on Windows 10 and earlier (ANSI/cp1252 default)
- `git config core.autocrlf` should be `true` (Windows) or `input` (macOS/Linux)
- Re-read a file with the Read tool before Edit if any external process may have touched it
  since the last Read — a stale cache silently overwrites external repairs (RULE-ENC2)
- Never decode source with `errors='replace'` in tooling — it *manufactures* U+FFFD from invalid
  bytes and turns a hard failure into a silent corruption. Use `errors='strict'`.

**Detection:** `python -m pytest tests/test_source_encoding.py -v` before committing — covers
both classes (class 2 via `test_no_replacement_char_in_ui_string_literals`).

**Fix (class 1 only):** re-encode the garbled characters as cp1252 bytes, then decode as UTF-8:
```python
garbled = 'â€"'                                      # garbled em dash
fixed   = garbled.encode('cp1252').decode('utf-8')   # -> '—'
```

### RULE-ENC2 (blocking): Re-read any file before editing it if an external process may have modified it
The Edit tool applies changes against the agent's cached file content and writes the full
modified buffer back to disk.  If any external process has modified the file since the last
Read — another chat session, `fix_encoding.py`, a git operation, a linter — the Edit will
silently overwrite those external changes.

**This is how encoding repairs get undone:** fix_encoding.py repairs a file, but the agent's
context still has the pre-repair version. The next Edit call writes the old content + the
change, discarding the fix.

**Rule:** Before calling Edit on any file, call Read on it first (even if you have read it
earlier in the session) when any of these conditions are true:
- Another chat session or tool has been running concurrently
- A repair or formatting tool (`fix_encoding.py`, `black`, `isort`, etc.) was run
- A git operation (`checkout`, `reset`, `rebase`) has occurred
- The user mentions the file was just fixed or changed externally

```python
# Wrong — stale context may overwrite external repairs:
Edit(file="ui/pages/home_page.py", old_string="...", new_string="...")

# Correct — re-read first to refresh context:
Read("ui/pages/home_page.py")   # even if read earlier in the session
Edit(file="ui/pages/home_page.py", old_string="...", new_string="...")
```

After any repair tool runs, also verify with `python -m pytest tests/test_source_encoding.py -v`
before proceeding to ensure the repair is intact.

### RULE-ENC3 (blocking): PowerShell must never write Python source files with a UTF-8 BOM
Windows PowerShell 5.1 writes UTF-8 with BOM (`EF BB BF`) when you use `Set-Content`,
`Out-File`, or `[System.IO.File]::WriteAllText` without explicit encoding. A BOM at the start
of a `.py` file causes `ast.parse` to raise `SyntaxError: invalid non-printable character
U+FEFF`, which silently empties the import set in `test_style_token_imports.py`.

**Never use PowerShell to write Python source files in general.** When forced to (e.g.
regex-replacing a problematic character), strip any BOM immediately afterward:

```powershell
# Strip UTF-8 BOM from a Python source file written by PowerShell
$bytes = [System.IO.File]::ReadAllBytes('path/to/file.py')
if ($bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF) {
    $nobom = $bytes[3..($bytes.Length-1)]
    [System.IO.File]::WriteAllBytes('path/to/file.py', $nobom)
}
```

Then verify the file still parses:
```powershell
python -c "import ast; ast.parse(open('path/to/file.py', encoding='utf-8').read()); print('OK')"
```

And re-run `test_style_token_imports.py` to confirm no false-positive "missing import" failures.

---

## APM Source File Hygiene

### RULE-APM1 (blocking): Never edit `.claude/rules/` directly — edit `.apm/instructions/` only
Everything under `.claude/rules/` (read by Claude Code) is a **generated output**.
It is regenerated by `apm install` + `apm compile` — automatically via the
PostToolUse hook in `.claude/settings.json` whenever `apm.yml` or any
`.apm/instructions/*.md` file is edited, and again on every `bump_version.py` run.
Any edit to a generated file is silently overwritten on the next compile.

`apm.yml` `targets:` is `claude` only — this project does not use Copilot or
Gemini, so `AGENTS.md`, `GEMINI.md`, and `.github/instructions/` are not
generated and must not be recreated or checked in.

`CLAUDE.md` is **no longer used** — current APM does not generate it (Claude Code
reads `.claude/rules/` directly). Do not recreate a root `CLAUDE.md`; it would
duplicate the rules into context twice.

**The canonical source files are:**
```
.apm/instructions/architecture.instructions.md        ← architecture rules, file layout, nav patterns
.apm/instructions/development-rules.instructions.md   ← RULE-*, commit gate, testing, Windows rules
.apm/instructions/project-vision.instructions.md      ← product goals, features, backlog
.apm/instructions/session-workflow.instructions.md    ← plan-first, stability covenant, source precedence
.apm/instructions/changelog.instructions.md           ← CHANGELOG.md / README.md entry format
.apm/instructions/tests.instructions.md               ← URL-assertion, scaling-guard, LOC-budget, coverage-ratchet conventions
```

To regenerate manually: `apm install && apm compile --clean`.

**Diagnosis:** If you edited a rule and the change disappeared, you edited a
generated output. Make the change in the matching `.apm/instructions/` file instead.

---

## Process Quality

### RULE-REQ1 (blocking): Every feature must define measurable acceptance criteria before implementation starts

Before writing a single line of code, write the done-state as a numbered list of observable
outcomes. Vague requirements ("add onboarding", "improve the Network Map") have no finish line
and will be rebuilt indefinitely.

**Required format:**
```
Feature: <name>
Done when:
  1. <specific observable outcome — widget state, log line, or user action>
  2. <second outcome>
  3. Verified in live app with [QSettings key / flag / condition] reset to simulate clean state.
```

### RULE-REQ2 (blocking): Do not start a replacement/redesign of an existing feature without a written failure report

If an existing implementation is being replaced, write one paragraph stating:
- what specifically fails (user can't do X, test Y fails, crash in scenario Z)
- what was tried to fix it
- why replacement is the right response vs. iterating

This prevents "rewrite because it feels incomplete" replacing "rewrite because criterion 3 is
unachievable with the current design."

### RULE-SPIKE1 (blocking): Platform-specific or low-level API features require a spike document before implementation

Any feature that touches: Windows native APIs (`nativeEvent`, `ctypes.windll`, `winreg`,
`WM_*` messages), PyInstaller frozen-exe behaviour, or OS-level packaging (MSIX, AppxManifest)
requires a spike document written to `docs/spikes/<feature>.md` before the first implementation
commit.

**Minimum spike content:**
1. What Windows API / constraint is involved
2. Known incompatibilities with PyInstaller frozen exe (check this explicitly)
3. PyQt6-specific constraints (frameless windows, QApplication state, nativeEvent side effects)
4. Proof-of-concept result: works / doesn't work / deferred

**Do NOT implement platform-specific features without completing the spike first, even if the
implementation feels obvious.**

### RULE-SPIKE2 (blocking): If a platform feature has already been reverted once, it requires a spike document before the next attempt

A revert is evidence that the constraints were not fully understood at implementation time.
The second attempt must open with a spike document that explains why this attempt will not
hit the same constraint.

Pattern to check in git log before re-attempting:
```powershell
git log --oneline | Select-String "revert.*<feature-name>"
```
If any revert exists, the spike document is mandatory.

### RULE-NAV-RENAME (blocking): Nav label renames require a 3-step migration — never rename in-place

The nav system routes pages by string label (`_nav_rail_go_to("Label")`). A rename that
updates the definition but not all callers silently creates dead navigation paths — no
type error, no test failure, just a broken link.

**Mandatory rename protocol:**
1. Add the new label to `_build_pro_nav()` alongside the old one (two entries temporarily).
2. Find and update every caller: `_nav_rail_go_to`, `navigate_to` signals, `_PAGE_HELP` keys,
   `_FEATURES` entries in `discover_data.py`, help text, README.
3. Remove the old label entry from `_build_pro_nav()`.
4. Run `python -m pytest tests/test_nav_completeness.py -v` to confirm no orphans.

Never skip step 1 — the two-entry temporary state is what makes step 2 safe to verify
before step 3 removes the safety net.

### RULE-T7 (blocking): Every UI page feature must have one behavioral integration test

Unit tests on module functions and worker lifecycle tests do not catch behavioral regressions
in running UI pages. For every substantive new UI feature, add one test that:

1. Instantiates the page (or a mock of the dashboard)
2. Injects realistic mock data (the same data shape the worker would emit)
3. Calls the slot/method that handles the data
4. Asserts a specific widget state (table row count, label text, stack index, node count)

```python
# Example: Network Map — nodes appear after scan result
def test_network_map_shows_nodes_after_scan(qt_app, monkeypatch):
    page = NetworkMapPage(store=mock_store)
    devices = [DeviceInfo(ip="192.168.1.1", mac="aa:bb:cc:dd:ee:ff", ...)]
    page.on_scan_result({"devices": devices})
    assert page._node_count() == 1  # the page must expose a testable accessor
```

### RULE-STAB1 (required): Budget 20% of every sprint for stabilization of the previous sprint

The feat → fix → fix pattern repeats for every major feature area. Fix commits after a sprint
are not anomalies — they are predictable and preventable.

**Concrete rule:** When planning a sprint, if the previous sprint had 5 items, reserve 1 slot
explicitly for: running the 30-minute monkey test, fixing any failures it reveals, and adding
the behavioral test (RULE-T7) for the feature most likely to regress.

This is not "if there's time" — it is a scheduled slot. Skipping it means the next sprint
starts with unacknowledged debt that will surface as fix commits.

### RULE-EXP1 (required): Iterative or uncertain UI patterns must be gated behind a QSettings flag before shipping

When a UI feature is being actively redesigned (onboarding, tour flows, home page layout,
theme switching), implement the new version behind a `QSettings("experimental/<feature>", False)`
flag. The old implementation stays active by default. The new implementation only activates
when the flag is True.

```python
# In the page or mixin:
_use_new_onboarding = QSettings().value("experimental/onboarding_v2", False, type=bool)
if _use_new_onboarding:
    self._build_new_onboarding()
else:
    self._build_legacy_onboarding()
```

Only remove the flag and delete the old implementation after the new one passes RULE-REQ1
acceptance criteria verified in the live app.

### RULE-CHAOS1 (required): A clean 30-minute monkey session is required before every version bump

Random UI interaction at scale finds bugs unit tests cannot: cross-thread timing, focus-steal
edge cases, unexpected widget-lifecycle interactions. This is a required step, not optional —
Step 0 for version bumps specifically (not required for individual fix commits).

**Agent does not launch the session.** Ask the user to run it themselves and paste the
results: `tools/run_all_monkey_tests.ps1`, or `python tools/monkey_test.py --source --seed 99
--duration 1800` (covers all 62 pages at wild chaos level at least twice). Clean run → proceed
with `bump_version.py`. Crashes/hangs in the pasted results → fix them first, then ask for a
re-run before bumping.

### RULE-CHAOS2 (blocking): A control may be excluded from the monkey test ONLY for an app-lifecycle reason — never because clicking it crashed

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

### RULE-PACE1 (required): No more than 8 commits in a single day without a stabilization pause

High-velocity days correlate directly with increased fix density in the subsequent 2–3 days. When 8 commits are reached in a calendar day,
the mandatory next action is:

1. Run the full commit gate (Steps 1–3)
2. Run a 15-minute monkey test
3. Confirm no new CodeQL alerts: `git diff main -- '*.py' | grep -E "pass$|except Exception"` 

Only then continue with new feature work. This pause catches the regressions that pile up
when the write-commit loop is compressed below verification threshold.

### RULE-AH1-ENFORCE (blocking): File size limit is enforced in CI — raising the budget is not a valid fix

`test_module_loc.py` enforces the 780-line budget per module. When a file approaches the limit,
the correct action is to plan a split (extract a `_helpers.py` or `_mixin.py`), not to raise
the budget entry in `KNOWN_LARGE_MODULES`.

Raising the budget entry is only valid when:
- The file is a generated file (not editable)
- A split plan has been written and approved, with a target sprint to complete it
- The entry comment explains WHY the budget is being raised and WHEN it will be reduced

### RULE-QC3 (blocking): New nav pages must pass reachability tests before the feat commit

Before writing any `feat:` commit that includes a new page, run both:

```powershell
python -m pytest tests/test_nav_completeness.py -v
python -m pytest tests/test_systematic_coverage.py -v
```

Both must pass. These tests confirm:
1. The page label appears in `_build_pro_nav()` output with a widget assigned.
2. The page is reachable via `_nav_rail_go_to("Label")` at runtime.

Failing to do this produces orphaned pages that appear in the nav but are silently
unreachable — no type error, no crash, just a dead link.

### RULE-CI1 (blocking): Install a git pre-push hook that runs the commit gate

The commit gate (Step 1: ruff + import-lint + mypy) must run before code reaches
GitHub CI — not after. Install a pre-push hook once per clone by running this
in PowerShell at the repo root:

```powershell
# UTF8Encoding($false) = no BOM. A BOM before the `#!/bin/sh` shebang breaks
# the OS's ability to recognize the shebang at all (RULE-ENC3 is the same
# gotcha for .py files -- [System.Text.Encoding]::UTF8 always writes a BOM).
$content = "#!/bin/sh`nruff check . --select=F401,F811,F841 || exit 1`npython tools/check_import_lint.py || exit 1`npython -m mypy modules/ || exit 1`npython -m mypy modules/ --platform linux || exit 1`necho '[pre-push] gate passed.'"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText(".git/hooks/pre-push", $content, $utf8NoBom)
```

**Both mypy invocations are required — neither alone covers both branch sets.** The hook
runs on Windows; GitHub CI type-checks on Ubuntu. Windows-only ctypes symbols
(`ctypes.WinDLL`, `ctypes.WINFUNCTYPE`) exist in the Windows stubs but not the Linux ones,
so the native run reports `Success` on code CI will reject — this shipped a red CI on
v2.1.37's `modules/startup_task.py`. The `--platform linux` run mirrors CI; the native run
is what still checks the `sys.platform == "win32"` branches.

For the same reason, **never** set `platform = win32` in `mypy.ini` to make CI match local.
It silences the class (a clean 164 files) by making mypy treat every `sys.platform == "win32"`
test as always-true, which stops the macOS/Linux branches from being checked at all. Silence
individual Windows-only lines with `# type: ignore[attr-defined]` instead.

If the hook blocks a push: fix the violations — never use `git push --no-verify`.

A hook eliminates the discipline requirement — the gate runs automatically on every push
regardless of session context.

### RULE-CI2 (required): GitHub branch protection must require CodeQL to pass before merge

In GitHub repository settings → Branches → main → "Require status checks to pass before
merging", add the CodeQL workflow as a required check.

Once set, no push with open CodeQL alerts can be merged to main — eliminating the entire
category of `fix: resolve N CodeQL alerts` commits. This is a one-time repository
configuration, not a per-commit action.

If CodeQL is not already running, see `.github/workflows/codeql.yml`.

### RULE-SD1 (blocking): A sprint is "done" only when this 5-item checklist passes

A `feat:` commit is not the end of a sprint. Sprint done means all five pass:

1. `python tools/run_test_suite.py` — verdict `[PASS]` (RULE-GATE1; a bare
   `pytest | tail` cannot tell "all passed" from "died mid-run")
2. `python tools/debug_launch.py` — `window.show() called OK` present in log
3. `python -m pytest tests/test_nav_completeness.py tests/test_systematic_coverage.py -v` — new pages reachable
4. The behavioral integration test for the new feature (RULE-T7) exists and passes
5. State explicitly in session: "Verified in live app: [what was observed]" (RULE-T6)

Steps 1–2 are the existing commit gate. Steps 3–5 are sprint-specific additions the commit
gate does not cover. None can be skipped.

The commit gate verifies code quality; it does not verify feature correctness. Steps 3–5
cover the behavioral gap between "the code is clean" and "the feature works as described."

### RULE-TP4 (required): Write the prevention RULE before writing the fix commit

When a bug is discovered — in tests, in the live app, or via the monkey test — the sequence is:

1. Identify the root cause mechanism (not just the symptom).
2. Write a `RULE-*` entry in `.apm/instructions/development-rules.instructions.md` that
   captures: what the violation looks like, why it causes the bug, and the correct pattern.
3. Then write the fix commit.

Writing the rule first, while the failure is being actively debugged, produces mechanistic
rules ("X causes Y via mechanism Z"). Writing it after produces shallow rules ("don't do X").
Compare RULE-WIN5 — which explains the zombie C++ object corruption chain step by step — vs
a post-hoc rule that just says "use parented timers."

The technical mechanism is clearest during debugging. Writing the rule after the fact means
writing from memory, which produces shallower rules.

### RULE-SS1 (blocking): Every Security Audit result handler must call _nav_set_scan_state

The Security Overview Scan Status card, flyout dot badges, and rail button badge all read from
`_scan_registry`. If a scan result handler does not call `_nav_set_scan_state`, the page shows
"Never run" in the Scan Status card even after the scan completed — a silent mismatch between
actual scan state and displayed state.

**Required pattern in every `_on_*_result()` handler for a Security Audit scan:**
```python
def _on_syn_result(self, result):
    # ... populate table ...
    self._nav_set_scan_state(
        "Port Scan (TCP)",
        "fresh",
        ts=time.time(),
        verdict=f"{len(result.open_ports)} open ports",
    )

def _start_syn_scan(self):
    self._nav_set_scan_state("Port Scan (TCP)", "running")
    self._syn_worker.start()

def _on_syn_error(self, msg: str):
    self._nav_set_scan_state("Port Scan (TCP)", "error", error=msg)
```

**Label matching:** the string passed to `_nav_set_scan_state` must exactly match the entry
in `_AUDIT_SCAN_LABELS` in `security_overview_page.py` and the nav item label registered via
`_nav_add_rail_item()`. A mismatch produces a silent "Never run" row in the Scan Status card.

**Adding a new Security Audit scan tool:**
1. Add the exact nav label to `_AUDIT_SCAN_LABELS` in `security_overview_page.py` (adds a row to the Scan Status card).
2. If the scan needs no user-supplied host (can run automatically), also add it to `_AUDIT_SEQUENCE` in `security_overview_page.py` — this includes it in the "▶ Run Security Audit" coordinator. Currently only 2 scans qualify: Port Scan (TCP) and Exposed to Internet.
3. Wire `_nav_set_scan_state` calls in all three slots: start, result, error.

Enforcement: `tests/test_scan_status_labels.py` and `tests/test_nav_scan_badges.py` cover the
registry update logic. No automated test enforces that every audit handler calls this — rely on
code review and the fact that a missing call produces a visibly wrong "Never run" in the UI.

### RULE-ENFORCE1 (required): Rules that rely on agent memory or discipline fail — prefer tool enforcement

Documented rules are only effective when the agent reads them this session and time pressure
does not override them.

The only reliable enforcement is toolchain enforcement:

| Enforcement type | Reliability | Examples |
|---|---|---|
| CI gate (GitHub Actions) | High — blocks merge | CodeQL check, test suite |
| Pre-push hook (git) | High — blocks push | ruff, mypy (RULE-CI1) |
| Test suite assertion | High — fails CI | `test_nav_completeness.py`, `test_module_loc.py` |
| Rule text only (`.apm/instructions`) | Low — requires discipline | Most RULE-* entries |

When adding a new RULE-*: immediately ask "can this be enforced by a test or a hook?" If yes,
write the test/hook in the same commit as the rule. A rule with no enforcement mechanism is
documentation, not a gate.

Currently tool-enforced (high reliability):
- RULE-LINT1 → `ruff` in commit gate
- RULE-LINT5 → `tools/check_import_lint.py` + `tests/test_import_lint.py`, CI and RULE-CI1 pre-push hook
- RULE-LINT6 → `tools/check_import_lint.py` (`find_unused_global_violations`) + `tests/test_import_lint.py`, CI and RULE-CI1 pre-push hook; local-variable half via tightened `dummy-variable-rgx` in `pyproject.toml`
- RULE-LINT7 → `tools/check_import_lint.py` (`find_shadowed_import_violations`) + `tests/test_import_lint.py`, CI and RULE-CI1 pre-push hook
- RULE-UI2 → `test_toast_fits_message.py` (the real ToastManager path shows a long message in full, with and without an action button)
- RULE-AH1 → `test_module_loc.py`
- RULE-NAV1 → `test_nav_completeness.py`
- RULE-AX1 → `test_interactive_states.py`
- RULE-QSS1 → `test_qss_scoping.py`
- RULE-QSS2 → `test_qss_hex_alpha.py`
- RULE-QSS3 → `test_qss_recipe_adoption.py`
- RULE-QSS4 → `test_qss_widget_coverage.py` (class-level net + `_STYLING_CRITICAL_SUBCONTROLS` one level down) + `test_qss_derived_contrast.py` (fg/bg pairs derived from the real QSS, both themes) + `test_qss_tab_styling.py` (SMB-tabs pin)
- RULE-QSS5 → `test_home_ack_button_glyph.py` (label-width arithmetic + ink-pixel render under the real app stylesheet) + `test_spinbox_text_fit.py` (every fixed-width spin box's widest value fits its text area, measured natively)
- RULE-GATE1 → `test_run_test_suite.py` (canned-output classification of all five modes) + `tools/run_test_suite.py` as COMMIT GATE Step 2
- RULE-UX7 → `test_item_tooltip_wrap.py` (ratchet on `safe_tooltip` call-site count)
- RULE-ENC1 → `test_source_encoding.py`
- RULE-WIN3/5 → test suite heap corruption surfaces violations automatically
- RULE-WIN7 → `test_widget_visibility_order.py`
- RULE-WIN8 → `test_command_palette_leak.py` (palette toggle-reopen case) + `test_dialog_leak_guard.py` (general AST guard: no bare dialog `.exec()` anywhere in `ui/`) + `test_dialog_utils.py` (`run_dialog()` behavior)
- RULE-CHAOS2 → `test_monkey_chrome_coverage.py` (blacklist invariants + chrome-action coverage)
- RULE-TP4-DASH → `test_suite_completes.py` (AST guard + run-to-completion guards)
- RULE-DBG5 → `test_passive_observer.py` (the real `_record()` must emit an ARP-resolved MAC) + `test_scan_enrichment.py` (the IP fallback refuses ambiguous and offline rows) + `test_orphan_functions.py` (tree-wide sweep via `tools/check_orphan_functions.py`: shrink-only count of definitions only tests reference)
- RULE-DBG6 → `test_metric_store_schema.py::test_noop_guard_marker_advances_on_every_guarded_open`
- RULE-ID1 → `test_ip_identity_keying.py` (AST guard on `X.ip or X.mac`, shrink-only baseline) + `test_alert_engine.py` (ack on a shared address must not mute a co-tenant)
- RULE-WIN2 → `test_native_chrome.py` (NC-message-set completeness + no-Qt-in-callback AST guard)
- RULE-WIN10 → `test_uia_warmup.py` (AST guard that app.py calls the warmup + `monkey`-marked e2e)
- RULE-WIN11 → `test_store_update_flow.py` (raw `GetPackageFamilyName` code must be 122/15700, never 6)
- RULE-WIN12 → `test_app_settings.py` (placement-fix-before-showMaximized source-order guard)
- RULE-WIN13 → `test_settings_startup_card.py` (regression: toggle after prior worker's `deleteLater()` must not raise)
- RULE-WIN14 → `test_window_chrome.py` (regression: restore that leaves the QWidget hidden must re-show it)
- RULE-WIN16 → `test_single_instance.py` (real CreateMutexW round-trip) + `test_single_instance_race.py` (RED/GREEN regression)
- RULE-WIN17 → `test_protocol_canvas.py` (hide/show timer lifecycle, step + live mode, nested QStackedWidget propagation)
- RULE-WIN18 → `test_page_timer_lifecycle.py` (never-shown page has zero active timers; start-on-show/stop-on-hide via real QStackedWidget transitions; plus an AST coverage guard so a new page with a repeating timer cannot slip past the hand-maintained factory list)
- RULE-WIN19 → `test_crash_handler_encoding.py` (non-ASCII traceback must write, not raise)
- RULE-WIN20 → `test_crash_handler_encoding.py` (_fatal off the GUI thread constructs no widget)
- RULE-WIN21 → `test_subprocess_decoding.py` (text-mode gets a codec; bytes-mode untouched; caller wins)
- RULE-WIN22 → `test_scheduled_scan_next_run.py` (0/negative/non-numeric interval cannot hang or raise)
- RULE-WIN23 → `test_locale_independent_parsing.py` (sv-SE/es-BO/ru-RU/zh-CN/en-US ping, tracert, wlan, net view fixtures)
- RULE-WIN24 → `test_crash_handler_encoding.py` (the stderr replacement must carry a codec and never raise on an unrepresentable path)
- RULE-WIN25 → `test_receiver_reset_resilience.py` (a WSAECONNRESET must not end a syslog/SNMP/SSDP/mDNS listen loop)
- RULE-WIN26 → `test_subprocess_decoding.py` (AST guard: every entry point installs the codec and hardens stdio) + `test_console_codec.py` (behavioural, incl. a real redirected cp1252 child pipe) + `test_crash_net.py` (behavioural + per-entry-point crash-net wiring guard) + `test_app_logging.py` (behavioural + per-entry-point app-log wiring guard, incl. that it is configured after rotate_logs())
- RULE-WIN27 → `test_ui_thread_affinity.py` (AST guard: no widget write in a `threading` target in `ui/`) + `test_iot_thread_affinity.py` (behavioural: IoT writes land on the GUI thread; failure / Stop / restart states)
- RULE-STARTUP2 → `test_startup_repaint_guard.py` (AST guard: every QApplication.setStyleSheet() call is inside `_suspend_repaints()`)
- RULE-REL1 → `test_vt_scan.py` (classify() threshold boundaries) + `test_update_release_body.py` (status-aware rendering)
- RULE-W3 → `test_winget_pr_watch.py` (label routing, idempotency, no-false-claims) + `.github/workflows/winget-watch.yml` as the runtime gate
- RULE-W4 → `test_version_consistency.py` (version-resource/UPX/installer-metadata guards)
- RULE-R1b → `test_version_consistency.py::test_whats_new_version` + `bump_version.py::_preflight_whats_new()` (aborts the bump before any file is written)
- RULE-SURF1 / RULE-SURF2 (ratchet, not yet zero) → `test_error_surfacing_ratchet.py` via `tools/check_error_surfacing.py` (silent broad handlers, undefined toast kinds, scan labels without an error path — all shrink-only)
- RULE-A2 → `test_error_surfacing_ratchet.py` via `tools/check_error_surfacing.py` (raw exception sinks and exceptions passed as text, both held at zero) + `test_worker_error_catalogue.py` (wording budgets, every `WE.<NAME>` resolves statically, no unused entry)

Rules that should be converted to tool enforcement (future work):
- RULE-D2 → add startup assertion that crashes if a registered page has no `_FEATURES` entry
- RULE-T1 → add test that every `modules/*.py` has a corresponding `tests/test_*.py`
- RULE-T7 → add test that every `ui/pages/*.py` has at least one behavioral test referencing it

### RULE-GARDEN1 (required): When a rule gains a tool enforcer, compress its prose to a pointer in the same commit
These instruction files load into context every session, so prose has a recurring
cost. The moment a rule is backed by a CI gate, test, or hook, its long "how to fix"
explanation is redundant — the tool's failure message is the live instruction.

When you add or discover a test/hook that enforces a rule:
1. Trim that rule to **invariant + correct one-line pattern + "Enforced by `tests/<file>.py`"** — aim for ≤ 6 lines.
2. Move any detailed remediation steps into the test's assertion message, not the rule.
3. Add the rule to the "Currently tool-enforced" list in RULE-ENFORCE1.

**Exception — keep full prose for mechanism rules.** When the prose explains *why* a
bug happens (the corruption chain in RULE-WIN5, the HANDLE race in RULE-WIN1, the
mojibake/encoding mechanics in RULE-ENC1, the DWM timing in RULE-STARTUP1), that
explanation *is* the value and a test cannot replace it — leave it intact.

This rule is what keeps the de-bloat from regrowing: prune at the moment a rule
becomes tool-enforced, not in a periodic cleanup that never happens.
