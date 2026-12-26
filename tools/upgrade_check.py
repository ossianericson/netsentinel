"""Prove that an update keeps what the user has, on a throwaway machine.

    seed    fill a profile through the OLD version's own code, then note everything in it
    verify  after the NEW version has run on it: nothing lost, no choice overridden,
            no burst of alerts

Used by .github/workflows/branch-windows.yml between two installs. It writes to the
settings of the user who runs it, so never run `seed` on a PC in use; it asks for
--throwaway to make that hard to do by accident.

Usage:
    python tools/upgrade_check.py seed --source OLD_CHECKOUT --db DB --note NOTE.json --throwaway
    python tools/upgrade_check.py verify --db DB --note NOTE.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

_DAY = 86400
# (mac, ip, hostname, vendor, type). The third is an Apple range v2.8.0 called Google, the fourth
# a PC with an ASUS board, which every version up to v2.9.2 took for a router.
_DEVICES = (
    ("50:c7:bf:00:00:01", "192.168.77.1", "router", "TP-Link", "Router"),
    ("00:11:32:00:00:20", "192.168.77.20", "nas", "Synology Incorporated", "File / NAS Server"),
    ("3c:22:fb:00:00:40", "192.168.77.40", "annas-iphone",
     "Google Nest / Nest Wifi / Google Wifi Router", "iPhone / iPad"),
    ("04:d9:f5:00:00:50", "192.168.77.50", "DESKTOP-AB12CD3", "Asus", "Router / Gateway"),
)
# (mac, column, what the first start makes of it)
_CORRECTED = (
    (_DEVICES[2][0], "vendor", "Apple"),
    (_DEVICES[3][0], "device_type", "Windows PC"),
)
_SETTINGS = {
    "alert_rules/new_device/enabled": False,       # default on, switched off
    "alert_rules/packet_loss/enabled": True,       # default off, switched on
    "alerts/model_v3_switch_reset_done": True,
    "alerts/sensitivity": "balanced",
    "notif/toast_enabled": True,
    "notif/webhook_url": "https://example.invalid/hook",
    "ui/theme": "Arctic Clean",
    "traffic/monthly_cap_gb": 500,
}
# What the user typed or chose. The app may correct the other columns.
_USER_COLUMNS = ("mac", "custom_name", "room", "notes", "is_pinned", "is_authorized",
                 "alert_opt_in", "first_seen")
# Rows the app itself rewrites.
_LIVING_TABLES = {"meta", "sqlite_sequence", "known_device", "device_ip_history", "alert_fired"}


def _rows(db: Path, sql: str) -> list[list]:
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        return [list(r) for r in con.execute(sql).fetchall()]
    finally:
        con.close()


def take_note(db: Path, settings: dict) -> dict:
    tables = [r[0] for r in _rows(db, "SELECT name FROM sqlite_master WHERE type='table'")]
    return {
        "tables": {t: _rows(db, f'SELECT * FROM "{t}"') for t in tables if t not in _LIVING_TABLES},
        "devices": _rows(db, f"SELECT {', '.join(_USER_COLUMNS)} FROM known_device ORDER BY mac"),
        "alerts": _rows(db, "SELECT id, ts, rule_name, host, message, acked_ts FROM alert_fired ORDER BY id"),
        "settings": settings,
    }


def compare(before: dict, after: dict) -> list[str]:
    """What the update lost, changed or announced. Empty = a clean update."""
    problems = []
    for table, rows in before["tables"].items():
        now = {json.dumps(r) for r in after["tables"].get(table, [])}
        lost = [r for r in rows if json.dumps(r) not in now]
        if lost:
            problems.append(f"{table}: {len(lost)} of {len(rows)} rows lost or changed, e.g. {lost[0]}")
    now_devices = {r[0]: r for r in after["devices"]}
    for row in before["devices"]:
        if now_devices.get(row[0]) != row:
            problems.append(f"device changed: {row} -> {now_devices.get(row[0])}")
    kept = {r[0]: r for r in after["alerts"]}
    for row in before["alerts"]:
        if kept.get(row[0]) != row:
            problems.append(f"alert changed: {row} -> {kept.get(row[0])}")
    old_ids = {r[0] for r in before["alerts"]}
    problems += [f"new alert after the update: {r[2]} on {r[3]}: {r[4]}"
                 for r in after["alerts"] if r[0] not in old_ids]
    for key, value in before["settings"].items():
        if after["settings"].get(key) != value:
            problems.append(f"setting changed: {key}: {value!r} -> {after['settings'].get(key)!r}")
    return problems


def not_corrected(db: Path) -> list[str]:
    """The stored devices that the new version still calls what the old one did."""
    problems = []
    for mac, column, right in _CORRECTED:
        found = _rows(db, f"SELECT {column} FROM known_device WHERE mac = '{mac}'")
        if found != [[right]]:
            problems.append(f"{mac} was not corrected: {column} is {found}, not {right!r}")
    return problems


def _read_settings() -> dict:
    from PyQt6.QtCore import QSettings
    qs = QSettings("NetSentinel", "NetSentinel")
    return {key: qs.value(key, None, type=type(value)) for key, value in _SETTINGS.items()}


def seed(source: Path, db: Path) -> None:
    sys.path.insert(0, str(source))
    from modules.metric_store import MetricStore
    from PyQt6.QtCore import QSettings

    store, now = MetricStore(db), int(time.time())
    for mac, ip, hostname, vendor, kind in _DEVICES:
        store.upsert_known_device(mac, ip, hostname, vendor, kind, True, ts=now - 2 * _DAY)
    store.update_device_ha_info(_DEVICES[1][0], custom_name="Family NAS", room="Office",
                                notes="do not unplug", is_pinned=True)
    store.set_device_alert_opt_in(_DEVICES[1][0], True)
    for step in range(200):
        ts = now - 2 * _DAY + step * 600
        hosts = [d[1] for d in _DEVICES] + ["8.8.8.8", "1.1.1.1"]
        store.record_availability_cycle(
            [{"host": h, "rtt_ms": 5.0 + step % 7, "ts": ts} for h in hosts],
            [{"ip": h, "state": "UP", "rtt_ms": 5.0 + step % 7, "ts": ts} for h in hosts])
    store.record_alert_fired("Host Down", _DEVICES[2][1], "CRITICAL", "went offline",
                             ts=now - 3 * 3600, rule_type="HOST_DOWN")
    acked = store.record_alert_fired("ARP Spoof Detected", _DEVICES[0][1], "CRITICAL", "two owners",
                                     ts=now - 7200, rule_type="ARP_SPOOF")
    store.acknowledge_alert(acked, comment="known")
    for day in range(5):
        store.record_speed_test(250 + day, 40, 12, "Server", "Stockholm", "SE", ts=now - day * _DAY)
    row = store.upsert_cve_lifecycle("CVE-2023-38408", "OpenSSH 8.9", _DEVICES[1][1], 9.8, "CRITICAL", "x")
    store.update_cve_state(row, "Accepted", "me", "fine")
    # As v2.8.0 left it: its users can update straight to any later version, so stored devices are
    # corrected on the way. v2.9.1 did that at its own first start, before these rows were written.
    store.set_meta("identity_reenrich_generation", "1")
    store.close()

    qs = QSettings("NetSentinel", "NetSentinel")
    for key, value in _SETTINGS.items():
        qs.setValue(key, value)
    qs.sync()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("step", choices=("seed", "verify"))
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--note", type=Path, required=True)
    parser.add_argument("--source", type=Path, help="checkout of the old version (seed)")
    parser.add_argument("--throwaway", action="store_true", help="this machine's settings may be overwritten")
    args = parser.parse_args(argv)

    if args.step == "seed":
        if not args.throwaway or args.source is None:
            parser.error("seed needs --source and --throwaway")
        seed(args.source.resolve(), args.db)
        note = take_note(args.db, _read_settings())
        args.note.write_text(json.dumps(note), encoding="utf-8")
        print(f"seeded {args.db}: {sum(map(len, note['tables'].values()))} history rows")
        return 0

    before = json.loads(args.note.read_text(encoding="utf-8"))
    after = json.loads(json.dumps(take_note(args.db, _read_settings())))
    problems = compare(before, after) + not_corrected(args.db)
    print("\n".join(f"PROBLEM: {p}" for p in problems) or "OK: nothing lost, nothing overridden, no new alerts")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
