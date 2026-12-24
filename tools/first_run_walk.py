"""Walk through a first start as a newcomer: the real app, an empty profile, this PC's network.

    python tools/first_run_walk.py
    python tools/first_run_walk.py --theme light --screen 1366x728 --shots walk

It presses the tour's own buttons, lets the scan run, opens every page, closes the app and starts
it a second time. It fails when

  * two pop-ups are on screen at the same time, or a card is up while the scan looks for devices
  * two places disagree on the number of devices, the verdict or the alerts
  * the menu shows another section than the page that is open
  * the window does not fit on the screen, or a page draws a part over another or cuts a text off
  * the tour comes back, or the second start does not open Home with the same devices
  * the app wrote an error into one of its logs

Run it before a release (docs/internal/first-run-plan-2026-12-17.md, "Keeping it that way"). It
takes about four minutes, scans the network this PC is on as the app does on its first day, and
leaves the settings and the history of the person who runs it alone (tools/sandbox_app.py).
A developer tool: not part of any build.

--screen 1366x728 [--scale 1.25]  a simulated screen of that many physical pixels, without the
                                  taskbar; without it the app opens on the real screen
--shots DIR                       a picture of every step and page, and every sentence on them
--simple                          choose "Keep it simple" at the end of the tour
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sandbox_app  # noqa: E402

_THEMES = {"dark": "Midnight Pro", "light": "Arctic Clean"}
_LIMITS_S = {"first card": 90, "devices": 180, "scan": 300, "pages": 120}
_ONE_CYCLE_S = 65       # the monitors look again once a minute; no answer may change by itself


# ── The report (also imported by tests/test_first_run_walk.py) ────────────────

def problems_of(first: dict, second: dict) -> list[str]:
    """What the two starts did wrong, in words. Empty = a good first session."""
    found = [f"first start: {p}" for p in first.get("problems", ["it did not finish"])]
    found += [f"second start: {p}" for p in second.get("problems", ["it did not finish"])]
    for name, start in (("first", first), ("second", second)):
        found += [f"{name} start, {moment}: {line}"
                  for moment, lines in start.get("disagreements", {}).items() for line in lines]
    before, after = first.get("devices"), second.get("devices")
    if before and after and before != after:
        found.append(f"{before} devices before the restart, {after} after it")
    if second.get("page", "Home") != "Home":
        found.append(f"the second start opened {second['page']}, not Home")
    if any(p["kind"] == "tour" for p in second.get("popups", [])):
        found.append("the tour came back on the second start")
    return found


_TRACE = re.compile(r"Traceback \(most recent call last\):\n((?:[ \t].*\n)+)(\S.*)")
_FRAME = re.compile(r'File "(?:[^"]*[\\/])?([^"\\/]+)", line (\d+), in (\S+)')


def errors_in(folder: Path, known: set) -> list[str]:
    """What the app wrote down as broken, each once, without what is ``known`` already."""
    found = []
    for log in sorted(folder.rglob("netsentinel_*.log")):
        text = log.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            said = re.search(r"\b(ERROR|CRITICAL)\s+(\S+:.*)", line)
            if said:
                found.append(" ".join(said.groups())[:200])
        for frames, what in _TRACE.findall(text):
            name, line, function = (_FRAME.findall(frames) or [("?", "?", "?")])[-1]
            found.append(f"{what} ({name}:{line} in {function})")
    new = [line for line in dict.fromkeys(found) if line not in known]
    known.update(new)
    return new


def report(first: dict, second: dict) -> str:
    lines = []
    for name, start in (("First start", first), ("Second start", second)):
        lines.append(f"{name}: window {start.get('window')} on a screen of {start.get('screen')}")
        lines += [f"  {seconds:6.1f} s  {what}" for what, seconds in start.get("times", {}).items()]
        lines.append(f"  pop-ups: {len(start.get('popups', []))}")
        lines += [f"    {p['at']:6.1f} s  {p['kind']}: {p['text']}" for p in start.get("popups", [])]
    for text in first.get("scan_texts", []):
        lines.append(f"  during the scan: {text}")
    for page, text in first.get("other_counts", []):
        lines.append(f"  another number of devices, look at it: {page}: {text}")
    return "\n".join(lines)


def other_counts(texts: dict, devices: str) -> list[tuple[str, str]]:
    """Sentences that name a number of devices other than ``devices``. Often right (a filter, a
    room), so they are shown, not counted as a problem."""
    found = []
    for page, sentences in texts.items():
        for text in sentences:
            numbers = re.findall(r"\b(\d+)\s+(?:\w+\s+)?(?:devices?|hosts?|nodes?)\b", text)
            if any(n != devices for n in numbers):
                found.append((page, " ".join(text.split())[:160]))
    return found


# ── Inside the app ────────────────────────────────────────────────────────────

def _parts(layout) -> list:
    """(widget, rectangle) of what ``layout`` places: a nested layout counts as one part."""
    from PyQt6.QtCore import QRect
    parts = []
    for item in (layout.itemAt(i) for i in range(layout.count())):
        if item.widget() is not None:
            if item.widget().isVisible():
                parts.append((item.widget(), item.widget().geometry()))
        elif item.layout() is not None and (inner := _parts(item.layout())):
            box = QRect()
            for _widget, rect in inner:
                box = box.united(rect)
            parts.append((inner[0][0], box))
    return parts


def _name(widget) -> str:
    """What a person would call it: its first text, else its class."""
    from PyQt6.QtWidgets import QAbstractButton, QLabel, QWidget
    for w in [widget, *widget.findChildren(QWidget)]:
        if isinstance(w, (QLabel, QAbstractButton)) and w.isVisible() and w.text().strip():
            return repr(" ".join(re.sub(r"<[^>]+>", " ", w.text()).split())[:50])
    return type(widget).__name__


def layout_faults(root) -> list[str]:
    """What is drawn over its neighbour or cut off on the screen that ``root`` shows now."""
    from PyQt6.QtWidgets import QAbstractButton, QAbstractScrollArea, QBoxLayout, QLabel, QWidget

    def on_screen(w) -> bool:       # a closed drawer is "visible", zero pixels wide
        while w is not root and not w.isWindow():
            if not w.isVisible() or w.width() < 2 or w.height() < 2:
                return False
            w = w.parentWidget()
        return True

    faults = []
    for w in [root, *root.findChildren(QWidget)]:
        if w is not root and (w.isWindow() or not on_screen(w)):
            continue
        if isinstance(w.layout(), QBoxLayout):
            stack = [w.layout()]
            while stack:
                layout = stack.pop()
                stack += [layout.itemAt(i).layout() for i in range(layout.count())
                          if isinstance(layout.itemAt(i).layout(), QBoxLayout)]
                parts = _parts(layout)
                for i, (a, ra) in enumerate(parts):
                    for b, rb in parts[i + 1:]:
                        both = ra.intersected(rb)
                        if both.width() > 4 and both.height() > 4:
                            faults.append(f"{_name(a)} lies over {_name(b)} ({both.width()} x "
                                          f"{both.height()} px)")
        parent = w.parentWidget() if w is not root else None
        if parent is not None and not isinstance(parent.parentWidget(), QAbstractScrollArea) \
                and parent.layout() is not None and parent.layout().indexOf(w) >= 0:
            below, beside = w.geometry().bottom() - parent.height(), w.geometry().right() - parent.width()
            if below > 2 or beside > 2:
                faults.append(f"{_name(w)} is cut off ({max(below, beside)} px)")
        if isinstance(w, (QLabel, QAbstractButton)) and "<" not in w.text() \
                and any(c.isalnum() or c in "–—" for c in w.text()):       # not a lone symbol
            metrics = w.fontMetrics()
            wraps = isinstance(w, QLabel) and w.wordWrap()
            lines = w.text().replace("&&", "&").split("\n")
            wide = 0 if wraps else max(metrics.horizontalAdvance(line) for line in lines) - w.width()
            tall = (w.heightForWidth(w.width()) if wraps else
                    metrics.ascent() + metrics.descent() if len(lines) == 1 else 0) - w.height()
            if wide > 1:
                faults.append(f"{_name(w)} is {wide} px too wide")
            if tall > 3:
                faults.append(f"{_name(w)} is {tall} px too high")
    return faults


class _Walk:
    """One start of the app, driven from inside its event loop."""

    def __init__(self, dash, options: dict) -> None:
        self.dash, self.options = dash, options
        self.t0 = float(options["started"])
        self.out: dict = {"problems": [], "popups": [], "times": {}, "disagreements": {},
                          "scan_texts": []}
        self.texts: dict = {}
        self._known: list = []          # pop-ups already written down
        self._wrong_menu_since = 0.0

    # Small helpers

    def since(self) -> float:
        return round(time.time() - self.t0, 1)

    def mark(self, what: str) -> None:
        self.out["times"][what] = self.since()

    def problem(self, text: str) -> None:
        if text not in self.out["problems"]:
            self.out["problems"].append(text)

    def until(self, ready, limit: str) -> bool:
        from PyQt6.QtTest import QTest
        end = time.monotonic() + _LIMITS_S[limit]
        while not ready():
            if time.monotonic() > end:
                self.problem(f"waited {_LIMITS_S[limit]} s in vain for: {limit}")
                return False
            QTest.qWait(50)
        return True

    # What is on screen

    def cards(self) -> list:
        from ui.widgets.coach_mark import CoachMarkOverlay
        return [c for c in self.dash.findChildren(CoachMarkOverlay) if c.isVisible()]

    def popups(self) -> list:
        """(widget, kind, text) of everything that asks for the user's attention right now."""
        from PyQt6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox
        from ui.widgets.toast import _Toast
        found = [(c, "tour", c.findChildren(QLabel)[0].text()) for c in self.cards()]
        found += [(t, "message", t.findChildren(QLabel)[1].text())
                  for t in self.dash.findChildren(_Toast) if t.isVisible()]
        for d in QApplication.topLevelWidgets():
            if isinstance(d, QDialog) and d.isVisible():
                text = d.text() if isinstance(d, QMessageBox) else ""
                found.append((d, "question" if d.isModal() else "window",
                              f"{d.windowTitle()} {text}".strip()))
        return found

    def watch(self) -> None:
        """Ten times a second: what popped up, and does the menu show the open page?"""
        now = self.popups()
        if len(now) > 1:
            self.problem("at the same time: " + " | ".join(f"{k}: {t}" for _w, k, t in now))
        if self.dash._is_scanning and not self.dash._m1_result and any(k == "tour" for _w, k, _t in now):
            self.problem("a tour card is up while the scan looks for devices")
        for widget, kind, text in now:
            if not any(widget is w for w in self._known):
                self._known.append(widget)
                self.out["popups"].append({"at": self.since(), "kind": kind, "text": text})
                self.shot(f"popup-{len(self._known):02d}-{kind}", widget if widget.isWindow() else None)
                if widget.isWindow() and kind == "question":
                    self._answer(widget)
        page = self.dash._nav_current_page_label
        section = next((s["name"] for s in self.dash._nav_sections
                        if any(e.label == page for e in s["entries"])), "")
        shown = [n for n, b in self.dash._nav_rail_buttons.items() if b.isChecked()]
        if self.dash._nav_flyout.is_open and shown and section and shown != [section]:
            self._wrong_menu_since = self._wrong_menu_since or time.monotonic()
            if time.monotonic() - self._wrong_menu_since > 1.0:
                self.problem(f"the menu shows {shown[0]} while {page} ({section}) is open")
        else:
            self._wrong_menu_since = 0.0

    def _answer(self, dialog) -> None:
        """Answer a question the way a newcomer does: the button that is already chosen."""
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QPushButton
        buttons = dialog.findChildren(QPushButton)
        chosen = next((b for b in buttons if b.isDefault()), buttons[0] if buttons else None)
        if chosen is not None:
            click = QTimer(dialog)
            click.setSingleShot(True)
            click.timeout.connect(chosen.click)
            click.start(1500)

    def sentences(self, root) -> list[str]:
        """Every visible text on ``root``, from top to bottom."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtWidgets import QAbstractButton, QLabel, QLineEdit, QWidget
        rows = []
        for w in root.findChildren(QWidget):
            if not w.isVisible():
                continue
            if isinstance(w, (QLabel, QAbstractButton)):
                text = re.sub(r"<[^>]+>", " ", w.text())
            elif isinstance(w, QLineEdit):
                text = w.text() or w.placeholderText()
            else:
                continue
            if text.strip():
                at = w.mapTo(root, QPoint(0, 0))
                rows.append((at.y() // 8, at.x(), " ".join(text.replace("&&", "&").split())))
        return [text for _y, _x, text in sorted(rows)]

    def shot(self, name: str, widget=None) -> None:
        folder = self.options.get("shots")
        if folder:
            (widget or self.dash).grab().save(str(Path(folder) / f"{name}.png"))
            self.texts[name] = self.sentences(widget or self.dash)

    def compare(self, moment: str) -> None:
        from tests._surfaces import disagreements, seen
        values = seen(self.dash)
        self.out["disagreements"][moment] = disagreements(values)
        self.out["devices"] = values["count"]["devices"]
        self.out["verdict"] = values["verdict"]["home"]

    def fits(self) -> None:
        """The whole window is on the screen, its own title bar first of all."""
        # On a real Windows screen Qt adds a title bar that ui/native_chrome.py does not let
        # Windows draw.
        from PyQt6.QtGui import QGuiApplication
        real = self.dash._native_chrome and QGuiApplication.platformName() == "windows"
        window = self.dash.geometry() if real else self.dash.frameGeometry()
        screen = self.dash.screen().availableGeometry()
        self.out["window"] = [window.x(), window.y(), window.width(), window.height()]
        self.out["screen"] = [screen.width(), screen.height()]
        if window.top() < screen.top() or window.left() < screen.left():
            self.problem(f"the window starts off the screen, at {window.x()}, {window.y()}")
        elif window.bottom() > screen.bottom() or window.right() > screen.right():
            self.problem(f"the window is larger than the screen: {window.width()} x {window.height()} "
                         f"on {screen.width()} x {screen.height()}")

    def note_progress(self) -> None:
        """What the status bar says during the scan, each sentence once (the numbers left out)."""
        text = re.sub(r"\d+", "N", self.dash._status_bar.currentMessage()).strip()
        if text and text not in self.out["scan_texts"]:
            self.out["scan_texts"].append(text)

    # The two starts

    def press(self, choice: int = 0) -> None:
        """The card's action button (0) or its second choice (1)."""
        from PyQt6.QtWidgets import QPushButton
        self.cards()[0].findChildren(QPushButton)[1 + choice].click()

    def card(self) -> str:
        from PyQt6.QtWidgets import QLabel
        cards = self.cards()
        return cards[0].findChildren(QLabel)[0].text() if cards else ""

    def pages(self, prefix: str) -> None:
        from tests._wait import go
        from PyQt6.QtTest import QTest
        self.until(lambda: not self.dash._lazy_hosts, "pages")
        for number, label in enumerate(str(k) for k in self.dash._nav_label_to_widget):
            go(self.dash, label)
            QTest.qWait(300)
            for fault in layout_faults(self.dash):
                self.problem(f"{label}: {fault}")
            self.shot(f"{prefix}{number:02d}-" + re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_"))
        go(self.dash, "Home")

    def first(self) -> None:
        from PyQt6.QtTest import QTest
        self.fits()
        if not self.until(lambda: self.card().startswith("Step 1"), "first card"):
            return
        self.mark("the first card asks to scan")
        QTest.qWait(400)
        self.shot("01-first-screen")
        self.press()
        started = self.since()
        while not self.card() and self.dash._is_scanning and self.since() - started < _LIMITS_S["devices"]:
            self.note_progress()
            if "02-scanning" not in self.texts and self.since() - started > 4:
                self.shot("02-scanning")
            QTest.qWait(100)
        if not self.until(lambda: self.card().startswith("Step 2"), "devices"):
            return
        self.mark("the devices are listed")
        for step in (2, 3, 4, 5):
            self.until(lambda s=step: self.card().startswith(f"Step {s}"), "first card")
            QTest.qWait(500)
            self.shot(f"03-tour-step-{step}")
            self.press(1 if step == 5 and not self.options.get("simple") else 0)
        self.mark("the tour is over")
        self.compare("when the devices are listed")
        while self.dash._is_scanning and self.since() - started < _LIMITS_S["scan"]:
            self.note_progress()
            QTest.qWait(200)
        self.until(lambda: not self.dash._is_scanning, "scan")
        self.mark("the scan is finished")
        QTest.qWait(3000)
        self.shot("04-home-after-the-scan")
        self.compare("after the scan")
        ended = time.monotonic()
        self.pages("page-")
        while time.monotonic() - ended < 2 * _ONE_CYCLE_S:
            QTest.qWait(500)
        self.shot("05-home-two-minutes-later")
        self.compare("two minutes later")

    def second(self) -> None:
        from PyQt6.QtTest import QTest
        self.fits()
        self.until(lambda: not self.dash._lazy_hosts, "pages")
        self.mark("every page is built")
        QTest.qWait(6000)
        self.out["page"] = self.dash._nav_current_page_label
        self.shot("06-second-start")
        self.compare("right after the start")

    def run(self) -> None:
        from PyQt6.QtCore import QTimer
        self.mark("the window can be used")
        watcher = QTimer(self.dash)
        watcher.timeout.connect(self.watch)
        watcher.start(100)
        try:
            self.second() if self.options["second"] else self.first()
        except BaseException:  # noqa: BLE001 - whatever stops the walk belongs in its report
            self.problem("the walk stopped: " + traceback.format_exc(limit=-3))
        watcher.stop()
        self.out["other_counts"] = other_counts(self.texts, str(self.out.get("devices", "")))
        Path(self.options["result"]).write_text(json.dumps(self.out), encoding="utf-8")
        if self.options.get("shots"):
            name = "texts-second.txt" if self.options["second"] else "texts-first.txt"
            (Path(self.options["shots"]) / name).write_text(
                "\n\n".join(f"=== {k}\n" + "\n".join(v) for k, v in self.texts.items()), encoding="utf-8")
        self.dash._quit_app()


def _child(options: dict) -> None:
    sandbox_app.install(Path(options["profile"]))
    if not options["second"]:
        from PyQt6.QtCore import QSettings
        settings = QSettings("NetSentinel", "NetSentinel")
        settings.setValue("ui/theme", _THEMES[options["theme"]])    # read when ui.styles is imported
        settings.sync()
    walks: list = []            # keeps the walk alive while the app runs

    def _script(dash) -> None:
        walks.append(_Walk(dash, options))
        walks[0].run()

    sandbox_app.run(_script)


# ── From the outside ──────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--theme", choices=sorted(_THEMES), default="dark")
    parser.add_argument("--screen", default="", help="simulate a screen, e.g. 1366x728")
    parser.add_argument("--scale", default="", help="display scaling, e.g. 1.25")
    parser.add_argument("--shots", type=Path, help="folder for pictures and texts")
    parser.add_argument("--simple", action="store_true", help='choose "Keep it simple"')
    parser.add_argument("--profile", type=Path, help="use this empty folder and keep it")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        _child(json.loads(args.child))
        return 0
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    kept = args.profile or Path(tempfile.mkdtemp(prefix="netsentinel-walk-"))
    kept.mkdir(parents=True, exist_ok=True)
    profile = kept.resolve()
    results, known = [], set()
    for second in (False, True):
        result = profile / f"walk-{2 if second else 1}.json"
        options = {"profile": str(profile), "second": second, "theme": args.theme,
                   "simple": args.simple, "result": str(result), "started": time.time(),
                   "shots": str(args.shots.resolve()) if args.shots else ""}
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", json.dumps(options)],
                              env=sandbox_app.environment(profile, args.screen, args.scale),
                              cwd=profile, timeout=1200)
        results.append(json.loads(result.read_text(encoding="utf-8")) if result.exists()
                       else {"problems": [f"the app ended with exit code {done.returncode} before the walk was over"]})
        results[-1]["problems"] += [f"in the log: {line}" for line in errors_in(profile, known)]
    print(report(*results))
    problems = problems_of(*results)
    print("\n".join(f"PROBLEM: {p}" for p in problems) or "OK: one pop-up at a time, one answer everywhere")
    if not args.profile:
        import shutil
        shutil.rmtree(profile, ignore_errors=True)
    return 1 if problems else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
