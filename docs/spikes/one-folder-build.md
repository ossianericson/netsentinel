# Spike — the Windows and macOS app as a folder instead of one packed file

**Status:** COMPLETE, implemented for v2.9.2. **Result: works.**
**Related:** RULE-SPIKE1, RULE-R5, RULE-W4, `NetSentinel.spec`, `installer.iss`,
`packaging/build_msix.ps1`, `modules/app_paths.py`.
**Trigger:** the measurements after v2.9.1. The packed app unpacks itself at every start.

## 1. What is involved

`NetSentinel.spec` built one packed file for every system. PyInstaller's bootloader unpacks it into
`_MEIxxxxxx` in the temp folder, starts it from there and deletes the folder at the end.

| Measured with v2.9.1 (Linux program, `--smoke`) | One file | Folder |
|---|---|---|
| Start | 6.4 to 7.5 s | 2.6 to 3.9 s |
| Written to the temp folder at every start | 763 MB | nothing |

- [PyInstaller's manual](https://pyinstaller.org/en/stable/operating-mode.html) says about Windows:
  do not give administrator rights to a one-file program. The bootloader opens the unpacked folder to
  the current user (`pyi_win32_initialize_security_descriptor`), so with "Run as administrator" a
  program without those rights can change the libraries while they load. NetSentinel asks for exactly
  that on its admin pages.
- A macOS `.app` made from one file is an error in PyInstaller 7 (`PyInstaller/building/osx.py`).
- When Windows, Setup or a crash ends the app, the 763 MB stay in the temp folder.

## 2. The frozen exe: what changes, and the trap

- `sys._MEIPASS` is the library folder next to the program, not a temp folder. All code that reads
  bundled files through it works unchanged.
- **The trap:** `Dashboard.closeEvent()` deleted `sys._MEIPASS`. In a folder build that is the
  installation: the first exit would have deleted it. Only `app_paths.unpacked_folder()` may name a
  folder to delete now: `_MEI*`, directly in the temp folder.
- matplotlib: PyInstaller's run-time hook points it to a new, empty temp folder at every start, in a
  folder build too. The app read every font on the PC again each time, and because
  `ui/shutdown.py::hard_exit()` skips `atexit`, the folder stayed. `chart_fonts.keep_font_list()`
  keeps the list in the app data folder.

## 3. PyQt6 and WebEngine

`collect_all("PyQt6")` packed all of Qt. Without it, PyInstaller's own hooks collect what the listed
modules need. `QtQml`, `QtQuick` and `QtQuickWidgets` are excluded as Python modules only: their
hooks add every QML plug-in with the 3D, video and style libraries behind it, while the C++
libraries WebEngine links to still come in. Also left out: Qt's translations (the app loads none),
WebEngine's languages except English, which it falls back to, and its developer tools.
Linux folder: 766 MB before, 563 MB after.

`--smoke-maps` draws both maps in the built app. Without one of WebEngine's files the interactive map
falls back to the classic view without a word, so an import check cannot notice.

## 4. Decisions

- **Linux stays one file.** Its install steps are "download, `chmod +x`, run".
- **The library folder carries the version** (`app-2.9.2`) on Windows. Inno Setup closes a running app
  only *after* `CurStepChanged(ssInstall)`, and its rollback does not bring overwritten files back. So
  "delete the old libraries, then copy" could leave neither version working. Now the new libraries
  land next to the old ones, the program file is replaced last, and the other folders go in
  `ssPostInstall`. Tried with Inno Setup 6.7 in Wine and on GitHub's Windows: when the program file
  cannot be replaced, Setup takes its files back and the old version starts.
- **`CloseApplications = force`.** The app lives in the tray and answers "close" by hiding.
  `app._end_with_the_session()` lets it end by itself; force is for older versions and hangs.
- **The CLI and the service stay one file each.** Shared with the window, their `import` would find
  half of matplotlib and scapy in the common folder, and `except ImportError` would no longer hold.
  The warning in section 1 does not reach the service: it runs as SYSTEM, and the bootloader opens
  its folder to SYSTEM only.
- **The Store package holds the same folder**, made by one script for the release and the branch check.

## 5. Found on the way: the background service never ran in the installed app

Setup offers it as a task. In v2.9.1 every command of `NetSentinel-svc.exe` that talks to Windows
stopped with `No module named 'win32timezone'` (tried with the released file), Windows starts a
service without arguments and the program then printed its help, and the uninstaller used a command
that does not exist. Fixed in `svc.py`, `NetSentinelSvc.spec` and `installer.iss`, because "update
with the service running" could not be tried otherwise.

With the service repaired, every later update ended with "file in use" (exit code 5). Restart Manager
closes the app but gets no service out of the way in time, and the packed program holds its file a few
seconds longer than Windows reports it as running. Setup stops the service itself in `PrepareToInstall`,
waits for the file, and starts it again in `DeinitializeSetup`, which also runs after a failed update.
Repeated in Wine with a small service that holds its file for three seconds after "stopped".

## 6. Proof

`.github/workflows/branch-windows.yml`, job "Build, install, start": update from the released version
while it runs, service, second and third start, an update that cannot replace the program, uninstall,
Store package. Tests: `test_exit_cleanup_golden.py`, `test_session_end_golden.py`,
`test_windows_service_golden.py`, `test_spec_hiddenimports.py`, `test_installer_script.py`.
