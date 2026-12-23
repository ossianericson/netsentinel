"""
Plugin System — lightweight extensible check engine.

Scans a plugins directory for .py files. Each plugin must expose:

    PLUGIN_META = {
        "name":        "My Plugin",
        "version":     "1.0.0",
        "description": "What it checks",
        "author":      "Your Name",
        "tags":        ["cloud", "AD", "ICS"],   # optional
    }

    def run(devices: list, **kwargs) -> PluginResult:
        ...

Plugin search order (first found wins):
  1. Sibling `plugins/` folder next to the executable / app.py
  2. ~/.config/NetSentinel/plugins/

A bundled example plugin is written to the plugins/ folder on first run
so users have a working template to copy.

Public API:
    load_plugins()              -> List[PluginInfo]
    run_plugin(info, devices)   -> PluginResult
    plugins_dir()               -> Path
"""

from __future__ import annotations

import ast as _ast
import importlib.util
import inspect as _inspect
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from modules.app_paths import beside_the_program

try:
    from modules.utils import is_store_app as _is_store_app
    from modules.utils import get_app_data_dir as _get_app_data_dir
except ImportError:
    def _is_store_app() -> bool:  # type: ignore[misc]
        return False
    def _get_app_data_dir() -> Path:  # type: ignore[misc]
        return Path.home() / ".config" / "NetSentinel"


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class PluginResult:
    plugin_name: str
    findings:    List[str] = field(default_factory=list)
    risk_level:  str = "LOW"           # LOW / MEDIUM / HIGH / CLEAN / CRITICAL
    raw_data:    Dict[str, Any] = field(default_factory=dict)
    error:       str = ""

    @property
    def plain_verdict(self) -> str:
        if self.error:
            return f"[{self.plugin_name}] Error: {self.error}"
        if not self.findings:
            return f"[{self.plugin_name}] No findings."
        return f"[{self.plugin_name}] {self.risk_level} — " + "; ".join(self.findings[:3])


@dataclass
class PluginInfo:
    name:        str
    version:     str
    description: str
    author:      str
    tags:        List[str]
    path:        Path
    api_version: str = ""
    _run_fn:     Optional[Callable] = field(default=None, repr=False)

    @property
    def tag_str(self) -> str:
        return ", ".join(self.tags) if self.tags else "—"


# ── Plugin directory ─────────────────────────────────────────────────────────

_plugins_dir_cache: Optional[Path] = None
_EXAMPLE = "example_open_ports_report.py"


def plugins_dir() -> Path:
    """Return the active plugins directory, creating it if needed.

    Search order:
    1. Sibling ``plugins/`` next to the exe / app.py (portable / dev installs)
    2. ``get_app_data_dir() / "plugins"`` — writable user dir (matches where
       the plugin wizard and .nspkg installer write new plugins)

    Result is cached after the first successful resolution to avoid repeated
    mkdir() calls on every plugin API invocation.
    """
    global _plugins_dir_cache
    if _plugins_dir_cache is not None:
        return _plugins_dir_cache

    # Next to exe/app.py. A folder that holds only the example is not in use: a start as
    # administrator made it, and nothing can be added to it from a normal start.
    candidate = beside_the_program(
        "plugins", in_use=lambda d: any(p.name != _EXAMPLE for p in d.glob("*.py")))
    if candidate and not candidate.exists():
        try:
            candidate.mkdir(parents=True, exist_ok=True)
        except OSError:
            candidate = None

    # Fallback: use the same AppData location the wizard writes to, so
    # user-created plugins are always visible to the loader.
    if not candidate or not candidate.exists():
        candidate = _get_app_data_dir() / "plugins"
        candidate.mkdir(parents=True, exist_ok=True)

    _plugins_dir_cache = candidate
    return candidate


def _ensure_example_plugin(directory: Path) -> None:
    """Write the bundled example plugin if the directory is empty."""
    if any(directory.glob("*.py")):
        return
    example = directory / _EXAMPLE
    example.write_text(
        '''\
"""
Example NetSentinel Plugin — Open Port Reporter
================================================
Scans the scan results for devices with high-risk ports open and
reports them in a structured way.

Copy this file, rename it, and modify run() to build your own check.
"""

PLUGIN_META = {
    "name":        "Open Port Reporter",
    "version":     "1.0.0",
    "description": "Lists all devices with HIGH-risk ports open (Telnet, RDP, VNC, SMB, MQTT).",
    "author":      "NetSentinel built-in example",
    "tags":        ["ports", "risk"],
    "api_version": "1",
}

HIGH_RISK = {23: "Telnet", 445: "SMB", 1883: "MQTT", 3389: "RDP", 5900: "VNC", 7547: "CWMP"}


def run(devices, **kwargs):
    from modules.plugin_system import PluginResult
    findings = []
    raw = {}
    for device in devices:
        ip = getattr(device, "ip", None) or (device.get("ip") if isinstance(device, dict) else "?")
        ports = getattr(device, "open_ports", None) or (device.get("open_ports", []) if isinstance(device, dict) else [])
        hit = []
        for p in ports:
            pnum = p if isinstance(p, int) else (p.get("port") if isinstance(p, dict) else getattr(p, "port", 0))
            if pnum in HIGH_RISK:
                hit.append(f"{pnum}/{HIGH_RISK[pnum]}")
        if hit:
            findings.append(f"{ip}: {', '.join(hit)}")
            raw[ip] = hit

    risk = "HIGH" if findings else "CLEAN"
    return PluginResult(
        plugin_name=PLUGIN_META["name"],
        findings=findings,
        risk_level=risk,
        raw_data=raw,
    )
''',
        encoding="utf-8",
    )


# ── Scan plugin validator ─────────────────────────────────────────────────────

def validate_scan_plugin(path: Path) -> List[str]:
    """Validate a scan plugin file.

    Checks:
      1. File is readable and has valid Python syntax.
      2. Module imports without errors.
      3. ``PLUGIN_META`` is present and a dict with required keys.
      4. ``PLUGIN_META`` has an ``api_version`` key (advisory warning if absent).
      5. ``run()`` is present, callable, and accepts ``(devices, **kwargs)``.

    Returns a list of issue strings.  An empty list means all checks pass.
    """
    issues: List[str] = []

    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"Cannot read file: {exc}"]

    try:
        _ast.parse(source, filename=str(path))
    except SyntaxError as exc:
        return [f"Syntax error at line {exc.lineno}: {exc.msg}"]

    try:
        spec = importlib.util.spec_from_file_location(f"_scan_validate_{path.stem}", path)
        if spec is None or spec.loader is None:
            return ["Cannot create module spec — file may not be a valid Python module."]
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[attr-defined]
    except Exception as exc:
        return [f"Import/runtime error: {exc}"]

    meta = getattr(mod, "PLUGIN_META", None)
    if meta is None:
        issues.append("PLUGIN_META dict is missing — scan plugins must declare PLUGIN_META.")
    elif not isinstance(meta, dict):
        issues.append(f"PLUGIN_META must be a dict, got {type(meta).__name__}.")
    else:
        for key in ("name", "version", "description"):
            if key not in meta:
                issues.append(f"PLUGIN_META is missing required key: '{key}'.")
        if "api_version" not in meta:
            issues.append(
                "PLUGIN_META is missing 'api_version'. "
                "Add: \"api_version\": \"1\"."
            )

    run_fn = getattr(mod, "run", None)
    if run_fn is None:
        issues.append("run() function is missing — scan plugins must define run(devices, **kwargs).")
    elif not callable(run_fn):
        issues.append("run is defined but is not callable.")
    else:
        try:
            sig = _inspect.signature(run_fn)
            params = list(sig.parameters.values())
            positional = [
                p for p in params
                if p.kind in (
                    _inspect.Parameter.POSITIONAL_ONLY,
                    _inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )
            ]
            has_var_keyword = any(
                p.kind == _inspect.Parameter.VAR_KEYWORD for p in params
            )
            if not positional:
                issues.append(
                    "run() must accept at least one positional argument: run(devices, **kwargs)."
                )
            if not has_var_keyword:
                issues.append("run() must accept **kwargs: run(devices, **kwargs).")
        except (TypeError, ValueError) as exc:
            issues.append(f"run() signature could not be inspected: {exc}.")

    return issues


# ── Loader ────────────────────────────────────────────────────────────────────

def load_plugins() -> List[PluginInfo]:
    """
    Discover and import all .py plugins from the plugins directory.
    Returns a list of PluginInfo objects (already imported, ready to run).
    """
    directory = plugins_dir()
    _ensure_example_plugin(directory)

    plugins: List[PluginInfo] = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                f"netsentinel_plugin_{path.stem}", path
            )
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)          # type: ignore[attr-defined]

            meta = getattr(mod, "PLUGIN_META", {})
            run_fn = getattr(mod, "run", None)
            if not callable(run_fn):
                continue

            plugins.append(PluginInfo(
                name        = str(meta.get("name",        path.stem)),
                version     = str(meta.get("version",     "?")),
                description = str(meta.get("description", "")),
                author      = str(meta.get("author",      "Unknown")),
                tags        = list(meta.get("tags",        [])),
                path        = path,
                api_version = str(meta.get("api_version", "")),
                _run_fn     = run_fn,
            ))
        except Exception:
            # Record broken plugin with error info
            plugins.append(PluginInfo(
                name=path.stem, version="?", description="Failed to load",
                author="?", tags=[], path=path, _run_fn=None,
            ))
    return plugins


def run_plugin(info: PluginInfo, devices: list, **kwargs) -> PluginResult:
    """Execute a loaded plugin against a device list."""
    if _is_store_app():
        return PluginResult(
            plugin_name=info.name,
            error=(
                "Plugin execution is disabled in the Microsoft Store build. "
                "Download the direct installer from GitHub to use the full plugin system."
            ),
        )
    if info._run_fn is None:
        return PluginResult(
            plugin_name=info.name,
            error="Plugin failed to load — check the file for syntax errors.",
        )
    try:
        result = info._run_fn(devices, **kwargs)
        if not isinstance(result, PluginResult):
            return PluginResult(
                plugin_name=info.name,
                error=f"Plugin returned {type(result).__name__} instead of PluginResult.",
            )
        return result
    except Exception:
        return PluginResult(
            plugin_name=info.name,
            error=traceback.format_exc(limit=5),
        )
