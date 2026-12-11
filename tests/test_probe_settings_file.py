"""A2: probe-settings.json holds only the fields that differ from the defaults.

Data contract (Probe Targets audit 2026-12-11, F3/A2): ``{"format": 2, <changed fields>}``.
The v2.6.2 file (all 14 fields, no ``format`` key) still loads unchanged; the next Save
writes the sparse form. A newer ``format`` is refused rather than half-read.
"""
import json
from dataclasses import replace

import pytest

from modules import probe_settings as ps
from modules.probe_settings import (
    DEFAULTS,
    load_probe_settings,
    read_probe_settings,
    save_probe_settings,
    settings_fields,
)

_PING_ONLY = replace(DEFAULTS, ping_hosts=("192.0.2.21", "192.0.2.22"))


@pytest.fixture
def appdata(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    return tmp_path


def _written(appdata):
    return json.loads((appdata / "probe-settings.json").read_text(encoding="utf-8"))


def test_save_writes_only_changed_fields(appdata):
    save_probe_settings(_PING_ONLY)
    assert _written(appdata) == {"format": 2, "ping_hosts": "192.0.2.21, 192.0.2.22"}


def test_saving_the_defaults_writes_no_fields(appdata):
    save_probe_settings(DEFAULTS)
    assert _written(appdata) == {"format": 2}
    assert load_probe_settings() == DEFAULTS


def test_sparse_file_round_trips(appdata):
    save_probe_settings(_PING_ONLY)
    assert load_probe_settings() == _PING_ONLY


def test_v262_full_file_still_loads(appdata):
    full = settings_fields(_PING_ONLY)
    (appdata / "probe-settings.json").write_text(json.dumps(full), encoding="utf-8")
    assert load_probe_settings() == _PING_ONLY


def test_a_changed_default_reaches_a_user_who_customised_one_field(appdata, monkeypatch):
    save_probe_settings(_PING_ONLY)
    new_defaults = replace(DEFAULTS, leak_domain="leak.example.org")
    monkeypatch.setattr(ps, "DEFAULTS", new_defaults)
    loaded = load_probe_settings()
    assert loaded.leak_domain == "leak.example.org"
    assert loaded.ping_hosts == _PING_ONLY.ping_hosts


@pytest.mark.parametrize("fmt", [3, "2", None])
def test_unknown_format_is_refused(appdata, fmt):
    path = appdata / "probe-settings.json"
    path.write_text(json.dumps({"format": fmt, "ping_hosts": "192.0.2.1"}), encoding="utf-8")
    with pytest.raises(ValueError):
        read_probe_settings(path)
    assert load_probe_settings() == DEFAULTS


def test_unknown_field_is_refused(appdata):
    path = appdata / "probe-settings.json"
    path.write_text(json.dumps({"format": 2, "ping_host": "192.0.2.1"}), encoding="utf-8")
    with pytest.raises(ValueError):
        read_probe_settings(path)


# ── A1: one settings source, read once per file change; a damaged file is loud ──

def _count_reads(monkeypatch):
    reads = []
    real = ps.read_probe_settings
    monkeypatch.setattr(ps, "read_probe_settings", lambda path: reads.append(path) or real(path))
    return reads


def test_unchanged_file_is_read_once(appdata, monkeypatch):
    save_probe_settings(_PING_ONLY)
    reads = _count_reads(monkeypatch)
    for _ in range(5):
        assert load_probe_settings() == _PING_ONLY
    assert len(reads) == 1


def test_a_save_is_seen_by_the_next_load(appdata):
    save_probe_settings(_PING_ONLY)
    assert load_probe_settings() == _PING_ONLY
    other = replace(DEFAULTS, ping_hosts=("192.0.2.31", "192.0.2.32"))   # same file size
    save_probe_settings(other)
    assert load_probe_settings() == other


def test_an_outside_edit_is_seen_by_the_next_load(appdata):
    save_probe_settings(_PING_ONLY)
    assert load_probe_settings() == _PING_ONLY
    (appdata / "probe-settings.json").write_text(
        json.dumps({"format": 2, "dns_name": "lookup.example.org"}), encoding="utf-8")
    assert load_probe_settings().dns_name == "lookup.example.org"


def test_missing_file_is_the_defaults_and_status_ok(appdata):
    assert load_probe_settings() == DEFAULTS
    assert ps.probe_settings_status().ok


def test_damaged_file_warns_once_and_reports_status(appdata, caplog):
    (appdata / "probe-settings.json").write_text("{not json", encoding="utf-8")
    with caplog.at_level("WARNING", logger="modules.probe_settings"):
        for _ in range(3):
            assert load_probe_settings() == DEFAULTS
    warnings = [r for r in caplog.records if r.name == "modules.probe_settings"]
    assert len(warnings) == 1
    status = ps.probe_settings_status()
    assert not status.ok
    assert "defaults" in status.message
    assert "Expecting" not in status.message    # raw parser text stays out of the UI (RULE-A2)
    assert "Expecting" in status.detail


def test_saving_over_a_damaged_file_clears_the_status(appdata):
    (appdata / "probe-settings.json").write_text("{not json", encoding="utf-8")
    load_probe_settings()
    save_probe_settings(_PING_ONLY)
    assert load_probe_settings() == _PING_ONLY
    assert ps.probe_settings_status().ok
