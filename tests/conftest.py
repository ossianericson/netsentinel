"""
Shared pytest fixtures for NetSentinel test suite.

Keeps a single QApplication instance alive for the entire session so that
Qt-based tests (overview_page, settings_and_onboarding, themes, etc.) do not
segfault when the app is garbage-collected between test modules.

Also processes pending Qt events after each test to flush deleteLater() queues
and prevent C++ object use-after-free segfaults caused by accumulated widgets.

AppData redirect (import-time, before any test runs):
  Production code calls get_app_data_dir() which resolves to
  %LOCALAPPDATA%/NetSentinel/ on Windows and ~/Library/... on macOS.
  Without redirection, test runs silently create files in the real user
  profile.  We point the profile variables (LOCALAPPDATA, APPDATA, USERPROFILE,
  HOMEDRIVE, HOMEPATH and HOME on Windows; HOME and XDG_CONFIG_HOME on POSIX)
  at a per-session tmp directory so all file writes are hermetic.
"""
import atexit
import gc
import logging
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
import pytest

# --- Hermetic AppData / home directory (runs at import time) ---

_TMP_APPDATA = Path(tempfile.mkdtemp(prefix="netsentinel-test-"))

# ASSIGN, never setdefault(): the OS always sets these (Windows the first five,
# POSIX HOME), so setdefault() was a no-op and get_app_data_dir() resolved to the
# developer's REAL %LOCALAPPDATA%\NetSentinel — a test snooze rewrote their
# notification_snoozes.json (2026-12-09). HOME is forced on Windows too: Git Bash
# exports it and _hermetic_home() below reads it first. Subprocess children never
# load this file; they inherit these values through env={**os.environ, ...}.
# Guarded by tests/test_file_isolation.py (RULE-T8).
if os.name == "nt":
    os.environ["LOCALAPPDATA"] = str(_TMP_APPDATA)
    os.environ["APPDATA"] = str(_TMP_APPDATA)
    os.environ["USERPROFILE"] = str(_TMP_APPDATA)
    os.environ["HOMEDRIVE"] = _TMP_APPDATA.drive
    os.environ["HOMEPATH"] = str(_TMP_APPDATA)[len(_TMP_APPDATA.drive):]
    os.environ["HOME"] = str(_TMP_APPDATA)
else:
    os.environ["HOME"] = str(_TMP_APPDATA)
    os.environ["XDG_CONFIG_HOME"] = str(_TMP_APPDATA)

# Patch Path.home() so any code that calls it directly gets the hermetic dir.
def _hermetic_home(_cls=Path) -> Path:
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE")
    return Path(home) if home else _TMP_APPDATA

Path.home = classmethod(_hermetic_home)  # type: ignore[method-assign]

# Patch Path.expanduser() so ~/... paths never raise RuntimeError on CI.
_ORIGINAL_EXPANDUSER = Path.expanduser

def _hermetic_expanduser(self: Path) -> Path:
    try:
        return _ORIGINAL_EXPANDUSER(self)
    except RuntimeError:
        parts = self.parts
        if not parts or not parts[0].startswith("~"):
            return self
        remainder = parts[1:]
        return _TMP_APPDATA.joinpath(*remainder) if remainder else _TMP_APPDATA

Path.expanduser = _hermetic_expanduser  # type: ignore[method-assign]

# --- Hermetic QSettings (runs at import time, before any test runs) ---
#   The LOCALAPPDATA/HOME redirect above only covers *file* writes. On Windows
#   QSettings defaults to NativeFormat, i.e. the REGISTRY
#   (HKCU\Software\NetSentinel\NetSentinel), which that redirect cannot reach.
#
#   Production code constructs QSettings("NetSentinel", "NetSentinel") directly,
#   and ui/styles.py::apply_theme() ends by calling set_active_theme_name(),
#   which persists "ui/theme". tests/test_charts_theme_switch.py and
#   tests/test_badge_medallion.py drive the REAL apply_theme("Arctic Clean"),
#   so a full suite run rewrote the developer's own saved theme (verified live:
#   Midnight Pro before a run, Arctic Clean after). Those tests restore the
#   previous value only if the file runs to completion — any mid-file failure
#   left the developer stuck on the wrong theme. The same hole let
#   test_lab_mode_page.py / test_protocol_viz_page.py write real QSettings flags.
#
#   Qt offers no setting that redirects this on Windows: QSettings(organization,
#   application) hard-selects NativeFormat and ignores setDefaultFormat(), and
#   setPath() has no effect for NativeFormat on Windows (both verified
#   experimentally, 2026-07-22). The same hole let the suite write fake What's
#   Wrong? history and thousands of hardware/health/* keys into the developer's
#   real settings (2026-12).
#
#   So tests/_hermetic_qsettings.py replaces PyQt6.QtCore.QSettings with a
#   subclass that rewrites the organisation/application constructor forms to
#   IniFormat under this session's temp dir. It must run here, at conftest
#   import, before any production module binds `from PyQt6.QtCore import
#   QSettings`. Subprocess children (tests/_*_child.py) call it themselves.
#   _preserve_real_theme below stays as a second line of defence.
#   Guarded by tests/test_qsettings_isolation.py (RULE-T8).

from tests._hermetic_qsettings import install as _install_hermetic_qsettings  # noqa: E402

try:
    _install_hermetic_qsettings(_TMP_APPDATA / "qsettings")
except ImportError:
    pass  # PyQt6 is not installed: there is no QSettings to redirect

# --- Hermetic keyring (runs at import time, before any test runs) ---
#   Production code keeps secrets in the OS keyring (RULE 22-A), which neither
#   redirect above reaches: a recorded suite run made 530 reads and 695 deletes
#   against the developer's real Windows Credential Manager (2026-12-10).
#   install() puts an in-memory backend in place for this process and exports
#   PYTHON_KEYRING_BACKEND, so subprocess children, which inherit os.environ,
#   resolve it too. Guarded by tests/test_keyring_isolation.py (RULE-T8).

try:
    from tests._hermetic_keyring import install as _install_hermetic_keyring  # noqa: E402
except ImportError:
    pass  # keyring is not installed: production code has no keyring to reach either
else:
    _install_hermetic_keyring()

# --- Remove the session dir at exit ---
#   mkdtemp() above never had a matching delete: 887 netsentinel-test-* dirs sat
#   in %TEMP% (2026-12-10), each with a matplotlib font cache and a 2.7 MB scapy
#   cache. Guarded by tests/test_file_isolation.py (RULE-T8).

_SESSION_DIR_PREFIX = "netsentinel-test-"


def _is_session_dir(path) -> bool:
    """True only for a `netsentinel-test-*` dir directly under the temp dir."""
    p = Path(path).resolve()
    return (p.name.startswith(_SESSION_DIR_PREFIX)
            and p.parent == Path(tempfile.gettempdir()).resolve()
            and p.is_dir())


def _live_child_processes():
    """This process's live descendants, or None when they cannot be listed."""
    try:
        import psutil
        return [c for c in psutil.Process().children(recursive=True)
                if c.is_running() and c.status() != psutil.STATUS_ZOMBIE]
    except Exception:
        return None  # cannot tell: the caller keeps the dir


def _close_file_handlers_inside(root: Path) -> None:
    """Close and detach logging FileHandlers writing inside `root`.

    atexit runs callbacks last-registered-first and logging registered its own
    shutdown before this file loaded, so these are still open here, and Windows
    cannot delete an open file. Detaching stops a later record from reopening it.
    """
    loggers = [logging.getLogger()] + [
        lg for lg in list(logging.Logger.manager.loggerDict.values())
        if isinstance(lg, logging.Logger)]
    for lg in loggers:
        for h in list(lg.handlers):
            if (isinstance(h, logging.FileHandler)
                    and Path(h.baseFilename).resolve().is_relative_to(root)):
                lg.removeHandler(h)
                h.close()


def _close_crash_log_fd() -> None:
    """Close the crash-log fd `modules.crash_net` armed faulthandler on, if it is loaded.

    `import cli` / `import svc` call `crash_net.install()`, which opens the log in
    get_app_data_dir() with os.open() and never closes it. pytest_unconfigure has
    already run faulthandler.disable() by the time atexit runs, so nothing uses it.
    """
    crash_net = sys.modules.get("modules.crash_net")
    fd = getattr(crash_net, "_crash_log_fd", None)
    if fd is None:
        return
    crash_net._crash_log_fd = None
    try:
        os.close(fd)
    except OSError:
        pass  # already closed: nothing holds the file open


def _remove_session_dir(path, *, live_children=_live_child_processes) -> None:
    """Delete this session's temp dir at exit. Never raises.

    Skips while a child process is alive (it inherited the profile variables and
    may still write there). A file still locked, such as a WAL database a test
    left open, stays behind silently: rmtree ignores the error.
    """
    try:
        if not _is_session_dir(path):
            return
        if live_children() != []:
            return
        root = Path(path).resolve()
        _close_file_handlers_inside(root)
        _close_crash_log_fd()
        gc.collect()  # unreferenced SQLite connections close their files
        shutil.rmtree(root, ignore_errors=True)
    except Exception:
        pass  # at interpreter exit there is no one to report to; a leftover dir is harmless


atexit.register(_remove_session_dir, _TMP_APPDATA)


@pytest.fixture(scope="session", autouse=True)
def _preserve_real_theme():
    """Restore the developer's real `ui/theme` after the suite finishes.

    `ui/styles.py::apply_theme()` calls `set_active_theme_name()`, which writes
    "ui/theme" to the real QSettings store (the Windows registry — see the
    import-time note above for why it cannot be sandboxed).
    `tests/test_charts_theme_switch.py` and `tests/test_badge_medallion.py`
    drive the REAL `apply_theme("Arctic Clean")`, so before this fixture a full
    suite run left the developer on Arctic Clean (verified live: Midnight Pro
    before a run, Arctic Clean after).

    Those tests do restore the prior value themselves, but only when the file
    runs to completion — a mid-file failure skipped it. This session finalizer
    runs even when tests fail, so the value survives a red suite.
    """
    try:
        from PyQt6.QtCore import QSettings
    except ImportError:
        yield
        return

    original = QSettings("NetSentinel", "NetSentinel").value("ui/theme")
    try:
        yield
    finally:
        qs = QSettings("NetSentinel", "NetSentinel")
        if original is None:
            qs.remove("ui/theme")      # key did not exist before the run
        else:
            qs.setValue("ui/theme", original)
        qs.sync()


@pytest.fixture(scope="session", autouse=True)
def _preserve_real_window_settings():
    """Restore the developer's real NetSentinel.ini after the suite finishes.

    Unlike the registry-backed theme setting above, ui.app_settings.settings_path()
    resolves to a real FILE at the repo root (not frozen -> exe_dir = repo root),
    so it CAN be sandboxed by snapshotting its bytes -- no registry redirect
    limitation applies here.

    Why this matters: tests/_lazy_pages_child.py, tests/_startup_minimised_child.py
    and tests/_theme_switch_deferred_child.py each run subprocess children that
    construct a real, never-shown, offscreen Dashboard and call dash.close(),
    whose closeEvent() unconditionally calls save_settings() -- on the real
    on-disk NetSentinel.ini if not redirected. That silently overwrote the
    developer's actual saved window geometry with the degenerate rect a
    never-shown widget reports (small, often off-screen-ish coordinates) on
    every test-suite run -- confirmed live via an MD5 hash of the file before
    and after. Those three files now redirect ui.app_settings.settings_path to
    an isolated temp file themselves; this fixture is the session-level
    backstop for any test (present or future) that does not.
    """
    from ui.app_settings import settings_path

    path = settings_path()
    original = path.read_bytes() if path.exists() else None
    try:
        yield
    finally:
        if original is None:
            path.unlink(missing_ok=True)   # file did not exist before the run
        else:
            path.write_bytes(original)


@pytest.fixture(scope="session", autouse=True)
def qt_app():
    """Session-scoped QApplication — created once, lives until all tests finish."""
    try:
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        yield None
        return

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv + ["-platform", "offscreen"])
    yield app
    # Do NOT call app.quit() or del app here — let Python GC handle it after
    # pytest has finished so no test module is left with a dangling reference.


@pytest.fixture(scope="session", autouse=True)
def _crash_logger(tmp_path_factory):
    """Write each test name to a file before it runs.

    After a process-level crash (STATUS_STACK_BUFFER_OVERRUN) the last line
    in crash_last_test.txt is the test that triggered the crash.
    """
    log_path = Path(tempfile.gettempdir()) / "ns_test_crash_log.txt"
    log_path.write_text("", encoding="utf-8")
    return log_path


@pytest.fixture(autouse=True)
def _log_test_name(request, _crash_logger):
    """Append the current test node-id to the crash log before it runs."""
    with open(_crash_logger, "a", encoding="utf-8") as f:
        f.write(request.node.nodeid + "\n")
    yield


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch):
    """Give each test its own QSettings namespace so registry state cannot
    leak between tests.  Without this, a test that writes to QSettings can
    change the behaviour of a completely unrelated test that reads the same key.
    """
    try:
        from PyQt6.QtCore import QCoreApplication
    except ImportError:
        yield
        return

    key = str(uuid.uuid4())[:8]
    original_org = QCoreApplication.organizationName()
    original_app = QCoreApplication.applicationName()
    QCoreApplication.setOrganizationName(f"NetSentinel-test-{key}")
    QCoreApplication.setApplicationName("test")
    yield
    QCoreApplication.setOrganizationName(original_org)
    QCoreApplication.setApplicationName(original_app)


@pytest.fixture
def store_setting():
    """store_setting(key, value): a setting of the app, for one test."""
    from PyQt6.QtCore import QSettings
    qs, keys = QSettings("NetSentinel", "NetSentinel"), []

    def store(key, value):
        keys.append(key)
        qs.setValue(key, value)

    yield store
    for key in keys:
        qs.remove(key)


@pytest.fixture(autouse=True)
def _flush_qt_events(qt_app):
    """
    After every test: close any orphaned top-level widgets created during the
    test (timers keep them alive otherwise), then drain the deleteLater queue.
    Without this, OverviewPage / other QWidget-heavy tests accumulate Qt
    objects across tests and trigger a C-level segfault.
    """
    yield
    if qt_app is None:
        return
    for w in list(qt_app.topLevelWidgets()):
        try:
            w.close()
            w.deleteLater()
        except Exception:
            pass  # non-fatal
    # processEvents() alone does NOT process DeferredDelete events in Qt6; we
    # must call sendPostedEvents(DeferredDelete) explicitly to drain the queue.
    try:
        from PyQt6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    except Exception:
        pass  # non-fatal — best-effort cleanup
    for _ in range(3):
        qt_app.processEvents()


@pytest.fixture(autouse=True)
def _no_stand_in_waits_for_a_theme():
    """A MagicMock in place of the window registers its "labels" for the next change of theme.
    They stay until Python collects its garbage, whenever that is, and a theme test that came
    first got a MagicMock for a style sheet: red in one run, green in the next."""
    yield
    styles = sys.modules.get("ui.styles")
    if styles is not None:
        for w in list(styles._THEMED_REGISTRY):
            if not hasattr(type(w), "setStyleSheet"):
                styles._THEMED_REGISTRY.pop(w, None)


@pytest.fixture
def closed_kernel(monkeypatch):
    """A sandbox that does not let the app ask the kernel: the commands have to do."""
    from nethelper import netlink

    def refuse(*_a, **_k):
        raise PermissionError(1, "Operation not permitted")
    for question in ("links", "addresses", "default_route", "neighbours", "neighbours6", "gateways6"):
        monkeypatch.setattr(netlink, question, refuse)


@pytest.fixture
def windows_words(monkeypatch):
    """Pages speak of Npcap and "Run as administrator", whatever system the tests run on. Linux has words of
    its own for that (ui/npcap_banner.py, tested in test_npcap_banner.py)."""
    from types import SimpleNamespace

    from ui import npcap_banner
    monkeypatch.setattr(npcap_banner, "platform", SimpleNamespace(system=lambda: "Windows"))


@pytest.fixture
def fake_windows(monkeypatch):
    """Make a POSIX host take the Windows branch of a platform-switched module.

    Many ``modules/`` functions branch on ``platform.system()`` and, inside the Windows
    branch, reference Windows-only ``subprocess`` constants. Those constants **do not
    exist** on Linux or macOS, so a test that fakes ``platform.system() == "Windows"``
    without supplying them makes the branch raise ``AttributeError: module 'subprocess'
    has no attribute 'CREATE_NO_WINDOW'`` — a failure in the *test's* fiction, not in the
    shipped code, which never reaches that line on a real POSIX box.

    This broke the v2.2.8 release CI: ``test_locale_independent_parsing.py`` passed on the
    Windows runner and failed on both POSIX runners, so no macOS or Linux artifact was
    produced. Worth having as a shared fixture rather than a per-test stub, because the
    locale-parsing tests are precisely the ones that must fake Windows to be meaningful,
    and there are ~15 modules carrying the same constant.
    """
    import platform as _platform
    import subprocess as _subprocess

    monkeypatch.setattr(_platform, "system", lambda: "Windows")

    for _name, _value in (
        ("CREATE_NO_WINDOW", 0x08000000),
        ("STARTF_USESHOWWINDOW", 0x00000001),
        ("SW_HIDE", 0),
        ("DETACHED_PROCESS", 0x00000008),
        ("CREATE_NEW_PROCESS_GROUP", 0x00000200),
    ):
        if not hasattr(_subprocess, _name):
            monkeypatch.setattr(_subprocess, _name, _value, raising=False)

    if not hasattr(_subprocess, "STARTUPINFO"):
        class _StartupInfo:
            dwFlags = 0
            wShowWindow = 0

        monkeypatch.setattr(_subprocess, "STARTUPINFO", _StartupInfo, raising=False)
