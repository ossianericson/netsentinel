"""
GuidedTour — the one first-run tour: scan, your devices, your Home page, "What's Wrong?",
and a choice of menu (simple or everything).

It starts by itself on the first launch and from Settings ("Restart guided tour").
One card is on screen at a time, none while a scan runs, and other messages wait until
the tour is over (``ToastManager.hold``). Closing a card, cancelling the scan or opening
another page ends it for good.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PyQt6.QtCore import QObject, QSettings, QTimer
from PyQt6.QtWidgets import QScrollArea

from ui.nav.labels import NavLabel as L

if TYPE_CHECKING:
    from ui.widgets.coach_mark import CoachMarkOverlay

_SEEN_KEY = "ui/onboarding_v2_done"
# Written by the two tours this one replaced. Read only: who finished either has seen a tour.
_OLD_SEEN_KEYS = ("tour/v1_done", "tour/v2_done")

_FIRST_CARD_DELAY_MS = 400
_PAGE_DELAY_MS = 300        # the page cross-fade and the menu's slide


@dataclass(frozen=True)
class _Step:
    page: str
    title: str
    body: str
    action: str
    secondary: str = ""     # a second choice on the card (step 5 only)


_STEPS = (
    _Step(L.HOME, "Step 1 of 5 — Scan your network",
          "NetSentinel looks for every device on your network. It only looks; it changes "
          "nothing on them.", "Start Scan →"),
    _Step(L.DEVICES, "Step 2 of 5 — Your devices",
          "These are the devices on your network. Right-click one to rename it, change its "
          "type, or be alerted if it goes down.", "Next →"),
    _Step(L.HOME, "Step 3 of 5 — Your Home page",
          "Home tells you if anything needs your attention. The same answer is always at the "
          "top of the window.", "Next →"),
    _Step(L.HOME, "Step 4 of 5 — What's Wrong?",
          "If something is slow or not working, click What's Wrong? and pick the problem. "
          "NetSentinel checks it and suggests what to do.", "Next →"),
    # Trust week, session 7: the only place the simple menu is offered unasked. Closing
    # the card keeps the full menu; Settings → Display changes it any time.
    _Step(L.HOME, "Step 5 of 5 — Your menu",
          "Keep it simple puts the everyday tools first. Every other tool stays in the "
          "menu under More tools. Change it any time in Settings.",
          "Keep it simple", secondary="Show everything"),
)
# Restarted from Settings with devices already listed: nothing to start.
_REPLAY_STEP_ONE = replace(
    _STEPS[0], action="Next →",
    body="▶ Scan looks for every device on your network. Run it again whenever you want a "
         "fresh list.")


class GuidedTour(QObject):
    """Drives the tour on a Dashboard, which reports scans to it (``on_*``)."""

    def __init__(self, dashboard) -> None:
        super().__init__(dashboard)
        self._dash = dashboard
        self._step: int | None = None       # None: the tour is not running
        self._waiting = False               # step 1 is done, the scan has not listed devices yet
        self._card: "CoachMarkOverlay | None" = None
        self._show_timer = QTimer(self)
        self._show_timer.setSingleShot(True)
        self._show_timer.timeout.connect(self._show_card)
        dashboard._stack.currentChanged.connect(self._on_page_changed)

    # ── Start / end ───────────────────────────────────────────────────────────

    @staticmethod
    def seen() -> bool:
        qs = QSettings("NetSentinel", "NetSentinel")
        return any(qs.value(k, False, type=bool) for k in (_SEEN_KEY, *_OLD_SEEN_KEYS))

    def start_on_first_launch(self) -> None:
        if self.seen():
            return
        # Nothing changed for someone who has never used the app.
        self._dash._home_page._dismiss_alert_scope_card()
        self.restart()

    def restart(self) -> None:
        # Seen as soon as it is shown: a card that is never clicked must not bring the
        # tour back on every launch.
        QSettings("NetSentinel", "NetSentinel").setValue(_SEEN_KEY, True)
        from ui.widgets.toast import ToastManager
        ToastManager.instance().hold()
        self._waiting = False
        self._go(0, _FIRST_CARD_DELAY_MS)

    def end(self) -> None:
        if self._step is None:
            return
        self._step = None
        self._waiting = False
        self._close_card()
        from ui.widgets.toast import ToastManager
        ToastManager.instance().release()

    # ── Reported by the Dashboard ─────────────────────────────────────────────

    def on_scan_requested(self) -> None:
        """A scan is about to start, from the card or a scan button; it may ask first."""
        if self._step == 0:
            self._waiting = True
            self._close_card()

    def on_scan_stopped(self) -> None:
        """Cancelled, failed, or finished. Devices already listed have moved the tour on."""
        if self._waiting:
            self.end()

    def on_devices_listed(self, count: int, first_scan: bool) -> None:
        # The stack changes only when a page's fade-out ends; the user may already have left.
        self._on_page_changed(-1)
        if self._waiting:
            self._waiting = False
            if count:
                self._go(1)
            else:
                self.end()
        elif (first_scan and count and self._step is None
                and self._dash._nav_current_page_label == L.HOME):
            self._dash._nav_rail_go_to(L.DEVICES)

    def _on_page_changed(self, _index: int) -> None:
        if self._step is None:
            return
        page = self._dash._nav_current_page_label
        # Watching the list fill up during the scan is fine; step 2 opens there.
        if page != _STEPS[self._step].page and not (self._waiting and page == L.DEVICES):
            self.end()

    # ── Cards ─────────────────────────────────────────────────────────────────

    def _go(self, step: int, delay_ms: int = _PAGE_DELAY_MS) -> None:
        self._close_card()
        self._step = step
        page = _STEPS[step].page
        if self._dash._nav_current_page_label != page:
            self._dash._nav_rail_go_to(page)
        self._show_timer.start(delay_ms)

    def _on_action(self) -> None:
        step = self._step
        if step is None:
            return
        if step == len(_STEPS) - 1:
            self.end()
            self._dash._set_simple_menu(True)
        elif step == 0 and not self._dash._device_count:
            if self._dash._is_scanning:
                self.on_scan_requested()
            else:
                self._dash._start_full_scan()
        else:
            self._go(step + 1)

    def _on_secondary(self) -> None:
        """'Show everything' on the last card: the full menu, which is already showing."""
        if self._step == len(_STEPS) - 1:
            self.end()
            self._dash._set_simple_menu(False)

    def _targets(self) -> list:
        """What the card points at; it sits next to the first one."""
        d, home = self._dash, self._dash._home_page
        return (
            [d._header_scan_btn, home._btn_scan],
            [d._m1_table],
            [home._health_card, d._verdict_badge],
            [home._btn_diagnose],
            [d._nav_rail_panel],
        )[self._step or 0]

    def _show_card(self) -> None:
        if self._step is None or self._waiting:
            return
        from ui.widgets.coach_mark import CoachMarkOverlay
        step = _STEPS[self._step]
        if self._step == 0 and self._dash._device_count:
            step = _REPLAY_STEP_ONE
        targets = self._targets()
        area = targets[0].parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(targets[0])
        self._card = CoachMarkOverlay(self._dash, step.title, step.body, step.action, targets,
                                      secondary_text=step.secondary)
        self._card.dismissed.connect(self.end)
        self._card.advanced.connect(self._on_action)
        self._card.secondary.connect(self._on_secondary)
        self._card.show_animated()

    def _close_card(self) -> None:
        self._show_timer.stop()
        if self._card is not None:
            self._card.close_card()
            self._card = None
