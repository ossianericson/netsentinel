---
applyTo: ".github/**,installer.iss,bump_version.py,packaging/**,scripts/**,*.spec,build.bat,build.sh"
description: "Release, version-bump, winget and VirusTotal-gate rules for NetSentinel."
---

# NetSentinel — Release & Distribution Rules

Loaded for release and packaging files. The `/bump` skill runs the full release workflow;
these rules are the constraints it enforces.

## Version & CI basics

### RULE 11 (a.k.a. RULE-R1): Version bump checklist
Every version bump touches `app.py`, `cli.py`, `apm.yml`, `installer.iss`, `build.bat`/`build.sh`,
`README.md`, `modules/rest_api.py`, `tools/debug_launch.py`, and all 3 winget manifests.
`bump_version.py` updates all of them automatically — never hand-edit. Invoke `/bump`
(RULE-BUMP1); `tests/test_version_consistency.py` enforces consistency and must never be
bypassed.

### RULE 20: Winget CI job structure
The winget submission job must live in `release.yml` as `needs: [release]`. Never use a separate workflow triggered by `workflow_run`.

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
1. Add a `### vX.Y.Z` entry at the top of `CHANGELOG.md` (format: `changelog.instructions.md`);
   the script promotes the topmost header.
2. Replace the `### vX.Y.Z (current)` block under `## Changelog` in `README.md` with 3–5
   plain-English bullets for this version; the script promotes this header too. README shows
   only the current version: never keep older version blocks there.
3. Rewrite `_WHATS_NEW_ENTRIES` in `ui/help_tab.py`, then set `_WHATS_NEW_VERSION` to the new
   version. `bump_version.py` must never auto-bump that constant — it exists to prove a human
   rewrote the prose (v2.1.47 shipped v2.1.46's bullets).

Test-count figures in README and `docs/architecture.md` are recomputed by `bump_version.py`;
never hand-edit them. Enforced by `tests/test_version_consistency.py::test_whats_new_version` and
`bump_version.py::_preflight_whats_new()` (aborts before any file is written).

Detail: `docs/internal/rule-detail.md` § RULE-R1b.

### RULE-R2 (blocking): Winget locale manifest must be full — never minimal
Every winget submission must include all locale fields: Description, Tags, Moniker, PublisherUrl, PublisherSupportUrl, PackageUrl, LicenseUrl, ReleaseNotesUrl.

### RULE-R3 (blocking): Ookla.Speedtest.CLI must never be a winget PackageDependencies entry
Using `PackageDependencies` blocks install when the package is not in the official winget index.
The manifests in `.github/winget/` declare no dependency at all — the Ookla CLI is optional, and
the speedtest-cli backend is the default on a fresh install. If a declaration is ever added, it
must be `ExternalDependencies`.

### RULE-R4 (blocking): MSIX Version format must be exactly 4 parts (X.Y.Z.0)
`AppxManifest.xml` Version must be `X.Y.Z.0`. `bump_version.py` generates this automatically. `test_version_consistency.py::test_appxmanifest_msix_version_format()` validates it.

### RULE-R5 (blocking): The Windows app is a folder — ship `NetSentinel.exe` and `app-X.Y.Z` together, and keep the program file last in `installer.iss`

`NetSentinel.spec` makes `dist\NetSentinel\`: the program and its libraries in `app-X.Y.Z\` (macOS:
`NetSentinel.app`; Linux: `NetSentinel`, the helper `netsentinel-net` and `_internal/`, from which
`packaging/linux/build_packages.py` makes the `.deb` and the AppImage). The Windows program finds only the
folder of its own version.

- The Store package is made by `packaging/build_msix.ps1` and nowhere else. It copies the whole
  folder and stops when a part is missing.
- `installer.iss` `[Files]`: the libraries first, `NetSentinel.exe` last. Until the program is
  replaced, the version before still works. Never delete a library folder before that; other
  versions go in `RemoveOtherVersions()`, after everything is in place.
- Nothing may delete `sys._MEIPASS`: it is the installed app. Only `app_paths.unpacked_folder()`
  names a folder that may go.

Enforced by `tests/test_installer_script.py`, `tests/test_spec_hiddenimports.py` and
`tests/test_exit_cleanup_golden.py`. Why: `docs/spikes/one-folder-build.md`.

### RULE-R7 (blocking): The Linux build brings along only the libraries that `packaging/linux/libraries.py` lets through, and what the app starts gets none of them

A program loads each library once, so ours is also the one that the system's graphics driver gets. One that
was older than the driver ended the whole app on Network Map (v2.9.4). And PyInstaller names our folder in
`LD_LIBRARY_PATH`, which every program started by the app inherited: links did not open on GNOME.

- A new system library: into `SYSTEM` (`libraries.py`) with its Debian package in `SYSTEM_PACKAGES`
  (`build_packages.py`), or it comes along. The build stops when it is neither.
- Every entry point calls `give_others_their_own_libraries()` before it imports what may start a program.
- Try both packages on the oldest and the newest system: `tools/try_linux_packages.sh dist`. The machine
  that built them proves nothing.

Enforced by `tests/test_linux_libraries.py`, `tests/test_linux_packages.py` and
`tests/test_packed_linux.py`. Why: `docs/spikes/linux-network-helper.md` section 15.

### RULE-R8 (blocking): The snap gets no further plug without the maintainer's word, and a page says what its sandbox closes

Every plug beyond the list in `tests/test_snap_recipe.py` is a question to the store and one more command for the
user. Inside a snap the system's programs, `/proc/net`, the hidden files of the home folder and the key ring are closed.

- Linux code that starts a system program (`ip`, `nmcli`, `ssh`) or reads `/proc`, `/sys` or `/run`: a way
  without it, such as `nethelper/netlink.py`. Where there is none, the page says so with `app_paths.OUTSIDE_THE_SNAP`.
  An empty list there is a lie (RULE-SURF1). A snap raises `PermissionError`, not only `FileNotFoundError`.
- A ping goes through `modules/ping.py`. A file for the user goes to `user_home()` or `user_folder()`, one of the
  app to `get_app_data_dir()`. `Path.home()` is a folder of one version of the snap.
- Try it: `sudo tools/try_snap.sh FILE`, on a whole Ubuntu that can be thrown away.
- When only `build-snap` of a release failed, "Re-run failed jobs" repeats the fault of the tag. Start
  `.github/workflows/snap.yml` with the version instead. GitHub offers it only once it is on `main`.

Enforced by `tests/test_snap_recipe.py`, `tests/test_what_a_snap_cannot_do.py` and `tests/test_ping.py`.
Why: `docs/spikes/linux-network-helper.md` section 16.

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

VirusTotal votes across ~90 engines because any single engine is noisy on a new binary; failing
on one hit is a coin flip (v2.1.45: 1/92 failed the `release` job, which through
`needs: [release]` also skipped the release-notes security section and the whole `winget` job).
`scripts/vt_scan.py::classify()` returns `clean`, `flagged` (hits ≤ `VT_SOFT_FLAG_MAX`, default 2:
exit 0 with a `::warning::`, a step summary and a "Flagged by N/M engines" line in the release
notes) or `blocked` (exit nonzero; still blocks `winget`). "Prepend security section" runs
`if: always()`.

Never `gh run rerun` a job whose `needs:` chain includes the failed one — it rebuilds and
re-releases everything. For a human-judged false positive use `.github/workflows/winget-submit.yml`
(`workflow_dispatch`, `version` input); procedure in `docs/internal/vt-false-positive-runbook.md`.
Enforced by `tests/test_vt_scan.py` and `tests/test_update_release_body.py`.

Detail: `docs/internal/rule-detail.md` § RULE-REL1.

### RULE-REL2 (blocking): Every cosign signing call in the release job goes through `scripts/cosign_sign_retry.py` — cosign gives up on a transparency-log upload within about a second

Keyless signing uploads each signature to sigstore's Rekor log. cosign retries that upload
four times in about a second and then fails the step, and with it the whole `release` job and
`winget`. On 2026-12-11 a Rekor v1 write incident failed v2.6.2 three runs in a row, each on a
different artifact. The script re-runs the complete signing with waits growing to about five
minutes; each attempt gets a fresh key, so a retry never leaves a half-signed bundle.

```yaml
python scripts/cosign_sign_retry.py "$MSIX" "NetSentinel-${VER}.msix.bundle"
```

Never answer the outage with `--tlog-upload=false`: users verify the release against that log.
Enforced by `tests/test_cosign_sign_retry.py`.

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

`wingetcreate --submit` exits 0 once the PR exists. When `microsoft/winget-pkgs` applies an error
label it also adds `Needs-Author-Feedback`, assigns the PR to us, and auto-closes it after about
8 idle days (PR #430336 sat 64 h unnoticed). One author comment moves it to `Needs-Attention`.
Auto-comment only on labels in `AUTO_COMMENT_LABELS` (documented remedy: "add a comment");
everything else notifies a human. Never claim something not done: WDSI submission is a manual
web form, and nothing we ship is Authenticode-signed (cosign bundles are not), so never write
"the installer is signed".

Enforced by `tests/test_winget_pr_watch.py`, with `.github/workflows/winget-watch.yml` as the
runtime gate. Procedure: `docs/internal/vt-false-positive-runbook.md` Part 2.

Detail: `docs/internal/rule-detail.md` § RULE-W3.

### RULE-W4 (blocking): Ship no unsigned PE without VERSIONINFO, and never UPX-pack one

Our binaries are unsigned, so VERSIONINFO metadata is the only free reputation signal, and UPX
packing is a top-tier AV heuristic. Every spec sets `upx=False` and attaches a version resource
(UPX is on no builder today, so `upx=True` was a latent trap, not the cause of the v2.3.0
Defender flag). `packaging/version_info.py` reads the version from `app.py`'s
`setApplicationVersion(...)` at build time and raises on a miss — deliberately not a
`bump_version.py` target, whose `_sub()` only warns on a no-match.

Enforced by `tests/test_version_consistency.py` (`test_version_info_helper_matches_canonical`,
`test_specs_do_not_reenable_upx`, `test_specs_attach_a_version_resource`,
`test_installer_declares_version_metadata`).

Detail: `docs/internal/rule-detail.md` § RULE-W4.
