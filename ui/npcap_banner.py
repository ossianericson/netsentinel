"""
NpcapMissingBanner — thin warning bar on pages that listen to the network, shown while this PC does not
let them, and the words for it on the rest of the page.

Windows needs a driver (Npcap) and administrator rights, macOS libpcap and root. Linux needs a right that
root has, or the helper (modules/capture.py says which of them is missing).

Conforms to the NetSentinel design system:
  • Height: 28px fixed (Rule 7 — admin warning is thin, never a card)
  • Background: ADMIN_WARN_BG, bottom border ADMIN_WARN_BORDER
  • ⚠ icon + message text + one button: a download link, or on Linux the next step

Usage::

    from ui.npcap_banner import NpcapMissingBanner
    banner = NpcapMissingBanner(parent=page)
    lay.addWidget(banner)            # always add it
    # It hides itself when nothing is missing, and on Linux as soon as nothing is any more.
"""

from __future__ import annotations

import getpass
import platform
from typing import NamedTuple, Optional, TypeVar

from PyQt6.QtCore    import QObject, QUrl, Qt, pyqtSignal
from PyQt6.QtGui     import QDesktopServices
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from modules import capture, net_helper
from modules.app_paths import snap
from modules.utils   import is_npcap_available, is_store_app
from ui import styles as _s

_Any = TypeVar("_Any")
_NPCAP_URL = "https://npcap.com/#download"

# Platform-specific install hint shown in the message
_INSTALL_HINT: dict[str, str] = {
    "Windows": "Npcap is required for packet capture.",
    "Darwin":  "libpcap is required.  Install via: brew install libpcap",
}
# Store variant: makes clear the user must install outside the Store sandbox
_INSTALL_HINT_STORE = (
    "Npcap must be installed manually — "
    "Windows Store apps cannot install system drivers."
)
_DOWNLOAD_LABEL: dict[str, str] = {
    "Windows": "Download Npcap →",
    "Darwin":  "View download →",
}


# ── Linux ─────────────────────────────────────────────────────────────────────

class _Need(NamedTuple):
    why: str              # for a status line of 140 characters with the name of the check, as next_step
    next_step: str
    bar: str              # the line on the bar
    button: str = ""
    command: str = ""     # what the button copies


_ALLOW = "Allow listening"
_COPY = "Copy command"
_CONNECT = "sudo snap connect netsentinel:network-control"


def _on_linux() -> Optional[_Need]:
    """What is missing on Linux, None when nothing is."""
    missing = capture.missing()
    if not missing:
        return None
    if missing == net_helper.ASK_PASSWORD:
        return _Need("Linux asks for an administrator's password first.", f"Click “{_ALLOW}” at the top.",
                     "Some checks listen to the network itself. Linux asks for an administrator's password first.", _ALLOW)
    if missing == net_helper.CONNECT_SNAP:
        return _Need("It needs your permission once.", "Copy the command at the top of this page into a terminal.",
                     f"To listen to the network, NetSentinel needs your permission once: {_CONNECT}", _COPY, _CONNECT)
    if missing == net_helper.JOIN_GROUP:
        command = f"sudo usermod -aG netsentinel {getpass.getuser()}"
        if snap() is not None:           # which may not make a group. The .deb has made it
            command = f"sudo groupadd -f netsentinel && {command}"
        return _Need("Your account may not listen to the network.", "The command at the top of this page changes that.",
                     f"An administrator can allow it: {command}  Then log in again.", _COPY, command)
    if missing == net_helper.OUTDATED:
        return _Need("NetSentinel was updated while it was open.", "Use ⚙ › Quit, then start it again.",
                     "NetSentinel was updated while it was open. Use ⚙ › Quit, then start it again.")
    if missing == net_helper.STARTING:
        return _Need("The part that listens to the network is still starting.", "Try again in a moment.",
                     "The part of NetSentinel that listens to the network is still starting.")
    if missing == net_helper.MISSING:
        return _Need("The part that listens to the network does not answer.", "Restart the PC.",
                     "The part of NetSentinel that listens to the network does not answer. Restart the PC.")
    return _Need("Only an administrator may listen to the network.", "Start NetSentinel with root rights.",
                 "Only an administrator may listen to the network. Start NetSentinel with root rights for that.")


def _linux_words() -> tuple[str, str]:
    """(why, what to do) for a check that could not listen."""
    need = _on_linux()
    if need is None:
        return "The network adapter did not let it listen.", "Check that this PC is connected, then try again."
    return need.why, need.next_step


def words_here(spec) -> tuple[str, str]:
    """(why, what to do) of an entry in ui/worker_error_catalogue.py, in the words of this system."""
    if platform.system() == "Linux":
        if getattr(spec, "listens", False):
            return _linux_words()
        why, next_step = getattr(spec, "on_linux", ("", ""))
        if why:
            return why, next_step
    return spec.why, spec.next_step


def nav_mark(admin_required: bool, npcap_required: bool, elevated: bool) -> str:
    """The small mark beside a page in the side menu, for what keeps it from working. "" for nothing."""
    if platform.system() == "Linux":
        # A question goes out without any right there. Only listening needs one.
        return "admin" if npcap_required and not elevated else ""
    if admin_required:
        return "" if elevated else "admin"
    return "Npcap" if npcap_required else ""


def not_elevated_note(elevated: bool) -> str:
    """For the end of a tooltip."""
    if elevated:
        return ""
    return " — not allowed to listen to the network" if platform.system() == "Linux" else " — not running as Administrator"


def missed_note(snapshot) -> str:
    """For the end of a line of numbers: what came too fast for this PC to count (RULE-SURF1)."""
    missed = getattr(snapshot, "missed", 0)
    return f"  •  {missed:,} more packets came too fast to count, so the real numbers are higher" if missed else ""


def on_linux(there: _Any, elsewhere: _Any) -> _Any:
    """One of two sentences, or lists of them, for a page that needs something else on Linux."""
    return there if platform.system() == "Linux" else elsewhere


def lldp_hint() -> str:
    """Both views of Network Map, when nothing could listen for managed switches."""
    return "⬡  " + on_linux("Managed switches show up here once NetSentinel may listen to the network (LLDP)",
                            "Run as administrator to discover managed switch topology via LLDP")


def what_capture_needs(elevated: bool) -> str:
    """What to do when a check that listens to the network itself could not run."""
    if platform.system() == "Linux":
        return " ".join(_linux_words())
    windows = platform.system() == "Windows"
    if not is_npcap_available():
        if windows:
            return ("It listens to the network itself and needs Npcap, a free driver. "
                    "Install it from npcap.com, restart NetSentinel, then scan again.")
        return f"{_INSTALL_HINT.get(platform.system(), 'A packet capture library is required.')}  Then scan again."
    if not elevated:
        if windows:
            return ("It listens to the network itself and needs administrator rights. Exit NetSentinel in "
                    "the tray, start it with a right-click and “Run as administrator”, then scan again.")
        return "It listens to the network itself. Start NetSentinel with administrator (root) rights, then scan again."
    return ("Nothing is missing, but the network adapter did not let it listen. Scan again; "
            "if this stays, restart the PC.")


class _Changes(QObject):
    """The helper's state changes on other threads. Only a signal may bring that to a widget (RULE-WIN27)."""
    changed = pyqtSignal()


_changes: Optional[_Changes] = None


def changes() -> _Changes:
    """`changed` comes on the GUI thread when the app may listen from now on, or no longer (Linux)."""
    global _changes
    if _changes is None:
        made = _changes = _Changes()
        net_helper.on_change(lambda _state: made.changed.emit())
    return _changes


_said_for_all_pages = False


def _nobody_says_it_for_all() -> None:
    global _said_for_all_pages
    _said_for_all_pages = False


class NpcapMissingBanner(QFrame):
    """Thin 28 px amber warning bar. Hides itself while nothing is missing."""

    def __init__(self, parent=None, optional: bool = False, for_all_pages: bool = False):
        """optional: for a page of which only a part listens. It then shows only where one click or one
        command is all that is missing, which can be on Linux.
        for_all_pages: the window's own line, above every page. Only in a snap, where the program may not even
        ping before the one command was typed. The pages then leave it out."""
        global _said_for_all_pages
        super().__init__(parent)
        self._optional, self._for_all_pages = optional, for_all_pages
        if for_all_pages:
            _said_for_all_pages = True
            self.destroyed.connect(_nobody_says_it_for_all)
        self._command = ""
        self._worker = None
        self.setFixedHeight(28)
        _s.themed_ss(self, "QFrame {{ background:{ADMIN_WARN_BG};"
            " border:none; border-bottom:1px solid {ADMIN_WARN_BORDER}; }}")

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 16, 0)
        lay.setSpacing(8)

        icon = QLabel("⚠")
        _s.themed_ss(icon, "font-size:12px; color:{ADMIN_WARN_FG}; background:transparent; border:none;")
        self._msg = QLabel("")
        _s.themed_ss(self._msg, "font-size:11px; color:{ADMIN_WARN_FG}; background:transparent; border:none;")

        self._btn = QPushButton("")
        self._btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self._btn.setCursor(Qt.CursorShape.PointingHandCursor)
        _s.themed_ss(self._btn, "QPushButton {{ border:none; background:transparent; font-size:11px;"
            " font-weight:bold; color:{ADMIN_WARN_FG}; text-decoration:underline; }}"
            "QPushButton:hover {{ color:{ADMIN_WARN_HOVER}; }}"
            "QPushButton:pressed {{ background:{BG_HOVER}; color:{ADMIN_WARN_FG}; }}")
        self._btn.clicked.connect(self._on_click)

        lay.addWidget(icon)
        lay.addWidget(self._msg)
        lay.addWidget(self._btn)
        lay.insertStretch(-1 if for_all_pages else 2)       # at the right end the first card of the tour would lie over it

        if not self._fill():
            self.setVisible(False)
        if platform.system() == "Linux":
            changes().changed.connect(self._on_changed)
            if for_all_pages:
                changes().changed.emit()            # the pages that are there already leave theirs out from now on

    def _fill(self) -> bool:
        """The line and the button. False when nothing is missing."""
        system, self._command = platform.system(), ""
        if system == "Linux":
            need = _on_linux()
            if need is None or self._optional and not need.button:
                return False
            line, button, self._command = need.bar, need.button, need.command
            if (self._command == _CONNECT and _said_for_all_pages) is not self._for_all_pages:
                return False
            if self._for_all_pages:
                line = f"To ping and listen, type this once in a terminal: {_CONNECT}"
        elif self._optional or is_npcap_available():
            return False
        elif system == "Windows" and is_store_app():
            line, button = _INSTALL_HINT_STORE, "Get Npcap at npcap.com →"
        else:
            line = _INSTALL_HINT.get(system, "Packet capture library is required.")
            button = _DOWNLOAD_LABEL.get(system, "View download →")
        self._msg.setText(line)
        self._btn.setText(button)
        self._btn.setEnabled(True)
        self._btn.setHidden(not button)
        return True

    def _on_changed(self) -> None:
        self.setVisible(self._fill())

    def _on_click(self) -> None:
        if platform.system() != "Linux":
            QDesktopServices.openUrl(QUrl(_NPCAP_URL))
        elif self._command:
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(self._command)
                self._btn.setText("Copied")
        else:
            self._allow()

    def _allow(self) -> None:
        """Open the desktop's password window, which only a click may do (RULE-UX8)."""
        from workers.base_worker import keep_until_finished
        from workers.net_helper_worker import NetHelperWorker
        self._msg.setText("Type an administrator's password in the window that opens…")
        self._btn.setEnabled(False)
        self._worker = NetHelperWorker()
        keep_until_finished(self._worker)       # the page can be gone before the password is typed
        self._worker.start()
