---
name: bump
description: >
  Run the full NetSentinel version bump and release workflow. Invoke whenever the user says
  "version bump", "bump version", "bump to X.Y.Z", "bump the version", "ship it", "release",
  "tag and release", or any variation. Handles CHANGELOG, README, What's New in-app,
  bump_version.py, push, and tag in the correct order. Also covers "re-push the tag",
  "retrigger CI", "send tags again" (retag mode, no version bump).
role: worker
user-invocable: true
---

# NetSentinel Version Bump & Release

## Two modes

| User says | Mode |
|---|---|
| "bump to X.Y.Z", "version bump", "release" | **Full bump** — new version number, CHANGELOG, push + tag |
| "re-push the tag", "retrigger CI", "send tags again" | **Retag** — same version, move tag to HEAD, no CHANGELOG |

---

## Mode A: Full bump

### Step 0 — Determine the target version

Use the version the user specifies. If none given, increment the current patch digit (X.Y.Z → X.Y.Z+1).
Run to confirm current version:
```powershell
python -c "import re; print(re.search(r'setApplicationVersion\(\"(.+?)\"\)', open('app.py').read()).group(1))"
```

### Step 1 — Run the commit gate first

Before touching any version file, the working tree must be clean.
Invoke `/commit-gate` (Steps 1–3 only — the bump itself IS the commit, so no separate git commit instruction is needed yet).

If the commit gate fails, fix the failures before proceeding.

### Step 2 — Write the CHANGELOG.md entry

Add a `### vX.Y.Z` entry at the **top** of `CHANGELOG.md`, following the format already in that file.

Required structure (omit empty groups):
```
### vX.Y.Z
**Added**
- One line per new feature or module

**Changed**
- One line per behaviour change

**Fixed**
- One line per bug fix

**Security**
- One line per security hardening (always last)
```

Rules for entries:
- One line per logical change. Combine related commits into one entry.
- Use backticks for code references: module names, page labels, file paths.
- Start each bullet with a capital letter; no trailing period.
- Do NOT include version-bump machinery ("bump to vX.Y.Z", "update winget manifests").
- Do NOT pad ("various improvements", "minor fixes").

### Step 3 — Update README.md changelog summary

Under `## Changelog` in `README.md`, update the topmost `### vX.Y.Z (current)` block to a
3–5 bullet plain-English summary of the most important changes. This is the public-facing
highlights; full history lives in CHANGELOG.md. Replace the previous version's block: README
shows only the current version.

### Step 4 — Update "What's New" in ui/help_tab.py

Edit the `_WHATS_NEW_VERSION` / `_WHATS_NEW_ENTRIES` pair at the **top** of `ui/help_tab.py`:

1. Rewrite `_WHATS_NEW_ENTRIES` to match this version's CHANGELOG entry — plain-English,
   user-facing phrasing (RULE-A1), not the CHANGELOG's technical wording.
2. Set `_WHATS_NEW_VERSION` to the new version.

This is hand-written prose — `bump_version.py` never rewrites it (auto-bumping the constant
would relabel the last release's bullets as this one). Skipping this step is not a silent
miss any more: Step 5 aborts before touching a single file (RULE-R1b).

### Step 5 — Run bump_version.py

```powershell
python bump_version.py X.Y.Z
```

This updates all tracked version files, runs consistency tests, and **auto-commits** the version
files. Do NOT manually edit `app.py`, `cli.py`, `apm.yml`, `installer.iss`, winget manifests —
`bump_version.py` handles all of them.

It also recomputes the test-count figures (README badge, both README prose mentions, and the
`docs/architecture.md` "test suite has N tests across M files" line) via
`pytest --collect-only`, so don't hand-edit those either — they self-correct on every bump.

If `bump_version.py` exits non-zero: fix the reported failures before continuing.

`bump_version.py` handles every tracked version file (RULE 11) — don't hand-edit any of them.

### Step 6 — Squash everything into one release commit

The user works with many small local WIP commits between releases and never pushes them
individually — `origin/main` must only ever receive **one commit per release**. `bump_version.py`
(Step 5) also auto-commits separately (`chore: bump version to vX.Y.Z`), so by this point there
are almost always ≥2 local commits ahead of `origin/main`.

Check how many:
```powershell
git log origin/main..HEAD --oneline
```

If more than one commit — or the single commit isn't already named `release: vX.Y.Z` — squash
everything ahead of `origin/main` into one commit:
```powershell
git reset --soft origin/main
git commit -m "release: vX.Y.Z"
```

`--soft` keeps every file change staged, so nothing is lost — it only rewrites local history,
never anything already pushed. Do this **before** the monkey test so the build that gets tested
is byte-for-byte what will be pushed.

### Step 7 — Get a clean 30-minute monkey test from the user (RULE-CHAOS1)

Version bumps require a clean monkey session before the tag push. **The agent does not launch
the session** — ask the user to run it themselves and paste the results:

```powershell
tools/run_all_monkey_tests.ps1
# or:
python tools/monkey_test.py --source --seed 99 --duration 1800
```

If the pasted results show crashes or hangs: fix them, re-run Steps 1–5, then ask the user to
re-run the monkey test. If clean: proceed to Step 8.

Do NOT skip this step and do NOT proceed to Step 8 until the user has pasted a clean result.

### Step 8 — Push branch and tag

`bump_version.py` auto-commits, so only push and tag remain:

```powershell
git push origin main
git tag vX.Y.Z
git push origin vX.Y.Z
```

**Critical — branch push must precede the tag push.** `codeql.yml` and `docs.yml` trigger on
`push: branches: [main]`; pushing only the tag means CI never runs on the commit.

**Non-semver tags are blocked.** Tags like `v1.9.52-codeql` break `AppxManifest.xml`
(requires `X.Y.Z.0`) and the version-consistency tests. Plain semver only.

### Self-verification checklist

Before presenting the result to the user, confirm every box:

- [ ] CHANGELOG.md has a `### vX.Y.Z` entry with full detail
- [ ] README.md `## Changelog` block updated with 3–5 bullet summary
- [ ] "What's New" in `ui/help_tab.py` matches the changelog
- [ ] `assets/store/partner-center-listing.md` "What's new in this version" holds this release's notes (hand-maintained; the user pastes it into Partner Center at the next submission)
- [ ] `bump_version.py X.Y.Z` exited 0; consistency test passed
- [ ] Exactly one commit ahead of `origin/main`, named `release: vX.Y.Z`
- [ ] User pasted a clean 30-minute monkey test result (seed 99)
- [ ] `git push origin main` completed before tag push
- [ ] `git tag vX.Y.Z` and `git push origin vX.Y.Z` completed

If architecture docs need updating (new modules, new pages), do those before
Step 5 so the bump commit includes everything.

### After the release run finishes

The bump is not the end of the release — winget distribution is downstream of it and used
to be unwatched. Median time to merge is ~1 h (28 of the first 30 PRs merged inside 4 h),
so a submission still open after a few hours is worth a look.

- [ ] Release run green, including the `winget` job
- [ ] winget PR merged: `gh search prs --repo microsoft/winget-pkgs --author <you> --limit 3`
- [ ] Microsoft Store: Actions → "Microsoft Store upload" → Run workflow, approve it, and after certification press "Publish now" in Partner Center (`docs/internal/store-upload.md`)

You do **not** need to poll it. `.github/workflows/winget-watch.yml` checks every 30 minutes
and opens an issue in this repo if the PR is flagged — and for the "cannot reproduce" label
family it posts the author comment that moves the PR from `Needs-Author-Feedback` to
`Needs-Attention` (RULE-W3). If an issue appears, follow
`docs/internal/vt-false-positive-runbook.md` Part 2.

Why this box exists: v2.3.0's PR was flagged 30 minutes in and then sat for 64 hours because
nobody knew — and a PR left under `Needs-Author-Feedback` is auto-closed after 8 idle days.

---

## Mode B: Retag (same version, retrigger CI)

When the user says "re-push the tag", "retrigger CI", or "send tags again" **without** a
version bump, the tag must be moved to HEAD before pushing. Simply deleting and re-pushing
the tag without moving it re-pushes to the **same old commit** — CI silently runs the
old workflow.

```powershell
# Confirm current tag vs HEAD before touching anything
$tagCommit  = git rev-parse vX.Y.Z
$headCommit = git rev-parse HEAD
if ($tagCommit -ne $headCommit) {
    Write-Host "Tag is behind HEAD — moving it"
}

# Move tag to HEAD
git push origin --delete vX.Y.Z   # remove from remote
git tag -d vX.Y.Z                  # remove locally
git tag vX.Y.Z HEAD                # re-create at HEAD
git push origin vX.Y.Z             # push — triggers CI
```

**Why this matters:** GitHub Actions uses the workflow file from the commit the tag points to.
If the tag still points to an older commit (e.g. before a `release.yml` fix was merged),
CI runs the old, unfixed workflow — silently, with no error.

This mode does NOT apply to normal version bumps (Mode A). A bump always creates a brand-new
tag at the just-committed HEAD.

---

## Rationalization prevention

| Excuse | Reality |
|---|---|
| "I'll update CHANGELOG after" | CHANGELOG must precede `bump_version.py` — the script promotes the topmost header |
| "Monkey test takes too long, I'll skip it" | Every version bump requires it. Fix crashes before shipping |
| "I'll push the tag first, branch after" | Branch push must come first — CI won't run on tag-only push |
| "README is close enough, I'll fix it later" | The bump commit is the canonical record. Fix it now |
| "The WIP commits don't matter, I'll leave them" | `origin/main` gets exactly one commit per release — squash in Step 6, always |
