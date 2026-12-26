"""
NetSentinel Logger — Windows Service

Runs the NetworkLogger as a Windows background service so connectivity
monitoring continues even when no user is logged in.

Usage (run PowerShell as Administrator):
    python svc.py install    Install the service (starts at boot, and again after a crash)
    python svc.py start      Start the service now, and look whether it runs
    python svc.py stop       Stop the service
    python svc.py remove     Uninstall the service
    python svc.py restart    Restart the service
    python svc.py status     Show current status (no admin required)
    python svc.py debug      Run in the foreground — Ctrl+C to stop

Requires:
    pip install pywin32
    python -m pywin32_postinstall -install   (run once, as Administrator)

Config file (created automatically on first run):
    %PROGRAMDATA%\\NetSentinel\\netsentinel-svc.ini

Log files (one a day; a start on the same day goes on in it):
    %PROGRAMDATA%\\NetSentinel\\logs\\netlog_YYYYMMDD.csv

Config example (all keys optional — defaults shown):
    [logger]
    interval_s        = 60
    targets           = 8.8.8.8, 1.1.1.1, google.com
    slow_threshold_ms = 150
    enable_jitter     = false
    enable_dns        = true
    enable_http       = false
    enable_arp        = true
"""

import configparser
import datetime
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

# Allow running from the project root without installation.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Console-output decoding (RULE-WIN21). NetSentinelSvc.exe is its own PyInstaller
# entry point and never imports app.py. This one runs UNATTENDED as a Windows service,
# so an unhandled UnicodeDecodeError out of NetworkLogger's ping/netsh captures has no
# user present to see it -- the service simply stops logging.
from modules.console_codec import harden_stdio as _harden_stdio  # noqa: E402
from modules.console_codec import install as _install_console_codec  # noqa: E402

_install_console_codec()
_harden_stdio()

# Crash net (A3): faulthandler for native faults, sys.excepthook for the main
# thread, threading.excepthook for plain threads. The service runs UNATTENDED,
# so without a written record a failure is completely invisible.
from modules.crash_net import install as _install_crash_net  # noqa: E402

_install_crash_net()

# ── Bound the logs before anything opens one (A4) ─────────────────────────────
# Nothing rotated anything before this: a real install carried a 4.08 MB
# theme-switch log and ~1 MB each of stderr, shutdown and scan-timing history.
# Only fires above a size threshold, and never touches netsentinel_crash.log --
# monkey_test.py baselines that file's byte size to detect native SEH faults, so
# shrinking it would silently disarm the project's primary stability gate.
# Runs BEFORE any log handle is opened: Windows cannot rename an open file.
from modules.log_rotation import rotate_logs as _rotate_logs  # noqa: E402

_rotate_logs()

# ── The formatted application log (D4) ────────────────────────────────────────
# Configured by each entry path below, NOT at import time: `import svc` would
# otherwise create and hold netsentinel_app.log as a side effect of the import alone.
# This binary has the most to gain from the log itself -- the service runs UNATTENDED,
# so a log.warning out of NetworkLogger reached stderr as a bare undated message that
# nobody was present to read, and log.info was dropped outright. The version comes from
# modules/version.py because svc.py carries no version string of its own, and "which
# build wrote this?" is the first question asked of a service log.
from modules.app_logging import configure as _configure_app_log  # noqa: E402
from modules.https_trust import trust_public_roots  # noqa: E402
from modules.error_text import explain as _explain  # noqa: E402
from modules.version import APP_VERSION as _APP_VERSION  # noqa: E402


def _headless_error(what: str, exc: BaseException) -> str:
    """S10.1 — what failed, why, and what to do next, for a surface with no tooltip.

    RULE-A2's sinks are Qt widgets, so the census cannot see the Windows Event Log or a
    ``print`` to stderr; both were handed the exception's own text, which Windows localizes
    and which says nothing about what to do. The raw text and its traceback belong in
    ``netsentinel_app.log``, where a reader who wants them can find them.
    """
    explanation = _explain(exc)
    return f"{what}. {explanation.why} {explanation.next_step}"


# ── Service identity ──────────────────────────────────────────────────────────

_SVC_NAME        = "NetSentinelLogger"
_SVC_DISPLAY     = "NetSentinel Logger"
_SVC_DESCRIPTION = (
    "NetSentinel background connectivity monitor — pings targets on a "
    "configurable interval and writes timestamped CSV logs. "
    "Configure via %PROGRAMDATA%\\NetSentinel\\netsentinel-svc.ini."
)

# ── Paths ─────────────────────────────────────────────────────────────────────

_CONFIG_DIR  = Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / "NetSentinel"
_CONFIG_FILE = _CONFIG_DIR / "netsentinel-svc.ini"
_LOG_DIR     = _CONFIG_DIR / "logs"

# ── Config helpers ────────────────────────────────────────────────────────────

def _load_config() -> dict:
    """Read config file; return settings dict with sensible defaults."""
    cfg = configparser.ConfigParser()
    if _CONFIG_FILE.exists():
        cfg.read(_CONFIG_FILE, encoding="utf-8")

    sec = cfg["logger"] if "logger" in cfg else {}

    def _bool(key: str, default: bool) -> bool:
        return sec.get(key, str(default)).strip().lower() in ("true", "1", "yes")

    targets_raw = sec.get("targets", "")
    targets = [t.strip() for t in targets_raw.split(",") if t.strip()]

    return {
        "interval_s":        int(sec.get("interval_s", "60")),
        "targets":           targets,
        "probe_settings_path": sec.get("probe_settings_path", "").strip(),
        "slow_threshold_ms": float(sec.get("slow_threshold_ms", "150")),
        "enable_jitter":     _bool("enable_jitter", False),
        "enable_dns":        _bool("enable_dns", True),
        "enable_http":       _bool("enable_http", False),
        "enable_arp":        _bool("enable_arp", True),
    }


def _write_default_config() -> None:
    """Create a default config file if none exists."""
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not _CONFIG_FILE.exists():
        _CONFIG_FILE.write_text(
            "[logger]\n"
            "# Seconds between each ping cycle.\n"
            "interval_s = 60\n\n"
            "# Comma-separated list of hosts to ping each cycle.\n"
            "# Leave blank to use app-wide probe targets (service user profile).\n"
            "targets =\n\n"
            "# Optional explicit path to a trusted probe-settings.json readable by this service.\n"
            "probe_settings_path =\n\n"
            "# RTT above this value is flagged SLOW instead of OK.\n"
            "slow_threshold_ms = 150\n\n"
            "# Set to true to measure jitter (3x pings per host per cycle).\n"
            "enable_jitter = false\n\n"
            "# Set to true to measure DNS resolution latency each cycle.\n"
            "enable_dns = true\n\n"
            "# Set to true to run an HTTP connectivity check each cycle.\n"
            "enable_http = false\n\n"
            "# Set to true to snapshot ARP table and alert on changes.\n"
            "enable_arp = true\n",
            encoding="utf-8",
        )


# ── Logger runner ─────────────────────────────────────────────────────────────

class _ProbeSettingsPathError(Exception):
    """``probe_settings_path`` names a file that is missing or not valid probe settings.

    Show ``_probe_settings_path_problem()``, never this exception's text (RULE-A2): the
    cause it wraps goes to netsentinel_app.log with its traceback.
    """


def _probe_settings_path_problem() -> str:
    """What failed and what to do, built from the config rather than the exception."""
    return (
        f"probe_settings_path in {_CONFIG_FILE} points to {_load_config()['probe_settings_path']}, "
        "which is missing or is not valid probe settings. Fix that file or clear the setting, "
        "then start the logger again."
    )


def _run_logger(stop_event: threading.Event) -> Path:
    """
    Start NetworkLogger and block until *stop_event* is set.
    Returns the path of the CSV log file that was written.
    """
    from modules.network_logger import NetworkLogger
    from modules.probe_settings import read_probe_settings

    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    cfg = _load_config()
    probe_path = cfg["probe_settings_path"]
    try:
        probes = read_probe_settings(Path(probe_path)) if probe_path else None
    except (OSError, ValueError) as exc:
        # Fail loudly rather than fall back to the defaults: an admin sets this path to
        # avoid those hosts, and logging against them would record outages that are not there.
        raise _ProbeSettingsPathError(probe_path) from exc

    def file_of(day: datetime.date) -> Path:
        return _LOG_DIR / f"netlog_{day.strftime('%Y%m%d')}.csv"

    today = datetime.date.today()
    logger = NetworkLogger(
        interval_s=cfg["interval_s"],
        probes=probes,
        targets=cfg["targets"],
        log_path=file_of(today),
        rotation_hours=0,          # a new file each day, below
        slow_threshold_ms=cfg["slow_threshold_ms"],
        enable_jitter=cfg["enable_jitter"],
        enable_dns=cfg["enable_dns"],
        enable_http=cfg["enable_http"],
        enable_arp=cfg["enable_arp"],
    )
    logger.start()

    try:
        while not stop_event.wait(timeout=1):
            if not logger.is_running():
                raise RuntimeError("the thread that measures has ended")
            if datetime.date.today() != today:
                today = datetime.date.today()
                logger.go_on_in(file_of(today))
    finally:
        logger.stop()

    return logger.log_file


# ── Windows service class (only available when pywin32 is installed) ──────────

try:
    import win32event
    import win32service
    import win32serviceutil
    import servicemanager

    class _NetSentinelLoggerService(win32serviceutil.ServiceFramework):
        _svc_name_         = _SVC_NAME
        _svc_display_name_ = _SVC_DISPLAY
        _svc_description_  = _SVC_DESCRIPTION

        def __init__(self, args):
            win32serviceutil.ServiceFramework.__init__(self, args)
            self._win32_stop  = win32event.CreateEvent(None, 0, 0, None)
            self._thread_stop = threading.Event()

        def GetAcceptedControls(self):
            # Accept pre-shutdown notification so we can flush the CSV on OS shutdown.
            result = win32serviceutil.ServiceFramework.GetAcceptedControls(self)
            result |= win32service.SERVICE_ACCEPT_PRESHUTDOWN
            return result

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self._win32_stop)
            self._thread_stop.set()

        def SvcOtherEx(self, control, event_type, data):
            if control == win32service.SERVICE_CONTROL_PRESHUTDOWN:
                self.SvcStop()
            else:
                win32serviceutil.ServiceFramework.SvcOtherEx(self, control, event_type, data)

        def SvcDoRun(self):
            # The unattended path: nobody is watching stderr, so the timestamped
            # record is the only account of what this service did (D4).
            _configure_app_log(_APP_VERSION)
            servicemanager.LogMsg(
                servicemanager.EVENTLOG_INFORMATION_TYPE,
                servicemanager.PYS_SERVICE_STARTED,
                (self._svc_name_, ""),
            )
            _write_default_config()

            # Bridge the win32 stop event to a threading.Event so _run_logger
            # can use a simple Python event without importing win32event.
            def _watch_win32_stop():
                win32event.WaitForSingleObject(self._win32_stop, win32event.INFINITE)
                self._thread_stop.set()

            threading.Thread(target=_watch_win32_stop, daemon=True).start()

            try:
                _run_logger(stop_event=self._thread_stop)
            except _ProbeSettingsPathError:
                logging.getLogger("netsentinel.svc").error(
                    "%s did not start: unreadable probe_settings_path", _SVC_DISPLAY, exc_info=True)
                servicemanager.LogErrorMsg(
                    f"{_SVC_DISPLAY} is not logging. {_probe_settings_path_problem()}"
                    " The full error is in netsentinel_app.log."
                )
            except Exception as exc:
                logging.getLogger("netsentinel.svc").error(
                    "%s stopped on an error", _SVC_DISPLAY, exc_info=exc)
                servicemanager.LogErrorMsg(
                    _headless_error(f"{_SVC_DISPLAY} stopped and is no longer logging", exc)
                    + " The full error is in netsentinel_app.log."
                )
                raise       # Windows starts it again only when it knows that this was no orderly end
            finally:
                servicemanager.LogMsg(
                    servicemanager.EVENTLOG_INFORMATION_TYPE,
                    servicemanager.PYS_SERVICE_STOPPED,
                    (self._svc_name_, ""),
                )

    _WIN32_AVAILABLE = True

except ImportError:
    _WIN32_AVAILABLE          = False
    _NetSentinelLoggerService = None
    # Provide stubs so the module still imports cleanly on non-Windows.
    win32service      = None  # type: ignore[assignment]
    win32serviceutil  = None  # type: ignore[assignment]


# ── CLI: status & debug (no pywin32 required for debug) ──────────────────────

def _cmd_status() -> None:
    if not _WIN32_AVAILABLE:
        print("pywin32 is not installed — cannot query service status.", file=sys.stderr)
        sys.exit(1)

    _labels = {
        win32service.SERVICE_RUNNING:       "RUNNING",
        win32service.SERVICE_STOPPED:       "STOPPED",
        win32service.SERVICE_START_PENDING: "STARTING",
        win32service.SERVICE_STOP_PENDING:  "STOPPING",
        win32service.SERVICE_PAUSED:        "PAUSED",
    }
    try:
        code = win32serviceutil.QueryServiceStatus(_SVC_NAME)[1]
        print(f"{_SVC_DISPLAY}: {_labels.get(code, f'UNKNOWN ({code})')}")
    except Exception as exc:
        # S10.1 — the likeliest cause by far is "not installed yet", and the generic
        # explain() next step ("try again") cannot help with that. The service control
        # manager's own text is localized, so it goes to the log, not to the operator.
        logging.getLogger("netsentinel.svc").warning(
            "could not query %s", _SVC_NAME, exc_info=exc)
        print(f"Could not query {_SVC_DISPLAY}. It may not be installed, or this "
              f"prompt may not have permission to ask.\n"
              f"Install it with: netsentinel-svc install   (as Administrator)",
              file=sys.stderr)
        sys.exit(1)


# ── CLI: start, and what Windows does after a crash ───────────────────────────

_ACCESS_DENIED, _ALREADY_RUNNING, _DISABLED, _NOT_INSTALLED = 5, 1056, 1058, 1060
_START_TRIES = 3


def _stays_running() -> bool:
    """It says "running" before it has begun to work, so look again a little later."""
    def state() -> int:
        return win32serviceutil.QueryServiceStatus(_SVC_NAME)[1]

    for _ in range(80):
        if state() != win32service.SERVICE_START_PENDING:
            break
        time.sleep(0.5)
    if state() != win32service.SERVICE_RUNNING:
        return False
    time.sleep(3)
    return state() == win32service.SERVICE_RUNNING


def _cmd_start() -> int:
    """Start the service and look whether it runs. Windows gives a service 30 seconds, and a program that
    Setup has just written can need longer while a virus scanner reads it: up to three times."""
    log = logging.getLogger("netsentinel.svc")
    for attempt in range(1, _START_TRIES + 1):
        try:
            win32serviceutil.StartService(_SVC_NAME)
        except win32service.error as exc:
            advice = {
                _ACCESS_DENIED: "Run this as Administrator.",
                _DISABLED: "It is disabled in Windows' list of services.",
                _NOT_INSTALLED: "It is not installed: netsentinel-svc install   (as Administrator)",
            }.get(exc.winerror)
            if advice:
                log.warning("%s cannot be started", _SVC_NAME, exc_info=exc)
                print(f"{_SVC_DISPLAY} could not be started. {advice}", file=sys.stderr)
                return 1
            if exc.winerror != _ALREADY_RUNNING:
                log.warning("start %d of %d of %s: Windows says no", attempt, _START_TRIES, _SVC_NAME, exc_info=exc)
        if _stays_running():
            log.info("%s runs after start %d", _SVC_NAME, attempt)
            print(f"{_SVC_DISPLAY} runs." if attempt == 1 else f"{_SVC_DISPLAY} runs, after {attempt} starts.")
            return 0
        log.warning("%s does not run after start %d of %d", _SVC_NAME, attempt, _START_TRIES)
    print(f"{_SVC_DISPLAY} could not be started. The reason is in Windows' event log and in "
          "netsentinel_app.log.", file=sys.stderr)
    return 1


def _let_windows_restart_it() -> None:
    """After a crash, or an error that ended it: after one minute, one more, then every ten minutes."""
    sc = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "sc.exe"
    for words in (["failure", _SVC_NAME, "reset=", "86400", "actions=", "restart/60000/restart/60000/restart/600000"],
                  ["failureflag", _SVC_NAME, "1"]):
        try:
            answer = subprocess.run([str(sc), *words], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
        except OSError as exc:
            answer = exc.errno
        if answer:          # the service runs all the same
            logging.getLogger("netsentinel.svc").warning("sc %s: error %s", words[0], answer)


def _cmd_debug() -> None:
    """Run the logger in the foreground — not as a Windows service."""
    import signal

    _write_default_config()
    cfg = _load_config()

    print(f"{_SVC_DISPLAY} — debug mode (Ctrl+C to stop)")
    print(f"Config:   {_CONFIG_FILE}")
    print(f"Logs:     {_LOG_DIR}")
    print(f"Targets:  {', '.join(cfg['targets']) or '(from the probe settings)'}")
    print(f"Interval: {cfg['interval_s']}s")
    extras = [n for n, v in [("jitter", cfg["enable_jitter"]),
                              ("dns",    cfg["enable_dns"]),
                              ("http",   cfg["enable_http"]),
                              ("arp",    cfg["enable_arp"])] if v]
    if extras:
        print(f"Extras:   {', '.join(extras)}")
    print()

    stop_event = threading.Event()

    def _on_signal(sig, frame):
        print("\nStopping…")
        stop_event.set()

    signal.signal(signal.SIGINT,  _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    try:
        log_path = _run_logger(stop_event=stop_event)
    except _ProbeSettingsPathError:
        logging.getLogger("netsentinel.svc").error(
            "%s did not start: unreadable probe_settings_path", _SVC_DISPLAY, exc_info=True)
        print(_probe_settings_path_problem(), file=sys.stderr)
        sys.exit(1)
    print(f"Log saved: {log_path}")


# ── Entry point ───────────────────────────────────────────────────────────────

_NOT_STARTED_BY_WINDOWS = 1063     # ERROR_FAILED_SERVICE_CONTROLLER_CONNECT


def _run_as_service() -> bool:
    """Hand this process to Windows, which starts an installed service without arguments.

    False when a person started the program: then Windows wants nothing from it.
    """
    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(_NetSentinelLoggerService)
    try:
        servicemanager.StartServiceCtrlDispatcher()
    except win32service.error as exc:
        if exc.winerror != _NOT_STARTED_BY_WINDOWS:
            raise
        return False
    return True


def main() -> None:
    _configure_app_log(_APP_VERSION)
    trust_public_roots()

    installed = getattr(sys, "frozen", False)
    me = "NetSentinel-svc.exe" if installed else "python svc.py"
    _USAGE = (
        f"Usage: {me} [install|start|stop|remove|restart|status|debug]\n"
        f"       Run as Administrator for install / start / stop / remove.\n\n"
        f"       {me} debug   — run in foreground without installing\n"
        f"       {me} status  — show current service state\n"
    )

    if len(sys.argv) < 2:
        # From source, pywin32's own pythonservice.exe runs the service.
        if installed and _WIN32_AVAILABLE and _run_as_service():
            return
        print(_USAGE)
        sys.exit(1)

    cmd = sys.argv[1].lower()

    if cmd == "status":
        _cmd_status()
        return

    if cmd == "debug":
        _cmd_debug()
        return

    if not _WIN32_AVAILABLE:
        print("pywin32 is not installed.", file=sys.stderr)
        print("Install:  pip install pywin32", file=sys.stderr)
        print("Post-install (run as Administrator): python -m pywin32_postinstall -install",
              file=sys.stderr)
        sys.exit(1)

    if cmd == "start":
        sys.exit(_cmd_start())

    installs = "install" in (word.lower() for word in sys.argv[1:])
    if cmd == "install":
        sys.argv[1:1] = ["--startup", "auto"]     # pywin32's default waits until somebody starts it

    # install / stop / remove / restart — delegate to win32serviceutil.
    failed = win32serviceutil.HandleCommandLine(_NetSentinelLoggerService)
    if failed:
        sys.exit(1)
    if installs:
        _let_windows_restart_it()


if __name__ == "__main__":
    main()
