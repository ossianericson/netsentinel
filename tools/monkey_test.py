#!/usr/bin/env python3
"""
tools/monkey_test.py - Chaos / monkey harness for NetSentinel
==============================================================
Launches the app, then hammers the live UIA control tree for N iterations,
logging every interaction and detecting crashes, hangs, and memory leaks.

Usage (exe):
    python tools/monkey_test.py "dist\\NetSentinel\\NetSentinel.exe"

Usage (source - skips build step, faster iteration):
    python tools/monkey_test.py --source

Usage (attach to already-running app):
    python tools/monkey_test.py --connect

Options:
    --source              Launch via "python app.py" instead of an exe
    --connect             Attach to an already-running NetSentinel window
    -n / --iterations N   Iterations (default: 200)
    --duration SECS       Run by wall-clock time instead of a fixed iteration count
                          (overrides -n/--iterations when both are given)
    --chaos LEVEL         mild | moderate | wild (default: moderate)
    --seed N              RNG seed for reproducibility
    --no-screenshots      Skip PIL screenshots on crash
    --mem-limit MB        RSS limit before leak warning (default: 800)
    --log FILE            Log file path (default: netsentinel_monkey.log)
    --max-restarts N      Max app restarts on unexpected exit (default: 3)
    --warmup-secs SECS    Wait after overlay dismissal before first click (default: 5)

Requirements:
    pip install pywinauto psutil Pillow

Exit codes:
    0  All iterations completed, no crash
    1  App crashed or became unresponsive during testing
    2  Could not launch or connect to app
"""

import argparse
import collections
import ctypes
import dataclasses
import json
import logging
import random
import shutil
import string
import subprocess
import sys
import time
import threading
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

# ── Dependency checks ──────────────────────────────────────────────────────────

try:
    import psutil
except ImportError:
    if __name__ == "__main__":
        sys.exit("ERROR: psutil required.  pip install psutil")
    raise ImportError("psutil required — pip install psutil")

try:
    from pywinauto import Application, Desktop
    from pywinauto.base_wrapper import ElementNotEnabled, ElementNotVisible
    from pywinauto.controls.uiawrapper import UIAWrapper
    from pywinauto.findwindows import ElementNotFoundError
    from pywinauto.keyboard import send_keys as _send_keys
    from pywinauto.uia_element_info import UIAElementInfo
except ImportError:
    if __name__ == "__main__":
        sys.exit("ERROR: pywinauto required.  pip install pywinauto")
    raise ImportError("pywinauto required — pip install pywinauto")

try:
    from PIL import ImageGrab
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

# ── Constants ──────────────────────────────────────────────────────────────────

_VERSION = "1.6.8"
# Title STARTS with "NetSentinel" — never matches VS Code's
# "monkey_test.py — NetSentinel — Visual Studio Code" title.
_WINDOW_RE = r"^NetSentinel"
_CONNECT_POLL = 2.0         # seconds between connection attempts
_HEALTH_INTERVAL = 2.0      # seconds between background health checks


def _crash_log_path() -> Optional[Path]:
    """Path of the crash log app.py's faulthandler writes to (see RULE 23).

    Resolved via the app's own get_app_data_dir() so the harness and the app can
    never disagree about the location.
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from modules.utils import get_app_data_dir
        return Path(get_app_data_dir()) / "netsentinel_crash.log"
    except Exception:
        return None  # non-fatal — crash-log watching is best-effort


def _shutdown_log_path() -> Optional[Path]:
    """Path of netsentinel_shutdown.log, which Dashboard.closeEvent() writes on
    the real quit path. Same resolution as _crash_log_path() (RULE 23)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from modules.utils import get_app_data_dir
        return Path(get_app_data_dir()) / "netsentinel_shutdown.log"
    except Exception:
        return None  # non-fatal — quit classification then reads as "not delivered"


#: Line Dashboard.closeEvent() logs the moment it starts the real shutdown path.
_CLOSE_EVENT_MARKER = "closeEvent: real shutdown path"


def _file_size(path: Optional[Path]) -> int:
    """Byte size of *path*, 0 when it is missing or unreadable."""
    try:
        return path.stat().st_size if path is not None else 0
    except OSError:
        return 0  # missing log — treat as empty


def _read_appended(path: Optional[Path], offset: int) -> str:
    """Text appended to *path* after byte *offset* ('' when there is none)."""
    if path is None:
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""  # missing log — nothing was appended


def classify_quit(alive: bool, shutdown_log_delta: str) -> str:
    """Classify a real-quit attempt once its deadline has passed.

    *shutdown_log_delta* is only what netsentinel_shutdown.log gained after the
    close click. Returns:
      "exited"        — the process is gone.
      "hang"          — still alive AFTER the app logged its real shutdown path:
                        a genuine shutdown hang (an app defect).
      "not_delivered" — still alive and the app never logged a closeEvent: the
                        close never reached it (e.g. an open popup menu ate the
                        click). A harness problem, never an app hang.
    """
    if not alive:
        return "exited"
    if _CLOSE_EVENT_MARKER in shutdown_log_delta:
        return "hang"
    return "not_delivered"


def _tracemalloc_log_path() -> Optional[Path]:
    """Path of the tracemalloc snapshot log app.py writes to under --tracemalloc.

    Same resolution mechanism as _crash_log_path() (get_app_data_dir(), RULE 23).
    app.py truncates this file fresh on every launch (RULE-TM1), so a mid-phase
    MonkeyTest._restart_app() destroys everything logged before the restart
    unless it is salvaged first — see MonkeyTest._salvage_tracemalloc_log().
    """
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from modules.utils import get_app_data_dir
        return Path(get_app_data_dir()) / "tracemalloc_snapshots.log"
    except Exception:
        return None  # non-fatal — salvage is best-effort

# ── Windows power management ───────────────────────────────────────────────────
_ES_CONTINUOUS       = 0x80000000
_ES_SYSTEM_REQUIRED  = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002

# HWNDs of windows that must never receive WM_CLOSE from the dialog-guard.
# Captured at import time, before the app is launched, so they reflect the
# environment hosting the monkey test (PowerShell console, Windows Terminal,
# VS Code integrated terminal, etc.).
#
# _OWN_CONSOLE_HWND  — classic Win32 console (GetConsoleWindow); NULL in
#                       pseudo-terminals (VS Code, Windows Terminal conpty).
# _OWN_FOREGROUND_HWND — whatever window was in the foreground when the
#                        script was imported.  In VS Code this is the VS Code
#                        Electron window (class "Chrome_WidgetWin_1"); in a
#                        classic console it overlaps with _OWN_CONSOLE_HWND.
try:
    _OWN_CONSOLE_HWND: int = ctypes.windll.kernel32.GetConsoleWindow()
except Exception:
    _OWN_CONSOLE_HWND = 0

try:
    _OWN_FOREGROUND_HWND: int = ctypes.windll.user32.GetForegroundWindow()
except Exception:
    _OWN_FOREGROUND_HWND = 0

# UIA control types the dispatcher knows how to handle.
# Hyperlink is intentionally excluded — clicking UIA Hyperlink controls
# activates their default action (follows the link), which opens Chrome,
# IE, Spotify, or any registered URI-scheme handler outside the app.
_SUPPORTED_TYPES = frozenset({
    "Button", "Edit", "ComboBox", "CheckBox", "RadioButton",
    "ListItem", "TabItem", "Slider", "TreeItem",
    "MenuItem", "SplitButton",
})

# ── NetSentinel-specific blacklist ─────────────────────────────────────────────
#
# Matched case-insensitively against (control_name + " " + automation_id).
# Add patterns here whenever a new page introduces a dangerous button.
#
_BLACKLIST: List[str] = [
    # --- External side effects (notifications, webhooks, email) ---
    "send test",        # "Send Test Email", "Test Send"
    "test email",
    "test webhook",
    "test push",        # Pushover test
    "test ntfy",
    "test telegram",
    "send email",
    "publish",          # MQTT "Publish" button
    # --- Active network scans (long-running, may affect real network) ---
    "run login test",   # credentialed_scan — can lock accounts
    "start scan",
    "launch scan",
    "full discovery",
    "syn scan",
    "port scan",
    "scan ports",        # Port Scanner page "Scan Ports" button — TCP connect scan
    "run diagnostics",  # triggers several network probes
    # --- Destructive data operations ---
    "delete",
    "remove device",
    "clear all",
    "wipe",
    "purge",
    "reset to default",
    "forget",           # HubCard "Forget" / device page "Forget Saved Password" — deletes from the
                        # keychain of this PC, which the owner's installed app reads too
    # --- External installer triggers (hangs UI waiting for winget) ---
    "install speedtest",
    "install ookla",
    "install npcap",
    # --- Window chrome (frameless titlebar buttons) ---
    # ONLY app-lifecycle controls belong here.  A control may be blacklisted
    # because clicking it kills or hides the app under test -- NEVER because
    # clicking it crashed the app.  A crash is the harness doing its job; the
    # fix is to fix the app, not to stop clicking the button.
    #
    # History: maximize/restore used to be blacklisted here (and the whole top
    # 60px of the window was spatially excluded in _enabled_controls()).  That
    # made the entire header invisible to chaos testing, which is why a broken
    # maximize button -- it called showFullScreen(), covering the taskbar --
    # shipped to users unnoticed.  Maximize/restore are benign and reversible,
    # so they are now exercised; see _act_window_chrome().
    "",   # Close   -- terminates the app under test
    "",   # Minimize -- hides the window, so UIA can no longer see any control
    "close/x",     # accessible-name variant of the close button
    # NOTE: "_chromebutton" (auto_id catch-all) deliberately NOT blacklisted --
    # it also matched maximize/restore.  Close/minimize are caught by glyph above.
    # --- System power / OS lifecycle (initiates Windows restart or shutdown) ---
    # These are the primary source of the "Windows restart dialog" bug — any button
    # containing these words must never be clicked during automated testing.
    "restart",       # "Restart", "Restart Service", "Restart Now", "Restart App"
    "reboot",        # "Reboot Router", "Reboot Device", "Reboot System"
    "shutdown",      # "Shutdown", "Shut Down System"
    "power off",     # "Power Off Device"
    # --- App lifecycle ---
    "quit",
    "exit application",
    "start minimised",  # Settings "Start minimised to the system tray" checkbox.
                        # Writes QSettings startup/start_minimised, which app.py
                        # honours on EVERY later launch by never showing a window
                        # at all -- so one chaos click leaves nothing for UIA to
                        # find (or for _assert_focus()/_focus_heartbeat() to
                        # reclaim) for the rest of the run and every future run on
                        # the machine.  Same app-lifecycle harm as minimize above,
                        # only persistent.  _reset_hazardous_settings() clears an
                        # already-set value; this stops it being set again.
    # --- Windows Settings openers (ms-settings: URIs, tabs_network.py) ---
    # Settings is ApplicationFrameHost.exe, which _is_system_hwnd() matches, so
    # the harness never closes it, and it outlives the app. One click in the
    # 2026-12-26 run's first sweep held the foreground for every later phase.
    # tests/test_monkey_settings_page_blacklist.py fails when a new opener
    # matches none of these.
    "wi-fi settings",
    "ethernet settings",
    "network status",
    "vpn settings",
    "firewall & security",
    # --- File open/save dialogs (Windows native) — must never be opened ---
    # A Windows file picker steals focus from the app and stalls the harness.
    "browse",           # any "Browse…" button for file/folder selection
    "folder",           # "Open Plugins Folder" (tabs_recon.py, settings_cards.py),
                        # "Open Folder ›" (reports_page.py) — spawns a real Windows
                        # Explorer window (subprocess.Popen(["explorer", ...]) or
                        # QDesktopServices.openUrl on a folder path) that steals
                        # foreground focus.  Explorer is not a Win32 dialog (class
                        # #32770) so _dismiss_blocking_dialogs() never catches it, and
                        # it does not match _is_system_hwnd() either — once open, the
                        # tester's coordinate-based click_input() calls can land on
                        # the Explorer window instead of NetSentinel controls
                        # (confirmed cause of "monkey clicking around in File
                        # Explorer" after ~10 min of a chaos run).
    "floor plan",       # WiFi Heatmap — floor plan image import
    "choose file",      # generic file picker label
    "select file",      # generic file picker label
    "load plugin",      # plugin file loader
    "import plugin",    # plugin file loader
    "save as",          # Save As… dialog
    "generate report",  # triggers a file-save dialog
    # Every other QFileDialog opener in ui/ (swept 2026-12-14 after Geo Map's
    # "Import a .mmdb file…" let the monkey drive a native dialog for 33 s:
    # +169,820 b of 0x8001010e crash-log dumps). Kept narrow so export controls
    # that open no dialog stay covered. tests/test_monkey_file_dialog_blacklist.py
    # fails when a new opener's text matches none of these.
    ".mmdb",            # Geo Map "Import a .mmdb file…" → getOpenFileName
    "↓ export",         # "↓ Export" (CVE, Inventory, log source panel), "↓ Export HTML" (Config Snapshots)
    "export…",          # What's Wrong? "Export…", Overview "⬇  Export…"
    "export diff",      # Inventory Changes "⬇ Export Diff as CSV"
    "export selection", # Devices bulk bar "Export selection"
    "sanitized png",    # Network Map "Share (Sanitized PNG)"
    "save png",         # Protocol Visualizer "Save PNG…", Overview share-card menu
    "save html",        # Overview share-card menu "Save HTML…"
    "storyboard",       # Protocol Visualizer "▤  Storyboard" / "Export storyboard…"
    "export settings",  # Settings "Export settings (JSON)"
    "import settings",  # Settings "Import settings"
    "load survey",      # WiFi Heatmap "▶  Load Survey"
    "⊟  network health report",  # ISP report button; glyph keeps the nav page itself clickable
    # --- Export / file creation (clutters disk, may open save dialogs) ---
    "export pdf",
    "export csv",
    "export json",
    "export report",
    "export png",       # Network Map / WiFi Heatmap — opens native OS file save dialog
    "save pdf",
    "save report",
    # --- Log-hub file loaders (opens native OS file open dialog) ---
    "load & analyse",   # Network Logger "⊕  Load && Analyse" — UIA name shows one "&"
    "load  analyse",    # older UIA form, when the lone "&" was eaten as a mnemonic
    "load analyse",     # variant — single-space normalised form
    # --- Credential / auth dialogs that block automation ---
    "sign in",
    "authenticate",
    # --- Dangerous config actions ---
    "factory reset",
    "restore defaults",
    # --- Active network probes added in v2.0+ ---
    "run probe",        # Service Diagnostics — fires DNS/TCP/HTTPS/ICMP/traceroute
    "diagnose",         # Service Heartbeat "Diagnose →" button → fires probes
    "run health check", # health check probe
    "check connection", # connectivity probe
    "run selected",     # Overview page Security Scan panel "Run Selected" → _advance_security_audit() fires selected tools sequentially
    "rescan",           # Scan Center card "▶  Rescan" → rescan_requested signal → triggers full network scan
    "re-run",           # re-triggers any prior scan/probe
    "run again",        # re-triggers any prior scan/probe
    # --- Packet capture / active monitors (Scapy / Npcap) ---
    # "start capture" only matched "App Traffic" button but NOT "Start STP Capture"
    # or "Start Broadcast Capture" (word between "start" and "capture").
    # Replace with bare "capture" to catch ALL capture-starting buttons regardless
    # of what appears between the words.
    "capture",          # catches: "Start STP Capture", "Start Broadcast Capture",
                        #          "Start App Traffic Capture", etc.
    "start sniff",      # 802.11 monitor — passive frame capture
    "start detection",  # DHCP Rogue — passive ARP/DHCP sniff
    # --- Npcap install/download buttons (open external browser or installer) ---
    # NpcapMissingBanner shows these buttons on all Npcap-required pages.
    # Clicking them opens a browser (focus steal) or a Windows installer dialog.
    "download npcap",   # NpcapMissingBanner "Download Npcap →" (Windows)
    "get npcap",        # NpcapMissingBanner "Get Npcap at npcap.com →" (Store)
    "view download",    # NpcapMissingBanner "View download →" (macOS/Linux)
    # --- Network segment editor (opens blocking inline dialog) ---
    "add segment",      # opens segment name/colour editor dialog
    # --- Scheduled task triggers ---
    "run now",          # fires scheduled report delivery immediately
    "schedule now",     # fires a maintenance window or scheduled task
    # --- Extend / Hardware Hub (file dialogs + blocking modals) ---
    # These buttons open QFileDialog or modal wizard dialogs.  Even with
    # DontUseNativeDialog, the dialog briefly takes foreground; if
    # _post_click_dialog_guard() fires while GetForegroundWindow() transiently
    # returns the Windows Desktop HWND, _dismiss_native_window() sends
    # WM_CLOSE to the Desktop, triggering the Shut Down Windows dialog.
    "add integration",  # HardwareIntegrationPage "＋ Add Integration" → QFileDialog.getOpenFileName
    "import .nspkg",    # HardwareIntegrationPage "⬡ Import .nspkg" → QFileDialog.getOpenFileName
    "nspkg",            # catch any variant of the .nspkg import button
    "save template",    # PluginGuide "💾 Save template as .py…" → QFileDialog.getSaveFileName
    "new plugin",       # HardwareIntegrationPage "⬡ New Plugin" → blocking modal wizard dialog
    # --- HubCard per-plugin action buttons (open file dialogs or credential dialogs) ---
    "re-import",        # HubCard "⤵ Re-import" → QFileDialog.getOpenFileName via _on_browse()
    "re-enter",         # HubCard "🔑 Re-enter Password" → show_credential_dialog() modal
    "install dep",      # HubCard "⬇ Install dependency" → PipInstallDialog modal
    # --- Opens external browser/app on a real file or URL (confirmed by a real-mouse
    # chaos run, 2026-07-05: monkey_mouse_test.py launched Edge + Explorer windows
    # mid-run by real-clicking these) ---
    "open log file",    # Network Logger "Open Log File" (tabs_logger.py) → webbrowser.open()
    "open dashboard",   # Home "Open Dashboard" (home_data_mixin.py) → QDesktopServices.openUrl()
    "open in browser",  # Lab Mode / Overview / Network Doc post-export → webbrowser.open()
    "write a review",   # What's Wrong? review card (review_card.py) → opens the Microsoft Store
    "share on github",  # same card in non-Store builds → opens the browser
    "rate netsentinel", # Help and Ctrl+K → the same review page
    "view on nvd",      # CVE Lookup row context menu → webbrowser.open(nvd.nist.gov/...)
    "open in editor",   # Plugin wizard "Plugin Created" dialog (plugin_wizard_mixin.py) →
                        # os.startfile() on the generated .py template. On a stock Windows
                        # box .py has no editor association, so it opens in Notepad, which
                        # steals foreground focus (not a #32770 dialog, so the dialog-guard
                        # can't catch it by class). "new plugin"/"save template" already
                        # block the entry points; this covers the post-create dialog too.
]

# Safe pages to navigate to via the Ctrl+K command palette.
# Only read-only / lightweight pages are listed.
_SAFE_PAGES: List[str] = [
    # Getting Started — always-safe read-only entry points
    "Dashboard", "Home",
    # Monitor — read-only aggregated views (no scan buttons)
    "Monitor Status", "Network Timeline", "Availability History",
    "Inventory Changes", "Uptime & SLA",
    # Reports / Analysis — read-only
    "Network Grade", "Trend Forecasts", "IP Calculator", "Network Doc",
    "Root Cause Correlator",
    # Always-on passive logger — read-only display
    "Network Logger",
    # Geolocation / viz — no network calls
    "Geolocation Map", "Protocol Visualizer",
    # Education — fully read-only
    "Lab Mode", "Feature Guide", "Help & Reference",
]

# Keyboard shortcuts that are safe to inject at any time.
_SAFE_SHORTCUTS: List[str] = [
    "^f",       # Ctrl+F — sidebar search
    "{ESC}",    # Esc    — close flyout / dismiss overlay
]

# ── Configuration ──────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Config:
    exe_path: Optional[str] = None   # None when using --source or --connect
    use_source: bool = False
    connect_only: bool = False       # attach to already-running app, do not launch
    iterations: int = 200
    duration_secs: Optional[float] = None  # when set, run by wall-clock time instead of iteration count
    chaos: str = "moderate"          # mild | moderate | wild
    seed: Optional[int] = None
    screenshots: bool = True
    mem_limit_mb: int = 1500         # main-process RSS limit (children have their own)
    child_mem_limit_mb: int = 1000   # all child processes together (ping.exe/conhost.exe
                                     # during a sweep reach ~832 MB; a WebEngine leak grows past it)
    app_cwd: str = ""                # CWD for the launched app; empty = repo root (source) /
                                     # inherited (exe). The runner points it at a scratch dir so a
                                     # stray relative-path write cannot land in the repo.
    output_dir: str = "test_output"  # all generated files written here
    log_file: str = ""               # empty = auto-derive from output_dir
    cpu_threshold: float = 35.0      # % CPU — wait below this before acting
    cpu_wait_max: float = 12.0       # max seconds to wait for CPU to settle
    nav_prob: float = 0.15           # probability of a navigation action per iteration
    history_size: int = 15
    focus_interval: float = 1.5     # seconds between focus-heartbeat pulses
    prevent_sleep: bool = True       # suppress Windows sleep/screensaver
    tracemalloc: bool = False        # enable in-process tracemalloc snapshots in app
    gc_census: bool = False          # enable in-process gc.get_objects() class-count census in app
    vmem_census: bool = False        # enable in-process VirtualQuery region-type census in app
    procdump: bool = False           # attach Sysinternals ProcDump to the launched process (RULE-DBG2)
    max_restarts: int = 3            # auto-restart app when window vanishes unexpectedly
    max_consecutive_focus_skips: int = 20  # restart app if a system window (e.g. the
                                            # desktop) holds foreground this many
                                            # iterations in a row — see _run_one()
    warmup_secs: float = 5.0        # seconds to wait after overlay dismissal before first click
    connect_timeout_secs: float = 60.0  # seconds to wait for the window after launch
    unresponsive_secs: float = 45.0     # seconds without a completed iteration before hang alarm
                                         # (raised from 20 -- "Update Feeds" on Threat Intel takes ~26 s)

    def resolved_log_file(self) -> str:
        if self.log_file:
            return self.log_file
        return str(Path(self.output_dir) / "monkey.log")


# ── Statistics ─────────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Stats:
    t0: float = dataclasses.field(default_factory=time.time)
    completed: int = 0
    skipped: int = 0
    exceptions: int = 0
    crashes: int = 0
    blacklisted: int = 0
    peak_rss_mb: float = 0.0        # main + children (RULE-DBG4), across every process segment
    peak_main_rss_mb: float = 0.0   # main process only
    peak_child_rss_mb: float = 0.0  # all child processes together
    # One entry per app process (a restart starts a new one), so a restart that
    # resets RSS cannot hide the trend — see MonkeyTester._begin_rss_segment().
    rss_segments: List[Dict] = dataclasses.field(default_factory=list)
    focus_stolen: int = 0   # how many times another window grabbed foreground
    off_window: int = 0     # raw-mouse actions skipped: target point outside live window rect
    restarts: int = 0       # app restart count (auto-restart on unexpected exit)
    by_type: Dict[str, int] = dataclasses.field(default_factory=dict)
    by_action: Dict[str, int] = dataclasses.field(default_factory=dict)

    def record(self, ctype: str, action: str) -> None:
        self.by_type[ctype] = self.by_type.get(ctype, 0) + 1
        key = action.split(":")[0]
        self.by_action[key] = self.by_action.get(key, 0) + 1

    @property
    def elapsed(self) -> float:
        return time.time() - self.t0

    def to_dict(self) -> Dict:
        return {
            "elapsed_s": round(self.elapsed, 1),
            "iterations_completed": self.completed,
            "iterations_skipped": self.skipped,
            "exceptions_caught": self.exceptions,
            "crashes": self.crashes,
            "blacklisted_skipped": self.blacklisted,
            "peak_rss_mb": round(self.peak_rss_mb, 1),
            "peak_main_rss_mb": round(self.peak_main_rss_mb, 1),
            "peak_child_rss_mb": round(self.peak_child_rss_mb, 1),
            "rss_segments": [dict(seg) for seg in self.rss_segments],
            "focus_stolen_count": self.focus_stolen,
            "off_window_skips": self.off_window,
            "restarts": self.restarts,
            "by_control_type": self.by_type,
            "by_action": self.by_action,
        }


# ── Action history ─────────────────────────────────────────────────────────────

@dataclasses.dataclass
class Action:
    n: int
    ts: str
    ctype: str
    name: str
    auto_id: str
    action: str
    result: str


class History:
    def __init__(self, maxsize: int):
        self._q: collections.deque = collections.deque(maxlen=maxsize)

    def add(self, a: Action) -> None:
        self._q.append(a)

    def dump(self) -> List[Dict]:
        return [dataclasses.asdict(a) for a in self._q]

    def fmt(self) -> str:
        lines = ["Last actions (oldest -> newest):"]
        for a in self._q:
            lines.append(
                f"  [{a.ts}] #{a.n:4d}  {a.ctype:<14} {a.action:<24}  "
                f"name={a.name!r}  -> {a.result}"
            )
        return "\n".join(lines)


# ── Logging ────────────────────────────────────────────────────────────────────

def _setup_log(log_file: str) -> logging.Logger:
    log = logging.getLogger("monkey")
    log.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s [%(levelname)-5s] %(message)s", "%H:%M:%S.%f"[:-3])
    # Use errors='replace' so non-cp1252 characters in window titles / control
    # names produce a '?' rather than crashing the entire test run.
    import io as _io
    ch = logging.StreamHandler(_io.TextIOWrapper(
        sys.stdout.buffer, encoding=sys.stdout.encoding or "utf-8", errors="replace"
    ))
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    log.addHandler(ch)
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    log.addHandler(fh)
    return log


# ── Helpers ────────────────────────────────────────────────────────────────────

def _safe_name(ctrl) -> str:
    try:
        return (ctrl.window_text() or "").strip()[:80]
    except Exception:
        return ""


def _safe_id(ctrl) -> str:
    try:
        return (ctrl.element_info.automation_id or "").strip()[:80]
    except Exception:
        return ""


def _safe_type(ctrl) -> str:
    try:
        return ctrl.element_info.control_type or "Unknown"
    except Exception:
        return "Unknown"


def _wait_gone(procs, timeout: float) -> tuple:
    """Wait for terminated processes: ([(proc, exit code or None)], [still alive]).

    Not psutil.wait_procs(): it lets AccessDenied through, which Windows can answer for a
    process that is on its way out. That is no reason to end the run, so the PID is
    watched instead.
    """
    deadline = time.monotonic() + timeout
    gone, alive = [], []
    for p in procs:
        code = None
        try:
            code = p.wait(timeout=max(0.0, deadline - time.monotonic()))
        except psutil.TimeoutExpired:
            alive.append(p)
            continue
        except psutil.AccessDenied:
            while psutil.pid_exists(p.pid) and time.monotonic() < deadline:
                time.sleep(0.05)
            if psutil.pid_exists(p.pid):
                alive.append(p)
                continue
        except psutil.NoSuchProcess:
            pass  # already gone, exit code unknown
        gone.append((p, code))
    return gone, alive


def _is_main_window(win) -> bool:
    """True when *win* looks like the main app window and not a toast / popup.

    NetSentinel's own toast notifications and Windows system-tray popups are
    small (< 600 × 400 px).  The main app window is always larger.
    """
    try:
        r = win.rectangle()
        return (r.right - r.left) >= 600 and (r.bottom - r.top) >= 400
    except Exception:
        return False


# Process names that are never NetSentinel — prevents connecting to VS Code
# when its window title contains "NetSentinel" (workspace folder name).
_EXCLUDED_PROCESS_NAMES = frozenset({
    "code.exe",       # VS Code
    "code - insiders.exe",
    "devenv.exe",     # Visual Studio
    "msedge.exe",     # Edge
    "chrome.exe",
    "firefox.exe",
    "explorer.exe",   # Windows Explorer
    "notepad.exe",
    "notepad++.exe",
})

# Process names that must NEVER receive a dismiss/close message from
# _is_system_hwnd(), regardless of *which* window handle they present.
#
# _OWN_FOREGROUND_HWND (captured once, at script-import time) only protects
# the ONE specific hwnd that happened to be foreground at that instant. That
# is not reliable: when the monkey test is launched from a background/detached
# shell (no real interactive foreground yet), the captured hwnd may not be
# the IDE window at all — and even when it is, the IDE can open new top-level
# windows (a second workspace, a notification, a quick-pick popup) with a
# different hwnd that the single captured value doesn't cover. VS Code's
# window class ("Chrome_WidgetWin_1") is not in the system-class list either,
# so once the hwnd check misses, _dismiss_native_window()'s escalation ends in
# a real WM_CLOSE against the editor hosting the automation itself.
# Checking by owning PROCESS name protects every window the IDE ever opens,
# not just the one hwnd sampled at import time.
_PROTECTED_APP_PROCESS_NAMES = frozenset({
    "code.exe",       # VS Code
    "code - insiders.exe",
    "cursor.exe",     # Cursor (VS Code fork)
    "devenv.exe",     # Visual Studio
})


def _is_netsentinel_window(win, expected_pid: Optional[int] = None) -> bool:
    """True when *win* is the NetSentinel main window, not an IDE or browser.

    Checks in order: size (fast), process PID match (when we launched the app),
    process name exclusion (blocks VS Code, browsers, etc.).
    """
    if not _is_main_window(win):
        return False
    try:
        win_pid = win.element_info.process_id
        # If we know which PID we launched, the window must belong to it.
        if expected_pid is not None and win_pid != expected_pid:
            return False
        # Reject windows owned by known IDEs / browsers by process name.
        proc_name = psutil.Process(win_pid).name().lower()
        if proc_name in _EXCLUDED_PROCESS_NAMES:
            return False
    except Exception:
        pass  # non-fatal — fall back to size-only check
    return True


def _hwnd_still_ours(win, expected_pid: Optional[int]) -> bool:
    """Cheap raw-win32 liveness check for a cached UIA wrapper's HWND.

    UIAWrapper (the real return type of Desktop().windows()) has no .exists()
    method at all -- IsWindow + PID match is the actual equivalent. Unlike a
    fresh Desktop(backend="uia").windows() re-scan, this still works whether
    or not the window is currently minimized (see _is_minimized_and_alive's
    docstring for why a UIA re-scan can't tell the two apart).
    """
    if win is None:
        return False
    try:
        hwnd = win.handle
    except Exception:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return False
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return expected_pid is None or pid.value == expected_pid
    except Exception:
        return False


def _is_minimized_and_alive(win, expected_pid: Optional[int]) -> bool:
    """True when *win*'s cached HWND still belongs to expected_pid and is minimized.

    Minimizing the real native-chrome window clears WS_VISIBLE (live-confirmed via
    ctypes IsWindowVisible flipping 1 -> 0 across a real Win+Down chaos action),
    which drops it out of Desktop(backend="uia").windows() entirely -- rather than
    merely failing _is_main_window()'s size check, it is never enumerated at all,
    so a fresh UIA re-scan can never find it while minimized. The HWND cached on
    *win* from a prior successful match is still a valid identity check via raw
    win32 state even though the UIA element itself has gone stale.
    """
    if not _hwnd_still_ours(win, expected_pid):
        return False
    try:
        return bool(ctypes.windll.user32.IsIconic(win.handle))
    except Exception:
        return False


def _window_title_ok(win) -> bool:
    """True when the window title matches _WINDOW_RE (used only in --connect fallback)."""
    try:
        import re as _re
        return bool(_re.search(_WINDOW_RE, win.window_text() or ""))
    except Exception:
        return False


def _is_blacklisted(name: str, auto_id: str) -> bool:
    combined = (name + " " + auto_id).lower()
    if combined.strip().startswith(("http://", "https://")):
        # Router quick-link buttons (tabs_network.py "btnRouterLink") use the
        # target URL itself as the accessible name — e.g. "http://192.168.1.1/" —
        # and fire webbrowser.open() on click. No fixed string can match every
        # gateway IP, so match on the URL prefix instead.
        return True
    return any(pat in combined for pat in _BLACKLIST)


def _realistic_text(chaos: str) -> str:
    """Return context-aware input text rather than pure random garbage."""
    ips = ["192.168.1.1", "192.168.0.1", "10.0.0.1", "172.16.0.1",
           "192.168.1.100", "10.0.0.254", "0.0.0.0"]
    hosts = ["gateway", "router", "nas", "desktop-1", "laptop", "raspberrypi", "localhost"]
    ports = ["80", "443", "22", "8080", "3000", "8443", "53"]
    emails = ["test@example.com", "admin@local.net"]

    if chaos == "mild":
        return random.choice(ips + hosts)
    if chaos == "moderate":
        pool = ips + hosts + ports + emails + ["", "255.255.255.0", "subnet"]
        return random.choice(pool)
    # wild — include some genuinely junk inputs
    junk = "".join(random.choices(string.printable[:80], k=random.randint(1, 40)))
    pool = ips + hosts + ports + [junk, "", " " * 8, "'; DROP TABLE devices; --"]
    return random.choice(pool)


def _screenshot(label: str, log: logging.Logger, output_dir: str = ".") -> Optional[str]:
    if not _HAS_PIL:
        return None
    try:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = str(Path(output_dir) / f"monkey_{label}_{ts}.png")
        ImageGrab.grab().save(path)
        log.info("Screenshot: %s", path)
        return path
    except Exception as exc:
        log.debug("Screenshot failed: %s", exc)
        return None


def _wait_cpu(proc: psutil.Process, threshold: float, timeout: float) -> bool:
    """Return when CPU% < threshold, or after timeout. Always returns True (best-effort)."""
    deadline = time.time() + timeout
    try:
        proc.cpu_percent(interval=None)   # prime the counter
    except psutil.NoSuchProcess:
        return False
    while time.time() < deadline:
        try:
            if proc.cpu_percent(interval=0.4) < threshold:
                return True
        except psutil.NoSuchProcess:
            return False
    return True   # proceed even if CPU is still high


def _get_foreground_hwnd() -> int:
    """Return the HWND of the current foreground window, or 0 on error."""
    try:
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return 0


def _app_has_foreground(main_hwnd: int) -> bool:
    """True when the window in front is *main_hwnd* or another window of the same process."""
    user32 = ctypes.windll.user32
    front, main = ctypes.c_ulong(0), ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(_get_foreground_hwnd(), ctypes.byref(front))
    user32.GetWindowThreadProcessId(main_hwnd, ctypes.byref(main))
    return bool(main.value) and front.value == main.value


def _is_system_hwnd(hwnd: int) -> bool:
    """Return True when *hwnd* belongs to a Windows shell, system, or console window.

    Sending WM_CLOSE (or WM_COMMAND/IDCANCEL) to the Desktop/Shell window
    triggers the "Shut Down Windows" dialog — the same mechanism as the
    Alt+F4-to-Desktop bug fixed in fac15b5.  This guard must be checked
    before every call to _dismiss_native_window() so we never accidentally
    close-message a system window regardless of which button was last clicked.

    Also protects terminal/console windows:  if the monkey test is running
    inside a PowerShell or Windows Terminal window and that window briefly
    steals focus (e.g. the user clicks it, or a control's tooltip moves it),
    the dialog-guard must NOT send WM_CLOSE to it — that would kill the host
    process and terminate the test.  Bug first seen at interaction ~2709 when
    hwnd=0x1079a (a terminal window) gained focus and the guard dismissed it.

    Covered cases:
      HWND 0 / NULL                  — GetForegroundWindow() returned NULL
      GetDesktopWindow()             — the desktop root window (class "Progman")
      GetShellWindow()               — the Windows shell host
      _OWN_CONSOLE_HWND              — the console window running this script (classic console)
      _OWN_FOREGROUND_HWND           — foreground window at import time (VS Code, Windows Terminal)
      class "Progman"                — desktop icon host
      class "WorkerW"                — behind-the-desktop wallpaper worker
      class "DV2ControlHost"         — Windows taskbar / Start menu host
      class "Shell_TrayWnd"          — primary taskbar window
      class "Shell_SecondaryTrayWnd" — secondary monitor taskbar
      class "ConsoleWindowClass"     — classic Win32 console (cmd, PowerShell)
      class "CASCADIA_HOSTING_WINDOW_CLASS" — Windows Terminal app
      class "PseudoConsoleWindow"    — conhost pseudo-console host
      owning process in _PROTECTED_APP_PROCESS_NAMES — VS Code / Cursor / Visual
        Studio, by PID rather than hwnd, so every window the IDE owns is safe
        (not just the one captured at import time)
    """
    if not hwnd:
        return True
    # Explicitly protect the terminal/IDE window that launched the monkey test.
    # _OWN_CONSOLE_HWND covers classic cmd/PowerShell (GetConsoleWindow).
    # _OWN_FOREGROUND_HWND covers VS Code / Windows Terminal (pseudo-console hosts
    # where GetConsoleWindow() returns NULL but the IDE window is in the foreground
    # at script import time, before the app under test is launched).
    if _OWN_CONSOLE_HWND and hwnd == _OWN_CONSOLE_HWND:
        return True
    if _OWN_FOREGROUND_HWND and hwnd == _OWN_FOREGROUND_HWND:
        return True
    try:
        user32 = ctypes.windll.user32
        if hwnd == user32.GetDesktopWindow():
            return True
        if hwnd == user32.GetShellWindow():
            return True
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        if buf.value in (
            "Progman", "WorkerW", "DV2ControlHost",
            "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
            # Terminal / console windows — never send WM_CLOSE to these or
            # the monkey test kills its own host process (seen at iter ~2709).
            "ConsoleWindowClass",           # classic cmd / PowerShell console
            "CASCADIA_HOSTING_WINDOW_CLASS", # Windows Terminal (wt.exe)
            "PseudoConsoleWindow",          # conhost pseudo-console wrapper
        ):
            return True
        # Process-name check — protects EVERY window the IDE owns (any
        # workspace window, notification, popup), not just the single hwnd
        # _OWN_FOREGROUND_HWND happened to capture at import time. See the
        # comment on _PROTECTED_APP_PROCESS_NAMES for why the hwnd-only
        # check above is insufficient on its own.
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            proc_name = psutil.Process(pid.value).name().lower()
            if proc_name in _PROTECTED_APP_PROCESS_NAMES:
                return True
    except Exception:
        pass  # non-fatal — ctypes/psutil call failed; treat hwnd as non-desktop
    return False


def _describe_hwnd(hwnd: int) -> str:
    """Best-effort 'class=... proc=... pid=...' description of a window, for diagnostics.

    Used when a system/desktop window steals foreground so the log records exactly what
    the thief is (class name + owning process) instead of only a bare hwnd — e.g. to tell
    a Progman/WorkerW desktop window apart from a shell or notification host.
    """
    cls = proc = "?"
    pid_val = 0
    try:
        user32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        cls = buf.value or "?"
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = pid.value
        if pid_val:
            proc = psutil.Process(pid_val).name()
    except Exception:
        pass  # non-fatal — diagnostic only; return whatever was resolved
    return f"class={cls!r} proc={proc!r} pid={pid_val}"


def _app_popup_open(hwnd: int) -> bool:
    """True while the process of window *hwnd* shows a Qt popup: an open dropdown or menu.

    Qt names those window classes "Qt<version>QWindowPopup...". Tooltips and tool windows
    (the "?" help panel) have other names and do not count.
    """
    user32 = ctypes.WinDLL("user32")
    pid = ctypes.c_ulong(0)
    user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    found: List[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    def _collect(handle, _lparam):
        owner = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(owner))
        if owner.value == pid.value and user32.IsWindowVisible(ctypes.c_void_p(handle)):
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(ctypes.c_void_p(handle), buf, 256)
            if "QWindowPopup" in buf.value:
                found.append(handle)
        return 1

    if pid.value:
        user32.EnumWindows(_collect, None)
    return bool(found)


def _close_app_popups(hwnd: int) -> bool:
    """Close the app's open dropdown or menu with Esc, without moving focus (RULE-CHAOS4).

    Qt ignores a window activation that arrives while a popup is open. Forcing the main
    window forward at that moment, with the "?" help panel active, left Qt believing the
    panel was still the active window: every main-window shortcut was dead from then on,
    and four sweeps on 2026-12-26/27 lost their last 46 pages.
    """
    try:
        for _ in range(3):   # a submenu needs one Esc per level
            if not _app_popup_open(hwnd):
                return True
            if not _app_has_foreground(hwnd):
                return False   # Esc would go to another program
            _send_keys("{ESC}")
            _wait_until(lambda: not _app_popup_open(hwnd), 0.5)
        return not _app_popup_open(hwnd)
    except Exception:
        logging.getLogger("monkey").debug("closing the app's popup failed", exc_info=True)
        return False


def _type_to_main(win, keys: str, **kwargs) -> None:
    """Send *keys* to the main window. The only way to do it: a plain win.type_keys() takes
    the foreground itself, past the popup check in _force_foreground()."""
    _close_app_popups(win.handle)
    if _get_foreground_hwnd() != win.handle:
        _force_foreground(win.handle)
        time.sleep(0.05)
    win.type_keys(keys, set_foreground=False, **kwargs)


def _reactivate_main(win) -> None:
    """Send the app to the background and back, so Qt reads its active window afresh."""
    _force_foreground(ctypes.WinDLL("user32").GetShellWindow())
    time.sleep(0.2)
    _force_foreground(win.handle)
    time.sleep(0.2)


def _force_foreground(hwnd: int) -> None:
    """Force a window to the foreground using the AttachThreadInput trick.

    Plain SetForegroundWindow silently fails from background processes after
    Windows engages focus-theft protection. The documented bypass is to attach
    this thread's input queue to the thread that CURRENTLY holds foreground —
    that borrows the foreground thread's permission to change the foreground
    window. Attaching to the target window's own thread (the previous code
    here) does not do this: it shares input state with the window we're
    trying to promote, not with whoever is blocking it, so SetForegroundWindow
    stays subject to the same restriction. Found live 2026-08-06: with the
    desktop (Progman) holding foreground, this previously left every single
    reclaim attempt failing for an entire chaos phase.

    An open dropdown or menu is closed first; _close_app_popups() says why.
    """
    _close_app_popups(hwnd)
    try:
        user32   = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        cur_tid  = kernel32.GetCurrentThreadId()
        fg_hwnd  = user32.GetForegroundWindow()
        fg_tid   = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        attached = (fg_tid and cur_tid != fg_tid and
                    bool(user32.AttachThreadInput(cur_tid, fg_tid, True)))
        try:
            user32.ShowWindow(hwnd, 9)        # SW_RESTORE (un-minimise if needed)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass  # non-fatal — best-effort; health monitor catches real window loss


def _prevent_sleep_begin(log: logging.Logger) -> None:
    """Prevent Windows sleep and screensaver while this process runs."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(
            _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED
        )
        log.info("[power] Sleep and screensaver suppressed")
    except Exception as exc:
        log.warning("[power] Could not suppress sleep: %s", exc)


def _prevent_sleep_end(log: logging.Logger) -> None:
    """Restore default Windows sleep/screensaver behaviour."""
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        log.info("[power] Sleep and screensaver restored")
    except Exception:
        pass  # non-fatal


# ── Control interaction dispatcher ────────────────────────────────────────────

def _act_button(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click"


def _act_edit(ctrl, chaos: str) -> str:
    text = _realistic_text(chaos)
    # Strip chars that pywinauto type_keys() treats as key-sequence tokens;
    # leaving them in raises KeySequenceError on controls like port-number fields.
    _PYWINAUTO_SPECIAL = str.maketrans("", "", "+^%~(){}")
    safe_text = text.translate(_PYWINAUTO_SPECIAL)
    try:
        ctrl.set_focus()
        # select-all then overwrite, rather than appending
        ctrl.type_keys("^a", pause=0.05)
    except Exception:
        logging.debug("select-all failed; continuing")
    ctrl.type_keys(safe_text, with_spaces=True, pause=0.02)
    return f"type:{safe_text!r}"


def _act_combobox(ctrl, chaos: str) -> str:
    try:
        count = ctrl.item_count()
        if count and count > 0:
            idx = random.randint(0, min(count - 1, 6))
            ctrl.select(idx)
            return f"select:{idx}"
    except Exception:
        logging.debug("item_count or select failed")
    ctrl.click_input()
    time.sleep(0.15)  # let popup render
    try:
        # Immediately close the dropdown we just opened. Without this, the popup
        # holds focus for the rest of the run and _assert_focus() skips every
        # subsequent iteration (accounts for ~80 % skip rate in mild/wild chaos).
        ctrl.type_keys("{ESCAPE}")
    except Exception:
        pass  # non-fatal — popup may have already closed
    return "click_open"


def _act_checkbox(ctrl, chaos: str) -> str:
    ctrl.toggle()
    return "toggle"


def _act_radio(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click"


def _act_listitem(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click"


def _act_tabitem(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click_tab"


def _act_slider(ctrl, chaos: str) -> str:
    try:
        r = ctrl.rectangle()
        w = r.right - r.left
        x = int(w * random.uniform(0.1, 0.9))
        y = (r.bottom - r.top) // 2
        ctrl.click_input(coords=(x, y))
        return "slide"
    except Exception:
        ctrl.click_input()
        return "click_fallback"


def _act_treeitem(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click"


def _act_fallback(ctrl, chaos: str) -> str:
    ctrl.click_input()
    return "click_fallback"


_DISPATCHER: Dict[str, Callable] = {
    "Button":       _act_button,
    "Edit":         _act_edit,
    "ComboBox":     _act_combobox,
    "CheckBox":     _act_checkbox,
    "RadioButton":  _act_radio,
    "ListItem":     _act_listitem,
    "TabItem":      _act_tabitem,
    "Slider":       _act_slider,
    "TreeItem":     _act_treeitem,
    "MenuItem":     _act_button,
    "SplitButton":  _act_button,
}


# ── Navigation actions ─────────────────────────────────────────────────────────

def _nav_shortcut(win, chaos: str) -> str:
    sc = random.choice(_SAFE_SHORTCUTS)
    _type_to_main(win, sc)
    time.sleep(0.25)
    return f"shortcut:{sc}"


# Breadcrumb strip text is "Section  ›  Page" (ui/nav/builder.py _nav_rail_go_to).
_CRUMB_SEP = "  ›  "
# pywinauto SendKeys treats these as modifiers/grouping; wrap each in braces.
_SENDKEYS_SPECIAL = set("+^%~(){}[]")


def _sendkeys_escape(text: str) -> str:
    return "".join("{%s}" % ch if ch in _SENDKEYS_SPECIAL else ch for ch in text)


def _current_page(win) -> Optional[str]:
    """The page label the breadcrumb shows, or None if it can't be read."""
    try:
        descendants = win.descendants()
    except Exception:
        return None
    for ctrl in descendants:
        if _safe_type(ctrl) != "Text":
            continue
        name = _safe_name(ctrl)
        if _CRUMB_SEP in name:
            return name.split(_CRUMB_SEP, 1)[1].strip()
    return None


def _find_palette(win) -> int:
    """HWND of the app's open command palette, or 0.

    The win32 backend lists one process's top-level windows natively, so this is cheap
    enough to poll; only those few windows are then asked for their UIA id.
    """
    try:
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(win.handle, ctypes.byref(pid))
        for w in Desktop(backend="win32").windows(process=pid.value):
            if w.handle == win.handle:
                continue
            try:
                info = UIAElementInfo(w.handle)
                if (info.automation_id or "").endswith("CommandPalette"):
                    return w.handle
            except Exception:
                continue  # window closed between listing and reading it
    except Exception:
        logging.debug("palette lookup failed", exc_info=True)
    return 0


def _palette_text(palette_hwnd: int) -> Optional[str]:
    """What the palette's search box holds, or None if it can't be read."""
    try:
        for info in UIAElementInfo(palette_hwnd).descendants(control_type="Edit"):
            return UIAWrapper(info).window_text()
    except Exception:
        logging.debug("palette text read failed", exc_info=True)
    return None


def _wait_until(check, timeout: float, interval: float = 0.05):
    """Poll *check* until it returns something truthy; returns its last value."""
    deadline = time.time() + timeout
    while True:
        value = check()
        if value or time.time() >= deadline:
            return value
        time.sleep(interval)


def _close_palette(win) -> bool:
    """Close the palette if it is open. Esc must go to the palette itself: sent to the
    main window it does nothing, and the next Ctrl+K then closes the palette instead of
    opening one, losing that navigation too."""
    palette = _find_palette(win)
    if not palette:
        return True
    _force_foreground(palette)
    win.type_keys("{ESC}", set_foreground=False)
    return _wait_until(lambda: not _find_palette(win), 1.0)


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("flags", ctypes.c_uint32),
                ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
                ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
                ("rcCaret", ctypes.c_long * 4)]


def _describe_app_windows(win) -> str:
    """What could be stopping Ctrl+K: which window is in front, whether a modal dialog blocks
    the main window, who holds the keyboard, and every visible window of the app.

    The UIA id is what _find_palette() matches on, so a palette that did open but was not
    recognised shows up here with the id (or the error) that hid it.
    """
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    for fn in (user32.IsWindowEnabled, user32.GetWindowTextW, user32.GetWindowThreadProcessId):
        fn.restype = ctypes.c_int
    user32.IsWindowEnabled.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    user32.GetGUIThreadInfo.argtypes = [ctypes.c_ulong, ctypes.POINTER(_GuiThreadInfo)]

    def _title(hwnd: int) -> str:
        # These logs get shared, and another program's title can say what the user was reading.
        owner = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid.value:
            return "(another program)"
        buf = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, buf, 200)
        return buf.value

    main, front = win.handle, _get_foreground_hwnd()
    pid = ctypes.c_ulong(0)
    tid = user32.GetWindowThreadProcessId(main, ctypes.byref(pid))
    gui = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
    user32.GetGUIThreadInfo(tid, ctypes.byref(gui))
    lines = [
        f"front=0x{front or 0:x} title={_title(front)!r}; "
        f"main=0x{main:x} {'enabled' if user32.IsWindowEnabled(main) else 'BLOCKED by a modal dialog'}; "
        f"active=0x{gui.hwndActive or 0:x} focus=0x{gui.hwndFocus or 0:x} "
        f"capture=0x{gui.hwndCapture or 0:x} flags=0x{gui.flags:x}"
    ]
    for w in Desktop(backend="win32").windows(process=pid.value):
        try:
            uia_id = repr(UIAElementInfo(w.handle).automation_id)
        except Exception as exc:
            uia_id = f"unreadable ({exc.__class__.__name__}: {exc})"
        lines.append(f"  window 0x{w.handle:x} title={_title(w.handle)!r} "
                     f"class={w.class_name()!r} rect={w.rectangle()} uia_id={uia_id}")
    return "\n".join(lines)


def _harness_log_dir() -> Optional[str]:
    """The folder of this phase's log file, or None when nothing is logged to a file."""
    for handler in logging.getLogger("monkey").handlers + logging.getLogger().handlers:
        if isinstance(handler, logging.FileHandler):
            return str(Path(handler.baseFilename).parent)
    return None


_nav_recovered = False   # the last navigation needed the reactivating retry
_palette_shot_taken = False   # one screenshot per run of failures; reset when a palette opens


def _record_palette_failure(win) -> None:
    """Log the app's windows, and photograph the first failure of a streak."""
    global _palette_shot_taken
    log = logging.getLogger("monkey")
    try:
        log.warning("[nav] app windows: %s", _describe_app_windows(win))
    except Exception:
        log.warning("[nav] the app's windows could not be listed", exc_info=True)
    out_dir = _harness_log_dir()
    if out_dir and not _palette_shot_taken:
        _palette_shot_taken = True
        _screenshot("palette_not_open", log, out_dir)


def _palette_go(win, label: str, confirm_secs: float) -> str:
    """One Ctrl+K navigation. Returns "" once the breadcrumb shows *label*, else the reason."""
    global _palette_shot_taken, _nav_recovered

    def _palette_with_focus():
        hwnd = _find_palette(win)
        return hwnd if hwnd and _get_foreground_hwnd() == hwnd else 0

    # One retry, with Esc and a reactivation first. A retry that works is reported, never
    # silent: a user whose shortcuts die has no harness to bring them back.
    # _close_palette() each time: Ctrl+K toggles, and would close a palette that did open.
    for attempt in (1, 2):
        if not _close_palette(win):
            return "a command palette left open would not close"
        _force_foreground(win.handle)
        time.sleep(0.1)
        if attempt == 2:
            _type_to_main(win, "{ESC}")
            _reactivate_main(win)
        _type_to_main(win, "^k")
        # Letters sent before the palette has focus go to the main window and are lost.
        palette = _wait_until(_palette_with_focus, 3.0)
        if palette:
            _palette_shot_taken = False
            if attempt == 2:
                _nav_recovered = True
                logging.getLogger("monkey").warning(
                    "[nav] RECOVERED: Ctrl+K opened the palette for %r only after the window was "
                    "reactivated. The app may have stopped taking shortcuts; see the lines above",
                    label)
            break
        logging.getLogger("monkey").warning(
            "[nav] palette did not open with focus for %r (attempt %d of 2); window in front: %s",
            label, attempt, _describe_hwnd(_get_foreground_hwnd()))
        _record_palette_failure(win)   # before the retry's Esc can close what is in the way
    else:
        return "the command palette did not open with keyboard focus"
    # set_foreground=False: the default re-focuses `win`, the MAIN window, and takes the
    # keyboard straight back from the palette.
    win.type_keys(_sendkeys_escape(label), with_spaces=True, pause=0.04, set_foreground=False)
    if not _wait_until(lambda: _palette_text(palette) == label, 1.0):
        return (f"the search box held {_palette_text(palette)!r}; window in front: "
                f"{_describe_hwnd(_get_foreground_hwnd())}")
    win.type_keys("{ENTER}", set_foreground=False)
    if not _wait_until(lambda: _current_page(win) == label, confirm_secs, 0.25):
        return f"the breadcrumb shows {_current_page(win)!r}"
    return ""


def _navigate_via_palette(win, label: str, confirm_secs: float = 3.0) -> str:
    """Go to page *label* with the command palette and prove it from the breadcrumb.

    Returns "" on success, otherwise why the page was not reached. A page that is already
    showing is left first, so success always means the page really changed. On failure the
    palette is closed again, so one lost navigation cannot take the next one with it.
    """
    global _nav_recovered
    _nav_recovered = False
    try:
        before = _wait_until(lambda: _current_page(win), 1.0, 0.25)
        if not before:
            return "the breadcrumb could not be read"
        if before == label:
            hop = "Dashboard" if label != "Dashboard" else "Home"
            reason = _palette_go(win, hop, confirm_secs)
            if reason:
                _close_palette(win)
                return f"already showing, and {hop!r} could not be opened first: {reason}"
        reason = _palette_go(win, label, confirm_secs)
        if reason:
            _close_palette(win)
        return reason
    except Exception as exc:
        return f"{exc.__class__.__name__}: {exc}"


def _nav_command_palette(win, chaos: str) -> str:
    """Go to a random read-only page via Ctrl+K."""
    page = random.choice(_SAFE_PAGES)
    reason = _navigate_via_palette(win, page)
    return f"palette_not_reached:{page} ({reason})" if reason else f"palette:{page}"


def _nav_escape(win, chaos: str) -> str:
    """Dismiss any overlay / flyout that may have opened."""
    _type_to_main(win, "{ESC}")
    time.sleep(0.2)
    return "esc"


# ── Window-chrome actions ─────────────────────────────────────────────────────
#
# The window chrome was a total blind spot: every chrome button was blacklisted
# AND the whole top 60px of the window was spatially excluded, so no chaos run
# ever touched the header.  That is how a maximize button that actually called
# showFullScreen() (covering the taskbar) reached users.
#
# These also reach what UIA cannot: maximize/restore/snap live in the NON-CLIENT
# area, which is not a UIA control.  They are driven with keystrokes and Win32,
# and they are the surface where the known Snap-Layout COM fault (0x8001010d)
# lives -- so the crash-log watcher (_check_crash_log) is what makes them a net.

def _chrome_maximize_toggle(win, chaos: str) -> str:
    """Win+Up / Win+Down — the OS's own maximize/restore path."""
    key = random.choice(["{VK_UP}", "{VK_DOWN}"])
    _type_to_main(win, f"{{VK_LWIN down}}{key}{{VK_LWIN up}}")
    time.sleep(0.45)   # let the DWM maximize/restore animation finish
    return f"win+{'up' if 'UP' in key else 'down'}"


def _chrome_snap_side(win, chaos: str) -> str:
    """Win+Left / Win+Right — Aero Snap. Restores afterwards so the run continues
    against a normally-sized window."""
    key = random.choice(["{VK_LEFT}", "{VK_RIGHT}"])
    _type_to_main(win, f"{{VK_LWIN down}}{key}{{VK_LWIN up}}")
    time.sleep(0.5)
    _type_to_main(win, "{VK_LWIN down}{VK_DOWN}{VK_LWIN up}")  # un-snap
    time.sleep(0.4)
    return f"snap:{'left' if 'LEFT' in key else 'right'}"


def _chrome_snap_layout_flyout(win, chaos: str) -> str:
    """Win+Z — the Windows 11 Snap Layouts flyout.

    This is the exact interaction the gated-off _install_snap_subclass() hook
    exists to support, and the one that produced the 0x8001010d COM-reentrancy
    fault.  ESC dismisses it so the run continues either way.
    """
    _type_to_main(win, "{VK_LWIN down}z{VK_LWIN up}")
    time.sleep(0.7)
    win.type_keys("{ESC}", set_foreground=False)   # to the flyout, which has the keyboard
    time.sleep(0.3)
    return "snap_layout_flyout"


def _chrome_hover_maximize(win, chaos: str) -> str:
    """Park the cursor over the maximize button.

    Hovering is what triggers the Snap-Layout flyout on a window that reports
    HTMAXBUTTON, so this exercises the WM_NCHITTEST path even with no click.
    The three _ChromeButtons are 46px wide, flush right: close ~23px in from the
    right edge, maximize ~69px, minimize ~115px.
    """
    try:
        r = win.rectangle()
        x, y = r.right - 69, r.top + 21
        ctypes.windll.user32.SetCursorPos(int(x), int(y))
        time.sleep(0.6)   # dwell long enough for the flyout to be offered
        return "hover_maximize"
    except Exception as exc:
        return f"hover_err:{exc.__class__.__name__}"


_CHROME_ACTIONS = [
    _chrome_maximize_toggle,
    _chrome_snap_side,
    _chrome_hover_maximize,
    _chrome_snap_layout_flyout,
]

_NAV_MILD = [_nav_shortcut, _nav_command_palette, _nav_escape, _chrome_maximize_toggle]
_NAV_MODERATE = [_nav_shortcut, _nav_command_palette, _nav_escape,
                 _chrome_maximize_toggle, _chrome_hover_maximize, _chrome_snap_side]
_NAV_WILD = [_nav_shortcut, _nav_command_palette, _nav_escape, _nav_escape,
             _nav_command_palette] + _CHROME_ACTIONS


def _nav_pool(chaos: str) -> List[Callable]:
    return {"mild": _NAV_MILD, "wild": _NAV_WILD}.get(chaos, _NAV_MODERATE)


# ── Main tester ────────────────────────────────────────────────────────────────

class MonkeyTester:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        Path(cfg.output_dir).mkdir(parents=True, exist_ok=True)
        self.log = _setup_log(cfg.resolved_log_file())
        random.seed(cfg.seed)

        self.stats = Stats()
        self.hist = History(cfg.history_size)

        self._proc: Optional[psutil.Process] = None
        self._app: Optional[Application] = None
        self._win = None
        self._procdump_proc: Optional[subprocess.Popen] = None
        self._procdump_warned = False
        self._last_iter_time = time.time()
        # Consecutive iterations skipped by _assert_focus() (system window stuck
        # in foreground) — reset on any successful reclaim, see _run_one().
        self._consecutive_focus_skips = 0
        # Why the next restart is happening, when it is NOT a crash. None means
        # "the window/process genuinely went away". The focus escape hatch sets
        # it before returning False so the restart path can report the truth:
        # the 2026-08-11 12.5 h run logged "Window/process gone" and "App exited
        # unexpectedly" for two deliberate, healthy-app escape-hatch restarts,
        # because both messages were emitted unconditionally for any falsy
        # _run_one(). A release decision is read off that report, so a working
        # safety net must never be labelled a crash.
        self._restart_reason: Optional[str] = None
        self._stop = threading.Event()
        # White-frame/hang investigation (2026-07-19): exit code of the last
        # process _alive() observed disappearing, so a crash report can say
        # HOW it died instead of just that it did.
        self._last_exit_code: Optional[int] = None

        # Baseline the append-only crash log so _check_crash_log() can tell a fault
        # from THIS run apart from the weeks of history already in the file.
        self._crash_log: Optional[Path] = _crash_log_path()
        self._crash_log_size0 = 0
        if self._crash_log is not None:
            try:
                self._crash_log_size0 = self._crash_log.stat().st_size
            except OSError:
                self._crash_log_size0 = 0  # not created yet
            self.log.info("[setup] crash-log baseline: %s (%d bytes)",
                          self._crash_log, self._crash_log_size0)

    # ── Focus heartbeat & power management ───────────────────────────────

    def _focus_heartbeat(self) -> None:
        """Background thread: re-asserts window focus every focus_interval seconds.

        Windows blocks SetForegroundWindow from background processes after a while.
        The AttachThreadInput trick in _force_foreground bypasses this restriction
        so the tested app stays in the foreground between chaos iterations.

        Never while one of the app's OWN windows is in front: the command palette is a
        separate top-level window, and forcing the main window over it sends the rest of
        the typed page name and Enter to the main window (RULE-CHAOS4).
        """
        while not self._stop.is_set():
            self._stop.wait(self.cfg.focus_interval)
            target_pid = self._proc.pid if self._proc else None
            try:
                if self._win is not None and _hwnd_still_ours(self._win, target_pid):
                    hwnd = getattr(self._win, "handle", 0) or 0
                    if hwnd:
                        if not _app_has_foreground(hwnd):
                            _force_foreground(hwnd)
                    else:
                        self._win.set_focus()
            except Exception:
                pass  # non-fatal — health monitor handles real window loss

    def _assert_focus(self) -> bool:
        """Verify NetSentinel is the foreground window and reclaim it if not.

        Called before every single click.  If another window (VSCode, Explorer,
        a browser) stole focus since the last interaction, we reclaim it before
        touching any control.  If reclaim fails, the iteration is skipped — we
        never click into an unknown foreground window.

        Returns True when the app is (or has been restored to) the foreground.
        Returns False only when the hwnd is known and reclaim definitively failed.
        """
        try:
            hwnd = getattr(self._win, "handle", 0) or 0
            if not hwnd:
                # No hwnd available — best-effort fallback
                try:
                    self._win.set_focus()
                except Exception:
                    pass  # non-fatal — window ok check in health monitor
                return True
            fg = _get_foreground_hwnd()
            if fg == hwnd:
                return True  # fast path — already foreground
            # Focus drifted to another window
            self.stats.focus_stolen += 1
            # Screenshot what stole focus (first 5 times to avoid flood)
            if self.cfg.screenshots and self.stats.focus_stolen <= 5:
                _screenshot(
                    f"focus_stolen_{self.stats.focus_stolen:02d}",
                    self.log,
                    self.cfg.output_dir,
                )
            self.log.debug(
                "[focus] stolen by hwnd=0x%x (stolen_count=%d) — reclaiming",
                fg, self.stats.focus_stolen,
            )
            _force_foreground(hwnd)
            time.sleep(0.25)
            fg2 = _get_foreground_hwnd()
            if fg2 != hwnd:
                # Direct reclaim failed — try to dismiss the foreign window before giving up.
                # This recovers from dialogs that the post-click guard and blacklist both
                # missed (e.g. a newly added page that opens a file picker).
                self.log.debug(
                    "[focus] reclaim failed (fg=0x%x) — attempting to dismiss foreign window",
                    fg2,
                )
                # Root guard: same protection as _post_click_dialog_guard — never
                # send WM_CLOSE to the Desktop/Shell (triggers Shut Down Windows dialog).
                if _is_system_hwnd(fg2):
                    # B1 diagnostic: name the thief (class + owning process) so a
                    # persistent system-window hold is identifiable, not a bare hwnd.
                    self.log.warning(
                        "[focus] fg=0x%x is a system/desktop window (%s) — will not "
                        "WM_CLOSE it (triggers Shut Down dialog); escalating app reclaim",
                        fg2, _describe_hwnd(fg2),
                    )
                    # B2 escalation: a single _force_foreground can fail hundreds of
                    # times in a row against a sticky system window (447x / 16.5 min
                    # of controls=0 observed 2026-07-10). Retry harder on the APP side
                    # only — minimize/restore to knock the z-order, re-force foreground.
                    # Never send any message to the thief.
                    if self._escalate_app_reclaim(hwnd):
                        return True
                    self.log.warning(
                        "[focus] escalated reclaim failed against system window 0x%x "
                        "(stolen_count=%d) — skipping iteration", fg2, self.stats.focus_stolen,
                    )
                    return False
                dismissed = self._dismiss_native_window(fg2)
                if dismissed:
                    _force_foreground(hwnd)
                    time.sleep(0.2)
                    fg3 = _get_foreground_hwnd()
                    if fg3 == hwnd:
                        self.log.info(
                            "[focus] recovered after dismissing foreign window 0x%x "
                            "(stolen_count=%d)",
                            fg2, self.stats.focus_stolen,
                        )
                        return True
                self.log.warning(
                    "[focus] reclaim failed: fg=0x%x still not our hwnd=0x%x "
                    "(stolen_count=%d) — skipping iteration",
                    fg2, hwnd, self.stats.focus_stolen,
                )
                return False
            return True
        except Exception:
            return True  # non-fatal; proceed without blocking

    def _escalate_app_reclaim(self, hwnd: int, retries: int = 3) -> bool:
        """Bounded, app-side-only escalation to reclaim foreground from a sticky
        system/desktop window that a single _force_foreground() could not dislodge.

        Each attempt minimizes then restores OUR window (hwnd) to force the window
        manager to re-evaluate z-order — which usually knocks a stuck foreground
        holder off the top — then re-forces our window forward. This NEVER sends any
        message to the thief (WM_CLOSE to a Desktop/Shell window opens the Shut Down
        dialog), so it is safe against system windows. Returns True as soon as our
        window is foreground again, else False after *retries* attempts.
        """
        try:
            user32 = ctypes.windll.user32
        except Exception:
            return False  # non-fatal — ctypes unavailable; caller falls back to skip
        for attempt in range(1, retries + 1):
            try:
                user32.ShowWindow(hwnd, 6)   # SW_MINIMIZE — drop out of the z-order
                time.sleep(0.15)
                user32.ShowWindow(hwnd, 9)   # SW_RESTORE — pop back to the top
            except Exception:
                pass  # non-fatal — proceed to _force_foreground regardless
            _force_foreground(hwnd)
            time.sleep(0.25)
            if _get_foreground_hwnd() == hwnd:
                self.log.info(
                    "[focus] reclaimed foreground after escalation attempt %d/%d",
                    attempt, retries,
                )
                return True
        return False

    def _procdump_path(self) -> Optional[str]:
        """Locate procdump64.exe, or None if Sysinternals ProcDump isn't installed.

        winget installs it to a per-user path with a version-hash suffix that
        isn't on PATH by default, so check shutil.which() first (covers a
        manual install) then fall back to globbing the known winget layout.
        """
        found = shutil.which("procdump64") or shutil.which("procdump")
        if found:
            return found
        winget_pkgs = Path.home() / "AppData/Local/Microsoft/WinGet/Packages"
        try:
            for candidate in winget_pkgs.glob("Microsoft.Sysinternals.Suite_*/procdump64.exe"):
                return str(candidate)
        except OSError:
            pass  # winget packages dir doesn't exist on this machine
        return None

    def _attach_procdump(self, pid: int) -> None:
        """Attach Sysinternals ProcDump to `pid` in hang-detection mode (RULE-DBG2).

        Captures a full dump the moment Windows marks the window hung (via
        IsHungAppWindow), instead of relying on log correlation after the
        fact. Exception-monitoring mode (-e 1) was tried first but proved to
        be pure noise for this app: every launch throws a routine, immediately
        -handled pybind11::attribute_error during native-extension startup,
        which -e 1 can't distinguish from a real fault — confirmed via cdb.exe
        on 6/6 dumps across two runs, none related to the actual hangs being
        investigated. -h targets the real open bug (hang / high-RSS stalls)
        directly. No-ops silently if --procdump wasn't passed or ProcDump
        isn't installed — this is optional diagnostic tooling and must never
        abort the chaos run.
        """
        if not self.cfg.procdump:
            return
        # A previous leg's ProcDump instance dies on its own once its target
        # process exits, but detach defensively so restarts never accumulate
        # orphaned ProcDump processes.
        self._detach_procdump()

        path = self._procdump_path()
        if not path:
            if not self._procdump_warned:
                self._procdump_warned = True
                self.log.warning(
                    "[procdump] --procdump requested but ProcDump was not found "
                    "(winget install Microsoft.Sysinternals.Suite) — continuing without it"
                )
            return

        dump_dir = Path(self.cfg.output_dir) / "dumps"
        dump_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._procdump_proc = subprocess.Popen(
                [path, "-accepteula", "-ma", "-h", "-n", "5", str(pid), str(dump_dir)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.log.info("[procdump] attached to PID %d, dumps -> %s", pid, dump_dir)
        except OSError as exc:
            self.log.warning("[procdump] failed to attach: %s", exc)

    def _detach_procdump(self) -> None:
        """Terminate any attached ProcDump instance so it doesn't outlive the run."""
        if self._procdump_proc is not None and self._procdump_proc.poll() is None:
            try:
                self._procdump_proc.terminate()
            except OSError:
                pass  # already gone
        self._procdump_proc = None

    def _kill_stale_netsentinel(self) -> None:
        """Terminate any pre-existing NetSentinel processes before launching a new one.

        Prevents the new run from accidentally connecting to a stale instance that
        may be in a degraded state from a previous test run.
        """
        killed = 0
        terminated: list = []
        for proc in psutil.process_iter(["name", "cmdline", "pid"]):
            try:
                name    = (proc.info["name"] or "").lower()
                cmdline = " ".join(proc.info["cmdline"] or []).lower()
                if "netsentinel" in name or ("app.py" in cmdline and "netsentinel" in cmdline):
                    proc.terminate()
                    terminated.append(proc)
                    killed += 1
                    self.log.info("[setup] Killed stale process: %s (PID %d)",
                                  proc.info["name"], proc.info["pid"])
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass  # non-fatal — process may have already exited
        if terminated:
            # White-frame/hang investigation (2026-07-19): terminate() only requests
            # death — TerminateProcess is asynchronous, so confirm the OS actually
            # finished tearing the process down (releasing its NetSentinel.db-shm
            # mapping) before the caller relaunches into the same DB/WAL file.
            # A fixed sleep() here previously just guessed at this instead of checking.
            t0 = time.time()
            gone, alive = _wait_gone(terminated, timeout=5)
            for p, code in gone:
                self.log.info("[setup] stale PID %d confirmed exited (code=%s) after %.2fs",
                              p.pid, code, time.time() - t0)
            for p in alive:
                self.log.warning(
                    "[setup] stale PID %d STILL ALIVE %.2fs after terminate() — forcing kill()",
                    p.pid, time.time() - t0,
                )
                try:
                    p.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    pass  # already gone, or no permission to force-kill — nothing more we can do

    def _reset_hazardous_settings(self) -> None:
        """Clear a persisted flag that would hide the app window from this launch.

        "Start minimised to the system tray" is blacklisted (see _BLACKLIST) so
        chaos clicking won't set it going forward, but a machine where it is
        ALREADY set — by a prior run, by the developer's own settings, or before
        that blacklist entry existed — would otherwise start every launch in this
        run tray-only, with no window for _connect() to find and nothing for
        _assert_focus()/_focus_heartbeat() to reclaim. Reset it on every launch so
        a run is self-healing regardless of how the flag got set.

        QSettings("NetSentinel", "NetSentinel") uses the Windows registry native
        format, storing booleans as literal "true"/"false" REG_SZ strings.
        """
        try:
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\NetSentinel\NetSentinel\startup",
                0, winreg.KEY_SET_VALUE,
            )
            try:
                winreg.SetValueEx(key, "start_minimised", 0, winreg.REG_SZ, "false")
            finally:
                winreg.CloseKey(key)
            self.log.info("[setup] startup/start_minimised reset to false "
                          "(app must show a window for UIA to drive)")
        except FileNotFoundError:
            pass  # key doesn't exist yet — the flag was never set, nothing to reset
        except OSError as exc:
            # Non-fatal: the launch proceeds either way. If the flag really was
            # set, _connect() will time out and say so.
            self.log.warning("[setup] could not reset startup/start_minimised: %s", exc)

    # ── Launch & connect ──────────────────────────────────────────────────

    def _launch_exe(self) -> bool:
        self._kill_stale_netsentinel()
        self._reset_hazardous_settings()
        path = self.cfg.exe_path
        self.log.info("Launching exe: %s", path)
        try:
            cwd = None
            if self.cfg.app_cwd:
                Path(self.cfg.app_cwd).mkdir(parents=True, exist_ok=True)
                cwd = self.cfg.app_cwd
                self.log.info("App CWD: %s", cwd)
            raw = subprocess.Popen([path], cwd=cwd)
            self._proc = psutil.Process(raw.pid)
            self.log.info("PID: %d", raw.pid)
            self._attach_procdump(raw.pid)
            return True
        except (OSError, FileNotFoundError) as exc:
            self.log.error("Launch failed: %s", exc)
            return False

    def _launch_source(self) -> bool:
        self._kill_stale_netsentinel()
        self._reset_hazardous_settings()
        repo = Path(__file__).parent.parent
        entry = repo / "app.py"
        self.log.info("Launching source: python %s", entry)
        try:
            env = None
            if self.cfg.tracemalloc or self.cfg.gc_census or self.cfg.vmem_census:
                import os as _os
                env = _os.environ.copy()
                if self.cfg.tracemalloc:
                    env["NETSENTINEL_TRACEMALLOC"] = "1"
                    self.log.info("tracemalloc enabled — snapshots every 60s in app log")
                if self.cfg.gc_census:
                    env["NETSENTINEL_GC_CENSUS"] = "1"
                    self.log.info("gc census enabled — class-count snapshots every 60s in app log")
                if self.cfg.vmem_census:
                    env["NETSENTINEL_VMEM_CENSUS"] = "1"
                    self.log.info("vmem census enabled — region-type snapshots every 60s in vmem_census.log")
            cwd = Path(self.cfg.app_cwd) if self.cfg.app_cwd else repo
            cwd.mkdir(parents=True, exist_ok=True)
            self.log.info("App CWD: %s", cwd)
            raw = subprocess.Popen([sys.executable, str(entry)], cwd=str(cwd), env=env)
            self._proc = psutil.Process(raw.pid)
            self.log.info("PID: %d", raw.pid)
            self._attach_procdump(raw.pid)
            return True
        except Exception as exc:
            self.log.error("Source launch failed: %s", exc)
            return False

    def _connect(self) -> bool:
        """
        Poll until the main NetSentinel window appears.
        Uses Desktop.windows() (non-blocking) rather than Application.connect()
        to guarantee the outer deadline is respected regardless of pywinauto version.

        When we launched the process (_proc is set), we match by PID so we never
        accidentally connect to VS Code whose title may contain "NetSentinel".
        Falls back to title-regex + process-exclusion filtering for --connect mode.
        """
        self.log.info("Waiting for window (up to %ds)...", self.cfg.connect_timeout_secs)
        deadline = time.time() + self.cfg.connect_timeout_secs
        target_pid: Optional[int] = self._proc.pid if self._proc else None

        while time.time() < deadline:
            try:
                all_wins = Desktop(backend="uia").windows()

                # Primary: PID-based match — unambiguous when we launched the process.
                if target_pid is not None:
                    pid_wins = [w for w in all_wins
                                if _is_netsentinel_window(w, target_pid)]
                    if pid_wins:
                        main = pid_wins[0]
                        self._win = main
                        title = ""
                        try:
                            title = main.window_text()
                        except Exception:
                            self.log.debug("window_text() unavailable")
                        self.log.info("Connected via PID %d: %r", target_pid, title)
                        return True

                # Fallback (--connect mode): title regex + process-name exclusion.
                title_wins = [w for w in all_wins
                              if _window_title_ok(w) and _is_netsentinel_window(w)]
                if title_wins:
                    main = title_wins[0]
                    try:
                        pid = main.element_info.process_id
                        self._proc = psutil.Process(pid)
                        self.log.info("PID: %d", pid)
                    except Exception as exc:
                        self.log.warning("Could not get PID from window: %s", exc)
                    self._win = main
                    title = ""
                    try:
                        title = main.window_text()
                    except Exception:
                        self.log.debug("window_text() unavailable")
                    self.log.info("Connected: %r", title)
                    return True
            except Exception:
                self.log.debug("UIA scan error; retrying")
            time.sleep(_CONNECT_POLL)

        self.log.error("Timed out waiting for window")
        return False

    def _attach(self) -> bool:
        """
        Connect to an already-running NetSentinel window without launching.
        Used with --connect flag when the developer has the app open.
        """
        self.log.info("Attaching to running NetSentinel window...")
        try:
            all_wins = Desktop(backend="uia").windows()
            # Title match + process-exclusion (blocks VS Code and other IDEs)
            wins = [w for w in all_wins
                    if _window_title_ok(w) and _is_netsentinel_window(w)]
            main = wins[0] if wins else None
            if not main:
                self.log.error("No NetSentinel main window found on desktop")
                return False
            try:
                pid = main.element_info.process_id
                self._proc = psutil.Process(pid)
                self.log.info("Attached to PID %d", pid)
            except Exception as exc:
                self.log.warning("Could not get PID from window: %s", exc)
            self._win = main
            title = ""
            try:
                title = main.window_text()
            except Exception:
                self.log.debug("window_text() unavailable")
            self.log.info("Attached: %r", title)
            return True
        except Exception as exc:
            self.log.error("Attach failed: %s", exc)
            return False

    def _dismiss_startup_overlays(self) -> None:
        """
        NetSentinel shows an onboarding overlay and/or first-run dialog.
        Try to dismiss them so the main UI is reachable.
        """
        self.log.info("Checking for startup overlays…")
        time.sleep(2.0)   # let splash and first-run animate in

        # Button labels that close overlays / first-run dialogs
        dismiss_labels = [
            "Get Started", "Close", "Skip", "No Thanks", "Later",
            "Continue", "OK",
        ]
        for label in dismiss_labels:
            try:
                btn = self._win.child_window(title=label, control_type="Button")
                if btn.exists(timeout=0.5):
                    btn.click_input()
                    time.sleep(0.4)
                    self.log.info("Dismissed overlay via %r", label)
                    break
            except Exception:
                continue

        # Also handle any blocking modal from Desktop level
        self._dismiss_blocking_dialogs()

    def _dismiss_blocking_dialogs(self) -> None:
        """Close modal error/confirmation windows and Windows system file dialogs."""
        # Cancel-button labels for Windows file pickers (English + Swedish locale)
        _FILE_DLG_CANCEL = ["Cancel", "Avbryt", "Annullera", "Close"]
        app_hwnd = 0
        try:
            app_hwnd = getattr(self._win, "handle", 0) or 0
        except Exception:
            pass  # non-fatal — fall back to title-based skip below
        try:
            for win in Desktop(backend="uia").windows():
                try:
                    title = (win.window_text() or "").lower()
                    cls   = (win.element_info.class_name or "")
                except Exception:
                    continue
                # Skip the main NetSentinel application window by hwnd (precise match).
                # The old check `"netsentinel" in title` also skipped file dialogs whose
                # title the app set to include its own name — those must NOT be skipped.
                try:
                    if app_hwnd and win.handle == app_hwnd:
                        continue
                except Exception:
                    pass  # non-fatal — proceed with content-based check
                # Skip windows with no identifying information at all
                if not title and not cls:
                    continue
                # Skip large windows that look like the main app (≥600×400 px)
                try:
                    if _is_main_window(win):
                        continue
                except Exception:
                    pass  # non-fatal

                # Skip windows owned by a protected IDE/terminal process (VS Code,
                # Cursor, Visual Studio) — reuses the guard _is_system_hwnd() already
                # applies elsewhere. Without this, a title keyword match below (e.g.
                # "crash", "error") can match an open editor tab and WM_CLOSE the IDE
                # itself, which kills this script's own host process tree.
                try:
                    win_handle = getattr(win, "handle", 0) or 0
                    if win_handle and _is_system_hwnd(win_handle):
                        continue
                except Exception:
                    pass  # non-fatal — fall through to keyword-based checks

                # Windows common file dialog (Open/Save As) — class #32770.
                # The monkey gets trapped inside these when Browse… buttons open them;
                # dismiss immediately so stale control references don't accumulate.
                is_file_dialog = cls == "#32770"

                # Windows shutdown/restart dialog — initiated by a blacklisted
                # button that slipped through.  Abort the pending shutdown first,
                # then dismiss the dialog so the test can continue.
                is_shutdown = any(kw in title for kw in [
                    "shut down", "shutting down", "restart", "restarting", "reboot",
                ])
                if is_shutdown:
                    self.log.error(
                        "[shutdown-abort] Windows restart/shutdown dialog detected: %r — "
                        "aborting shutdown via 'shutdown /a'", title
                    )
                    try:
                        subprocess.run(
                            ["shutdown", "/a"],
                            capture_output=True, timeout=5,
                        )
                        self.log.warning("[shutdown-abort] 'shutdown /a' succeeded")
                    except Exception as exc:
                        self.log.warning("[shutdown-abort] 'shutdown /a' failed: %s", exc)

                is_blocking = is_shutdown or any(kw in title for kw in [
                    "error", "exception", "unhandled", "crash",
                    "warning", "confirm", "are you sure",
                ])

                if not (is_file_dialog or is_blocking):
                    continue

                kind = ("shutdown dialog" if is_shutdown
                        else "file dialog" if is_file_dialog
                        else "blocking dialog")
                self.log.warning("Dismissing %s: %r (class=%r)", kind, title, cls)
                btn_names = (_FILE_DLG_CANCEL if is_file_dialog
                             else ["Cancel", "No", "Close", "OK", "Dismiss"])
                for btn_name in btn_names:
                    try:
                        win.child_window(title=btn_name, control_type="Button").click()
                        return
                    except Exception:
                        continue
                try:
                    dlg_hwnd = getattr(win, "handle", 0) or 0
                    if dlg_hwnd:
                        self._dismiss_native_window(dlg_hwnd)
                    else:
                        self.log.debug("no hwnd for %s — skipping WM_CLOSE", kind)
                except Exception:
                    self.log.debug("WM_CLOSE fallback failed for %s", kind)  # non-fatal — dialog may already be closed
        except Exception as exc:
            self.log.debug("Dialog scan: %s", exc)

    def _dismiss_native_window(self, dlg_hwnd: int) -> bool:
        """Try to close a foreign window (file dialog, modal) without needing it focused.

        Tries four escalating Win32 approaches in order:
        1. PostMessage WM_COMMAND/IDCANCEL  — cancels any standard Win32 dialog directly
        2. PostMessage BM_CLICK on IDCANCEL — clicks the Cancel child button by dialog ID 2
        3. PostMessage WM_KEYDOWN VK_ESCAPE — queues an Escape keystroke
        4. PostMessage WM_CLOSE             — asks the window to close itself

        All calls use PostMessage so this method never blocks waiting for a modal loop.
        Returns True if IsWindow() returns False after the attempt (window is gone).
        """
        user32 = ctypes.windll.user32
        try:
            # 1. WM_COMMAND IDCANCEL (0x0111, wParam=2) — closes most Win32 dialogs
            user32.PostMessageW(dlg_hwnd, 0x0111, 2, 0)
            time.sleep(0.25)
            if not user32.IsWindow(dlg_hwnd):
                self.log.debug("[dismiss] WM_COMMAND/IDCANCEL closed hwnd=0x%x", dlg_hwnd)
                return True
            # 2. BM_CLICK on the Cancel button child (IDCANCEL dialog-item ID = 2)
            cancel_hwnd = user32.GetDlgItem(dlg_hwnd, 2)
            if cancel_hwnd:
                user32.PostMessageW(cancel_hwnd, 0x00F5, 0, 0)  # BM_CLICK
                time.sleep(0.2)
                if not user32.IsWindow(dlg_hwnd):
                    self.log.debug("[dismiss] BM_CLICK/Cancel closed hwnd=0x%x", dlg_hwnd)
                    return True
            # 3. VK_ESCAPE via PostMessage (0x0100 WM_KEYDOWN, 0x1B VK_ESCAPE)
            user32.PostMessageW(dlg_hwnd, 0x0100, 0x1B, 0x00010001)
            user32.PostMessageW(dlg_hwnd, 0x0101, 0x1B, 0xC0010001)
            time.sleep(0.25)
            if not user32.IsWindow(dlg_hwnd):
                self.log.debug("[dismiss] VK_ESCAPE closed hwnd=0x%x", dlg_hwnd)
                return True
            # 4. WM_CLOSE (0x0010) — last resort
            user32.PostMessageW(dlg_hwnd, 0x0010, 0, 0)
            time.sleep(0.25)
            closed = not user32.IsWindow(dlg_hwnd)
            if closed:
                self.log.debug("[dismiss] WM_CLOSE closed hwnd=0x%x", dlg_hwnd)
            else:
                self.log.warning("[dismiss] all methods failed for hwnd=0x%x", dlg_hwnd)
            return closed
        except Exception as exc:
            self.log.debug("[dismiss] error on hwnd=0x%x: %s", dlg_hwnd, exc)
            return False  # non-fatal — caller decides how to proceed

    def _post_click_dialog_guard(self) -> None:
        """Called immediately after every Button click to catch native dialogs before they strand the run.

        Native file open/save dialogs steal foreground the instant they open.  Detecting
        them here — within 150 ms of the triggering click — lets us dismiss them via
        _dismiss_native_window() before the next iteration's _assert_focus() check runs,
        keeping the skip count at zero rather than losing the entire remainder of the run.
        """
        time.sleep(0.15)   # let the dialog open and claim foreground
        try:
            hwnd = getattr(self._win, "handle", 0) or 0
            if not hwnd:
                return
            fg = _get_foreground_hwnd()
            if fg == hwnd:
                return  # no dialog appeared — common case, fast path
            # Root guard: never call _dismiss_native_window() on the Windows Desktop,
            # Shell, or Taskbar.  GetForegroundWindow() can transiently return the
            # Desktop HWND during a dialog-open transition (even with DontUseNativeDialog).
            # Sending WM_CLOSE to the Desktop shell triggers the Shut Down Windows dialog.
            if _is_system_hwnd(fg):
                self.log.warning(
                    "[dialog-guard] fg=0x%x is a system/desktop window — skipping dismiss "
                    "(WM_CLOSE to Desktop triggers Shut Down dialog)", fg,
                )
                return
            self.log.info(
                "[dialog-guard] post-click focus stolen by 0x%x — attempting dismiss", fg
            )
            self.stats.focus_stolen += 1
            dismissed = self._dismiss_native_window(fg)
            if dismissed:
                _force_foreground(hwnd)
                time.sleep(0.2)
                if _get_foreground_hwnd() == hwnd:
                    self.log.info("[dialog-guard] focus recovered after dialog dismiss")
            else:
                self.log.warning(
                    "[dialog-guard] could not dismiss 0x%x — next _assert_focus() will retry",
                    fg,
                )
        except Exception:
            pass  # non-fatal — _assert_focus() is the safety net

    # ── Health monitoring (background thread) ─────────────────────────────

    def _health_monitor(self) -> None:
        """
        Background thread: checks process liveness, memory, and hang detection.
        Sets self._stop on any serious problem.
        """
        while not self._stop.is_set():
            self._stop.wait(_HEALTH_INTERVAL)
            if self._stop.is_set():
                return  # signalled to stop during wait (restart or shutdown)

            # Process alive?
            if not self._alive():
                self.log.error("[health] Process died")
                self._stop.set()
                return

            # Memory leak guard — main and child RSS sampled and limited separately;
            # the peak stays main + children (RULE-DBG4). See _sample_rss().
            try:
                self._sample_rss()
            except psutil.NoSuchProcess:
                self._stop.set()
                return

            # Hang detection — main loop must complete an iteration every N seconds
            idle = time.time() - self._last_iter_time
            if idle > self.cfg.unresponsive_secs:
                self.log.error("[health] No iteration for %.0fs — app may be hung", idle)
                self._stop.set()
                return

            # Native-fault detection — see _check_crash_log()
            if self._check_crash_log():
                self._stop.set()
                return

    def _check_crash_log(self) -> bool:
        """True if the app wrote a NEW entry to netsentinel_crash.log during this run.

        Windows fatal exceptions (e.g. 0x8001010d RPC_E_CANTCALLOUT_ININPUTSYNCCALL,
        the Snap-Layout/COM reentrancy fault) are native SEH faults.  No Python
        try/except can catch them and they never reach netsentinel_exceptions.log --
        app.py's faulthandler.enable() writing to netsentinel_crash.log is the ONLY
        thing that records them.  A fault does not necessarily kill the process, so
        neither _alive() nor the hang check will notice: without this watcher the run
        goes green while the app is faulting.

        The log is append-only and never rotated, so a plain grep/line-count finds
        weeks of unrelated history.  Compare against the size captured at run start.
        """
        if self._crash_log is None:
            return False
        try:
            size = self._crash_log.stat().st_size
        except OSError:
            return False  # not created yet -> nothing has faulted
        if size <= self._crash_log_size0:
            return False
        try:
            with open(self._crash_log, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._crash_log_size0)
                new = f.read()
        except OSError:
            new = "(could not read new crash-log content)"
        self.log.error("[health] NEW crash-log entry — app hit a native fault:\n%s",
                       new.strip()[:2000])
        self._crash_log_size0 = size
        self._crash_report("native fault written to netsentinel_crash.log")
        return True

    def _total_rss_mb(self) -> float:
        """Main process RSS plus every child process (e.g. QtWebEngineProcess.exe
        for the Network Map Interactive view) — RULE-DBG4. A single-PID sample
        is structurally blind to any leak inside a spawned child process; a
        live repro (docs/spikes/network-map-bandwidth-worker-leak-repro.py)
        measured +107.72 MB in a WebEngine renderer child against only +0.71 MB
        in the main process for the identical workload."""
        main, children, _ = self._rss_breakdown()
        return main + children

    def _rss_breakdown(self) -> Tuple[float, float, Dict[str, int]]:
        """(main MB, all-children MB, {child image name: count}).

        Kept apart because a sweep's short-lived children (Start Discovery's ICMP
        sweep: 64 ping.exe + 64 conhost.exe ≈ 832 MB) are not app memory — summed
        into one number they made churn's "mem xN" unreadable (2026-12-06/07, 12-14)."""
        if self._proc is None:
            return 0.0, 0.0, {}
        try:
            main = self._proc.memory_info().rss
        except psutil.NoSuchProcess:
            return 0.0, 0.0, {}
        children = 0
        names: Dict[str, int] = {}
        try:
            for child in self._proc.children(recursive=True):
                try:
                    children += child.memory_info().rss
                except psutil.NoSuchProcess:
                    continue  # child exited between children() and memory_info() -- skip, not fatal
                try:
                    nm = child.name()
                except Exception:
                    nm = "?"  # name unreadable (exited, access denied) -- still counted in the total
                names[nm] = names.get(nm, 0) + 1
        except psutil.NoSuchProcess:
            pass  # main process exited mid-enumeration -- return what we already summed
        mb = 1024 * 1024
        return main / mb, children / mb, names

    def _begin_rss_segment(self) -> None:
        """Start a new RSS segment for the app process just launched or attached.

        A restart resets RSS, so one peak/last pair across the whole phase hides
        the trend (the 2026-12-14 moderate soak had to be cut at the 77-minute
        restart by hand). Each segment is one process lifetime."""
        pid = getattr(self._proc, "pid", None)
        self.stats.rss_segments.append({
            "segment": len(self.stats.rss_segments) + 1,
            "pid": pid,
            "started": datetime.now().strftime("%H:%M:%S"),
            "start_iter": self.stats.completed + 1,
            "end_iter": self.stats.completed + 1,
            "samples": 0,
            "peak_main_mb": 0.0, "peak_children_mb": 0.0, "peak_total_mb": 0.0,
            "last_main_mb": 0.0, "last_children_mb": 0.0, "last_total_mb": 0.0,
        })

    def _sample_rss(self) -> None:
        """One health-monitor RSS sample: update peaks and the current segment,
        and check the main-process and child-process limits separately."""
        main, children, names = self._rss_breakdown()
        total = main + children
        st = self.stats
        st.peak_rss_mb = max(st.peak_rss_mb, total)
        st.peak_main_rss_mb = max(st.peak_main_rss_mb, main)
        st.peak_child_rss_mb = max(st.peak_child_rss_mb, children)
        if st.rss_segments:
            seg = st.rss_segments[-1]
            seg["samples"] += 1
            seg["end_iter"] = max(seg["start_iter"], st.completed)
            seg["peak_main_mb"] = round(max(seg["peak_main_mb"], main), 1)
            seg["peak_children_mb"] = round(max(seg["peak_children_mb"], children), 1)
            seg["peak_total_mb"] = round(max(seg["peak_total_mb"], total), 1)
            seg["last_main_mb"] = round(main, 1)
            seg["last_children_mb"] = round(children, 1)
            seg["last_total_mb"] = round(total, 1)
        if main > self.cfg.mem_limit_mb:
            self.log.warning("[health] main RSS %.0f MB exceeds limit %d MB (children %.0f MB)",
                             main, self.cfg.mem_limit_mb, children)
        if children > self.cfg.child_mem_limit_mb:
            who = ", ".join(f"{n} x{c}" for n, c in sorted(names.items(), key=lambda kv: -kv[1]))
            self.log.warning("[health] child RSS %.0f MB exceeds child limit %d MB: %s",
                             children, self.cfg.child_mem_limit_mb, who)

    def _alive(self) -> bool:
        # When attached without a process handle, fall back to window check only
        if self._proc is None:
            return self._window_ok()
        try:
            if self._proc.is_running() and self._proc.status() != psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            pass  # vanished between is_running() and here -- exit-code capture below still runs
        # Process is gone — capture its exit code once, best-effort, so a crash
        # report says HOW it died (Python exception, native fault code, or a
        # clean 0) instead of just that it did. wait(timeout=0) is non-blocking
        # here since is_running() already returned False above.
        try:
            self._last_exit_code = self._proc.wait(timeout=0)
            self.log.warning("[health] process PID %d is gone — exit code %s",
                              self._proc.pid, self._last_exit_code)
        except Exception:
            self.log.debug("[health] process gone — exit code unavailable")
        return False

    def _window_ok(self, retries: int = 6) -> bool:
        """
        Returns True if the main NetSentinel window is accessible on the desktop.

        PyQt6 windows can briefly disappear from the UIA tree during overlay
        animations or startup sequences without the process dying.  After each
        failed check we do a fresh Desktop scan to pick up a new/re-created
        window handle before giving up.

        Uses PID-based matching when available so that a transient window loss
        never causes self._win to be reassigned to VS Code or another window
        whose title happens to contain "NetSentinel".
        """
        target_pid: Optional[int] = self._proc.pid if self._proc else None
        for i in range(retries):
            # Fast path: cached reference — verify it's still OUR main window
            try:
                if (self._win is not None and _hwnd_still_ours(self._win, target_pid)
                        and _is_netsentinel_window(self._win, target_pid)):
                    return True
            except Exception:
                self.log.debug("cached window reference stale")
            # Slow path: re-scan Desktop using PID when available
            try:
                all_wins = Desktop(backend="uia").windows()
                if target_pid is not None:
                    main = next(
                        (w for w in all_wins if _is_netsentinel_window(w, target_pid)),
                        None,
                    )
                else:
                    main = next(
                        (w for w in all_wins
                         if _window_title_ok(w) and _is_netsentinel_window(w)),
                        None,
                    )
                if main:
                    self._win = main
                    return True
            except Exception:
                self.log.debug("UIA desktop scan failed")
            # Fallback: the window may simply be minimized, which a UIA re-scan
            # can never find (see _is_minimized_and_alive docstring) -- check the
            # last-known HWND directly via raw win32 state instead.
            if _is_minimized_and_alive(self._win, target_pid):
                return True
            if i < retries - 1:
                time.sleep(0.5)
        return False

    # ── App restart ───────────────────────────────────────────────────────

    def _salvage_tracemalloc_log(self) -> None:
        """Copy the in-flight tracemalloc_snapshots.log into this phase's output
        dir before _restart_app() kills the process that's writing it.

        app.py truncates the log fresh on every launch (RULE-TM1), and the very
        next thing _restart_app() does after this call is kill the current
        process and relaunch a new one. Without this, every allocation snapshot
        since phase start — including the run-up to whatever triggered the
        restart (a hang, a crash, a dead process) — is silently discarded the
        moment the new process starts, and run_all_monkey_tests.ps1's
        end-of-phase copy only ever sees what accumulated since the LAST
        restart. Numbered by self.stats.restarts (already incremented by the
        caller) so multiple restarts in one phase each keep their own file.
        """
        if not self.cfg.tracemalloc:
            return
        src = _tracemalloc_log_path()
        if src is None or not src.exists():
            return
        try:
            import shutil
            out_dir = Path(self.cfg.output_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            dest = out_dir / f"tracemalloc_pre_restart_{self.stats.restarts}.log"
            shutil.copy2(src, dest)
            self.log.info("[restart] Salvaged tracemalloc log before restart -> %s", dest)
        except OSError as exc:
            self.log.warning("[restart] Could not salvage tracemalloc log before restart: %s", exc)

    def _restart_app(self) -> bool:
        """Kill the current app and relaunch it after an unexpected exit.

        Called when the main window disappears (e.g. the close button slipped
        past the spatial/blacklist filter).  Returns True if relaunch succeeded.
        """
        self.stats.restarts += 1
        # getattr: some tests build a MonkeyTester via __new__ without __init__.
        self.log.info(
            "[restart] %s — relaunch attempt %d/%d",
            getattr(self, "_restart_reason", None) or "App exited unexpectedly",
            self.stats.restarts, self.cfg.max_restarts,
        )
        # Consumed — a later restart with no reason set is a genuine app death
        # and must not inherit this one's label.
        self._restart_reason = None
        # Signal old background threads to exit; threads using _stop.wait() respond immediately.
        self._stop.set()
        time.sleep(0.3)   # allow focus heartbeat (uses _stop.wait) to notice and exit

        # Salvage BEFORE the kill below truncates the log via the new launch.
        self._salvage_tracemalloc_log()
        self._kill_stale_netsentinel()
        self._proc = None
        self._win = None
        self._consecutive_focus_skips = 0

        # Clear stop so new threads can run
        self._stop.clear()

        # Relaunch the app
        ok = self._launch_source() if self.cfg.use_source else self._launch_exe()
        if not ok:
            self.log.error("[restart] Relaunch failed — giving up")
            return False
        if not self._connect():
            self.log.error("[restart] Could not reconnect after restart — giving up")
            return False
        self._begin_rss_segment()

        # Start fresh monitoring threads (old ones exited on _stop.set() above)
        _ht = threading.Thread(
            target=self._health_monitor, daemon=True,
            name=f"health_r{self.stats.restarts}",
        )
        _ht.start()
        _ft = threading.Thread(
            target=self._focus_heartbeat, daemon=True,
            name=f"focus_r{self.stats.restarts}",
        )
        _ft.start()

        self._dismiss_startup_overlays()
        time.sleep(2.0)   # additional settle time after restart overlays clear
        try:
            hwnd = self._win.handle
            _force_foreground(hwnd)
            self.log.info("[restart] Foreground claimed (hwnd=0x%x)", hwnd)
        except Exception:
            pass  # non-fatal — main loop will assert focus on next iteration
        self._last_iter_time = time.time()
        self.log.info(
            "[restart] App relaunched — continuing from iteration %d",
            self.stats.completed + 1,
        )
        return True

    # ── Iteration ─────────────────────────────────────────────────────────

    def _get_controls(self) -> List:
        """Return enabled, visible descendants that are not blacklisted.

        pywinauto's UIA backend does NOT accept enabled_only/visible_only
        kwargs to descendants() — they raise TypeError. Filter manually.
        """
        try:
            all_ctrl = self._win.descendants()
        except Exception as exc:
            self.log.debug("descendants() failed: %s", exc)
            return []

        # Get window rectangle for spatial filters
        try:
            win_rect = self._win.rectangle()
        except Exception:
            win_rect = None

        result = []
        for ctrl in all_ctrl:
            try:
                ctype = _safe_type(ctrl)

                if ctype not in _SUPPORTED_TYPES:
                    continue
                # Manual enabled / visible check (UIA backend ignores kwargs)
                try:
                    if not ctrl.is_enabled():
                        continue
                except Exception:
                    self.log.debug("is_enabled() failed")
                try:
                    if not ctrl.is_visible():
                        continue
                except Exception:
                    self.log.debug("is_visible() failed")
                name = _safe_name(ctrl)
                auto_id = _safe_id(ctrl)
                if _is_blacklisted(name, auto_id):
                    self.stats.blacklisted += 1
                    continue
                # Bounds guard: control must be inside (or very close to) the
                # main window rect.  This prevents clicking on NetSentinel toast
                # notifications or any window that accidentally became self._win.
                if win_rect is not None:
                    try:
                        cr = ctrl.rectangle()
                        margin = 50  # allow slight overhang for drop-downs
                        if (cr.right  < win_rect.left   - margin or
                                cr.left   > win_rect.right  + margin or
                                cr.bottom < win_rect.top    - margin or
                                cr.top    > win_rect.bottom + margin):
                            self.stats.blacklisted += 1
                            continue
                    except Exception:
                        self.log.debug("rectangle() failed; skipping bounds check")
                # Spatial filter for the header strip.
                #
                # This used to exclude EVERY Button in the top 60px, which hid the
                # whole header -- window chrome, the settings gear, and the Scan
                # button -- from every chaos run.  That is why a broken maximize
                # button (it called showFullScreen(), covering the taskbar) shipped
                # unnoticed: not one iteration ever clicked it.
                #
                # Close and minimize are blacklisted by glyph above (close kills the
                # app under test; minimize hides it from UIA).  Everything else in
                # the header is safe and reversible, so it is now exercised.  The
                # only remaining guard is positional, and only for a chrome button
                # UIA failed to give a name to: the three _ChromeButtons are 46px
                # wide and flush right, so measuring from the window's right edge,
                #   close ~0px | maximize ~46px (ALLOWED) | minimize ~92px
                if (win_rect is not None and ctype in ("Button", "SplitButton")
                        and not name.strip()):
                    try:
                        cr = ctrl.rectangle()
                        if cr.top - win_rect.top < 60:
                            dist_from_right = win_rect.right - cr.right
                            if dist_from_right < 23 or 70 <= dist_from_right < 115:
                                self.stats.blacklisted += 1
                                continue
                    except Exception:
                        self.log.debug("title-bar check failed")
                # mild chaos: skip Edit boxes to avoid corrupting settings
                if self.cfg.chaos == "mild" and ctype == "Edit":
                    continue
                result.append(ctrl)
            except Exception:
                continue
        return result

    def _do_nav(self, n: int) -> Action:
        pool = _nav_pool(self.cfg.chaos)
        fn = random.choice(pool)
        ts = datetime.now().strftime("%H:%M:%S")
        try:
            action_str = fn(self._win, self.cfg.chaos)
            result = "ok"
        except Exception as exc:
            action_str = fn.__name__
            result = f"err:{exc.__class__.__name__}"
            self.stats.exceptions += 1
        return Action(n=n, ts=ts, ctype="Navigation", name="<win>",
                      auto_id="", action=action_str, result=result)

    def _do_control(self, n: int, ctrl) -> Action:
        ts = datetime.now().strftime("%H:%M:%S")
        name = _safe_name(ctrl)
        auto_id = _safe_id(ctrl)
        ctype = _safe_type(ctrl)
        fn = _DISPATCHER.get(ctype, _act_fallback)

        try:
            action_str = fn(ctrl, self.cfg.chaos)
            result = "ok"
            self.stats.record(ctype, action_str)
            # Immediately after any button click, check whether a native file dialog
            # opened and took focus.  Catching it here prevents cascading skip storms.
            if ctype in ("Button", "SplitButton"):
                self._post_click_dialog_guard()
        except (ElementNotEnabled, ElementNotVisible) as exc:
            action_str = "skip_state"
            result = f"skipped:{exc.__class__.__name__}"
            self.stats.skipped += 1
        except ElementNotFoundError:
            action_str = "skip_gone"
            result = "skipped:ElementNotFound"
            self.stats.skipped += 1
        except Exception as exc:
            action_str = "exception"
            result = f"err:{exc.__class__.__name__}:{str(exc)[:60]}"
            self.stats.exceptions += 1
            self.log.debug("Ctrl error  %r (%s): %s", name, ctype, exc)

        return Action(n=n, ts=ts, ctype=ctype, name=name,
                      auto_id=auto_id, action=action_str, result=result)

    def _run_one(self, n: int) -> bool:
        """
        Execute a single monkey iteration.
        Returns False if a hard failure is detected (crash / window gone).
        """
        # CPU cooldown before interacting
        if self._proc:
            _wait_cpu(self._proc, self.cfg.cpu_threshold, self.cfg.cpu_wait_max)

        # Jitter sleep — wild mode is faster / more abusive
        sleep = random.uniform(
            *{"mild": (0.6, 2.0), "wild": (0.05, 0.6)}.get(self.cfg.chaos, (0.3, 1.5))
        )
        time.sleep(sleep)

        # Liveness checks
        if not self._alive():
            self.log.error("Process died before iteration %d", n)
            return False
        if not self._window_ok():
            self.log.error("Window gone before iteration %d", n)
            return False

        # Dismiss any unexpected modal that appeared since last iteration
        self._dismiss_blocking_dialogs()

        # Verify NetSentinel is the foreground window before touching any control.
        # _assert_focus() reclaims focus when stolen and skips the iteration if
        # reclaim fails — this prevents clicking controls in another app window.
        if not self._assert_focus():
            self.log.warning("[focus] skipping iteration %d (could not reclaim foreground)", n)
            self.stats.skipped += 1
            self.stats.completed += 1
            self._last_iter_time = time.time()
            self._consecutive_focus_skips += 1
            if self._consecutive_focus_skips >= self.cfg.max_consecutive_focus_skips:
                # A system window (e.g. the desktop) has held foreground for
                # max_consecutive_focus_skips iterations straight — _assert_focus()'s
                # bounded per-iteration escalation (_escalate_app_reclaim) cannot
                # dislodge it on its own, and skipping forever burns the rest of the
                # phase doing nothing (observed live: 100% of a phase's iterations
                # skipped, 2026-08-06). Treat it like a hang and let the main loop's
                # existing restart path (which already caps at max_restarts) relaunch
                # the app instead of stalling.
                self.log.error(
                    "[focus] %d consecutive iterations skipped (foreground stuck) "
                    "— forcing a restart instead of stalling the rest of the phase",
                    self._consecutive_focus_skips,
                )
                self._restart_reason = (
                    "foreground held by another window — app healthy, "
                    "escape hatch forcing a restart"
                )
                return False
            return True
        self._consecutive_focus_skips = 0
        time.sleep(0.08)

        # Choose: navigation action or random control
        if random.random() < self.cfg.nav_prob:
            rec = self._do_nav(n)
        else:
            controls = self._get_controls()
            if not controls:
                self.log.debug("No safe controls on iteration %d — skipping", n)
                self.stats.skipped += 1
                self.stats.completed += 1
                self._last_iter_time = time.time()
                return True
            rec = self._do_control(n, random.choice(controls))

        self.hist.add(rec)
        self.log.debug(
            "[%4d] %-14s  %-24s  name=%-30r  %s",
            n, rec.ctype, rec.action, rec.name, rec.result,
        )
        self.stats.completed += 1
        self._last_iter_time = time.time()
        return True

    # ── Crash reporting ───────────────────────────────────────────────────

    def _crash_report(self, reason: str) -> None:
        self.stats.crashes += 1
        sep = "=" * 70
        self.log.error(sep)
        self.log.error("MONKEY TEST FAILURE")
        self.log.error("Reason   : %s", reason)
        if self.cfg.duration_secs:
            self.log.error("Iteration: %d (%.0fs / %.0fs)",
                            self.stats.completed, self.stats.elapsed, self.cfg.duration_secs)
        else:
            self.log.error("Iteration: %d / %d", self.stats.completed, self.cfg.iterations)
        self.log.error("Elapsed  : %.0fs", self.stats.elapsed)
        self.log.error(self.hist.fmt())
        self.log.error(sep)

        if self.cfg.screenshots:
            _screenshot("crash", self.log, self.cfg.output_dir)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        report = {
            "reason": reason,
            "iteration": self.stats.completed,
            "last_exit_code": self._last_exit_code,
            "stats": self.stats.to_dict(),
            "last_actions": self.hist.dump(),
        }
        rpath = str(Path(self.cfg.output_dir) / f"monkey_crash_{ts}.json")
        try:
            with open(rpath, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=2, default=str)
            self.log.info("Crash report: %s", rpath)
        except Exception:
            self.log.debug("could not write crash report")

    # ── Main run ──────────────────────────────────────────────────────────

    def run_logged(self) -> int:
        """run(), with an error that ends the harness written to the phase log.

        The runner cannot redirect stderr, so a traceback printed there is lost: the
        opening sweep of 2026-12-27 ended after 1 s with exit 1 and no reason.
        """
        try:
            return self.run()
        except Exception:
            self.log.critical("The harness itself failed, not the app", exc_info=True)
            return 1

    def run(self) -> int:
        self.log.info("NetSentinel Monkey Tester v%s", _VERSION)
        if self.cfg.duration_secs:
            self.log.info("chaos=%s  duration=%.0fs  seed=%s  mem_limit=%dMB",
                          self.cfg.chaos, self.cfg.duration_secs, self.cfg.seed,
                          self.cfg.mem_limit_mb)
        else:
            self.log.info("chaos=%s  iterations=%d  seed=%s  mem_limit=%dMB",
                          self.cfg.chaos, self.cfg.iterations, self.cfg.seed,
                          self.cfg.mem_limit_mb)

        # Launch or attach
        if self.cfg.connect_only:
            if not self._attach():
                return 2
        else:
            ok = self._launch_source() if self.cfg.use_source else self._launch_exe()
            if not ok:
                return 2
            if not self._connect():
                return 2
        self._begin_rss_segment()

        # Dismiss any startup overlays / onboarding dialogs.
        # Safe to call in --connect mode too: it checks for overlay buttons
        # and silently moves on if none are present.
        self._dismiss_startup_overlays()
        time.sleep(self.cfg.warmup_secs)   # let animations settle before first interaction

        # Claim foreground explicitly before starting chaos — without this,
        # the terminal that launched us (e.g. VS Code) retains focus and the
        # first iteration's _assert_focus() immediately triggers a reclaim cycle.
        try:
            hwnd = self._win.handle
            _force_foreground(hwnd)
            self.log.info("[startup] Foreground claimed (hwnd=0x%x)", hwnd)
        except Exception as exc:
            self.log.warning("[startup] Could not claim foreground: %s", exc)

        # Suppress sleep and start background threads
        if self.cfg.prevent_sleep:
            _prevent_sleep_begin(self.log)
        hthread = threading.Thread(target=self._health_monitor, daemon=True, name="health")
        hthread.start()
        fthread = threading.Thread(target=self._focus_heartbeat, daemon=True, name="focus")
        fthread.start()

        if self.cfg.duration_secs:
            self.log.info("Running for %.0fs (wall-clock)…", self.cfg.duration_secs)
            loop_limit = sys.maxsize
        else:
            self.log.info("Starting %d iterations…", self.cfg.iterations)
            loop_limit = self.cfg.iterations
        crashed = False
        self._last_iter_time = time.time()

        for i in range(1, loop_limit + 1):
            # Wall-clock duration limit reached — stop cleanly, same as running out of iterations.
            if self.cfg.duration_secs and self.stats.elapsed >= self.cfg.duration_secs:
                self.log.info(
                    "Duration limit reached (%.0fs elapsed) after %d iterations",
                    self.stats.elapsed, self.stats.completed,
                )
                break

            # Health monitor signalled a problem — try auto-restart before giving up
            if self._stop.is_set():
                if self.stats.restarts < self.cfg.max_restarts:
                    self.log.warning(
                        "[restart] Health monitor triggered at iter %d — "
                        "restarting app (attempt %d/%d)",
                        i, self.stats.restarts + 1, self.cfg.max_restarts,
                    )
                    if self._restart_app():
                        continue
                self._crash_report("health monitor triggered")
                crashed = True
                break

            # Progress update every 25 iterations
            if i % 25 == 0:
                main_mb = child_mb = 0.0
                try:
                    main_mb, child_mb, _ = self._rss_breakdown()
                except Exception:
                    self.log.debug("memory_info() unavailable")
                rss = main_mb + child_mb  # main + children, RULE-DBG4
                if self.cfg.duration_secs:
                    self.log.info(
                        "Progress iter=%d  elapsed=%.0fs/%.0fs  controls=%d  exceptions=%d  "
                        "rss=%.0fMB (main %.0f + children %.0f)",
                        i, self.stats.elapsed, self.cfg.duration_secs,
                        sum(self.stats.by_type.values()),
                        self.stats.exceptions,
                        rss, main_mb, child_mb,
                    )
                else:
                    self.log.info(
                        "Progress %d/%d  controls=%d  exceptions=%d  "
                        "rss=%.0fMB (main %.0f + children %.0f)  elapsed=%.0fs",
                        i, self.cfg.iterations,
                        sum(self.stats.by_type.values()),
                        self.stats.exceptions,
                        rss, main_mb, child_mb,
                        self.stats.elapsed,
                    )

            try:
                ok = self._run_one(i)
            except KeyboardInterrupt:
                self.log.info("Interrupted at iteration %d", i)
                break
            except Exception as exc:
                self.log.warning("Unexpected top-level error at iteration %d: %s", i, exc)
                self.stats.exceptions += 1
                ok = self._alive() and self._window_ok()

            if not ok:
                if self.stats.restarts < self.cfg.max_restarts:
                    self.log.warning(
                        "[restart] %s at iter %d — "
                        "restarting app (attempt %d/%d)",
                        getattr(self, "_restart_reason", None) or "Window/process gone",
                        i, self.stats.restarts + 1, self.cfg.max_restarts,
                    )
                    if self._restart_app():
                        continue
                self._crash_report(f"iteration {i}")
                crashed = True
                break

        self._stop.set()
        self._detach_procdump()
        if self.cfg.prevent_sleep:
            _prevent_sleep_end(self.log)

        # Final summary
        self.log.info("=" * 70)
        self.log.info("MONKEY TEST %s", "FAILED" if crashed else "PASSED")
        for k, v in self.stats.to_dict().items():
            self.log.info("  %-30s %s", k, v)
        self.log.info("=" * 70)

        summary_path = str(Path(self.cfg.output_dir) / "monkey_summary.json")
        try:
            with open(summary_path, "w", encoding="utf-8") as f:
                json.dump(self.stats.to_dict(), f, indent=2)
            self.log.info("Summary JSON: %s", summary_path)
        except Exception:
            self.log.debug("could not write summary JSON")

        # Real-quit phase — skip when in --connect mode (we didn't own the app)
        if not self.cfg.connect_only:
            if self._real_quit_phase():
                crashed = True
                self.log.error("=" * 70)
                self.log.error("MONKEY TEST FAILED — real-quit phase")
                self.log.error("=" * 70)

        return 1 if crashed else 0

    # ── Real-quit phase ────────────────────────────────────────────────────────

    #: Bound on the real shutdown path. Dashboard.closeEvent() drains every worker
    #: against a single 3 s deadline (ui/shutdown.py), so a close that has not
    #: finished well inside this is a hang, not slowness.
    QUIT_DEADLINE_S = 25.0

    def _quit_attempt(self) -> tuple:
        """Put the window in a known state, click the titlebar X once, wait up to
        QUIT_DEADLINE_S, and classify the outcome via classify_quit().

        Returns (outcome, elapsed_s); outcome is "exited" | "hang" |
        "not_delivered" | "click_failed".
        """
        try:
            hwnd = self._win.handle
            # RULE-CHAOS3: a prior chaos action (_chrome_maximize_toggle's Win+Down)
            # may have left the window minimized. rectangle() on a minimized window
            # is not its visible on-screen rect, so a coords= click computed from it
            # lands nowhere near the real close button. Restore first.
            if ctypes.windll.user32.IsIconic(hwnd):
                self.log.info("[quit] window is minimized — restoring before close click")
                ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                time.sleep(0.4)
            _force_foreground(hwnd)
            time.sleep(0.2)
        except Exception:
            pass  # non-fatal — best-effort; the click below still attempts normally

        # An open popup (QMenu, combo drop-down, palette) spends the next click
        # outside it on closing itself, so the X click never arrives. Reproduced
        # 2026-12-06: header gear click -> real-quit X click swallowed, no
        # closeEvent. Esc closes any popup; on the bare window it is a no-op.
        try:
            self._win.type_keys("{ESC}{ESC}", set_foreground=False)
            time.sleep(0.3)
        except Exception:
            pass  # non-fatal — click below still attempts normally

        log_path = _shutdown_log_path()
        offset = _file_size(log_path)

        # The three _ChromeButtons are 46px wide, flush right: close ~23px in from
        # the right edge (same geometry _chrome_hover_maximize relies on).
        # coords= is relative to the window rectangle, as at the other
        # click_input(coords=...) call site in this file.
        try:
            r = self._win.rectangle()
            rel_x, rel_y = int(r.width() - 23), 21
            self._win.click_input(coords=(rel_x, rel_y))
            self.log.info("[quit] clicked close button at window-relative (%d, %d)",
                          rel_x, rel_y)
        except Exception as exc:
            self.log.error("[quit] could not click the close button: %s", exc)
            return "click_failed", 0.0

        t0 = time.time()
        while time.time() - t0 < self.QUIT_DEADLINE_S:
            if not self._alive():
                break
            time.sleep(0.25)
        elapsed = time.time() - t0
        return classify_quit(self._alive(), _read_appended(log_path, offset)), elapsed

    def _real_quit_phase(self) -> bool:
        """Drive the REAL quit path and verify the app exits cleanly.

        Returns True on FAILURE (matching this file's `crashed` convention).

        Why this phase exists: every chaos run used to end with `self._win.close()`
        — a native WM_CLOSE, which Dashboard.closeEvent() answers by hiding to the
        tray whenever tray/minimize_to_tray is enabled (it defaults to True). The
        harness then fell through to psutil terminate(). So the shutdown path that
        real users take — titlebar X -> _quit_app -> _tray_quit=True -> the full
        worker drain and hard exit — had NEVER been exercised by automation, in
        any run, which is exactly how a shutdown crash reached the Store.

        Clicking the titlebar X is what makes this faithful: _quit_app bypasses the
        tray branch entirely, so this works without mutating the user's settings.
        The X is in _BLACKLIST for random clicking (RULE-CHAOS2: it ends the run by
        design) — clicking it deliberately, last, is the whole point of this phase.

        Fails on any of: the process not exiting within QUIT_DEADLINE_S (hang), a
        non-zero exit code, or ANY crash-log byte growth (RULE-CHAOS2 — a native
        SEH fault does not kill the process, so the crash log is the only witness).
        """
        if not self._alive():
            self.log.error("[quit] app was already dead before the real-quit phase")
            return True

        self.log.info("=" * 70)
        self.log.info("[quit] real-quit phase: clicking titlebar X (_quit_app path)")

        outcome, elapsed = self._quit_attempt()
        if outcome == "not_delivered":
            # RULE-CHAOS3: still alive, yet the app never logged a closeEvent --
            # the click did not reach it (2026-12-05/06: an open header-gear popup
            # menu ate it). That is the harness's problem, not an app hang.
            self.log.warning(
                "[quit] close not delivered: app still running %.1fs after the click "
                "and netsentinel_shutdown.log has no closeEvent since. Harness "
                "problem, not an app hang. Retrying once.", elapsed)
            outcome, elapsed = self._quit_attempt()

        if outcome == "click_failed":
            return True

        failed = False
        if outcome == "exited":
            self.log.info("[quit] app exited %.2fs after close", elapsed)
        else:
            failed = True
            if outcome == "hang":
                self.log.error(
                    "[quit] app STILL RUNNING %.1fs after close — shutdown hang. "
                    "Read netsentinel_shutdown.log for the per-worker drain timings.",
                    elapsed,
                )
                self._crash_report(f"shutdown hang: still alive {elapsed:.1f}s after close")
            else:
                self.log.error(
                    "[quit] close not delivered after retry — harness problem, NOT an "
                    "app hang (no closeEvent logged). The real quit path was not "
                    "exercised this phase.")
                self._crash_report("close not delivered after retry (harness — not an app hang)")
            try:
                self._proc.terminate()
            except Exception:
                self.log.debug("process terminate failed")

        # A native fault during teardown does not necessarily kill the process and
        # never reaches netsentinel_exceptions.log — crash-log growth is the only
        # record, so it must be checked even on a clean-looking exit.
        if self._check_crash_log():
            self.log.error("[quit] crash log grew during shutdown — native fault on the quit path")
            failed = True

        if not failed:
            self.log.info("[quit] real-quit phase PASSED (clean exit, no crash-log growth)")
        self.log.info("=" * 70)
        return failed


# ── CLI ────────────────────────────────────────────────────────────────────────

# --- IFEO GlobalFlag (+ust) preflight -----------------------------------------
# `gflags /i <image> +ust` sets FLG_USER_STACK_TRACE_DB in the image's IFEO key,
# making the OS capture a stack trace on EVERY heap allocation in every matching
# process. It is a debugging aid (tools/umdh_leak_probe.py needs it) but it is
# also process-wide, persistent across reboots, and completely invisible at
# runtime -- nothing in the app or this harness looks different, the numbers are
# just wrong. Measured cost when it was left armed by accident on 2026-08-03:
# app startup 5.8s -> 99s, the pytest suite 9min -> 68min, two "failures" that
# were pure instrumentation artifact, and an entire day of RSS/perf conclusions
# collected under it that had to be thrown out.
#
# A multi-hour overnight chaos run is the single most expensive thing to lose
# this way, so the harness refuses to start rather than produce numbers nobody
# can trust afterwards.
_FLG_USER_STACK_TRACE_DB = 0x1000
_IFEO_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options"
_GFLAGS_EXE = r"C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\gflags.exe"
_TRACE_SENSITIVE_IMAGES = ("python.exe", "NetSentinel.exe")


def _coerce_global_flag(raw: object) -> int:
    """Parse a GlobalFlag registry value, which may be REG_DWORD or REG_SZ.

    gflags writes the string form ("0x00001000"); a hand-set value is often
    decimal. Anything unparseable reads as 0 -- see _ifeo_global_flag for why
    this whole path fails open.
    """
    if isinstance(raw, int):
        return raw
    if raw is None:
        return 0
    text = str(raw).strip()
    if not text:
        return 0
    try:
        return int(text, 16) if text.lower().startswith("0x") else int(text, 10)
    except ValueError:
        return 0


def _ifeo_global_flag(image_name: str) -> int:
    """Read the IFEO GlobalFlag for `image_name`; 0 when unset or unreadable.

    Fails open deliberately. This backs a preflight ABORT, so a registry read
    that fails for an ordinary reason (non-Windows, no permission, no key at
    all -- the normal case) must never block a legitimate chaos run.
    """
    if sys.platform != "win32":
        return 0
    try:
        import winreg
    except ImportError:
        return 0
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{_IFEO_KEY}\\{image_name}") as key:
            raw, _ = winreg.QueryValueEx(key, "GlobalFlag")
    except OSError:
        return 0  # no IFEO key / no GlobalFlag value / access denied — all mean "not traced"
    return _coerce_global_flag(raw)


def _ust_traced_images(images=_TRACE_SENSITIVE_IMAGES) -> List[tuple]:
    """Return [(image, flag), ...] for images with +ust stack tracing armed."""
    return [(img, flag) for img in images
            if (flag := _ifeo_global_flag(img)) & _FLG_USER_STACK_TRACE_DB]


def _preflight_gflags(allow_gflags: bool) -> Optional[str]:
    """Return an abort message when +ust tracing is armed, else None.

    Only FLG_USER_STACK_TRACE_DB is a hard stop -- other GlobalFlag bits (heap
    checks etc.) don't carry the per-allocation cost that invalidates timing and
    RSS numbers, so they're left alone rather than blocking a run over them.
    """
    if allow_gflags:
        return None
    traced = _ust_traced_images()
    if not traced:
        return None
    lines = [
        "ABORTING -- gflags +ust stack-trace tracing is armed. Every number this",
        "run produces (RSS, peak RSS, timings, hang detection) would be an artifact",
        "of the instrumentation, not the app.",
        "",
        "Traced image(s):",
    ]
    lines += [f"    {img}  GlobalFlag=0x{flag:08X}" for img, flag in traced]
    lines += [
        "",
        "Clear it from an ELEVATED PowerShell (note the '&' -- the path has spaces):",
    ]
    lines += [f'    & "{_GFLAGS_EXE}" /i {img} -ust' for img, _ in traced]
    lines += [
        "",
        "Then re-run. Pass --allow-gflags to run under tracing on purpose",
        "(e.g. a deliberate UMDH soak) and accept that the numbers are not comparable.",
    ]
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Monkey / chaos tester for NetSentinel",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("exe_path", nargs="?",
                   help="Path to NetSentinel.exe (omit when using --source or --connect)")
    p.add_argument("--source", action="store_true",
                   help="Launch via 'python app.py' from repo root")
    p.add_argument("--connect", action="store_true",
                   help="Attach to an already-running NetSentinel window (do not launch)")
    p.add_argument("-n", "--iterations", type=int, default=200)
    p.add_argument("--duration", type=float, default=None, metavar="SECS",
                   help="Run by wall-clock time instead of a fixed iteration count "
                        "(overrides -n/--iterations when both are given)")
    p.add_argument("--chaos", choices=["mild", "moderate", "wild"], default="moderate")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--no-screenshots", action="store_true")
    p.add_argument("--mem-limit", type=int, default=800, metavar="MB",
                   help="Main-process RSS limit; each 2 s sample above it logs a "
                        "'[health] main RSS ... exceeds limit' warning (default 800)")
    p.add_argument("--child-mem-limit", type=int, default=Config.child_mem_limit_mb, metavar="MB",
                   help="Limit for all child processes together, checked separately from "
                        "the main process; a breach names the children (default %(default)s)")
    p.add_argument("--app-cwd", default="", metavar="DIR",
                   help="Working directory for the launched app (created if missing). "
                        "Default: repo root for --source, inherited for an exe. "
                        "run_all_monkey_tests.ps1 passes <run folder>\\app_cwd so a stray "
                        "relative-path write cannot land in the repo.")
    p.add_argument("--log", default="",
                   help="Log file path (default: <output-dir>/monkey.log)")
    p.add_argument("--output-dir", default="test_output",
                   help="Directory for all generated output files (default: test_output)")
    p.add_argument("--focus-interval", type=float, default=1.5, metavar="SECS",
                   help="Seconds between focus-heartbeat pulses (default 1.5)")
    p.add_argument("--no-prevent-sleep", action="store_true",
                   help="Do not suppress Windows sleep/screensaver")
    p.add_argument("--tracemalloc", action="store_true",
                   help="Enable tracemalloc profiling inside the app (sets NETSENTINEL_TRACEMALLOC=1; "
                        "requires --source; writes top-20 allocation snapshots to the app's debug log "
                        "every 60 s so you can identify the retained object type)")
    p.add_argument("--gc-census", action="store_true",
                   help="Enable gc.get_objects() class-count census inside the app (sets "
                        "NETSENTINEL_GC_CENSUS=1; requires --source; writes top-30 live-object "
                        "class counts to gc_census.log every 60 s — complements --tracemalloc by "
                        "seeing retained Python-side QWidget/QObject wrappers, not just raw bytes)")
    p.add_argument("--vmem-census", action="store_true",
                   help="Enable VirtualQuery region-type census inside the app (sets "
                        "NETSENTINEL_VMEM_CENSUS=1; requires --source; writes committed bytes bucketed "
                        "by Private/Mapped/Image region type to vmem_census.log every 60 s — the native "
                        "counterpart to --tracemalloc/--gc-census, showing WHICH native region grows "
                        "when the Python-heap byte and object-count views both stay flat)")
    p.add_argument("--procdump", action="store_true",
                   help="Attach Sysinternals ProcDump (winget install Microsoft.Sysinternals.Suite) "
                        "to the launched process in hang-detection mode (-h -n 5 -ma), so a real "
                        "IsHungAppWindow stall captures a full dump automatically instead of relying "
                        "on log correlation after the fact (RULE-DBG2). Re-attached on every restart. "
                        "No-ops with a one-time warning if ProcDump isn't installed.")
    p.add_argument("--max-restarts", type=int, default=3, metavar="N",
                   help="Max auto-restarts when the app window vanishes unexpectedly (default 3; 0 = disabled)")
    p.add_argument("--warmup-secs", type=float, default=5.0, metavar="SECS",
                   help="Seconds to wait after overlay dismissal before the first click (default 5)")
    p.add_argument("--connect-timeout", type=float, default=60.0, metavar="SECS",
                   help="Seconds to wait for the app window to appear after launch (default 60). "
                        "Raise this for launches with heavy startup instrumentation active (e.g. "
                        "gflags +ust / UMDH tracing), which can push real startup time well past "
                        "the default before the window ever appears.")
    p.add_argument("--unresponsive-secs", type=float, default=45.0, metavar="SECS",
                   help="Seconds without a completed iteration before the health monitor declares "
                        "the app hung and restarts it (default 45). Raise this alongside "
                        "--connect-timeout under gflags +ust / UMDH tracing -- its per-allocation "
                        "overhead can slow ordinary actions enough to false-trip this mid-run, "
                        "which forces a restart and invalidates a snap1/snap2 UMDH pairing (they "
                        "must come from the same process lifetime).")
    p.add_argument("--allow-gflags", action="store_true",
                   help="Run even when gflags +ust stack-trace tracing is armed on python.exe / "
                        "NetSentinel.exe. Off by default: +ust puts a stack trace on every heap "
                        "allocation, so RSS and timing numbers collected under it are artifacts "
                        "(measured: startup 5.8s -> 99s). Use only for a deliberate UMDH soak.")
    return p


def main() -> None:
    args = _build_parser().parse_args()

    if not args.source and not args.connect and not args.exe_path:
        print("ERROR: provide an exe path, --source, or --connect", file=sys.stderr)
        sys.exit(2)

    if args.exe_path and not Path(args.exe_path).exists():
        print(f"ERROR: exe not found: {args.exe_path}", file=sys.stderr)
        sys.exit(2)

    # Checked before anything is launched or any output dir is created -- an
    # overnight run must fail in seconds, not produce hours of unusable numbers.
    gflags_abort = _preflight_gflags(args.allow_gflags)
    if gflags_abort:
        print(gflags_abort, file=sys.stderr)
        sys.exit(2)

    if args.tracemalloc and not args.source:
        print("WARNING: --tracemalloc only works with --source (ignored for exe/connect mode)",
              file=sys.stderr)

    if args.gc_census and not args.source:
        print("WARNING: --gc-census only works with --source (ignored for exe/connect mode)",
              file=sys.stderr)

    if args.vmem_census and not args.source:
        print("WARNING: --vmem-census only works with --source (ignored for exe/connect mode)",
              file=sys.stderr)

    cfg = Config(
        exe_path=args.exe_path,
        use_source=args.source,
        connect_only=args.connect,
        iterations=args.iterations,
        duration_secs=args.duration,
        chaos=args.chaos,
        seed=args.seed,
        screenshots=not args.no_screenshots,
        mem_limit_mb=args.mem_limit,
        child_mem_limit_mb=args.child_mem_limit,
        app_cwd=args.app_cwd,
        output_dir=args.output_dir,
        log_file=args.log,
        focus_interval=args.focus_interval,
        prevent_sleep=not args.no_prevent_sleep,
        tracemalloc=args.tracemalloc and args.source,
        gc_census=args.gc_census and args.source,
        vmem_census=args.vmem_census and args.source,
        procdump=args.procdump,
        max_restarts=args.max_restarts,
        warmup_secs=args.warmup_secs,
        connect_timeout_secs=args.connect_timeout,
        unresponsive_secs=args.unresponsive_secs,
    )

    sys.exit(MonkeyTester(cfg).run_logged())


if __name__ == "__main__":
    main()
