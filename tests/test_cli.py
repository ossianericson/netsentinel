"""Tests for cli.py — import, version string, exit codes, subcommand registration."""

import os
import subprocess
import sys
import tempfile
from importlib import import_module
from pathlib import Path

# The children below are real `python cli.py …` runs, so they do everything the CLI
# normally does — including configuring netsentinel_app.log (D4). conftest.py redirects
# LOCALAPPDATA with `setdefault`, which never overrides a real Windows value, so without
# this the suite writes a session header into the developer's own app-data directory on
# every run. Set explicitly, not via setdefault, for the same reason.
_SANDBOX_APPDATA = tempfile.mkdtemp(prefix="netsentinel-cli-tests-")
_UTF8_ENV = {
    **os.environ,
    "PYTHONIOENCODING": "utf-8",
    "LOCALAPPDATA": _SANDBOX_APPDATA,
    "XDG_CONFIG_HOME": _SANDBOX_APPDATA,
}


def test_cli_imports():
    cli = import_module("cli")
    assert hasattr(cli, "main")
    assert hasattr(cli, "_VERSION")


def test_version_string_is_semver():
    cli = import_module("cli")
    parts = cli._VERSION.split(".")
    assert len(parts) == 3, f"_VERSION must be X.Y.Z, got {cli._VERSION!r}"
    assert all(p.isdigit() for p in parts), f"Non-numeric version part in {cli._VERSION!r}"


def test_version_matches_app():
    """cli._VERSION must stay in sync with app.py's setApplicationVersion."""
    cli = import_module("cli")
    app_src = (Path(__file__).parent.parent / "app.py").read_text(encoding="utf-8")
    assert f'setApplicationVersion("{cli._VERSION}")' in app_src, (
        f"cli._VERSION={cli._VERSION!r} not found in app.py — run bump_version.py"
    )


def test_log_without_targets_prints_the_probe_settings_targets(monkeypatch, tmp_path, capsys):
    """`cli log` with no --targets printed ', '.join(None) and died with a TypeError
    once the hard-coded default moved to the probe settings (PR #57)."""
    import argparse
    import signal

    from modules import network_logger
    from modules.probe_settings import DEFAULTS

    cli = import_module("cli")
    monkeypatch.setattr("modules.app_paths.get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(network_logger.NetworkLogger, "start", lambda self, **_: None)
    monkeypatch.setattr(network_logger.NetworkLogger, "is_running", lambda self: False)
    monkeypatch.setattr(signal, "signal", lambda *_: None)
    args = argparse.Namespace(targets=None, output=str(tmp_path / "log.csv"), interval=60,
                              jitter=False, dns=False, http=False, arp=False, quiet=True)
    cli.cmd_log(args)
    line = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("Targets:"))
    assert [t.strip() for t in line.split(":", 1)[1].split(",")] == list(DEFAULTS.ping_hosts)


def test_help_exits_zero():
    result = subprocess.run(
        [sys.executable, "cli.py", "--help"],
        capture_output=True,
        text=True,
        env=_UTF8_ENV,
    )
    assert result.returncode == 0
    assert "netsentinel" in result.stdout.lower()


def test_version_flag():
    result = subprocess.run(
        [sys.executable, "cli.py", "--version"],
        capture_output=True,
        text=True,
        env=_UTF8_ENV,
    )
    assert result.returncode == 0
    cli = import_module("cli")
    assert cli._VERSION in result.stdout


def test_all_subcommands_registered():
    result = subprocess.run(
        [sys.executable, "cli.py", "--help"],
        capture_output=True,
        text=True,
        env=_UTF8_ENV,
    )
    for cmd in ("scan", "diagnose", "log", "ports", "check-endpoints", "cloud-metadata", "log-chart"):
        assert cmd in result.stdout, f"Subcommand {cmd!r} missing from --help output"


def test_unknown_subcommand_exits_nonzero():
    result = subprocess.run(
        [sys.executable, "cli.py", "does-not-exist"],
        capture_output=True,
        text=True,
        env=_UTF8_ENV,
    )
    assert result.returncode != 0


def test_scan_help_exits_zero():
    result = subprocess.run(
        [sys.executable, "cli.py", "scan", "--help"],
        capture_output=True,
        text=True,
        env=_UTF8_ENV,
    )
    assert result.returncode == 0
    assert "--format" in result.stdout
    assert "--output" in result.stdout


def test_diagnose_prints_the_dns_leak_verdict_not_a_tick(monkeypatch, capsys):
    """Regression: a DNS leak test that could not run printed "✔ No leak"."""
    import argparse
    import cli
    from modules import network_diagnostics as nd
    leak = nd.DnsLeakResult(not_testable=True, plain_verdict="Could not test for a DNS leak.")
    monkeypatch.setattr(nd, "scan", lambda *a, **kw: nd.DiagnosticsResult(dns_leak=leak))
    cli.cmd_diagnose(argparse.Namespace(output=None, format="text", verbose=False, quiet=False))
    out = capsys.readouterr().out
    assert "Could not test for a DNS leak." in out
    assert "No leak" not in out
