"""
app_settings.py — Window geometry and QSettings persistence helpers.

Extracted from ui/dashboard.py (Sprint 6, S13-4).
These are pure persistence functions: they take a Dashboard window reference
and read/write QSettings / window geometry.  No UI construction logic.
"""
from __future__ import annotations

from pathlib import Path

from modules import app_paths


def settings_path() -> Path:
    """
    Return the path to NetSentinel.ini.

    Priority:
      1. Same directory as the running executable / script (portable use —
         settings travel with the exe on a USB stick or shared folder).
      2. Fallback: ~/.config/NetSentinel/NetSentinel.ini (if the exe dir
         is not writable, or the app is installed in Program Files).
    """
    candidate = app_paths.beside_the_program("NetSentinel.ini")
    if candidate is not None:
        try:
            candidate.touch(exist_ok=True)
            return candidate
        except OSError:
            pass  # non-fatal
    folder = Path.home() / ".config" / "NetSentinel" if app_paths.snap() is None else app_paths.get_app_data_dir()
    fallback = folder / "NetSentinel.ini"
    fallback.parent.mkdir(parents=True, exist_ok=True)
    return fallback


def places_in_file_windows() -> None:
    """Once, before the first of them. In a snap their "Home" is a folder of the snap, which nobody looks into and
    which goes away with that version of it."""
    if app_paths.snap() is None:
        return
    from PyQt6.QtCore import QSettings, QUrl
    places = QSettings(QSettings.Scope.UserScope, "QtProject")
    if not places.contains("FileDialog/shortcuts"):
        places.setValue("FileDialog/shortcuts", ["file:", QUrl.fromLocalFile(str(app_paths.user_home())).toString()])
        places.setValue("FileDialog/sidebarWidth", 140)         # without a width Qt does not read the places


#: The size of the window on the very first start, where the screen has room for it.
_FIRST_SIZE = (1440, 900)


def center_on_screen(window, w: int, h: int) -> None:
    """Center a w×h window on the primary screen; a smaller screen gets a smaller window.

    A 1080p laptop at 125 % scaling has room for 1536×816: centering the full 1440×900 there put
    the title bar, with Scan and Close in it, above the top of the screen on the first start.
    """
    from PyQt6.QtGui import QGuiApplication
    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        ag = screen.availableGeometry()
        w, h = min(w, ag.width()), min(h, ag.height())
        x = ag.x() + (ag.width()  - w) // 2
        y = ag.y() + (ag.height() - h) // 2
        window.setGeometry(x, y, w, h)
    else:
        window.resize(w, h)


def _clamp_rect_to_screen(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    """Clamp a saved window rect onto a currently-connected screen's available area.

    A rect saved under one monitor arrangement (e.g. docked to external
    displays) can reference coordinates no longer on any connected screen
    once the arrangement changes (undocked, RDP, resolution change) — nothing
    downstream validates it before feeding it into setGeometry() or the
    native SetWindowPlacement call, so the window restores partly or wholly
    off-screen. Same clamp shape as ui/widgets/page_header.py::show_at().
    """
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QApplication
    screen = QApplication.screenAt(QPoint(x, y)) or QApplication.primaryScreen()
    if screen is None:
        return x, y, w, h
    avail = screen.availableGeometry()
    w = min(w, avail.width())
    h = min(h, avail.height())
    x = max(avail.left(), min(x, avail.right() - w))
    y = max(avail.top(), min(y, avail.bottom() - h))
    return x, y, w, h


def apply_exact_geometry(window, s) -> bool:
    """Re-apply the exact saved rect, undoing Qt's title-bar clamp. Returns True if applied.

    QWidget::restoreGeometry() forces the restored top down to
    ``availableGeometry.top() + PM_TitleBarHeight`` (32px on Windows) so that a
    native title bar can never land off-screen — then clamps the height to keep the
    window inside the work area. Our window has no native title bar: the client IS
    the top edge. So a window left flush with the top of the screen comes back 32px
    lower and 31px shorter, and because that pushed-down rect is what save_settings()
    writes on exit, it sticks on every subsequent launch.

    Latent on the old frameless window, which could never be snapped flush to y=0.
    Immediately visible once native chrome made Aero Snap work.

    Regression test: tests/test_window_chrome.py::
    test_restore_geometry_does_not_push_the_window_down_by_a_title_bar
    """
    vals = [s.value(f"window/geo_{k}") for k in ("x", "y", "w", "h")]
    if any(v is None for v in vals):
        return False
    try:
        x, y, w, h = (int(v) for v in vals)
    except (ValueError, TypeError):
        return False  # corrupt entry — keep whatever restoreGeometry() produced
    if w <= 0 or h <= 0:
        return False
    x, y, w, h = _clamp_rect_to_screen(x, y, w, h)
    window.setGeometry(x, y, w, h)
    return True


def reapply_geometry_after_chrome(window) -> bool:
    """Put the window back on its saved rect once the native chrome is installed.

    Ordering problem this solves: the chrome can only be installed once the HWND
    exists, i.e. in showEvent — by which time _restore_settings() has already placed
    the window. It placed it against a frame that included a real caption, and
    WM_NCCALCSIZE has just deleted that caption, so the window is now a caption-height
    out. (Installing the chrome earlier is NOT the answer: forcing the HWND to exist
    during construction makes Qt re-push its stale creation-time geometry over the
    restored one, and the window collapses to its minimum size.)

    The very first start has no saved rect; its default place needs the same correction.
    Skips a maximized window — Windows owns that rect, not us.
    """
    from PyQt6.QtCore import QSettings
    if window.isMaximized():
        return False
    s = QSettings(str(window._settings_path()), QSettings.Format.IniFormat)
    if not s.value("window/geometry", ""):
        center_on_screen(window, *_FIRST_SIZE)
        return True
    return apply_exact_geometry(window, s)


def save_settings(window) -> None:
    """Persist window geometry, nav state, and scan inputs to NetSentinel.ini."""
    from PyQt6.QtCore import QSettings
    s = QSettings(str(window._settings_path()), QSettings.Format.IniFormat)
    # Window geometry (save maximized state separately — restoreGeometry alone
    # is unreliable for frameless windows before show() is called)
    s.setValue("window/geometry", window.saveGeometry().toBase64().data().decode())
    s.setValue("window/maximized", str(window.isMaximized()))
    # The exact rect, kept alongside Qt's blob because restoreGeometry() rewrites it
    # (see apply_exact_geometry). Only meaningful when not maximized — geometry() is
    # the maximized rect in that state, and the pre-maximize size is saved below.
    if not window.isMaximized():
        r = window.geometry()
        s.setValue("window/geo_x", r.x())
        s.setValue("window/geo_y", r.y())
        s.setValue("window/geo_w", r.width())
        s.setValue("window/geo_h", r.height())
    # Persist the pre-maximize size so the next startup restores correctly.
    if window.isMaximized() and window._pre_maximize_geo is not None:
        r = window._pre_maximize_geo
        s.setValue("window/normal_x", r.x())
        s.setValue("window/normal_y", r.y())
        s.setValue("window/normal_width", r.width())
        s.setValue("window/normal_height", r.height())
    if hasattr(window, "_ps_host"):
        s.setValue("scan/last_port_scan_host", window._ps_host.text())
    if hasattr(window, "_ps_mode"):
        s.setValue("scan/port_scan_mode", window._ps_mode.currentText())
    if hasattr(window, "_syn_host"):
        s.setValue("scan/last_syn_host", window._syn_host.text())
    if hasattr(window, "_syn_ports_combo"):
        s.setValue("scan/syn_port_range", window._syn_ports_combo.currentText())
    if hasattr(window, "_syn_rate"):
        s.setValue("scan/syn_rate_pps", window._syn_rate.value())
    if hasattr(window, "_udp_host"):
        s.setValue("scan/last_udp_host", window._udp_host.text())
    s.sync()
    # Refresh cache so changeEvent() picks up any settings change without a restart
    window._minimize_to_tray = QSettings("NetSentinel", "NetSentinel").value(
        "tray/minimize_window_to_tray", False, type=bool)


def fix_maximized_restore_rect(window, nx, ny, nw, nh) -> None:
    """
    Patch the window's WINDOWPLACEMENT restore rect (rcNormal) to
    (nx, ny, nw, nh) via a native Win32 call.

    Must be called AFTER window.showMaximized(), never before. Two constraints
    pull in opposite directions here and both must hold:

    1. Do not call this (or anything that touches window.winId()) before
       showMaximized() — forcing the native HWND to exist ahead of Qt's own
       show() call makes Qt re-push its stale creation-time geometry once it
       finally does show the window, and the window collapses to its minimum
       size (same mechanism reapply_geometry_after_chrome() warns about two
       functions up). That collapse desyncs any coordinate-based automation
       (pywinauto/UIA) from the window's real bounds — every subsequent click/
       keystroke silently lands on nothing, which is what caused a chaos/
       monkey run to get permanently stuck on whatever page was showing when
       this fired, never advancing again, with no exception anywhere.
    2. Do not defer this past the reveal either — the previous approach (a
       QTimer.singleShot(0, ...) in app.py, fired right after _splash.close())
       put the native SetWindowPlacement call one event-loop tick after the
       deliberately-unpainted maximized backbuffer was revealed. Under normal
       load that gap was invisible, but under chaos/monkey-test CPU
       contention the native call could force a frame/NC recalculation
       before Qt's first paint landed, exposing the unpainted backbuffer as a
       solid white/black flash — reproducible only on a 2nd+ launch
       (window/maximized only saves True after a prior maximized close) and
       likewise invisible to crash/exception logs (a pure compositor-timing
       race, no exception raised either way).

    Calling this right after showMaximized() satisfies both: the HWND already
    exists as a normal side effect of Qt's own show() call (the same one
    native chrome installation already safely uses via showEvent()), and it
    still runs long before _splash.close()'s later reveal.
    """
    import sys
    if sys.platform != "win32":
        return
    try:
        nx_i, ny_i, nw_i, nh_i = int(nx), int(ny), int(nw), int(nh)
    except (TypeError, ValueError):
        return
    try:
        import ctypes
        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        class _RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        class _WINDOWPLACEMENT(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint),
                        ("showCmd", ctypes.c_uint), ("ptMin", _POINT),
                        ("ptMax", _POINT), ("rcNormal", _RECT)]
        wp = _WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
        hwnd = int(window.winId())
        ctypes.windll.user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
        wp.rcNormal.left = nx_i
        wp.rcNormal.top = ny_i
        wp.rcNormal.right = nx_i + nw_i
        wp.rcNormal.bottom = ny_i + nh_i
        ctypes.windll.user32.SetWindowPlacement(hwnd, ctypes.byref(wp))
    except Exception:
        pass  # geometry fixup is best-effort; the window is already shown and usable


#: Port Scan (TCP) range texts saved by v2.8.0 and earlier, before the labels
#: stated real port counts (trust week, session 6) -> their row in the combo.
_LEGACY_SYN_RANGES = {"Top 1000 ports": 0, "Common 26 ports": 1}


def restore_syn_port_range(combo, saved: str) -> None:
    """Select the saved port range, including texts saved under the old labels."""
    idx = combo.findText(saved)
    if idx < 0:
        idx = _LEGACY_SYN_RANGES.get(saved, -1)
    if idx >= 0:
        combo.setCurrentIndex(idx)


def restore_settings(window) -> None:
    """Restore window geometry, nav state, and scan inputs from NetSentinel.ini."""
    from PyQt6.QtCore import QSettings, QByteArray
    s = QSettings(str(window._settings_path()), QSettings.Format.IniFormat)
    # Window geometry
    geom_b64 = s.value("window/geometry", "")
    was_maximized = s.value("window/maximized", "False") == "True"

    # Fresh-install / no-saved-geometry fallback: centered on the primary screen.
    center_on_screen(window, *_FIRST_SIZE)
    if was_maximized:
        nx = s.value("window/normal_x")
        ny = s.value("window/normal_y")
        nw = s.value("window/normal_width", "1440")
        nh = s.value("window/normal_height", "900")
        try:
            nw_i, nh_i = int(nw), int(nh)
        except (ValueError, TypeError):
            nw_i, nh_i = 1440, 900
        if nx is not None and ny is not None:
            # A rect saved under a different monitor arrangement (undocked,
            # RDP, resolution change) can reference coordinates no longer on
            # any connected screen — clamp before it reaches window.resize()
            # or the native restore-rect fixup below.
            try:
                nx, ny, nw_i, nh_i = _clamp_rect_to_screen(int(nx), int(ny), nw_i, nh_i)
            except (ValueError, TypeError):
                pass  # leave nx/ny as-is; the placement-rect fixup below swallows bad input too
        window.resize(nw_i, nh_i)
        # Always record the intent, even on the tray-only path — RULE-STARTUP1's
        # 3-way invariant. AppHeaderMixin.show_main_window() replays it (both
        # showMaximized() and the restore-rect fixup, in the same order) the
        # first time the window is actually revealed.
        window._pending_show_maximized = True
        if nx is not None and ny is not None:
            window._pending_maximize_restore_rect = (nx, ny, nw_i, nh_i)
        # Tray-only launch: leave the window unshown entirely. Do not call
        # window.winId() here either (via showMaximized() or the restore-rect
        # fixup) — forcing the HWND to exist this early, before the window is
        # ever actually shown, collapses it to minimum size once it finally is
        # (RULE-WIN12 failure mode 1). No splash was shown in this mode
        # (app.py's `if not _start_minimised: _splash.show()`), so there is no
        # atomic-transition concern being traded away by deferring.
        # Skip ONLY the show — never return here: the nav build and the rest of
        # this function are needed in every mode (RULE-STARTUP1).
        if not getattr(window, "_start_minimised", False):
            # Show maximized HERE during construction, with no prior setGeometry().
            # The HWND is created with Qt's default position — there is no
            # "animate-from-normal" rect for the maximize transition, so Windows
            # cannot animate from the saved off-screen-left position through the
            # splash. The backbuffer stays unpainted until _splash.close() fires in
            # app.py, giving an atomic transition (same DWM frame) from splash to
            # app. This is the same pattern that worked in v1.9.17.
            window.showMaximized()
            window._pending_show_maximized = False
            # Fix the restore-to rect AFTER showMaximized(), never before — see
            # fix_maximized_restore_rect() for why calling window.winId() (forced
            # by GetWindowPlacement/SetWindowPlacement) ahead of showMaximized()
            # collapses the window to its minimum size.
            if nx is not None and ny is not None:
                fix_maximized_restore_rect(window, nx, ny, nw_i, nh_i)
    elif geom_b64:
        try:
            window.restoreGeometry(QByteArray.fromBase64(geom_b64.encode()))
        except Exception:
            pass  # non-fatal
        # restoreGeometry() shoves the window a title-bar's height down the screen
        # and clips its height to match (it protects a native title bar we do not
        # have). Put it back exactly where the user left it.
        apply_exact_geometry(window, s)
    if hasattr(window, "_ps_host"):
        host = s.value("scan/last_port_scan_host", "")
        if host:
            window._ps_host.setText(host)
    if hasattr(window, "_ps_mode"):
        mode = s.value("scan/port_scan_mode", "")
        if mode:
            idx = window._ps_mode.findText(mode)
            if idx >= 0:
                window._ps_mode.setCurrentIndex(idx)
    if hasattr(window, "_syn_host"):
        syn_host = s.value("scan/last_syn_host", "")
        if syn_host:
            window._syn_host.setText(syn_host)
    if hasattr(window, "_syn_ports_combo"):
        syn_range = s.value("scan/syn_port_range", "")
        if syn_range:
            restore_syn_port_range(window._syn_ports_combo, syn_range)
    if hasattr(window, "_syn_rate"):
        rate = s.value("scan/syn_rate_pps", 500, type=int)
        window._syn_rate.setValue(rate)
    if hasattr(window, "_udp_host"):
        udp_host = s.value("scan/last_udp_host", "")
        if udp_host:
            window._udp_host.setText(udp_host)
    window._rebuild_nav_for_mode()

    # On first launch, default the logger to auto-start so monitoring begins immediately.
    _qs_app = QSettings("NetSentinel", "NetSentinel")
    if _qs_app.value("logger/auto_start") is None:
        _qs_app.setValue("logger/auto_start", True)
        if hasattr(window, "_log_chk_autostart"):
            window._log_chk_autostart.setChecked(True)

    # Auto-start stability logger if the user opted in (or on first launch)
    if _qs_app.value("logger/auto_start", True, type=bool):
        from PyQt6.QtCore import QTimer as _QTimer
        _t_lg = _QTimer(window)
        _t_lg.setSingleShot(True)
        _t_lg.timeout.connect(window._start_logger_if_needed)
        _t_lg.start(1500)

    # Auto-resume monitors that were running when the app was last closed
    from PyQt6.QtCore import QTimer as _QT_MR
    _t_mr = _QT_MR(window)
    _t_mr.setSingleShot(True)
    _t_mr.timeout.connect(window._restore_running_monitors)
    _t_mr.start(3000)

    # Retention helpers — run after the event loop is warm
    from PyQt6.QtCore import QTimer as _QT2
    _t2a = _QT2(window)
    _t2a.setSingleShot(True)
    _t2a.timeout.connect(window._compute_last_visit_summary)
    _t2a.start(2000)

    # Cache minimize-to-tray setting once so changeEvent() has no QSettings I/O
    window._minimize_to_tray = QSettings("NetSentinel", "NetSentinel").value(
        "tray/minimize_window_to_tray", False, type=bool)


# ── Internet plan speed (product-surface audit, step 3c) ──────────────────────

_PLAN_SPEED_KEY = "traffic/plan_speed_mbps"


def get_plan_speed_mbps() -> float:
    """The download speed the user's plan promises (Settings → Internet plan), or 0.0.

    Network Grade, Speed Test and the ISP report compare a Speed Test against it.
    An unreadable value is "no plan", never a guessed one."""
    from PyQt6.QtCore import QSettings
    try:
        value = float(QSettings("NetSentinel", "NetSentinel").value(_PLAN_SPEED_KEY, 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return value if value > 0 else 0.0


def set_plan_speed_mbps(mbps: float) -> None:
    from PyQt6.QtCore import QSettings
    QSettings("NetSentinel", "NetSentinel").setValue(_PLAN_SPEED_KEY, float(mbps))
