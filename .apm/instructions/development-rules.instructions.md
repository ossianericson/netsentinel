---
applyTo: "**/*.py"
description: "Development rules and architectural constraints for NetSentinel. All RULE-* entries are blocking unless marked 'required'."
---

# NetSentinel — Development Rules for AI Agents

---

## Commits and releases

The commit gate (`/commit-gate`), the commit-permission phrases and RULE-GIT1 (no co-author
trailers) live in `session-workflow.instructions.md`, which loads for every file. Release,
version-bump and winget rules (RULE 11, RULE 20, RULE-BUMP*, RULE-R*, RULE-TAG1, RULE-REL1,
RULE-W*) live in `release.instructions.md`.

---

## Non-Negotiable Rules

### RULE-LINT1 (blocking): No unused imports or unused local variables
Every `.py` file must have no unused imports (F401) and no unused local variables (F841).
Enforce with: `ruff check . --select=F401,F811,F841` (install via `pip install ruff`).
It runs in commit gate Step 1, the RULE-CI1 pre-push hook and CI.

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
  imports mutually depend on each other. **CodeQL counts imports inside functions too**, even
  though they cannot cause a load-time cycle; the local checker sees only module-level imports,
  so a function-level cycle passes it and fails CodeQL after the push (v2.6.2:
  `utils.get_local_ip()` → `probe_settings` → `utils.get_app_data_dir`, alerts #1674/#1675).
  Before adding a function-level first-party import, check the target does not import you
  back; break a cycle by moving the shared helper into a leaf module with no first-party
  imports (e.g. `modules/app_paths.py`) and re-exporting it from the old home.

Pre-existing debt is grandfathered in `BASELINE_IMPORT_AND_IMPORT_FROM` — do not add new
entries; fix new violations instead (rename to `from <parent-package> import <leaf>`).

The checker's file list is `git ls-files` **plus** `git ls-files --others --exclude-standard`.
A list built from `git ls-files` alone cannot see a file until it is committed, so a new file's
violation passes commit gate Step 1 and `tests/test_import_lint.py` and fails only after the
commit (`c33221f`: `modules/chart_fonts.py`). Enforced by
`tests/test_import_lint.py::test_untracked_file_is_linted`.

### RULE-LINT6 (blocking): No CodeQL py/unused-global-variable in modules/, ui/, or workers/

Ruff's F841 never sees a module-level name that is assigned but never read. Fix new
violations — use the name, delete it, or add it to `__all__`; never add to
`BASELINE_UNUSED_GLOBALS`. Blind spot: a name referenced only through a string literal
(`monkeypatch.setattr("mod.NAME", ...)`) — grep the literal before baselining. The local checker
is looser than CodeQL (it counts a cross-file `from mod import _NAME` as a use and is
flow-insensitive), so a green local run does not prove the CodeQL scan is green.

Enforced by `find_unused_global_violations()` in `tools/check_import_lint.py` via
`tests/test_import_lint.py`, CI and the RULE-CI1 pre-push hook.

Detail: `docs/internal/rule-detail.md` § RULE-LINT6.

### RULE-LINT7 (blocking): An import inside an `if`/`try`/loop makes that name local to the WHOLE function — alias it, or it shadows the module-level name at every other use site

Python decides local-vs-global per function from any binding anywhere in its body, so a bare
`import logging` inside one branch makes `logging` local to the whole function; every other use
raises `UnboundLocalError` whenever that branch did not run — often inside an `except`, so the
code just silently never happens. Alias the conditional import:

```python
if not server.listen(KEY):
    import logging as _instance_logging
    _instance_logging.getLogger("x").warning(...)
```

The `try: import X / except ImportError: return` optional-dependency guard (RULE-AH4) is not a
violation. Enforced by `find_shadowed_import_violations()` in `tools/check_import_lint.py` via
`tests/test_import_lint.py`, CI and the RULE-CI1 pre-push hook.

Detail: `docs/internal/rule-detail.md` § RULE-LINT7.

### RULE-LINT8 (blocking): Deleting a class constant from a mixin must not leave a `self.<CONSTANT>` read behind — no linter sees an attribute read on `self`

The Dashboard is many mixins in many files, so a constant defined in one is read in another, and
ruff, mypy and CodeQL accept any `self.X` read. Deleting the definition leaves a read that raises
`AttributeError` only when its path runs: v2.7.2's legacy-nav removal took `_MONITOR_PAGES` with
it, and every Ctrl+K opened the "Unhandled Error" dialog (a chaos run died on the stacked modals).
A test that stubs the method holding the read cannot see this — run the real method. Before
deleting a constant, `git grep -w` it; delete the read or keep the definition.

Enforced by `tests/test_self_constant_reads.py` (every UPPER_CASE `self.`/`cls.` read in `ui/`
and the entry points resolves to a definition) and `tests/test_command_palette_items.py`.

Detail: `docs/internal/rule-detail.md` § RULE-LINT8.

### RULE-LINT9 (blocking): A `getattr()` default is evaluated before the call — never put `X.get(...)` in the default of `getattr(X, ...)`

Python evaluates every argument first, so `getattr(d, "ip", d.get("ip", "?"))` runs `d.get()`
even when `d` is a dataclass, which has no `.get`: the expression raises on exactly the objects
the `getattr` was written for. A test that passes only dicts cannot see it (every HTML/PDF report
after a real scan failed, v2.1.13–v2.7.3). Branch on the type instead:

```python
def _field(item, name, default):
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)
```

Enforced by `tests/test_getattr_eager_default.py` (AST guard over `modules/`, `ui/`, `workers/`
and the entry points; a default that is itself `... if isinstance(X, dict) else ...` is allowed).

Detail: `docs/internal/rule-detail.md` § RULE-LINT9.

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
Any new page must wrap content in at least one card widget: `BG_CARD` background, 1 px `BORDER`
border, 0 px radius, 32 px title bar. Build it with `qss_frame()` (RULE-QSS3), never literal
colours (RULE 1).

### RULE 6: Status indicators must be coloured circles, not just text
Status columns use coloured `●` labels. Never use text-only status.

### RULE 9: New pages register in the correct rail section
Use the section the "Nav section placement guide" in `architecture.instructions.md` names.
Security Audit pages also pass `audit_item=True`, plus `admin_required=True` when root/admin
is needed.

Use `self._nav_add_rail_item(label, widget)` (or with `admin_required`/`audit_item` kwargs) inside `_build_pro_nav()` after the correct `_nav_begin_section()` call. The rail is the only nav; the pre-rail flat sidebar (`_nav_add_page()` and friends) was removed (RULE-NAV2).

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

The same holds for every theme token whose value is `rgba(...)` in either theme (`BORDER`,
`CARD_BORDER`, `AMBER_BG`, `RED_BG`, …) and for `alpha()` output: QSS only. For a translucent
`QColor`, build it from a plain-hex token and call `setAlpha()`.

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

Enforced by `tests/test_rgba_token_consumers.py` (AST scan; the `rgba()` token list is read from
both theme dicts at test time, so a new `rgba()` token is covered automatically).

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

**A folder the user typed is the one exception, and only once it is absolute.** `Path(text)` on
a relative string (`"test@example.com"`, or `""`, which is `.`) resolves against the process CWD:
the 2026-12-14 chaos run wrote two reports into the repo root. Refuse it before any `mkdir` or
write, both at the page (translated error, RULE-A2) and at the module that writes:
`if not out_dir.is_absolute(): raise ValueError(...)`. Enforced by
`tests/test_report_scheduler.py` and `tests/test_reports_page.py`.

**sys.stdout/stderr guard in main():** At the very top of `main()` in `app.py`, before anything else:
```python
if sys.stderr is None:
    try:
        sys.stderr = open(str(get_app_data_dir() / "netsentinel_stderr.log"), "a",
                          encoding="utf-8", errors="replace")   # RULE-WIN24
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

A layout's `sizeHint()` with a word-wrapped `QLabel` is computed at the label's unconstrained
width; pin a narrower width afterwards and the tail is cut off with no ellipsis or error. Ask
the layout what height the fixed width needs:

```python
th = t.heightForWidth(_WIDTH) if t.hasHeightForWidth() else t.sizeHint().height()
t.setGeometry(x, y, _WIDTH, th)
```

The same trap inside a layout: `addWidget(label, alignment=...)` lays a word-wrapped label out at
its narrow `sizeHint()` width with the height its cell's full width needs, and a
`setMaximumWidth()` on one in a vertical layout under-budgets the same way. Add it with neither;
centre the text with `setAlignment()`. `setAlignment()` on the *layout* does it to every label in it:
centre a column with a stretch above and below. An explicit `setMinimumHeight()` below what the
content needs lets a small window squeeze it (Windows at 150 % leaves 1280 x 672).

Put a long message's action button on its own row. Enforced by `tests/test_toast_fits_message.py`,
`tests/test_diagnosis_page.py::test_live_view_hint_shows_its_whole_text`,
`tests/test_empty_state_text_fits.py`, `tests/test_wrapped_label_alignment.py` (AST guard over
`ui/`) and `tests/test_small_windows.py`; `tools/first_run_walk.py` checks every page.

Detail: `docs/internal/rule-detail.md` § RULE-UI2.

### RULE-UI3 (required): A vertical layout of content-height cards ends with `addStretch()` — when its only stretch item is hidden, Qt spreads the spare height into the cards

Spare height in a box layout goes to the items with a stretch factor. When the only one is hidden
(a collapsed "Other findings" section), Qt shares it among every `Preferred` widget instead, and
one-line labels and short cards grow tall around empty gaps. A trailing stretch takes the spare
height only while no other stretch item is visible:

```python
outer.addLayout(btn_row)
outer.addStretch()
```

Enforced by `tests/test_diagnosis_page.py::test_result_cards_keep_their_natural_height`.

### RULE-UI4 (blocking): A layout constructed on a widget is already that widget's layout — add the widget, never `addLayout()` the layout

`QFormLayout(w)` installs itself on `w`, so the layout already has a parent. `addLayout()` /
`insertLayout()` refuse any layout with a parent: Qt logs `QLayout::addChildLayout: layout …
already has a parent`, adds nothing, and nothing raises, so the whole section silently never
appears (the Active Connections detail panel lost its Address column). Add the owning widget:

```python
ag = QFormLayout(addr)        # ag belongs to addr
lay.addWidget(addr, 1)        # never lay.addLayout(ag, 1)
```

Enforced by `tests/test_layout_already_parented.py` (AST guard over `ui/`) and
`tests/test_connections_page.py::test_connection_detail_shows_the_address_column`.

Detail: `docs/internal/rule-detail.md` § RULE-UI4.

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
4. Register in `_build_pro_nav()` (`ui/nav/builder.py`) via `_nav_add_rail_item(label, widget)` inside the correct section block
5. Add result cache `self._<name>_result = None` in Dashboard `__init__`
6. Wire `result_ready` signal to a `_on_<name>_result()` slot; inside that handler call:
   - `self._nav_set_scan_state("Nav Label", "fresh", ts=time.time(), verdict=<one-line summary>)`
   - At scan start: `self._nav_set_scan_state("Nav Label", "running")`
   - In the error slot: `self._nav_set_scan_state("Nav Label", "error", error=str(e))`
   - If the page is a Security Audit scan, add `"Nav Label"` to `_AUDIT_SCAN_LABELS` in `security_overview_page.py`
7. All colours must come from `ui/styles.py`
8. Add `tests/test_<name>.py` with at least one passing test
9. No `architecture.instructions.md` edit for a single new file — its layout map is
   directory-level by design; add an entry only for a new package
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

### RULE-T1 (blocking): Every new module ships with its test file in the same commit
Every new `modules/` file gets `tests/test_<name>.py` — at least one import test and one
behavioural test, written first (RULE-TDD1). Enforced by `tests/test_module_coverage_gate.py`
(`workers/` likewise by `tests/test_worker_coverage_gate.py`).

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
dash._start_tour(); QTest.qWait(600)             # trigger the full chain
assert _card(dash)[0].startswith("Step 1")       # assert downstream state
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
| `integration` | No | Multi-module end-to-end; runs in every full suite (commit gate Step 2, release CI) |

**`monkey` marker specifics:** `tests/test_monkey_test.py` tests `tools/monkey_test.py`, which requires `pywinauto` and `psutil` (listed in `requirements-dev.txt`). These tests are **local-only** — never run in GitHub Actions.

**CRITICAL — Do NOT run monkey tests as part of any commit gate, build, or automated check.** The full monkey/chaos test takes tens of minutes. It is a human-initiated exploratory session — the user starts it manually when they want to run extended chaos coverage. Do not add it to CI, do not suggest running it before committing, and do not include it in any automated pipeline. The commit gate is exactly the five `/commit-gate` steps; none of them is a monkey test.

To run a monkey session manually (user-initiated only):
```powershell
python tools/monkey_test.py --source
python tools/systematic_test.py
```
`tools/monkey_test.py` raises `ImportError` (not `sys.exit`) when imported without `pywinauto`, so the `_import_monkey()` helper in the test file calls `pytest.skip()` gracefully if the dep is missing locally.

### RULE-T6 (blocking): Do not claim a feature works unless it was exercised in the running app
Screenshot automation and unit tests do NOT substitute for a real-user flow test. Before marking
a first-run, onboarding, or post-scan flow as complete:
1. Delete the QSettings key (`ui/onboarding_v2_done`) to simulate a clean install.
2. Launch the app and walk the actual flow (guided tour card → scan → each step).
3. Confirm each step navigates to the correct page and the tour completes without errors.
State this explicitly in the session: "Verified in live app: [what was observed]." Do NOT
substitute "tests pass" or "screenshots show" for an actual walk-through of user-facing flows.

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

A Stop button is on only while there is something to stop, and Start only while nothing runs. Seven
tools had both on at rest. `ui/tabs_helpers.py::RunButtons` keeps the pair true, however the run
ends; make it once the buttons are in their layout:

```python
self._bw_buttons = RunButtons(btn_start, btn_stop, self._bw_stack)
self._bw_buttons.follow(worker)      # each run, before worker.start()
```

A start pressed with an empty field says what to type (`ask_for_address()`); a bare `return` looks
like a broken button. Enforced by `tests/test_button_states_golden.py`.

### RULE-UX3 (required): Every scan result row must have a right-click context menu
Minimum: "Copy" and "How to Fix". Use `customContextMenuRequested` signal.

### RULE-UX4 (required): Ctrl+F must always focus the sidebar search
Never intercept or consume Ctrl+F in a page widget.

### RULE-UX5 (blocking): Pages requiring scan data must show an empty state with an inline CTA
Static "Run a scan first" text with no action button is a blocking UX violation.

Required pattern:
1. Add `scan_requested = pyqtSignal()` to the page.
2. Build a `QStackedWidget`: page 0 = `EmptyStateCard` (the one button that fills the page, right under the title, then what it will show and why it matters) emitting `scan_requested`; page 1 = normal content.
3. Default to page 0. Switch to page 1 when the page's **own** result arrives. Network Grade switched on any device scan and showed dashes for a grade.
4. Wire signal in `app.py`: `window._my_page.scan_requested.connect(window._start_full_scan)`.

One start button at a time: the page's own waits while the panel offers the same
(`RunButtons(…, stack)`); an editor's toolbar stays whole.
A page that fills by itself, or has its button above the panel, gives the card no `btn_label`.
Fields that the button reads stand above it in the card: `EmptyStateCard(…, fields=(host, port))`.
Enforced by `tests/test_button_states_golden.py` (every page, 1366×728 and 1280×672).

Button label conventions: "Scan & Grade", "Scan & Document", "Start Monitoring", "Run Diagnostics", "Run Scan".
DO NOT auto-trigger scans on navigation.

A button that must scan first goes through `_scan_for_page()`; `_restore_waiting_pages()` brings the
panel back when the user cancels the scan or it fails, or the page says "Scanning…" forever.
Enforced by `tests/test_first_result.py` (real Dashboard).

`scan_requested` means "start a full network scan" and nothing else: app.py wires every page's
copy to `_start_full_scan`. Never emit it from a page's own action — the Speed Test page's Run
button did, so every speed test also started a full scan, and the command palette's "Run Speed
Test" emitted only it and ran no test. What's Wrong?'s Run Diagnosis did too: on a home network
every diagnosis also flushed the DNS and ARP caches and swept the network it was measuring. A
caller that wants the page's action calls the page's public method (`SpeedTestPage.start_test()`).
Enforced by `tests/test_speed_test_run_no_scan.py` and
`tests/test_diagnosis_page.py::test_run_diagnosis_starts_a_diagnosis_and_no_network_scan`.

### RULE-UX6 (blocking): Every `item:selected` and `QMenu::item:selected` QSS rule must set both background AND color using theme tokens
```python
# WRONG — white-on-white on dark themes
QTableWidget::item:selected { background: #CCE4F7; }
# CORRECT
QTableWidget::item:selected { background: {TABLE_SEL}; color: {TEXT_PRIMARY}; }
QMenu::item:selected        { background: {BG_HOVER};  color: {TEXT_PRIMARY}; }
```

### RULE-UX7 (blocking): Every `.setToolTip(...)` call — widget or item-view — must be wrapped in `safe_tooltip()`; Arctic Clean tooltips are illegible otherwise

Qt's tooltip renderer does not reliably honour the app-level `QToolTip` QSS: depending on the
call site the background is native black or the themed colour, so pinning only the foreground
is illegible somewhere (black-on-black, or white-on-near-white, in Arctic Clean).
`ui/styles.py::safe_tooltip()` HTML-escapes the text, turns `\n` into `<br>`, and pins both
`background-color` and `color` from the `TOOLTIP_INK_BG`/`TOOLTIP_INK_FG` pair.

```python
from ui import styles as _s
btn.setToolTip(_s.safe_tooltip("Layer 3 — Network Address Translation"))
```

Every non-empty `.setToolTip(...)` — widgets and item views alike — goes through it;
`setToolTip("")` needs no wrap; never re-wrap a tooltip read back via `.toolTip()`.
Enforced by `tests/test_item_tooltip_wrap.py` (call-site ratchet that may only increase, plus a
WCAG contrast check on the emitted pair).

Detail: `docs/internal/rule-detail.md` § RULE-UX7.

### RULE-UX8 (blocking): The first session has one voice — one pop-up at a time, and only when the user should act

Two tours, four page hints, a welcome screen and several toasts each decided on their own when to
open, so they opened on top of each other. A card is a child of the main window, so a page change
does not close it: it stayed up describing a page the user had left.

- `ui/guided_tour.py` is the only tour. It owns its card, closes it on any page change, and no card
  is up while a scan runs or a question is open. Never add a page hint or a second tour.
- While it runs, `ToastManager.hold()` queues toasts; `release()` shows only warnings, errors and
  actions. What NetSentinel does by itself (`_start_logger_if_needed()`) shows no toast.
- Anything that opens a page goes through `_nav_rail_go_to()`, which moves the open menu to that
  page's section (`_nav_sync_menu()`).
- Home offers one next step at a time, and only the scan card before the first scan. A card without
  data is hidden, never an advert for itself.
- Scan steps reach the status bar and Home through `_set_scan_status()`, in plain words; the module's
  own text is the tooltip.

Enforced by `tests/test_first_session.py`, `tests/test_first_result.py` (real Dashboard),
`tests/test_home_next_step.py` and `tests/test_scan_progress_text.py`.

### RULE-AX1 (blocking): Inline QPushButton stylesheets that set base `color:` must also set `color:` in explicit `:pressed` (and `:hover`) rules
An inline `setStyleSheet()` overrides the global QSS, so the base `color:` leaks
into the pressed state. **Mechanism / trap:** in Arctic Clean `WHITE == BG_CARD ==
#FFFFFF`, so `color:{WHITE}` with no explicit `:pressed { color: ... }` renders
white-on-white (invisible) when pressed. Always add `:pressed` (and `:hover`) rules
with `color:`, using `ui/styles.py` tokens (RULE-AH3).
Enforced by `tests/test_interactive_states.py` (AST scan of `ui/**/*.py`) — its
failure message gives the exact fix.

### RULE-QSS1 (blocking): Never set a bare (selector-less) stylesheet on a container widget — scope with an objectName selector

A selector-less sheet (`w.setStyleSheet("background:transparent;")`) means `* { ... }`: it
applies to the widget and every descendant and overrides the app QSS for all of them (shipped an
invisible "Run Speed Test" button). Type selectors (`QWidget { ... }`) match descendants too.
Scope by objectName; bare declarations are fine only on leaf widgets.

```python
content.setObjectName("pageContent")
content.setStyleSheet("QWidget#pageContent { background: transparent; }")
```

Enforced by `tests/test_qss_scoping.py` (zero tolerance for global-QSS buttons under a
bare-styled container; ratchet on the total — never raise `BARE_CONTAINER_BASELINE`).

Detail: `docs/internal/rule-detail.md` § RULE-QSS1.

### RULE-QSS2 (blocking): Never append hex alpha to a colour — in QSS or `QColor()` — use `alpha()`, `setAlpha()` or a `*_BG` token

Qt parses 8-digit hex as `#AARRGGBB` (alpha first) in stylesheets and `QColor("#…")` alike, so
`f"background:{ACCENT}22"` is fully transparent and `{AMBER}22` is opaque crimson. Any
expression counts: `{getattr(_s, cn)}22` and `RED + "22"` shipped five sites past a guard that
matched only `{NAME}22`.

```python
w.setStyleSheet(f"background:{alpha(AMBER, 0x22)};")   # or a named *_BG token
c = QColor(RED); c.setAlpha(0x22)                       # QColor cannot parse rgba()
```

Chrome on the dark nav bar uses a white-alpha hairline (`alpha(WHITE, 0x22)`), never a
plain-hex token that turns light in one theme.

Enforced by `tests/test_qss_hex_alpha.py` (AST scan of `ui/`, `workers/`, `plugins/` and the
entry points, with a self-test over every syntactic form) and
`tests/test_theme_switch_deferred.py::test_no_widget_stylesheet_holds_8_digit_hex` (every widget
of a fully built Dashboard, both themes).

Detail: `docs/internal/rule-detail.md` § RULE-QSS2.

### RULE-QSS3 (required): Use the `qss_*` recipe functions instead of hand-typing common inline QSS shapes
`ui/styles.py` exposes `qss_label()`/`qss_muted_label()`, `qss_frame()` (card/banner wrapper),
`qss_chip()` (pill badge), and `qss_dismiss_button()` (flat "X" close). Use these instead of
composing the f-string from scratch; don't reintroduce the raw literal shape in a file that
already migrated onto them.

A button's own sheet hides the app's `QPushButton:disabled`, so 343 of 413 buttons looked the same
off as on. `themed_ss()` adds the look of "off" to every button; where a state calls
`setStyleSheet()` itself, wrap the sheet in `qss_button()`.

Enforced by `tests/test_qss_recipe_adoption.py` (ratchet, scoped to `home_page.py`,
`overview_tile.py`, `settings_cards.py`) and `tests/test_button_states_golden.py`.

### RULE-QSS4 (blocking): The global QSS must cover every style-painted SUBCONTROL the app uses, not just the widget class — an unstyled subcontrol silently falls back to Qt's non-theme-aware palette

A rule on a widget class does not reach its style-painted subcontrols; an unstyled subcontrol
falls back to the native, non-theme-aware palette (v2.1.46 dark-on-dark SMB tabs; 15 files'
unstyled `QMenu::separator`). When you add a widget to the global QSS, give each subcontrol the
app paints (`::tab`, `::separator`, `::item`, `::handle`, `::chunk`, `::indicator`, `::section`)
its own rule:

```python
f"QMenu::separator {{ height:1px; background:{BORDER}; margin:3px 6px; }}"
```

Enforced by `tests/test_qss_widget_coverage.py` (`_STYLING_CRITICAL_SUBCONTROLS`; `_EXEMPT` must
stay empty), `tests/test_qss_derived_contrast.py` and `tests/test_qss_tab_styling.py`.

Detail: `docs/internal/rule-detail.md` § RULE-QSS4.

### RULE-QSS5 (blocking): A `setFixedSize()` button smaller than its `sizeHint()` must declare `padding` in its own inline sheet — an inline stylesheet MERGES with the global QSS, it does not replace it

An inline sheet is merged over the global rule. `MAIN_STYLE` gives every `QPushButton`
`padding: 5px 14px`, so `setFixedSize(22, 18)` leaves a negative label rect and the text elides
to nothing while `text()` still reports it (the Home ack button rendered as an empty box). Name
`padding:0` (or whatever fits) in the inline sheet. Spin boxes: the global `QLineEdit` padding
reaches the inner editor, and `sizeHint()` cannot see it — measure the real text area against
`maximum()` plus suffix on the native platform (offscreen fonts measure about 2× wider).

Test traps: a bare pytest `QApplication` has no app stylesheet — apply `MAIN_STYLE +
get_app_qss()` and restore it afterwards; count interior pixels that differ from the background,
not "is it multi-coloured". Enforced by `tests/test_home_ack_button_glyph.py` and
`tests/test_spinbox_text_fit.py`.

Detail: `docs/internal/rule-detail.md` § RULE-QSS5.

### RULE-QSS6 (required): Declare a theme colour with `themed_ss()`; `ui/theme_change.py` carries over what was set as a value

A theme change repaints `themed_ss()` sheets. Colours set as values (a state's `setStyleSheet()`, a
`QColor` in a table cell, `<span style=…>`, an attribute) kept the old theme on 166 widgets.
`ThemeChange` translates them by what they colour (text, fill, line), so take every colour from a
`ui/styles.py` token: a literal has no counterpart in the other theme. A colour that a widget
computes itself in `paintEvent()` reads the token there, not in `__init__`.

Enforced by `tests/test_theme_change.py` and the theme test in `tests/_first_session_child.py`
(real Dashboard: change the theme, look for the old one's colours).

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

**Same class — `insertRow()` per row on a table with cell widgets is O(n²).** Every
`setCellWidget()` holds a persistent index, and each `insertRow()` revisits all of them, so a
fill loop slows with every row already in the table (Threat Intel: 5,000 rows = 18 s blocked,
the chaos-run hang after Update Feeds). Size the table once, then fill:

```python
self._table.setRowCount(len(display))     # one insert; never insertRow() inside the loop
for row, entry in enumerate(display):
    self._table.setCellWidget(row, 6, btn)
```

Enforced by `tests/test_threat_intel_page.py::test_table_fill_time_grows_linearly` and
`tests/test_table_fill_insert_row.py` (AST ratchet: no new loop may call both `insertRow` and
`setCellWidget`; the baseline may only shrink).

### RULE-PERF2 (blocking): GUI-thread rendering must be bounded by a cap set at ingestion — never by the size of a third-party feed

A threat feed is ~30,000 IPs today and grows without notice. A page that accepts all of it does
per-item work on the GUI thread on every redraw: the Geolocation Map took every Threat Intel entry
(28,516 plotted points) and its risk heatmap drew 3 patches each — 65 s blocked per toggle, two
chaos-run hangs. Cap where the data enters the page, keeping the most relevant items:

```python
entries = sorted(entries, key=lambda e: e.confidence, reverse=True)[:_MAX_THREAT_POINTS]
```

Enforced by `tests/test_geo_map_page.py::test_threat_entries_are_capped_to_the_most_confident`.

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

Every status surface shows whatever was written to it last. An error slot that writes nothing,
writes the completion state, or clears the indicator tells the user the opposite of the truth,
and nothing crashes or logs. A failure is a state of its own:

```python
worker.error.connect(lambda msg: window._nav_set_scan_state(label, "error", error=msg))
```

A check with nothing to check found nothing out: the hourly certificate check of an empty host list
recorded "fresh" and gave the security grade an A. Record `"never"`, and grade only on `fresh`/`stale`.
State a monitor's status from its worker (`_logger_running()`), never from a settings switch.

Use `"not_testable"` when the probe was blocked; any label that can go `running`/`fresh` must be
able to go `error`/`not_testable`; partial results say what is missing. A worker that ends with
`None` (error, cancel) has failed: "Verify this fix" found no findings in it and said
"✓ Fixed!". The inverse lie: a confirmation inside the `try` that guards the work reports a
finished action as failed if the confirmation raises — put it in `else:`. A banner is shown and
hidden by one method pair that targets its container: hiding the frame's label alias left an
empty coloured bar after the warning cleared, and every later message had no text. Never keep a
widget under a second attribute name.

Enforced by `tests/test_error_surfacing_ratchet.py`, `tests/test_toast_call_sites.py`,
`tests/test_diagnosis_page.py::test_verify_that_returns_no_result_never_says_fixed`,
`tests/test_hub_card_errors.py::test_plugin_device_page_banner_hides_and_reshows_its_text`,
`tests/test_widget_alias_guard.py` and `docs/spikes/error-surfacing-matrix.py`.

Detail: `docs/internal/rule-detail.md` § RULE-SURF1.

### RULE-SURF3 (blocking): The device count and "is my network OK?" each have one source — a page never works out its own

Home, the Dashboard, the header and the status bar each computed both, so one moment read
"All clear", 2 devices, 20 devices and 1 alert. Push, never recompute:

- **Count:** `_sync_device_count()` — the last scan plus mesh/plugin-only rows. A ping cycle never
  changes it; a device that does not answer is stated ("2 not answering"), not coloured as a fault.
- **Verdict:** `health_score.network_verdict()` via `_refresh_open_problems()`. Nothing scanned yet is
  "Not assessed", never healthy.
- **A warning means the user should act.** Only alerts that pass `alert_types.needs_attention()` may
  change the verdict or an alert number; the rest is Alert History.
- **Internet:** `modules/internet_state.py` decides whether it works, for the status bar, the banner,
  Home and the tray. Nothing else pings to find out.
- **Reports, mails, the share card and the API** have no window to ask. Devices:
  `MetricStore.count_devices_on_network()`; `known_device` keeps every guest of the last year.
  Uptime: `modules/uptime_summary.py`; `query_uptime_table()` also holds internet addresses and
  devices that left.
- **A device event** is worded by `ui/device_labels.device_event_words()` with `device_name()`. No page
  prints or translates `JOINED` … `RECOVERED` itself: three did, with names the database never had.
- **"Nothing wrong" lists what the run measured** (`CorrelationResult.checked`, `not_checked`), never a
  fixed line of virtues.

Enforced by `tests/test_one_truth.py` (real Dashboard), `tests/test_network_verdict.py`,
`tests/test_internet_state.py`, `tests/test_uptime_summary.py` and `tests/test_everyday_golden.py`.

### RULE-SURF2 (required): Raise a failure at a loudness proportional to its impact — and a swallow is a decision, not a comment

Loudness ladder, quietest first: **log** (at least `debug` with `exc_info`) → **in-place state**
→ **ambient indicator** (dot, pill, tray) → **toast/strip** (deduplicated, with an action) →
**alert** (network facts only, through AlertEngine) → **modal** (only a user-initiated action
that needs a decision).

- "NetSentinel can't see X" is an app-health condition, never a network alert.
- A broad `except` must log, mark its result degraded/partial/`not_testable`, or surface.
  `pass  # non-fatal` satisfies RULE-LINT2, not this rule.
- Above "log": what failed, why, what next (RULE-A2); raw exception text only in a tooltip or
  `setDetailedText()`.
- Never branch on exception message text — Windows localizes it; key on type, errno or status
  code (RULE-WIN23).

Enforced by `tests/test_error_surfacing_ratchet.py`. Plan and baselines:
`docs/internal/error-surfacing-audit-2026-09-15.md`.

Detail: `docs/internal/rule-detail.md` § RULE-SURF2.

---

## Architecture Health

### RULE-AH1 (required): Module files must not exceed 780 lines
Split at 780 lines. Measure: `wc -l modules/<name>.py`.

Budget raised from 600 to 780 (+30%) by owner decision, 2026-07-18. The intent is
unchanged — split when a file stops being one coherent unit; the threshold was
simply forcing splits earlier than the codebase's real cohesion boundaries.

### RULE-AH2 (required): Workers must not block their thread >5 seconds without a progress signal
Emit `progress(str)` or `status(str)` at least every 5 s. Use `msleep()` + `_running` flag check in loops.

### RULE-SHUT1 (blocking): A worker the shutdown drain stops must have a `stop()` that reaches its long work — `quit()` is a no-op without an event loop, and an injected probe cannot see a flag it is never given

`drain_workers()` calls `stop()`, else `quit()`. A `QThread` whose `run()` has no event loop ignores
`quit()`, and an interval worker's `_running` flag is invisible to the probe it calls, so both ran
past the 3 s deadline into the hard exit (`PreScanWorker`'s 254-host sweep; the port sweep, which
scans every known device at each launch). Pass the stop into the long loop, and do not report a
probe that ran into a stop — its result is partial:

```python
probe=lambda: run_nightly_port_sweep(store, should_stop=port_sweep_worker.is_stopping)
```

A partial result must not be stored as complete (a partial sweep snapshot made the next one report
every missed port as new). A request that waits for its server sees no flag for up to 30 s: do it in
`speed_tester_backends.run_until_stopped()`, which leaves it behind, and end a program that was started.
A page that drops a worker after `wait(2000)` failed hands it to `let_go()`: with the page as its parent,
deleting the page ends the app (0xC0000409). Give same-class workers an `objectName()`: the drain log
names them by it.
Enforced by `tests/test_scan_worker.py::test_prescan_stop_ends_the_sweep_and_emits_no_done`,
`tests/test_proactive_probe_worker.py::test_a_probe_can_see_the_stop_and_a_stopped_probe_is_not_reported`,
`tests/test_port_sweep.py::test_a_stopped_sweep_scans_no_more_devices_and_stores_nothing`,
`tests/test_speed_test_stop.py`,
`tests/test_hardware_integration.py::test_a_check_that_does_not_end_in_time_outlives_the_page` and
`tests/test_shutdown_drain.py::test_drain_log_names_every_still_running_worker`.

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

### RULE-NAV2 (blocking): There is one nav — never build a second one, not even hidden
All pages go into `_build_pro_nav()` only. The pre-rail flat sidebar ("Pinned / Standard /
Advanced …") stayed built and hidden for many releases; one skipped hide (RULE-STARTUP1's tray
branch) put it back on screen beside an empty rail. It was deleted. A nav that must stay hidden
to be correct is a bug waiting for its trigger — delete it instead. Enforced by
`tests/test_no_legacy_nav.py` (its building blocks may not appear in `ui/`) and
`tests/test_startup_show_sequence.py` (no list sidebar in a built Dashboard, normal and tray start).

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

### RULE-D2 (required): Every new page must have a _FEATURES entry in ui/pages/discover_data.py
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

Several instances of one plugin poll at the same time, so anything process-wide (an environment
variable, a NetSentinel module global) lets one instance poll another's IP. Host side:
`workers/plugin_polling_worker.py` and `ui/widgets/hub_card.py` `exec_module()` a fresh module per
instance and set `mod._NETSENTINEL_INSTANCE_IP` / `mod._NETSENTINEL_INSTANCE_ID`. Plugin side
resolves `globals().get("_NETSENTINEL_INSTANCE_IP")` → `os.environ.get("NETSENTINEL_PLUGIN_IP")`
→ `HARDWARE_IP`. The env var is a legacy shim: whoever sets it saves the previous value and
restores it in `finally`.

Enforced by `tests/test_env_var_isolation.py`, `tests/test_plugin_isolation.py` and
`tests/test_bundled_plugins_behavior.py`.

Detail: `docs/internal/rule-detail.md` § RULE-PL1.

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

### RULE-PL5 (blocking): `AUTH:` means the device refused this password, and a refused one is not tried again by itself
Routers count wrong passwords. ASUS lets nobody in after five, its owner included, until a factory reset.
- Someone else signed in, a router that is still starting (503) or a missing package is `ERR:`. No answer
  is `NET:`, decided by the type of the exception: Windows translates the text.
- After a refusal a plugin returns `extra["try_again_after"]` (seconds). Whatever asks by itself calls
  `trigger_now(by_user=False)`; only a click or a newly saved password asks sooner.
- A bundled integration runs in its test with its real library against a simulated router
  (`tests/_simulated_routers.py`). Its library is in `requirements.txt` and in `NetSentinel.spec`.

Enforced by `tests/test_router_integrations_golden.py`, `tests/test_integration_setup_golden.py` and
`tests/test_bundled_plugin_libraries.py`.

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

Shape: `if <field>: <correct path> else: <legacy fallback>`. If nothing ever fills `<field>`,
all traffic silently takes the fallback — the bug the fix was written to close (v2.2.5:
`enrich_mac()` had zero non-test callers, so passive observations never carried a MAC). A test
that hands in the field itself cannot see this.

1. `grep` the populating helper for callers outside `tests/`; zero means the preferred path is dead.
2. Assert the real producer populates the field, in a test that builds no part of it by hand.
3. Make the fallback safe on its own terms (refuse to guess on an ambiguous IP rather than take
   the first row).
4. A slot test builds the signal payload with the function that emits it, never a hand-written dict:
   Home's tests passed a `"devices"` key `cycle_payload()` never sends, while every ping cycle reset
   the device count to 0.

Enforced by `tests/test_home_page.py` (real `cycle_payload()`),
`tests/test_passive_observer.py` (drives the real `_record()`),
`tests/test_scan_enrichment.py` and `tests/test_orphan_functions.py`.

Detail: `docs/internal/rule-detail.md` § RULE-DBG5.

### RULE-DBG6 (required): A "was this written by a fixed build?" marker must be a timestamp that ADVANCES on every guarded start — a write-once marker cannot see an older build writing after it

A gate that excuses history before a "guard active since T" marker assumes every later write came
from a guarded build. When two builds share one database (Store auto-start beside a dev build, a
downgrade, a portable copy), an older build writes violations after T and the gate fails on
history no code change can fix. Refresh the marker on every guarded open:

```python
"INSERT INTO meta(key, value) VALUES(?, datetime('now')) "
"ON CONFLICT(key) DO UPDATE SET value = excluded.value"
```

An absent marker falls back to the full, stricter window — never a false PASS. The durable gate
is `tests/test_identity_churn_ratchet.py`, not the live audit. Enforced by
`tests/test_metric_store_schema.py::test_noop_guard_marker_advances_on_every_guarded_open`.

Detail: `docs/internal/rule-detail.md` § RULE-DBG6.

---

### RULE-ID1 (blocking): An IP address is a lease, not an identity — when a MAC is in hand, never write `ip or mac`; that expression prefers the ambiguous key over the exact one

One address routinely maps to several MACs (DHCP reuse, privacy MACs — 7 of 20 addresses on the
reference network), so anything keyed by IP merges different devices. `dev.ip or dev.mac`
prefers the ambiguous key, because `or` returns the first truthy operand. In `alert_engine` that
string is the cooldown and acknowledgement key, so acknowledging one device muted another.

```python
host = dev.mac or dev.ip   # exact key first, address only when there is genuinely no MAC
```

With only an IP, resolve an ambiguous address to the bare address rather than guess a claimant.
A scan-local index built from one ARP snapshot is exempt. Measure the collision before changing
a keying decision — `config_baseline.diff_snapshots()` and the `combined_discovery` sweep maps
were already correct.

Enforced by `tests/test_ip_identity_keying.py` (AST guard, shrink-only baseline) and
`tests/test_alert_engine.py`.

Detail: `docs/internal/rule-detail.md` § RULE-ID1.

### RULE-ARP1 (blocking): Classify an ARP packet by the IP→MAC binding it claims, never by its opcode

A gratuitous ARP (request, `psrc == pdst`) and a reply make the same claim: "this IP is at this
MAC". `ARPSniffer._handle()` returned from the gratuitous branch before the takeover check, so a
gratuitous announcement of another device's IP — the cheapest way to poison a cache — never
raised `IP_TAKEOVER`/`GATEWAY_HIJACK`. Every claim goes through one ownership check. A flood is a
self-announcement only if the sender already held the binding before the packet AND the IP had
no owner change this window — once a poisoner's first packet rewrites the working baseline, its
later ones "match" it.

```python
self_announce = prior_mac == src_mac and src_ip not in self._ip_flips
```

Enforced by `tests/test_arp_monitor.py` (gratuitous takeover, hijack, flood, dual-claim cases).

Detail: `docs/internal/rule-detail.md` § RULE-ARP1.

### RULE-ID2 (blocking): A packet that asks for something says what the sender is looking for, not what it is — only announcements and answers are identity evidence

SSDP `M-SEARCH` and `NOTIFY` carry the same service URNs, in `ST:` and `NT:`. `_parse_ssdp()`
never read the start line, so a phone or console searching for `InternetGatewayDevice` was
recorded as a 0.85 "Router / Gateway" (1,611 passive writes across 29 MACs). Read the message
kind first, and take each kind's own header:

```python
if start.startswith("notify"):  header = "nt:"   # an announcement about the sender
elif start.startswith("http/"): header = "st:"   # an answer about the sender
else: return                                      # M-SEARCH: a question, no evidence
```

Same mechanism in mDNS: a *query* (QR bit 0) can carry a known-answer list of other devices'
records (RFC 6762 §7.1), so `_parse_mdns()` returns on QR 0 before it reads any answer.

Fixing the parser does not heal stored labels: a scan that cannot name a device keeps the stored
type, so the label stays wrong. The label also drives `inferred_role` ("infrastructure"), which a
scan never clears.
`device_reenrichment.repair_passive_gateway_labels()` runs once per database (meta
`passive_gateway_repair`, set only when no row failed, so a locked write is retried at the next
startup). It reverts a passive-written "Router / Gateway" on a non-gateway row with no user
override to "Unknown Device" at 0.0, and clears its "infrastructure" role.

Enforced by `tests/test_passive_observer.py` (M-SEARCH, ST-in-NOTIFY and an mDNS query's
known answers give no observation) and `tests/test_device_reenrichment.py` (the repair).

Detail: `docs/internal/rule-detail.md` § RULE-ID2.

### RULE-ID3 (blocking): A `class_changed` event takes its old value from the stored row, never from the scan object

A scan classifies a device before the mesh supplies its hostname, so the in-memory type is
"Unknown Device" on every scan while `known_device` still holds the real label. Logging the
in-memory type as the old value recorded "Unknown Device → Print Server" after every scan: about
620 false changes per device in ten days, which no equal-values guard can catch. Read
`get_known_devices()[mac].device_type` before the upsert; `record_device_change_event()` then drops
the event when nothing changed.

Enforced by `tests/test_scan_enrichment.py` (the `test_hostname_sync_*` event tests).

### RULE-ID4 (blocking): Two writers of one stored field must ask the same sources in the same order — otherwise each undoes the other, and both report a fix

A scan names a device's vendor from `offenders.json` first, then the curated table, then its
hostname, and only then the IEEE lookup. The startup re-enrichment pass asked `lookup_vendor()`
alone. So every scan wrote "Sony" back and every pass "corrected" it to "Liteon Technology
Corporation" (5 devices on the reference database, R7). A repair pass computes what the regular
writer would write, through the same order, and is tested against the real writer:

```python
scan_vendor = _scan_vendor(mac, hostname, offenders, allow_online)   # rogue_device.scan()'s order
```

Enforced by `tests/test_device_reenrichment.py::TestItAgreesWithWhatAScanWrites` (real
`rogue_device.scan()` → `DeviceTracker` → pass, no pinned lookup).

### RULE-ID5 (blocking): An address range says who made a device, not what it is — what the device calls itself comes before its maker

A range belongs to a company, and most companies build many things. `mac_registry` gave each range
one product at 0.90, above everything else: a PC with an ASUS board was a router, a TP-Link plug a
mesh point. The order of evidence, one scale for all sources:

gateway 1.0 · the router's mesh list 0.95 · range of a maker of one kind of thing 0.90 · the
device's own name 0.86 · announcements 0.85 · DHCP 0.75 · a name that tells only the platform
("android-…", "esp-…") 0.60 · maker of mostly one kind 0.40 · otherwise "Unknown Device"

A `_RANGES` entry has a type only if its maker builds nothing else. A word in `hostname_re` needs
its edges ("nest" is in Ernest, "nas" in Jonas), and a model number that others use too needs
`vendor_gate`. Match names through `own_name()`, show makers through `brand_name()`.

Enforced by `tests/test_typical_devices_golden.py`, `tests/test_mac_registry.py` and
`tests/test_device_classifier_rules.py`.

Detail: `docs/internal/rule-detail.md` § RULE-ID5.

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

### RULE-ALERT2 (blocking): A condition alert speaks once per incident, about the network, and interrupts only for what matters

A cooldown only spaces repeats, so a condition that stays true re-alerted forever
(146 MODEM_SIGNAL_DROP firings for ~46 episodes). A rule type with a resolution path belongs
in `INCIDENT_RULE_TYPES`: while its incident is open, `_fire_if_cooled` re-announces only every
`INCIDENT_REMINDER_SECONDS`. Also:

- Open incidents survive a restart: `load_open_incidents()` restores the incident AND the
  check's `*_since` entry (`_INCIDENT_SINCE_ATTR`) — without the second, a condition that
  ended while the app was closed never resolves and mutes the next episode.
- A baseline threshold on a signed metric (dB, dBm) is `mean - k*σ`, never
  `BaselineMetric.low_threshold()`, which clamps at 0.
- This PC losing its link is app health, not a device outage. Several things failing at once
  is one outage. One scan is one notice (`_deliver_burst`).
- Only Critical alerts, `INTERRUPT_RULE_TYPES` alerts, or alerts on a channel's explicitly
  picked rules may toast or push. A recovery is delivered only where its problem was.
- An outage needs two failed checks in a row, a device that has answered before, and this PC on
  its network (`set_outage_confirmation`, `set_answer_history`, `set_lan_check`). Slow is online.
- An outage of the internet is `INTERNET_DOWN`, once. It stays silent while Host Down reports the
  router (and 5 minutes after), and speaks when nothing else would.
- An edge gate that admits one check per outage must remember an outage it could not announce
  (flapping, maintenance window, cooldown, startup), or that outage is never told.
- A finding that a background check sees again on every run is in `REPEATING_FINDING_RULE_TYPES`.

Enforced by `tests/test_alert_incident_model.py`, `tests/test_modem_signal_drop_quality.py`,
`tests/test_infra_unreachable_correlation.py`, `tests/test_alert_burst_grouping.py`,
`tests/test_notification_interrupt_tier.py`, `tests/test_alert_incident_seed.py`,
`tests/test_noise_golden.py`, `tests/test_alert_engine_internet.py` and
`tests/test_signal_quality_default_golden.py`.

### RULE-ALERT3 (blocking): Device alerts are opt-in per device — never decided by inference; Insight alerts never interrupt and are never Critical

Who alerts was inferred from vendor, device type and the highest tier of any MAC ever seen at
an IP, so a TV, a console and two tablets raised 94 Critical presence alerts in 5.3 days (a
laptop recorded as "Router / Gateway"; stale "infrastructure" rows at a reused IP). Under the
v3 model (`experimental/alert_model_v3`, default ON):

- A `WATCH_SCOPED_RULE_TYPES` rule fires only for a watched device
  (`MetricStore.is_device_watched()`: the MAC's own row, or the rows tied for newest
  `last_seen` at the IP) or known equipment (routing-table gateway, mesh nodes the mesh API
  reports). The watch scope wins over the importance tier.
- The switch is written by MAC, but the monitor asks by IP. Marking a row with no stored IP
  (enrichment wrote it before a scan did) set a flag no IP lookup could find, so the device
  was silently never alerted on. Marking fills a missing IP from the Devices row
  (`set_device_alert_opt_in(mac, on, ip=)`, never overwriting). Test with the key the
  engine uses, not the one the switch wrote.
- `INSIGHT_RULE_TYPES` are capped at Warning and never toast or push.
- A regression's x-axis unit travels into its projection: trend x is in hours, so an
  hours-to-threshold helper that assumes seconds made every ETA 3600× too short.
- Alert text names the device — "Living-room TV (192.168.68.51) went offline", "… is back
  online after 34 min" — via `MetricStore.get_device_display_name()` (custom_name > hostname >
  type > vendor, same row selection; disagreeing current rows → bare address). `host` stays
  the address or MAC: only the message changes.

Enforced by `tests/test_alert_model_v3.py`, `tests/test_device_watched_scope.py`,
`tests/test_trend_forecast_eta.py`, `tests/test_device_display_name.py`,
`tests/test_alert_device_wording.py`, `tests/test_devices_alert_opt_in_menu.py` and
`tests/test_alert_model_v3_e2e.py`.

---

## Network Info Contracts

### RULE-NET1 (blocking): `net_info["gateway"]`/`["gateway_mac"]` are `Optional[str]` — never chain a string method straight off `.get(key, default)`

`get_network_info()` sets `"gateway"` and `"gateway_mac"` to `None` until they resolve (VPN,
flushed ARP cache, no lease yet). `.get(key, "")` returns the explicit `None`, so a chained
`.strip()` raises (this crashed a 5-hour chaos run).

```python
gw_mac = (self._net_info.get("gateway_mac") or "").strip()
```

Prefer routing gateway MACs through `modules/deco_client.py::_norm_mac()`, which maps `None` to
`""`. Enforced by `tests/test_deco_client_norm_mac.py`,
`tests/test_scan_enrichment.py::test_plugin_enrichment_handles_unresolved_gateway_mac` and
`tests/test_plugin_page_mixin.py`.

Detail: `docs/internal/rule-detail.md` § RULE-NET1.

### RULE-NET2 (blocking): Classify "did not answer" vs "rejected" by the exception's CAUSE CHAIN, not its outer type — a library can wrap a transport error in its own exception

`tplinkrouterc6u` 5.44 retries a timed-out login and raises its own `ClientException` *from* the
`Timeout`, so `except (Timeout, ConnectionError)` missed it and a hung Deco was reported as a
wrong password. Walk `__cause__`/`__context__` before calling anything an auth failure:

```python
except Exception as exc:
    if _transport_failure(exc) is None:
        raise MeshAuthError(...) from exc
    ...                                   # unreachable
```

A library contract test simulates each transport error the caller distinguishes (timeout and
refused) through the real library. Enforced by
`tests/test_deco_library_contract.py::test_a_login_timeout_is_reported_as_unreachable_not_a_wrong_password`.

Detail: `docs/internal/rule-detail.md` § RULE-NET2.

### RULE-NET3 (blocking): A verified connection must not depend on which root certificates Windows has downloaded so far

Windows fetches a missing root on demand only when its own code verifies a certificate. Python's
`ssl.create_default_context()` reads just the roots already in the store, so a valid public
certificate fails with `CERTIFICATE_VERIFY_FAILED` on a fresh PC (`https://1.1.1.1`, SSL.com
root, read "No answer" in Probe Targets; What's Wrong? called it packet loss). Trust the Windows
store **and** certifi's bundle, through `modules/https_trust.py`; never turn verification off:

```python
urllib.request.urlopen(url, timeout=5)      # each entry point has called trust_public_roots()
smtp.starttls(context=public_context())     # any protocol but HTTP takes a context of its own
```

`https_context()` is one object for all web requests, read by several threads at a time: never
write to it. A plain `create_default_context()` is only for certificates on the home network,
which nobody can verify (`verify_mode = CERT_NONE` in the same function).

Enforced by `tests/test_https_trust.py` and
`tests/test_network_diagnostics.py::test_http_check_still_rejects_an_untrusted_certificate`.

### RULE-FEED1 (blocking): A third-party feed is untrusted input — validate a download before it replaces the saved copy, and keep the strongest claim when feeds overlap

The feed response was written over the cache before parsing, so an error page or empty body
replaced the last good list and read "fresh". Entries loaded in feed order with the last one
winning, so NetAPI (60) overrode Emerging Threats (70) for 905 addresses and would have turned a
Feodo C2 (90, red) amber. Parse first; write only a usable list (a well-formed empty list is
usable); cap the read; let no line match a non-global address or a range wider than /16 (/32 IPv6):

```python
parse = feed["parser"]
entries = parse(data)
if not entries and not _is_well_formed_empty_list(data):
    raise _UnusableFeed(_NO_USABLE_ADDRESSES)      # keeps and uses the saved copy
cache_path.write_bytes(data)
```

Enforced by `tests/test_threat_intel.py` (`test_an_address_on_two_feeds_keeps_the_stronger_entry`,
`test_a_download_with_no_usable_addresses_keeps_the_saved_copy`,
`test_a_feed_line_cannot_flag_private_addresses_or_huge_ranges`,
`test_an_oversized_download_keeps_the_saved_copy`).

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

One such line without `-platform offscreen` gave every full run on a PC real windows and the real clipboard.
Enforced by `tests/test_suite_completes.py`.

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

`Dashboard.closeEvent()` ends in `os._exit(0)`, and the autouse `_flush_qt_events` fixture closes
every top-level widget after each test — so an in-process Dashboard kills pytest with exit code
0 and no summary (this hid about 60% of the suite for months). Construct Dashboards only in a
subprocess child (`tests/_lazy_pages_child.py`): assert, then `dash.close()`; a failed assertion
exits 1 for the parent to check. Keep the child's QApplication in a module global.

Enforced by `tests/test_suite_completes.py`.

Detail: `docs/internal/rule-detail.md` § RULE-TP4-DASH.

### RULE-T8 (blocking): Tests must never reach the developer's real QSettings, files or keyring — every redirect is in place before production code imports, and subprocess children inherit or install them

**Files.** `tests/conftest.py` *assigns* the profile variables to the session temp dir —
`LOCALAPPDATA`, `APPDATA`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH` and `HOME` on Windows, `HOME`
and `XDG_CONFIG_HOME` on POSIX. The OS always sets them, so `os.environ.setdefault()` is a no-op:
`get_app_data_dir()` and `Path.home()` resolved to the real profile, and a test snooze rewrote the
developer's `notification_snoozes.json`. `HOME` matters on Windows too: Git Bash exports it.
Children inherit the redirect only through `env={**os.environ, ...}` (or no `env=`) — never build
a child's environment from scratch. The session dir is shared by the whole run, so a test whose
write a later test reads back (a snooze) points that writer at `tmp_path`. An `atexit` callback
deletes the session dir — only a `netsentinel-test-*` dir directly under the temp dir, never while
a child process is alive, and only after closing the logging `FileHandler`s inside it (`atexit` is
LIFO, so logging's own shutdown has not run yet, and Windows cannot delete an open file) and the
crash-log fd that `import cli`/`svc` arms through `crash_net` and never closes.

**QSettings.** On Windows, `QSettings("NetSentinel", "NetSentinel")` and the no-argument form always use
`NativeFormat` — the developer's real registry key. `setDefaultFormat()`/`setPath()` do not change
that, and the `LOCALAPPDATA` redirect covers files only (measured: 41,880 leaked
`HKCU\Software\NetSentinel-test-<id>` keys). `tests/_hermetic_qsettings.py::install()` swaps
`PyQt6.QtCore.QSettings` for a subclass that writes INI files to a temp directory. Order is the
whole fix: `tests/conftest.py` installs it before any production import, and every
`tests/_*_child.py` installs it itself before importing Qt or `ui`. Never delete
`hardware/health/*` keys to clean up — real plugin health lives there.

**Keyring.** Nothing kept `keyring` calls off Windows Credential Manager: one recorded run made
530 reads and 695 deletes there, because `NotificationsPage._save()` deletes every empty secret
field. `tests/_hermetic_keyring.py::install()` sets an in-memory backend and exports
`PYTHON_KEYRING_BACKEND` for children; conftest and every `tests/_*_child.py` call it before
production imports. Its priority must outrank keyring's chainer, whose reads fall through to the
real store. An unimportable backend name fails closed. Check for leaks by credential target name
(`cmdkey /list`), never by reading values.

**Live state and module caches.** A parser test that reaches `_record()` also reads this
machine's ARP cache, and a module-level store (`passive_observer._observations`) carries one
test's result into the next. Since `_record()` fires only for a new key, an "expect nothing" test
then passes on the earlier test's state. Reset the store, the cache and the lookup stub with an
autouse fixture covering the whole file.

Enforced by `tests/test_file_isolation.py`, `tests/test_qsettings_isolation.py`,
`tests/test_keyring_isolation.py` and `tests/test_passive_observer.py::test_state_is_hermetic`.

Detail: `docs/internal/rule-detail.md` § RULE-T8.

### RULE-GATE1 (blocking): A green test suite must be proven by a summary line — an exit code alone cannot distinguish "all passed" from "the process died before finishing"

`pytest`'s exit code alone cannot tell "all passed" from "died mid-run": `os._exit(0)` mid-run
(RULE-TP4-DASH) exits 0 with no summary, and `pytest | tail` returns `tail`'s exit code and
throws away the `Fatal Python error` block. Run `python tools/run_test_suite.py` (commit gate
Step 2): it requires a summary line, zero failure counts and exit 0, and fails closed on anything
it cannot parse. Beyond pytest: any gate whose subject can die mid-run needs a positive
completion signal, not just an exit code.

Enforced by `tests/test_run_test_suite.py`.

Detail: `docs/internal/rule-detail.md` § RULE-GATE1.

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

A widget built without `parent=` is its own top-level window until `addWidget()` runs, so
`setVisible(True)` first flashes it on screen with native chrome. Add it to the layout first:

```python
layout.addWidget(btn)
btn.setVisible(condition)
```

`setVisible(False)` before `addWidget` is harmless. Enforced by
`tests/test_widget_visibility_order.py` (AST guard over `ui/`).

Detail: `docs/internal/rule-detail.md` § RULE-WIN7.

### RULE-WIN8 (blocking): Reassigning the Python handle to a parented widget does NOT free the old one — delete it explicitly before replacing

A widget created with `parent=self` is owned by its parent in C++. Dropping the Python reference
(`self._x = New(parent=self)`, or a local `dlg` going out of scope) does not free it, so
recreating one per user action leaks a whole instance every time — invisible to GC and
tracemalloc (the Ctrl+K palette drove a soak past 1.2 GB; about 521 KB per dialog open). Delete
the old instance before replacing it, and run every locally built modal through
`ui/dialog_utils.py::run_dialog(dlg)`, which calls `exec()` and then `deleteLater()` in a
`finally`. `WA_DeleteOnClose` does not cover `accept()`/`reject()`, which only hide the dialog.

Enforced by `tests/test_dialog_leak_guard.py` (no bare dialog `.exec()` in `ui/` outside
`dialog_utils.py`), `tests/test_dialog_utils.py` and `tests/test_command_palette_leak.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN8.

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

The first `WM_GETOBJECT` a process answers makes UIAutomationCore initialise, which needs an
outgoing COM call — illegal inside the input-synchronous, cross-process `SendMessage` that
delivers `WM_GETOBJECT`. It faults with `0x8001010d`; faulthandler logs it, UIA recovers, and the
chaos harness correctly fails on the new crash-log entry. The Python traceback points wherever
the stack happened to be (three fixes targeted innocent code). Fix: warm UIA once, on the splash,
from a same-thread `SendMessage`:

```python
from ui.uia_warmup import warm_up_uia_provider
warm_up_uia_provider(int(_splash.winId()))   # never the Dashboard
```

- Never filter `0x8001010d` out of the crash log — RULE-WIN9 produces the same code from a
  malformed window.
- Validate an accessibility fix by asserting a UIA client can still read the tree, not by "the
  fault stopped".
- Get the native stack (RULE-DBG2) before trusting any theory about an SEH fault.

Enforced by `tests/test_uia_warmup.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN10.

### RULE-WIN11 (blocking): Declare `restype`/`argtypes` on every ctypes call that passes or returns a HANDLE or pointer

ctypes treats an undeclared return value or integer argument as a 32-bit C int, silently
truncating Win64 HANDLEs and pointers. The pseudo-handle `GetCurrentProcess() == -1` becomes
invalid and the API fails with `ERROR_INVALID_HANDLE (6)` (this made `is_store_app()` always
`False` in v2.1.33–v2.1.35). Declare types on a local `WinDLL` — never on the cached
process-global `ctypes.windll.<dll>.<Func>` objects:

```python
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.GetCurrentProcess.restype = ctypes.c_void_p
k32.GetPackageFamilyName.restype = ctypes.c_long
k32.GetPackageFamilyName.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_wchar_p]
```

Expose a syscall's raw return code rather than a boolean, and have at least one test exercise
the unmocked path. Enforced by
`tests/test_store_update_flow.py::test_package_family_name_syscall_receives_an_intact_process_handle`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN11.

### RULE-WIN12 (blocking): A startup native window-placement call must land in the narrow window AFTER showMaximized() and BEFORE _splash.close() — never before, never deferred past the reveal

The window is bounded on both sides:
- **Before `window.showMaximized()`** (or anything that forces `winId()` early): Qt later re-pushes
  stale geometry and the window collapses to minimum size while still looking normal, so
  coordinate-based automation silently misses from then on.
- **Deferred past `_splash.close()`** (e.g. `QTimer.singleShot(0, ...)`): it races Qt's first
  paint, and under CPU load DWM shows a white or black flash.

```python
window.showMaximized()
ctypes.windll.user32.SetWindowPlacement(hwnd, wp)   # here — before _splash.close()
```

Applies to `SetWindowPlacement`/`SetWindowPos`/`MoveWindow` anywhere near startup. Neither failure
logs anything and both only appear on a 2nd+ launch; catch them with a watched chaos run or
`/debug` Phase 7. Enforced by `tests/test_app_settings.py` (source-order guard).

Detail: `docs/internal/rule-detail.md` § RULE-WIN12.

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

Restoring a minimized window with a raw `ShowWindow(hwnd, SW_RESTORE)` brings the Win32 window
back but leaves `QWidget.isVisible()` False, and Qt gates both painting and the accessibility
tree on that flag: a blank client area and an empty UIA tree (the 2026-07-23 "100% black" chaos
report). Re-sync in `AppHeaderMixin.changeEvent()`:

```python
if was_minimized and not is_minimized_now and not self.isVisible():
    self.show()
```

Validate changes against `docs/spikes/minimize-restore-black-window-repro.py` on both client
brightness and UIA descendant count. Enforced by
`tests/test_window_chrome.py::test_changeevent_reshows_window_when_native_restore_leaves_it_hidden`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN14.

---

### RULE-WIN15 (blocking): Every page that starts a background worker/timer on `showEvent()` must stop it in `hideEvent()` — a `QStackedWidget` page switch does not free anything on its own

A `QStackedWidget` page switch delivers `hideEvent()` but frees nothing: a worker or timer started
on `showEvent()` keeps running (Network Map left a packet capture and a growing WebEngine process
running all session). Stop it in `hideEvent()`:

```python
def hideEvent(self, event) -> None:
    if self._bw_worker is not None and self._bw_worker.isRunning():
        self._bw_worker.stop()
        self._bw_worker.wait(300)
    super().hideEvent(event)
```

A never-shown page gets no `hideEvent()` at all — see RULE-WIN18. Enforced by
`tests/test_network_map_page.py::test_hide_stops_bandwidth_worker`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN15.

---

### RULE-WIN16 (blocking): A single-instance guard must use an atomic OS primitive as the gate — a client-probe-then-become-server dance has a TOCTOU race

Probing for a `QLocalServer` and then becoming the server is a TOCTOU race: two launches close
together both pass the probe, and the loser kept running as a second instance (five windows from
five Start-menu clicks). Gate on a named mutex, checked before `QApplication` exists:

```python
is_first_instance, handle = acquire_instance_mutex("NetSentinel_SingleInstance_v1")  # modules/single_instance.py
if not is_first_instance:
    sys.exit(0)   # after a best-effort QLocalSocket "bring to front" signal
```

`QLocalServer` is only that courtesy signal. Never close the handle — Windows releases it on exit,
crash included. On Linux and macOS the same function takes a `flock()` in the data folder; until v2.9.5
it did nothing there, and every start from the menu was one more instance. A "run without the guard if `listen()` fails" fallback becomes the normal path
for a race loser; prefer a primitive that cannot lose that way. Enforced by
`tests/test_single_instance.py` (real `CreateMutexW`) and `tests/test_single_instance_race.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN16.

---

### RULE-WIN17 (blocking): A reusable animated widget must own its own hideEvent/showEvent pair — embedding it in a second page does not double up review of the first page's lifecycle handling

`ProtocolCanvas` started a 30 fps `QTimer` and had no `hideEvent()`. It is embedded in two pages
(directly, and via `LabCanvasCard`), and neither page stopped it — the wild-soak RSS leak
bisected to v2.1.34–v2.1.36. Qt propagates real hide/show events to nested children, so the fix
belongs on the shared widget:

```python
def hideEvent(self, event) -> None:
    self._timer.stop()
    super().hideEvent(event)

def showEvent(self, event) -> None:
    super().showEvent(event)
    if (self._playing or self._live_mode) and not self._timer.isActive():
        self._timer.start()
```

Resume on the widget's own intent flags, never a "was it ticking" snapshot. Enforced by
`tests/test_protocol_canvas.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN17.

---

### RULE-WIN18 (blocking): Never start a repeating `QTimer` from a page's `__init__` — every lazy page is constructed at startup whether or not the user ever opens it, and a never-shown widget receives no `hideEvent`

`ui/nav/lazy_page.py` builds every registered page a few seconds after startup, and a never-shown
widget never receives `hideEvent()`. A repeating timer started in `__init__` therefore runs all
session on a page nobody opened (measured +556 MB/hr of idle RSS; native allocations, invisible
to tracemalloc). Watch for indirect starts: `setChecked(True)` firing a `toggled` slot that
starts the timer. Construct the timer in `__init__`, drive it from visibility:

```python
def showEvent(self, event) -> None:
    super().showEvent(event)
    if not self._timer.isActive():
        self._timer.start()

def hideEvent(self, event) -> None:
    self._timer.stop()
    super().hideEvent(event)

self._chk_auto.blockSignals(True)   # keep a checkbox default without firing its slot
self._chk_auto.setChecked(True)
self._chk_auto.blockSignals(False)
```

Shared widgets can carry it in (the skeleton-row pulse timer). When measuring: compare against
an equal-duration do-nothing control phase, and split main-process from child-process RSS.
Enforced by `tests/test_page_timer_lifecycle.py` (never-shown page has zero active timers, plus
an AST coverage guard over `ui/pages/`).

Detail: `docs/internal/rule-detail.md` § RULE-WIN18.

---

### RULE-WIN19 (blocking): A last-resort error handler must name its encoding and catch `Exception` — `UnicodeEncodeError` is a `ValueError`, so an `OSError`-only guard lets it escape

`open()` without `encoding=` uses the ANSI codepage, which cannot represent this repo's `→`/`✅`
literals or a non-Latin username in a path. `UnicodeEncodeError` is a `ValueError`, so an
`except OSError` guard let `app.py::_fatal()` raise and no crash report was written.

```python
with open(log_path, "w", encoding="utf-8", errors="replace") as f:
    f.write(message)
except Exception:
```

Enforced by `tests/test_crash_handler_encoding.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN19.

### RULE-WIN20 (blocking): Never construct a QWidget from `sys.excepthook` — PyQt routes worker-thread exceptions through it, and building a dialog there is undefined behaviour

With a custom `sys.excepthook` installed, PyQt6 runs it on the worker thread for an exception
escaping `QThread.run()`; building a `QMessageBox` there is undefined behaviour (access
violation, deadlock or hang). Check thread affinity first, and only log off the GUI thread:

```python
inst = QApplication.instance()
on_gui_thread = inst is None or QThread.currentThread() == inst.thread()
```

Every `QThread.run()` body needs its own `except Exception` — a bare `finally` does not count.
Enforced by `tests/test_crash_handler_encoding.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN20.

### RULE-WIN21 (blocking): `subprocess(text=True)` decodes with the ANSI codepage while console tools emit the OEM codepage — always name `encoding=`

`text=True` decodes with the ANSI codepage under `errors='strict'`, but `netsh`, `ipconfig`,
`arp`, `ping` and `net` emit the OEM codepage, so non-ASCII output raises `UnicodeDecodeError`.

```python
subprocess.run(cmd, text=True, encoding="oem", errors="replace")
```

`modules/console_codec.py` injects this centrally (every entry point installs it, RULE-WIN26) —
only for text-mode calls, and never overriding a caller's own encoding (Ookla and winget emit
UTF-8). Enforced by `tests/test_subprocess_decoding.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN21.

### RULE-WIN22 (blocking): A loop increment read from QSettings must be clamped positive before it is used — on the GUI thread an unclamped one is a hang, not a slow function

`while nxt <= now: nxt += timedelta(hours=hours)` never ends when `hours <= 0` — a GUI-thread
hang. QSettings values arrive as untyped INI text, so `int(...)` can also raise. Clamp positive,
parse defensively, and keep one shared helper (`modules/scheduler.py::next_scheduled_run`)
instead of two copies that disagree. Enforced by `tests/test_scheduled_scan_next_run.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN22.

### RULE-WIN23 (blocking): Parse Windows console output by untranslated STRUCTURE, never by English labels — and a default that means "bad" must not be reachable by a parse miss

Windows translates the labels in `ping`/`ipconfig`/`netsh`/`net` output but not the structure.
Match `%`, `=`, `<`, `TTL=`, `SSID N :`, dashed separators and column alignment — never
`Default Gateway`, `Signal`, `Lease Expires` or `time=`. Units can be translated too (`мс` on
Cyrillic locales): use `modules/utils_net.RTT_UNIT` and `reply_rtts()`. A parse miss must never
land on a pessimistic default (Swedish and Spanish hosts read as 100% packet loss).

```python
rtts = reply_rtts(output)
loss = re.search(r"\((\d+(?:\.\d+)?)\s*%", output)
```

Prefer locale-free sources: `winreg` (DHCP lease times are epoch DWORDs) and return codes
(netsh firewall). Keep the en-US case passing; enumerate translated values instead of
generalising their shape; let an ambiguous separator (`1,234`) fail visibly; name regex groups
instead of index arithmetic. Enforced by `tests/test_locale_independent_parsing.py` (captured
sv-SE / es-BO / ru-RU / zh-CN / en-US fixtures).

Detail: `docs/internal/rule-detail.md` § RULE-WIN23.

### RULE-WIN24 (blocking): A replacement for `sys.stderr`/`sys.stdout` must name `encoding=` and `errors=` — it is process-lifetime, and the ANSI codepage cannot represent the characters that appear in its own paths

In a windowed frozen build `app.py` replaces `None` stdio with a file for the whole process.
Without `encoding=` it uses the ANSI codepage under `errors='strict'`, which cannot represent a
Devanagari username in its own path, so every traceback write raises.

```python
sys.stderr = open(str(get_app_data_dir() / "netsentinel_stderr.log"), "a",
                  encoding="utf-8", errors="replace")
```

`errors="replace"` is required (`os.fsdecode` can yield unpaired surrogates). Not needed for a
`faulthandler.enable(file=...)` handle. Enforced by `tests/test_crash_handler_encoding.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN24.

### RULE-WIN25 (blocking): A long-lived UDP receive loop must treat `ConnectionResetError` as a per-iteration event — an `except` outside the `while` turns one stray ICMP into a permanent silent outage

On Windows a UDP `recvfrom()` raises `ConnectionResetError` when an earlier datagram drew an ICMP
port-unreachable — routine noise; the socket is still usable. A narrow `except socket.timeout`,
an `except OSError: break`, or a `try` around the whole `while` turns one reset into a listener
that silently stops for the session (the syslog and SNMP trap workers did).

```python
except (socket.timeout, ConnectionResetError):
    return None
```

Keep a genuine `except OSError: break` for the socket-closed exit, after the reset branch, and
put the `try` inside the loop. Enforced by `tests/test_receiver_reset_resilience.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN25.

---

### RULE-WIN26 (blocking): Every entry point must install the console codec AND harden its own stdio — a fix defined at one entry point's module scope protects only that binary

A fix at one entry point's module scope protects only that binary: `cli.py` and `svc.py` do not
import `app`, so they missed both the console codec (RULE-WIN21) and the crash net. Every entry
point (`app.py`, `cli.py`, `svc.py`) runs, at module scope:

```python
from modules.console_codec import harden_stdio as _harden_stdio
from modules.console_codec import install as _install_console_codec
_install_console_codec()
_harden_stdio()
```

and calls `crash_net.install()` (faulthandler, `sys.excepthook`, `threading.excepthook`).
`harden_stdio()` replaces only the error handler, never the encoding. Shared fixes live in
`modules/`; `crash_net`'s user dialog is a caller-supplied callback run after the record is
written, and `threading.excepthook` ignores `SystemExit`. Enforced by
`tests/test_subprocess_decoding.py`, `tests/test_console_codec.py`, `tests/test_crash_net.py` and
`tests/test_app_logging.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN26.

---

### RULE-WIN27 (blocking): A plain `threading.Thread` in `ui/` may touch Qt only by emitting a signal — and a callback handed to a `modules/` function runs on the thread that calls it

A cross-thread widget write usually works and occasionally corrupts the heap (release PyQt6 has
no thread assert). The hidden path is a callback: a `modules/` function calls
`progress_cb`/`on_error` on whatever thread called it, so a label-writing lambda runs on the
background thread. The thread only emits; a GUI-thread slot builds and owns everything:

```python
def _do():
    try:
        baselines = learn(devices, progress_cb=lambda m: self._iot_progress.emit(run, m))
    except Exception as exc:
        self._iot_failed.emit(run, exc)
    else:
        self._iot_ready.emit(run, baselines)
```

Tag each run with a counter bumped on every Start and Stop, and drop late signals from a stale
run. Enforced by `tests/test_ui_thread_affinity.py` (AST guard) and
`tests/test_iot_thread_affinity.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN27.

---

### RULE-WIN28 (blocking): A GUI-thread drain of a cross-thread queue takes a bounded batch per tick — and a per-packet producer must deduplicate at the source

`while True: q.get_nowait()` drains the whole queue in one tick; once the producer outpaces the
per-item widget work, the event loop never runs again and Windows marks the app Not Responding
with nothing logged (IoT Behaviour raised `NEW_PORT` for every packet). Drain a fixed batch per
tick (`for _ in range(_DRAIN_PER_TICK)`), cap any table that grows per event (keep the newest
rows, report the total), and deduplicate at the producer — fire once per (device, subject) on
the event you mean (an outbound SYN).

Enforced by `tests/test_iot_thread_affinity.py` and `tests/test_iot_baseline.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN28.

### RULE-WIN29 (blocking): Time a network probe with `time.perf_counter()` — `time.monotonic()` ticks every ~15.6 ms on Windows

On Windows `time.monotonic()` ticks every ~15.6 ms, so LAN latencies read 0 or 15.6 ms. Measure
durations with `time.perf_counter()`; keep `monotonic` for deadlines, timeouts and schedules.

Enforced by `tests/test_probe_timing_precision.py`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN29.

### RULE-WIN30 (blocking): A widget made `WA_NativeWindow` must sit alone in a plain wrapper and carry `WA_DontCreateNativeAncestors` — otherwise Qt makes every ancestor native, and every ancestor's children with it

`WA_NativeWindow` on a created child makes each ancestor native, and makes every child of its
parent native too (unless `AA_DontCreateNativeWidgetSiblings`); a sibling made native that way
climbs the ancestors itself. Network Map's web container reached the Dashboard's `_stack` through
the Classic view and made every page a native, non-top-level window; a `QMenu` on any page then
got one as its transient parent, which Qt rejects (`QWidgetWindow(…, name="QTabWidgetClassWindow")
must be a top level window`). Stop both routes:

```python
wrapper = QWidget(); QVBoxLayout(wrapper).addWidget(container)   # container is its only child
container.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
container.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
```

The container stays native, so the top-level HWND is still not recreated (Qt 6.11). The offscreen
plugin never cascades: test on the native plugin. Enforced by
`tests/test_network_map_page.py::test_native_web_container_leaves_its_ancestors_and_sibling_pages_alien`.

Detail: `docs/internal/rule-detail.md` § RULE-WIN30.

### RULE-DB1 (blocking): In an upsert, an omitted argument keeps the stored value — `excluded.x` cannot say "omitted" once `VALUES` has given it a default

`VALUES(COALESCE(?, 0.0))` turns an omitted argument into 0.0 before the conflict clause runs, so
`COALESCE(excluded.x, x)` never keeps the stored value. `upsert_known_device()` did this for
`confidence` and `mac_randomized`, and defaulted `is_authorized` to True, so a vendor lookup or an
ordinary scan reset all three. Bind the argument again in the UPDATE:

```sql
VALUES(..., COALESCE(?, 0.0)) ON CONFLICT(mac) DO UPDATE SET confidence = COALESCE(?, confidence)
```

A value that describes another column does not outlive it: a new `device_type` written without a
confidence stores 0.0, not the previous type's confidence.

`last_seen` follows the same rule: `ts` says when the device was seen, so pass it only for a real
observation (a scan, an HA scan answer, a live passive announcement). A vendor or hostname lookup, a
manual edit and a replayed announcement omit it; stamping "now" there made a device that had been
gone for days look online.

Enforced by `tests/test_metric_store_writes_device.py::TestUpsertKeepsWhatItWasNotGiven`, and
through its callers by `tests/test_vendor_persistence.py` and `tests/test_device_tracker.py`.

### RULE-CSV1 (blocking): CSV text written in text mode needs `newline=""` — `csv` already ends rows with `\r\n`, and Windows translates its `\n` again

`csv.writer` ends every row with `\r\n`. Text mode on Windows turns each `\n` into `\r\n`, so the
file gets `\r\r\n`, and Excel shows a blank row between records. `save_csv_report()`
built the CSV in a `StringIO` and wrote it with `write_text()`, which is text mode too.

```python
output_path.write_text(text, encoding="utf-8-sig", newline="")   # or open(..., newline="")
```

Writing bytes (`zipfile.writestr(text.encode(...))`) is not affected. Enforced by
`tests/test_report_exporter.py::test_csv_report_has_no_doubled_carriage_returns`.

---

## QSettings State Hygiene

### RULE-QS1 (blocking): Never gate data access on QSettings-persisted mode — use always-populated sources
Code that branches on a QSettings-restored value to decide which data source to read silently misbehaves on fresh installs. Read page labels from `_nav_label_to_widget`, which every build of the rail fills, not from a restored mode or section state.

### RULE-QS2 (required): Works in winget release but fails locally = QSettings state divergence
Diagnostic: `Remove-Item "HKCU:\Software\NetSentinel" -Recurse -Force` to reproduce clean-install state. If bug disappears, apply RULE-QS1.

### RULE-QS3 (blocking): A restore that falls back must not save the fallback — and a choice deferred until a capability loads must be re-applied when it loads

A change signal that saves a setting, connected before the restore runs, saves the restore's own
fallback over the user's choice. Network Map connected `currentChanged` before falling back to
Classic (WebEngine is lazy, so not available at construction); every lazy page is built at
startup, so each launch rewrote a saved `interactive` to `classic`, and nothing switched to the
tab once WebEngine loaded. Block the signal around the fallback, and re-apply the saved value
where the capability becomes available:

```python
self._inner_tab.blockSignals(True)
self._inner_tab.setCurrentIndex(1)          # fallback: shown, never saved
self._inner_tab.blockSignals(False)
```

Enforced by `tests/test_network_map_page.py::test_construction_keeps_a_saved_interactive_view`
and `::test_first_show_restores_the_saved_interactive_view`.

Detail: `docs/internal/rule-detail.md` § RULE-QS3.

---

## Startup / DWM Compositing

### RULE-STARTUP1 (blocking): Startup show sequence — showMaximized() during construction, geometry fix after, atomic reveal at splash close

`ui/app_settings.py::restore_settings()` (during `Dashboard.__init__`) and `app.py` share one show
sequence with three outcomes:
1. **Maximized, visible:** `showMaximized()` (HWND created, backbuffer deliberately unpainted),
   then `fix_maximized_restore_rect()` — in that order (RULE-WIN12); clear
   `_pending_show_maximized`.
2. **Not maximized, visible:** `restoreGeometry()` + `apply_exact_geometry()`;
   `_pending_show_maximized` stays False.
3. **Tray-only (`_start_minimised`):** never show, never force `winId()`, no splash.
   `_pending_show_maximized` / `_pending_maximize_restore_rect` carry the intent to
   `AppHeaderMixin.show_main_window()`, which replays it in RULE-WIN12 order. The tray icon is
   shown independently of `showEvent()`.

Only the show differs between the outcomes. The tray-only branch skips the show and falls
through; it never `return`s out of `restore_settings()`, because everything after the geometry
block (nav build, collapse state, scan inputs, logger auto-start) is needed in every mode. An
early return there left a maximized-then-tray launch with an empty rail and the pre-rail sidebar
on screen (v2.7.1 Store).

`app.py` then reveals with `window.show()` (if needed) and `_splash.close()`, so the first real
paint lands in one DWM frame. Enforced by `tests/test_startup_show_sequence.py` and
`tests/test_tray_icon_always_shown.py`.

Detail: `docs/internal/rule-detail.md` § RULE-STARTUP1.

### RULE-STARTUP2 (blocking): Every QApplication.setStyleSheet() call must be wrapped in _suspend_repaints()

`QApplication.setStyleSheet()` re-polishes every top-level widget (the splash included) and queues
repaints that can flush after the window is revealed. Wrap every app-level call:

```python
from ui.styles import _suspend_repaints
with _suspend_repaints():
    QApplication.instance().setStyleSheet(MAIN_STYLE + get_app_qss())
```

This is cheap protection, not a known cause: the real user-reported startup flash was a
RULE-WIN7 parentless widget. Check `python app.py --trace-windows` before citing this rule for a
flash. Enforced by `tests/test_startup_repaint_guard.py`.

Detail: `docs/internal/rule-detail.md` § RULE-STARTUP2.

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
.apm/instructions/development-rules.instructions.md   ← RULE-*, testing, Windows rules
.apm/instructions/release.instructions.md             ← version bump, release CI, winget, VirusTotal gate
.apm/instructions/project-vision.instructions.md      ← product goals, features, backlog
.apm/instructions/session-workflow.instructions.md    ← plan-first, stability covenant, commits (gate, RULE-GIT1)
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
--duration 1800` (covers every page at wild chaos level at least twice). Clean run → proceed
with `bump_version.py`. Crashes/hangs in the pasted results → fix them first, then ask for a
re-run before bumping.

### RULE-CHAOS2 (blocking): A control may be excluded from the monkey test ONLY for an app-lifecycle reason — never because clicking it crashed

Exclude a control (`_BLACKLIST`, or the spatial filters in `_enabled_controls()` in
`tools/monkey_test.py`) only when it ends the run by design: it terminates the app, hides it
from UIA, or opens an OS-modal or external flow the harness cannot dismiss. "Clicking it crashed"
is never a reason — blacklisting the window chrome is how a maximize button that went full-screen
shipped. An empty string in `_BLACKLIST` disables the whole run. A native SEH fault does not kill
the process, so fail a run on any new `netsentinel_crash.log` bytes against a run-start size
baseline, never `grep -c`.

Enforced by `tests/test_monkey_chrome_coverage.py`.

Detail: `docs/internal/rule-detail.md` § RULE-CHAOS2.

### RULE-CHAOS4 (blocking): The harness never takes focus from the app's own windows, and a navigation counts only once the breadcrumb confirms it

The command palette is its own top-level window, so a key goes to whichever window is in front.
The focus heartbeat forced the main window forward every 1.5 s, mid-typing: the rest of the page
name and Enter missed the palette, which stayed open, and the next Ctrl+K closed it. The sweep
returned True without looking, so it read 69/69. Before forcing focus, check that the window in
front is not already the app's; navigate only through the helper, which returns "" or the reason:

```python
if not _app_has_foreground(hwnd):
    _force_foreground(hwnd)
_mt._type_to_main(win, "{ESC}")                 # never a bare win.type_keys(): it takes the foreground
reason = _mt._navigate_via_palette(win, page)   # waits for focus, checks the text, reads the breadcrumb
```

Taking the foreground while a dropdown or menu is open can kill every main-window shortcut until
the app is reactivated (46 of 69 pages lost, 2026-12-26/27), so `_force_foreground()` closes it first.

Enforced by `tests/test_systematic_navigation.py` (default suite), `tests/test_scan_navigate_test.py`
and `tests/test_monkey_test.py` (`-m monkey`).

Detail: `docs/internal/rule-detail.md` § RULE-CHAOS4.

### RULE-PACE1 (required): No more than 8 commits in a single day without a stabilization pause

High-velocity days correlate directly with increased fix density in the subsequent 2–3 days. When 8 commits are reached in a calendar day,
the mandatory next action is:

1. Run commit gate Steps 1–3 (static checks → `run_test_suite.py` → `debug_launch.py`)
2. Run a 15-minute monkey test
3. Run `python tools/check_import_lint.py` (the local CodeQL-equivalent checks); after the next
   push, confirm the open CodeQL alert count has not grown:
   `gh api "repos/{owner}/{repo}/code-scanning/alerts?state=open" --jq length`

Only then continue with new feature work. This pause catches the regressions that pile up
when the write-commit loop is compressed below verification threshold.

### RULE-AH1-ENFORCE (blocking): File size limit is enforced by the test suite — raising the budget is not a valid fix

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

The commit gate's static checks (Step 1: ruff, import lint, mypy native and
`--platform linux`) must run before code reaches
GitHub CI — not after. Install a pre-push hook once per clone by running this
in PowerShell at the repo root:

```powershell
# UTF8Encoding($false) = no BOM. A BOM before the `#!/bin/sh` shebang breaks
# the OS's ability to recognize the shebang at all (RULE-ENC3 is the same
# gotcha for .py files -- [System.Text.Encoding]::UTF8 always writes a BOM).
$content = "#!/bin/sh`nruff check . --select=F401,F811,F841 || exit 1`npython tools/check_import_lint.py || exit 1`npython -m mypy modules/ nethelper/ || exit 1`npython -m mypy modules/ nethelper/ --platform linux || exit 1`necho '[pre-push] gate passed.'"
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

**Status (2026-12-06): not configured.** `main` has no branch protection, and work is pushed
straight to `main`, where a required check would bind only pull requests. Owner decision
pending: configure it, or delete this rule.

### RULE-SD1 (blocking): A sprint is "done" only when this 5-item checklist passes

A `feat:` commit is not the end of a sprint. Sprint done means all five pass:

1. `python tools/run_test_suite.py` — verdict `[PASS]` (RULE-GATE1; a bare
   `pytest | tail` cannot tell "all passed" from "died mid-run")
2. `python tools/debug_launch.py` — `window.show() called OK` present in log
3. `python -m pytest tests/test_nav_completeness.py tests/test_systematic_coverage.py -v` — new pages reachable
4. The behavioral integration test for the new feature (RULE-T7) exists and passes
5. State explicitly in session: "Verified in live app: [what was observed]" (RULE-T6)

Items 1–2 are commit gate Steps 2–3. Items 3–5 are sprint-specific additions the commit
gate does not cover. None can be skipped.

The commit gate verifies code quality; it does not verify feature correctness. Steps 3–5
cover the behavioral gap between "the code is clean" and "the feature works as described."

### RULE-TP4 (required): Write the prevention RULE before writing the fix commit

When a bug is discovered — in tests, in the live app, or via the monkey test — the sequence is:

1. Identify the root cause mechanism (not just the symptom).
2. Write a `RULE-*` entry in `.apm/instructions/development-rules.instructions.md` — or extend
   an existing rule when one already covers the mechanism — capturing what the violation looks
   like, why it causes the bug, and the correct pattern. Use the compact form (RULE-GARDEN1);
   the incident narrative goes in `docs/internal/rule-detail.md`.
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
2. If it runs without a user-supplied host and should be offered in the Overview Security Scan
   panel, add it to `_SecurityScanPanel._TOOLS` (`ui/widgets/overview_tile.py`) and add a
   dispatch branch in `dashboard._advance_security_audit()` that advances the queue (see
   "Security Audit Coordinator" in `architecture.instructions.md`).
3. Wire `_nav_set_scan_state` calls in all three slots: start, result, error.

Enforced by `tests/test_scan_status_labels.py` and `tests/test_nav_scan_badges.py` (registry
update logic) and by `python app.py --audit` — `modules/scan_guidance_audit.py`'s
`AUDIT_STATE_WIRED`, `AUDIT_CARD_PARITY` and `AUDIT_QUEUE_TERMINATES` checks, tested by
`tests/test_scan_guidance_audit.py`.

### RULE-ENFORCE1 (required): Rules that rely on agent memory or discipline fail — prefer tool enforcement

Documented rules are only effective when the agent reads them this session and time pressure
does not override them.

The only reliable enforcement is toolchain enforcement:

| Enforcement type | Reliability | Examples |
|---|---|---|
| CI gate (GitHub Actions) | High — fails the build | Push CI: ruff, import lint, mypy (Linux), pip-audit, CodeQL. Release CI: full test suite |
| Pre-push hook (git) | High — blocks push | ruff, import lint, mypy native + Linux (RULE-CI1; installed per clone) |
| Test suite assertion | High — fails commit gate Step 2 and the release build | `test_nav_completeness.py`, `test_module_loc.py` |
| Rule text only (`.apm/instructions`) | Low — requires discipline | Most RULE-* entries |

When adding a new RULE-*: immediately ask "can this be enforced by a test or a hook?" If yes,
write the test/hook in the same commit as the rule. A rule with no enforcement mechanism is
documentation, not a gate.

Each tool-enforced rule names its test or hook in an `Enforced by` line — that line is the
registry (`grep -n "Enforced by" .apm/instructions/*.md` lists them all). Do not keep a
second copy of it here.

Rules that should be converted to tool enforcement (future work):
- RULE-D2 → add startup assertion that crashes if a registered page has no `_FEATURES` entry
- RULE-T7 → add test that every `ui/pages/*.py` has at least one behavioral test referencing it

### RULE-GARDEN1 (required): When a rule gains a tool enforcer, compress its prose to a pointer in the same commit
These instruction files load into context every session, so prose has a recurring cost. Once a
rule is backed by a CI gate, test or hook, the tool's failure message is the live instruction.

When a rule gains a tool enforcer — or when you write a new one:
1. Keep it to **invariant + mechanism in two or three sentences + correct pattern + `Enforced by`**
   — about 15 lines at most, code included.
2. Put remediation detail in the test's assertion message.
3. Put the incident narrative (live case, measurements, failed fix attempts) in
   `docs/internal/rule-detail.md` under the rule's ID, and end the rule with a `Detail:` pointer.

The mechanism stays in the rule — it is what makes the rule generalise — but in its shortest
correct form. The full story lives in the detail doc, which is not loaded into context.

This rule is what keeps the file from regrowing: prune at the moment a rule becomes tool-enforced,
not in a periodic cleanup that never happens.
