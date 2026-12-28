"""A fake NetSentinel desktop that models keyboard FOCUS, for the chaos-harness tests.

A fake that accepts every key cannot see the fault this exists for: the command palette is a
window of its own, so a key goes to whichever window is in front when it is sent. Measured live
2026-12-15: the focus heartbeat put the main window in front mid-typing, and 0 of 12 sweep
navigations reached their page (12 of 12 with the heartbeat off).
"""
import types

MAIN = 0x10
PALETTE = 0x20
DESKTOP = 0x30


class _Ctrl:
    def __init__(self, text, ctype="Text"):
        self._text = text
        self.element_info = types.SimpleNamespace(control_type=ctype)

    def window_text(self):
        return self._text


class FakePaletteDesktop:
    """Stands in for both the pywinauto main-window wrapper and the Win32 focus state."""

    handle = MAIN

    def __init__(self, page="Home", pages=(), open_delay=0.03, steal_after=None, ignores_enter=False,
                 drop_opens=0, popup_open=False, shortcuts_dead=False):
        self.page = page
        self.pages = set(pages) | {page, "Home", "Dashboard"}
        self.open_delay = open_delay        # seconds from Ctrl+K until the palette has focus
        self.steal_after = steal_after      # main window forced to the front after N characters
        self.ignores_enter = ignores_enter
        self.drop_opens = drop_opens        # the first N Ctrl+K presses open nothing
        self.opens_sent = 0
        self.popup_open = popup_open        # an open menu or dropdown swallows every key but Esc
        # Qt ignores an activation while a popup is open. With the "?" panel active, a focus
        # grab at that moment kills every main-window shortcut until the app is reactivated.
        self.shortcuts_dead = shortcuts_dead
        self.visited = []
        self.now = 1000.0
        self.front = MAIN
        self.text = None                    # None = palette closed
        self._opens_at = None
        self._chars = 0

    # ── time ──
    def sleep(self, secs):
        self.now += secs
        self._settle()

    def _settle(self):
        if self._opens_at is not None and self.now >= self._opens_at:
            self._opens_at, self.text, self.front = None, "", PALETTE

    # ── keyboard: every key goes to the window in front ──
    def type_keys(self, keys, set_foreground=True, pause=0.0, **_kw):
        if set_foreground:
            self.grab_focus(MAIN)
        if keys == "^k":
            self.opens_sent += 1
            if self.front == MAIN and self.opens_sent > self.drop_opens and not self.popup_open \
                    and not self.shortcuts_dead:
                if self.text is not None:
                    self.text = None        # Ctrl+K toggles: it CLOSES an open palette
                else:
                    self._opens_at = self.now + self.open_delay
        elif keys == "{ESC}":
            if self.front == PALETTE:
                self._close()
            else:
                self.popup_open = False
        elif keys == "{ENTER}":
            if self.front == PALETTE and not self.ignores_enter:
                hits = sorted(p for p in self.pages if self.text.lower() in p.lower())
                self._close()
                if hits:
                    self.page = hits[0]
                    self.visited.append(self.page)
        else:
            for ch in self._characters(keys):
                if self.front == PALETTE:
                    self.text += ch
                self._chars += 1
                if self._chars == self.steal_after:
                    self.front = MAIN
                self.sleep(pause)

    def grab_focus(self, hwnd):
        if self.popup_open:
            self.shortcuts_dead = True
        elif self.front == DESKTOP and hwnd == MAIN:
            self.shortcuts_dead = False
        self.front = hwnd

    @staticmethod
    def _characters(keys):
        out, i = [], 0
        while i < len(keys):
            if keys[i] == "{":              # "{(}" is an escaped "("
                out.append(keys[i + 1])
                i += 3
            else:
                assert keys[i] not in "+^%~()}[]", f"unescaped SendKeys character in {keys!r}"
                out.append(keys[i])
                i += 1
        return out

    def _close(self):
        self.text, self.front = None, MAIN

    # ── what the harness can observe ──
    def descendants(self, **_kw):
        return [_Ctrl("Port Scan (TCP)", "Button"), _Ctrl(f"Section  ›  {self.page}"), _Ctrl("x")]

    def install(self, monkeypatch, mt):
        """Route monkey_test's Win32/UIA seams to this desktop."""
        monkeypatch.setattr(mt.time, "time", lambda: self.now)
        monkeypatch.setattr(mt.time, "sleep", self.sleep)
        monkeypatch.setattr(mt, "_get_foreground_hwnd", lambda: self.front)
        def _force(hwnd):
            mt._close_app_popups(hwnd)      # as the real one does; its own test proves that
            self.grab_focus(hwnd)

        def _reactivate(_win):
            self.grab_focus(DESKTOP)
            self.grab_focus(MAIN)

        monkeypatch.setattr(mt, "_force_foreground", _force)
        monkeypatch.setattr(mt, "_reactivate_main", _reactivate)
        monkeypatch.setattr(mt, "_app_popup_open", lambda _h: self.popup_open)
        monkeypatch.setattr(mt, "_app_has_foreground", lambda _h: self.front != DESKTOP)
        monkeypatch.setattr(mt, "_send_keys", lambda k: self.type_keys(k, set_foreground=False))
        # raising=False: these two seams arrived with the fix, and the tests must also run
        # (and fail) against the code that did not have them.
        monkeypatch.setattr(mt, "_find_palette",
                            lambda _w: PALETTE if self.text is not None else 0, raising=False)
        monkeypatch.setattr(mt, "_palette_text", lambda _h: self.text, raising=False)
        return self
