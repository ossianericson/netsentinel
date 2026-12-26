"""A full disk or a locked database must not end a monitor that runs day and night (trust work, session 27).

An unhandled error in something a timer of the window calls closes the app. In v2.8.0 that was
App Traffic (every ten seconds), every hardware plugin that is logged (every minute) and the
escalation of an alert.
"""
from __future__ import annotations

import ast
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

REPO = Path(__file__).resolve().parent.parent


def _full(*_a, **_k):
    raise sqlite3.OperationalError("database or disk is full")


@pytest.mark.parametrize("call", [
    lambda sp, store: sp.record_app_traffic_samples(store, [{"mac": "a"}]),
    lambda sp, store: sp.record_plugin_snapshot(store, "Router", {"a": 1}),
])
def test_a_reading_that_cannot_be_stored_is_lost_and_nothing_else(call, caplog):
    from modules import scan_persistence as sp
    store = NS(record_app_traffic_samples=_full, record_plugin_snapshot=_full)
    call(sp, store)
    assert "disk is full" in caplog.text, "the log must say why the history has a gap"


def test_app_traffic_survives_a_full_disk():
    pytest.importorskip("PyQt6")
    from ui.tabs import TabBuilderMixin
    sample = {"mac": "a", "label": "b", "category": "c", "app": "d", "bytes_total": 1, "window_s": 10}
    TabBuilderMixin._on_app_traffic_sample(NS(_store=NS(record_app_traffic_samples=_full)), [sample])


def _escalation(rows, mark=lambda _id: None, delivers=True):
    import app
    sent_to: list = []
    policy = NS(notify_channels=["phone"])
    alerts = NS(check_escalations=lambda _store: [{"alert_row": r, "policy": policy} for r in rows()])
    router = NS(dispatch_escalation=lambda alert, channel: (sent_to.append((alert.message, channel)), delivers)[1])
    sent: set = set()
    store = NS(mark_alert_escalated=mark)
    return lambda: app._escalate_unread(alerts, store, router, sent), sent_to


def test_an_escalation_goes_out_once_when_the_history_cannot_be_written():
    pytest.importorskip("PyQt6")
    tick, sent_to = _escalation(lambda: [{"id": 7, "message": "Host NAS is down"}], mark=_full)
    for _minute in range(5):
        tick()
    assert sent_to == [("[ESCALATED] Host NAS is down", "phone")]


def test_an_escalation_that_was_not_delivered_is_tried_again():
    pytest.importorskip("PyQt6")
    tick, sent_to = _escalation(lambda: [{"id": 7, "message": "x"}], delivers=False)
    tick()
    tick()
    assert len(sent_to) == 2


def test_two_rules_for_one_alert_both_go_out():
    pytest.importorskip("PyQt6")
    tick, sent_to = _escalation(lambda: [{"id": 7, "message": "x"}, {"id": 7, "message": "x"}])
    tick()
    tick()
    assert len(sent_to) == 2


# ── What the user changes ────────────────────────────────────────────────────

@pytest.fixture
def said(monkeypatch):
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication
    from ui.widgets import toast
    app = QApplication.instance() or QApplication([])
    out: list = []
    monkeypatch.setattr(toast.ToastManager, "show", lambda text, *a, **k: out.append(text))
    yield out
    del app


def test_a_cve_change_that_is_not_stored_is_told(said, monkeypatch):
    from PyQt6.QtWidgets import QDialog
    from ui.pages import cve_page
    refreshed = []
    host = NS(_store=NS(), _refresh=lambda: refreshed.append(1))
    monkeypatch.setattr(cve_page, "update_cve_state", _full)
    monkeypatch.setattr(cve_page, "_StateDialog", lambda **k: NS(state="fixed", owner="", notes=""))
    monkeypatch.setattr(cve_page, "run_dialog", lambda _dlg: QDialog.DialogCode.Accepted)
    cve_page.CvePage._change_state(host, {"id": 1, "cve_id": "CVE-1", "state": "new", "owner": "", "notes": ""})
    assert len(said) == 1 and said[0].startswith("Could not save the state of CVE-1") and refreshed


def test_an_import_that_is_not_stored_is_not_counted_as_imported(said, monkeypatch):
    from modules.cve_lookup import CVELookupResult
    from ui.pages import cve_page
    monkeypatch.setattr(cve_page, "upsert_cve_lifecycle", _full)
    text: list = []
    cve = NS(cve_id="CVE-1", cvss_score=9.8, severity="CRITICAL", description="x")
    result = CVELookupResult("OpenSSH 7.4", cves=[cve])
    host = NS(_store=NS(), _import_results=[], _import_host="192.168.1.2", _refresh=lambda: None,
              _status_lbl=NS(setText=text.append), _btn_import=NS(setEnabled=lambda _x: None, setText=lambda _x: None))
    cve_page.CvePage._on_import_result(host, "OpenSSH 7.4", result)
    cve_page.CvePage._on_import_finished(host)
    assert "database did not accept" in text[-1] and not text[-1].startswith("Imported")


def test_a_snapshot_that_is_not_stored_is_not_captured(said, monkeypatch):
    from ui.pages import baseline_page
    monkeypatch.setattr(baseline_page, "_store_snapshot", _full)
    monkeypatch.setattr(baseline_page, "build_snapshot_from_scan", lambda *a, **k: None)
    monkeypatch.setattr(baseline_page, "devices_from_discovery", lambda *a: [])
    seen: list = []
    host = NS(_store=NS(get_known_devices=lambda: []), _on_scan_error=seen.append)
    result = NS(error="", not_testable=False, not_testable_reason="", devices=[1])
    baseline_page.BaselinePage._on_scan_done(host, result, "")
    assert len(seen) == 1 and isinstance(seen[0], sqlite3.OperationalError)


def test_alerts_that_could_not_be_acknowledged_are_not_reported_as_done(said):
    from ui.pages.notif_alert_history import _NotifAlertHistoryMixin
    told: list = []
    host = NS(_store=NS(acknowledge_alerts=_full), _selected_alert_ids=lambda: [1, 2],
              _alert_history_table=NS(clearSelection=lambda: None), _refresh_alert_history=lambda: None,
              alert_acknowledged=NS(emit=lambda: told.append(1)))
    _NotifAlertHistoryMixin._bulk_acknowledge(host)
    assert len(said) == 1 and said[0].startswith("Could not save the acknowledgement") and not told


def test_a_device_edit_that_is_not_stored_stays_open(said, monkeypatch):
    from ui.widgets import device_detail_pane as pane
    monkeypatch.setattr(pane, "update_device_ha_info", _full)
    closed: list = []
    field = NS(text=lambda: "NAS", toPlainText=lambda: "")
    host = NS(_name=field, _tags=field, _notes=field, _store=NS(), _mac="a", _old_name="",
              accept=lambda: closed.append(1))
    dialog = next(c for c in vars(pane).values() if isinstance(c, type) and "_save" in vars(c))
    dialog._save(host)
    assert len(said) == 1 and not closed


# ── The files the user made ──────────────────────────────────────────────────

class _Full:
    """``open`` on a disk with room for ten characters: a plain write leaves half a file behind."""

    def __init__(self, real):
        self._real = real

    def __call__(self, file, mode="r", *a, **k):
        out = self._real(file, mode, *a, **k)
        if "w" not in mode or "/dev/" in str(file):
            return out
        write = out.write

        class Handle:
            def __getattr__(self, name):
                return getattr(out, name)

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                out.close()

            def write(self, text):
                write(text[:10])
                raise OSError(28, "No space left on device")
        return Handle()


@pytest.fixture
def full_disk(monkeypatch, tmp_path):
    """Everything that is written from now on hits a full disk."""
    import builtins
    import io
    for name in ("automation_hooks", "topology_layout", "trigger_expression", "wifi_heatmap", "utils"):
        monkeypatch.setattr(f"modules.{name}.get_app_data_dir", lambda: tmp_path)

    def fill():
        full = _Full(builtins.open)
        monkeypatch.setattr(builtins, "open", full)
        monkeypatch.setattr(io, "open", full)         # what Path.write_text calls
    return fill


def _triggers():
    from modules.trigger_expression import TriggerRule, load_rules, new_rule_id, save_rules
    rule = TriggerRule(id=new_rule_id(), name="Mine", expression="1 == 1", severity="CRITICAL",
                       cooldown_s=300, description="")
    return lambda n: save_rules([rule] * n), lambda: len(load_rules())


def _hooks():
    from modules.automation_hooks import AutomationEngine, AutomationRule

    def save(n):
        engine = AutomationEngine()
        for _ in range(n):
            engine.add_rule(AutomationRule(name="Mine"))
    return save, lambda: len(AutomationEngine().get_rules())


def _map_positions():
    from modules.topology_layout import NodePosition, load_layout, save_layout
    return (lambda n: save_layout("home", {str(i): NodePosition(str(i), 1.0, 2.0) for i in range(n)}),
            lambda: len(load_layout("home")))


def _survey():
    from modules.wifi_heatmap import HeatmapReading, HeatmapSurvey, load_survey, save_survey, surveys_dir

    def save(n):
        save_survey(HeatmapSurvey(name="Home", floor_plan_path="", readings=[HeatmapReading(0.1, 0.2, {"a": -50})] * n))
    return save, lambda: len(load_survey(surveys_dir() / "Home.json").readings)


def _device_baseline():
    from modules.utils import load_device_baseline, save_device_baseline
    return lambda n: save_device_baseline({str(i): {} for i in range(n)}), lambda: len(load_device_baseline())


@pytest.mark.parametrize("make", [_triggers, _hooks, _map_positions, _survey, _device_baseline],
                         ids=lambda f: f.__name__.strip("_"))
def test_what_the_user_made_survives_a_full_disk(make, full_disk, tmp_path):
    """v2.8.0 emptied the file first: one more trigger on a full disk, and all of them were gone."""
    save, count = make()
    save(3)
    assert count() == 3
    full_disk()
    try:
        save(5)
    except OSError:
        pass  # refused, as it should be; what is left is checked below
    assert count() == 3
    assert not list(tmp_path.rglob("*.tmp"))


def test_a_trigger_that_is_not_stored_is_told(said, monkeypatch):
    from ui.pages import trigger_builder_page as page
    monkeypatch.setattr(page, "save_rules", lambda _rules: (_ for _ in ()).throw(OSError(28, "No space left")))
    page.TriggerBuilderPage._store_rules(NS(_rules=[]))
    assert said == ["Could not save this change — the disk did not accept the change. It works until NetSentinel closes."]


def test_a_hook_that_is_not_stored_is_told_once(said, monkeypatch, tmp_path):
    from modules import automation_hooks as hooks
    from ui.pages.automation_page import AutomationPage
    monkeypatch.setattr(hooks, "get_app_data_dir", lambda: tmp_path)
    page = AutomationPage()
    monkeypatch.setattr(hooks, "write_whole", lambda *_a: (_ for _ in ()).throw(OSError(28, "No space left")))
    page._engine.add_rule(hooks.AutomationRule(name="Mine"))
    page._reload_table()
    page._reload_table()
    assert len(said) == 1 and "the disk did not accept the change" in said[0]


# ── Guard: no path from the window to a write without protection ─────────────

#: Run in a background job whose own error signal reports it.
_IN_A_WORKER = {"_reenrich_job", "_run_scheduled_speed_test_with_preference", "_tidy_up"}
#: Names that also belong to things that write nothing.
_ORDINARY = {"get", "set", "run", "start", "stop", "update", "add", "close", "record", "save", "clear",
             "remove", "delete", "load", "refresh", "reset", "check", "apply", "scan", "append", "write"}


def _functions(paths):
    """Every function, with names imported under another name put back."""
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        alias = {a.asname: a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
                 for a in n.names if a.asname}
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                node.id = alias.get(node.id, node.id)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield path, node


def _unprotected_calls(function, names) -> list:
    found: list = []

    def catches(handler) -> bool:
        return handler.type is None or bool(
            re.search(r"\b(Base)?Exception\b|sqlite3|OperationalError|DatabaseError", ast.unparse(handler.type)))

    def walk(node, safe):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and node is not function:
            return  # looked at by itself
        if isinstance(node, ast.Try):
            for child in node.body:
                walk(child, safe or any(map(catches, node.handlers)))
            for child in [c for h in node.handlers for c in h.body] + node.orelse + node.finalbody:
                walk(child, safe)
            return
        if isinstance(node, ast.Call) and not safe:
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name in names:
                found.append(name)
        for child in ast.iter_child_nodes(node):
            walk(child, safe)

    walk(function, False)
    return found


def test_no_way_from_the_window_to_a_database_write_is_unprotected():
    modules = sorted((REPO / "modules").rglob("*.py"))
    writers = {f.name for p, f in _functions([m for m in modules if m.name.startswith("metric_store")])
               if not f.name.startswith("_")
               and re.search(r"_execute_write|\.commit\(\)|executemany", ast.unparse(f))}
    assert {"record_alert_fired", "upsert_known_device", "record_rtt", "delete_snapshot"} <= writers
    # A module function that lets a writer's error through is a writer too, and so on.
    others = [f for p, f in _functions([m for m in modules if not m.name.startswith("metric_store")])
              if f.name not in _ORDINARY and not f.name.startswith("__")]
    caught = {f.name for f in others if f.name in writers and not _unprotected_calls(f, writers)}
    assert {"record_app_traffic_samples", "record_plugin_snapshot"} <= caught
    names = writers - caught
    while True:
        more = {f.name for f in others if f.name not in names | caught and _unprotected_calls(f, names)}
        if not more:
            break
        names |= more
    window = [*sorted((REPO / "ui").rglob("*.py")), REPO / "app.py"]
    bare = [f"{p.name}: {f.name} calls {', '.join(calls)}" for p, f in _functions(window)
            if f.name not in _IN_A_WORKER and (calls := _unprotected_calls(f, names))]
    assert not bare, bare
