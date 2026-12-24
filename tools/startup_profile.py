"""How long until the window can be used, and does it stand still afterwards?

    python tools/startup_profile.py
    python tools/startup_profile.py --starts 3 --offline

Starts the real app on an empty profile, closes it once every page is built, and starts it again
on the same profile. For each start it prints when each stage was reached and every time the
window stood still for longer than a tenth of a second, with the page that was being built.
The times count from the moment the process was started, Python itself included.

It leaves the settings and the history of the person who runs it alone (tools/sandbox_app.py).
A developer tool: not part of any build. Exit code 1: a stage was never reached.

--offline                         the app finds no internet and no devices: the same work each time
--theme-change                    also time the change to the other theme, with every page built
--screen 1366x728 [--scale 1.25]  a simulated screen; without it the app opens on the real one
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sandbox_app  # noqa: E402

STAGES = ("Python runs", "the splash screen is up", "the database is open", "the window is built",
          "the window is shown", "the window can be used", "every page is built")
_STILL_S = 0.1          # shorter than this nobody notices
_BEAT_MS = 20
_PAGES_LIMIT_S = 120


def report(name: str, start: dict) -> str:
    lines = [name] + [f"  {at:6.2f} s  {stage}" for stage, at in start.get("stages", {}).items()]
    still = sorted(start.get("still", []), key=lambda s: -s["seconds"])
    if start.get("stages"):
        total = sum(s["seconds"] for s in still)
        lines.append(f"  the window stood still {len(still)} times, {total:.1f} s together")
        lines += [f"    {s['seconds']:5.2f} s  at {s['at']:.1f} s"
                  + (f"  (building {s['during']})" if s["during"] else "") for s in still[:8]]
    if "theme change" in start:
        lines.append(f"  a theme change takes {start['theme change']:.1f} s")
    return "\n".join(lines)


def missing(start: dict) -> list[str]:
    return [stage for stage in STAGES if stage not in start.get("stages", {})]


# ── Inside the app ────────────────────────────────────────────────────────────

class _Clock:
    """Notes the first time that each stage is reached, and the pauses of the event loop."""

    def __init__(self, options: dict) -> None:
        self.options = options
        self.t0 = float(options["started"])
        self.stages: dict = {}
        self.still: list = []
        self.building: list = []
        self._beat = 0.0
        self.reached("Python runs")

    def reached(self, stage: str) -> None:
        self.stages.setdefault(stage, round(time.time() - self.t0, 2))

    def after(self, owner, method: str, stage: str) -> None:
        """Note ``stage`` once ``owner.method()`` has returned for the first time."""
        real = getattr(owner, method)

        def timed(*args, **kwargs):
            result = real(*args, **kwargs)
            self.reached(stage)
            return result
        setattr(owner, method, timed)

    def watch(self) -> None:
        from PyQt6.QtWidgets import QSplashScreen
        from modules.metric_store import MetricStore
        from ui.dashboard import Dashboard
        self.after(QSplashScreen, "show", "the splash screen is up")
        self.after(MetricStore, "__init__", "the database is open")
        self.after(Dashboard, "__init__", "the window is built")
        self.after(Dashboard, "showEvent", "the window is shown")
        build = Dashboard._materialize_host

        def timed_build(dash, host):
            label = next((str(k) for k, w in dash._nav_label_to_widget.items() if w is host), "?")
            self.building.append(label)
            return build(dash, host)
        Dashboard._materialize_host = timed_build

    def beat(self) -> None:
        now = time.perf_counter()
        if self._beat and now - self._beat > _STILL_S:
            self.still.append({"at": round(time.time() - self.t0, 1), "seconds": round(now - self._beat, 2),
                               "during": ", ".join(self.building)})
        self._beat = now
        self.building.clear()

    def run(self, dash) -> None:
        """Called by the app's event loop as soon as it turns: from now on clicks are answered."""
        from PyQt6.QtCore import Qt, QTimer
        from PyQt6.QtTest import QTest
        self.reached("the window can be used")
        self.building.clear()
        heart = QTimer(dash)
        heart.setTimerType(Qt.TimerType.PreciseTimer)
        heart.timeout.connect(self.beat)
        heart.start(_BEAT_MS)
        end = time.monotonic() + _PAGES_LIMIT_S
        while dash._lazy_hosts and time.monotonic() < end:
            QTest.qWait(_BEAT_MS)
        if not dash._lazy_hosts:
            self.reached("every page is built")
        QTest.qWait(1000)
        heart.stop()
        found = {"stages": self.stages, "still": self.still}
        if self.options["theme_change"]:
            from ui import styles as _s
            other = next(t for t in _s.THEMES if t != _s.get_active_theme_name())
            began = time.perf_counter()
            _s.apply_theme(other)
            QTest.qWait(1)              # until the window is painted and answers again
            found["theme change"] = round(time.perf_counter() - began, 2)
        Path(self.options["result"]).write_text(json.dumps(found), encoding="utf-8")
        dash._quit_app()


def _child(options: dict) -> None:
    clock = _Clock(options)
    sandbox_app.install(Path(options["profile"]))
    if options["offline"]:
        from tests._hermetic_network import install as _no_network
        _no_network()
    clock.watch()
    sandbox_app.run(clock.run)


# ── From the outside ──────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--starts", type=int, default=2)
    parser.add_argument("--offline", action="store_true", help="no internet, no devices")
    parser.add_argument("--theme-change", action="store_true", help="also time a change of theme")
    parser.add_argument("--screen", default="", help="simulate a screen, e.g. 1366x728")
    parser.add_argument("--scale", default="", help="display scaling, e.g. 1.25")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        _child(json.loads(args.child))
        return 0
    incomplete = False
    with tempfile.TemporaryDirectory(prefix="netsentinel-start-", ignore_cleanup_errors=True) as kept:
        profile = Path(kept).resolve()
        for number in range(1, args.starts + 1):
            result = profile / f"start-{number}.json"
            options = {"profile": str(profile), "result": str(result), "offline": args.offline,
                       "theme_change": args.theme_change, "started": time.time()}
            done = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--child", json.dumps(options)],
                env=sandbox_app.environment(profile, args.screen, args.scale), cwd=profile, timeout=600)
            start = json.loads(result.read_text(encoding="utf-8")) if result.exists() else {}
            print(report(f"Start {number}" + (" (empty profile)" if number == 1 else ""), start))
            if missing(start):
                incomplete = True
                print(f"  NEVER REACHED: {', '.join(missing(start))} (exit code {done.returncode})")
    return 1 if incomplete else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
