"""Does the background service start every time? Windows only, as administrator.

    python tools/service_check.py dist/NetSentinel-svc.exe --times 10 [--busy] [--crash]
    python tools/service_check.py --tell

Each round is the first start on a PC that never had the service: a new copy of the program, as
Setup writes it (a virus scanner looks at every new file), installed, started at once, looked at
three seconds later, removed with everything it wrote. ``--busy`` keeps the processors and the
disk at work meanwhile, as they are while a PC starts. ``--crash`` then ends it as a crash does:
Windows has to start it again within two minutes, and the log of the day has to go on in the same
file. ``--tell`` prints what Windows and the service itself wrote about the last start.

"start" tries up to three times. A first try that failed is no failure here, but it is told.

Why it is here: on 2026-12-26 the service stood still after Setup had started it, in one of four
runs of the branch check, and nothing said why.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

NAME = "NetSentinelLogger"
STATES = {1: "stopped", 2: "starting", 3: "stopping", 4: "running"}


def folders() -> list[Path]:
    """Where the service writes: its log for people, and the app data of the account it runs under."""
    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    return [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "NetSentinel",
            windows / "System32/config/systemprofile/AppData/Local/NetSentinel"]


def state() -> str:
    import win32serviceutil
    try:
        return STATES.get(win32serviceutil.QueryServiceStatus(NAME)[1], "?")
    except Exception as exc:
        return f"no answer ({exc})"


def tell(minutes: int = 15) -> None:
    ask = (f"Get-WinEvent -FilterHashtable @{{LogName='System','Application'; StartTime=(Get-Date).AddMinutes(-{minutes})}}"
           " -ErrorAction SilentlyContinue | Where-Object { $_.Message -match 'NetSentinel' -or $_.ProviderName -match 'NetSentinel' }"
           " | Sort-Object TimeCreated | Select-Object -Last 14"
           " | ForEach-Object { '{0:HH:mm:ss} {1} {2}: {3}' -f $_.TimeCreated, $_.ProviderName, $_.Id, ($_.Message -replace '\\s+', ' ') }")
    for command in (["sc.exe", "queryex", NAME], ["tasklist", "/fi", "imagename eq NetSentinel-svc.exe"]):
        print(subprocess.run(command, capture_output=True, text=True, errors="replace").stdout.strip())
    print("-- Windows' event log", flush=True)
    print(subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True,
                         errors="replace").stdout)
    for folder in folders():
        for path in sorted(folder.rglob("*")) if folder.is_dir() else []:
            print(f"-- {path} ({path.stat().st_size} bytes)" if path.is_file() else f"-- {path}")
            if path.suffix == ".log" or path.name.startswith("netlog_"):
                print("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]))
        if not folder.is_dir():
            print(f"-- {folder}: not there")
    sys.stdout.flush()


def one_start(exe: str) -> tuple[bool, str]:
    home = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "NetSentinel service check"
    program = home / "NetSentinel-svc.exe"

    def call(*words: str) -> subprocess.CompletedProcess:
        return subprocess.run([program, *words], capture_output=True, text=True, errors="replace")
    if program.exists():
        call("--wait", "20", "stop")
        call("remove")
        for _ in range(60):         # a packed program holds its file a little longer than it runs
            shutil.rmtree(home, ignore_errors=True)
            if not home.exists():
                break
            time.sleep(0.5)
    for folder in folders():
        shutil.rmtree(folder, ignore_errors=True)
    home.mkdir()
    shutil.copyfile(exe, program)
    made = call("install")
    clock = time.monotonic()
    started = call("start")
    took = time.monotonic() - clock
    at_once = state()
    time.sleep(3)
    later = state()
    said = "" if later == "running" else f"\n{made.stdout}{made.stderr}\n{started.stdout}{started.stderr}"
    if "starts" in started.stdout:
        print(f"::warning::{started.stdout.strip()}", flush=True)
        tell()
    return later == "running", (f"start took {took:.1f} s, exit code {started.returncode}, {at_once}, "
                                f"3 s later {later}{said}")


def day_log() -> list[str]:
    files = sorted((folders()[0] / "logs").glob("netlog_*.csv"))
    return files[-1].read_text(encoding="utf-8-sig").splitlines() if files else []


def after_a_crash() -> tuple[bool, str]:
    before, clock = day_log(), time.monotonic()
    subprocess.run(["taskkill", "/F", "/T", "/IM", "NetSentinel-svc.exe"], capture_output=True)
    down = False
    while time.monotonic() - clock < 120:
        now = state()
        down = down or now != "running"
        if down and now == "running":
            break
        time.sleep(1)
    else:
        return False, f"after a crash it is {state()} for two minutes"
    back = time.monotonic() - clock
    for _ in range(60):
        after = day_log()
        if len(after) > len(before):
            break
        time.sleep(1)
    kept = len(before) > 1 and after[:len(before)] == before and len(after) > len(before)
    return kept, (f"back {back:.0f} s after a crash, the log of the day has {len(before)} lines before and "
                  f"{len(after)} after it" + ("" if kept else ", and they are not the same ones"))


def keep_busy() -> list[subprocess.Popen]:
    work = ("import os,sys\np=sys.argv[1]+str(os.getpid()); b=os.urandom(1<<20)\nwhile True:\n"
            "    with open(p,'wb') as f:\n        for _ in range(64): f.write(b); sum(b)\n        os.fsync(f.fileno())")
    return [subprocess.Popen([sys.executable, "-c", work, os.path.join(tempfile.gettempdir(), "busy_")])
            for _ in range(2 * (os.cpu_count() or 2))]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", nargs="?")
    parser.add_argument("--times", type=int, default=10)
    parser.add_argument("--busy", action="store_true")
    parser.add_argument("--crash", action="store_true")
    parser.add_argument("--tell", action="store_true")
    args = parser.parse_args()
    if args.tell:
        tell()
        return 0
    load = keep_busy() if args.busy else []
    failed = 0
    try:
        for n in range(1, args.times + 1):
            good, what = one_start(args.exe)
            print(f"{n}: {what}", flush=True)
            if good and args.crash:
                time.sleep(15)          # the first round is in the log
                good, what = after_a_crash()
                print(f"{n}: {what}", flush=True)
            if not good:
                failed += 1
                tell()
    finally:
        for process in load:
            process.kill()
    print(f"{args.times - failed} of {args.times} starts worked")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
