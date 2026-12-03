"""Point every organisation/application QSettings at a throwaway INI file.

On Windows `QSettings("NetSentinel", "NetSentinel")` — and the no-argument
form, which uses the QCoreApplication names — hard-select NativeFormat, i.e.
the developer's real registry key (HKCU\\Software\\NetSentinel\\NetSentinel).
Qt has no switch for that: `setDefaultFormat(IniFormat)` is ignored by the
(organisation, application) constructor and `setPath()` has no effect on
NativeFormat (tests/test_qsettings_isolation.py). So the suite used to write
What's Wrong? history, plugin-health counters (3,497 stale `hardware/health/*`
keys by 2026-12) and other state into the developer's real settings.

`install()` replaces `PyQt6.QtCore.QSettings` with a subclass that turns those
constructor forms into `QSettings(IniFormat, scope, organisation, application)`
and points IniFormat at a temporary directory. Production modules bind the name
with `from PyQt6.QtCore import QSettings` when first imported, which under
pytest happens after conftest runs `install()`, so they all get the subclass.
Explicit-format and file-name constructors are left untouched: they never
reach the registry.

Imported by tests/conftest.py at import time, and by the subprocess children
(tests/_*_child.py), which run outside pytest and so never load conftest.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Dict, Optional

# A dict, not a rebound global: CodeQL models a global's store per definition
# and reports the run-once ``_INSTALLED = base`` as never read
# (py/unused-global-variable, RULE-LINT6) - the same fix as mac_registry's guard.
_INSTALLED: Dict[str, Path] = {}


def install(root: Optional[Path] = None) -> Path:
    """Redirect organisation/application QSettings under ``root``; returns the directory.

    Idempotent: a second call returns the first directory unchanged.
    """
    if "dir" in _INSTALLED:
        return _INSTALLED["dir"]
    from PyQt6 import QtCore

    real = QtCore.QSettings
    base = Path(root) if root is not None else Path(tempfile.mkdtemp(prefix="netsentinel-qsettings-"))
    base.mkdir(parents=True, exist_ok=True)
    real.setPath(real.Format.IniFormat, real.Scope.UserScope, str(base / "user"))
    real.setPath(real.Format.IniFormat, real.Scope.SystemScope, str(base / "system"))

    class HermeticQSettings(real):  # type: ignore[misc, valid-type]
        """QSettings whose registry-backed forms are redirected to INI files."""

        def __init__(self, *args, **kwargs):
            super().__init__(*_redirect(real, args, kwargs), **kwargs)

    HermeticQSettings.__name__ = "QSettings"
    HermeticQSettings.__qualname__ = "QSettings"
    QtCore.QSettings = HermeticQSettings
    _INSTALLED["dir"] = base
    return base


def _redirect(real, args: tuple, kwargs: dict) -> tuple:
    """Constructor arguments with any NativeFormat form rewritten to IniFormat."""
    from PyQt6.QtCore import QCoreApplication, QObject

    fmt_ini = real.Format.IniFormat
    rest = list(args)
    parent = []
    if rest and isinstance(rest[-1], QObject):
        parent = [rest.pop()]
    if "organization" in kwargs or "application" in kwargs:
        # Keyword form — normalise into positionals so the INI overload is chosen.
        org = kwargs.pop("organization", rest.pop(0) if rest and isinstance(rest[0], str) else "")
        app = kwargs.pop("application", "")
        return (fmt_ini, real.Scope.UserScope, org, app, *parent)
    if not rest:                                        # QSettings() / QSettings(parent)
        return (fmt_ini, real.Scope.UserScope,
                QCoreApplication.organizationName(), QCoreApplication.applicationName(), *parent)
    if all(isinstance(a, str) for a in rest) and len(rest) <= 2:
        if len(rest) == 2 and _looks_like_file(rest[0]):
            return tuple(args)                           # (fileName, format) — never the registry
        org, app = (rest + [""])[:2]
        return (fmt_ini, real.Scope.UserScope, org, app, *parent)
    if isinstance(rest[0], real.Scope):
        scope, names = rest[0], rest[1:]
        if not names:                                    # QSettings(scope)
            names = [QCoreApplication.organizationName(), QCoreApplication.applicationName()]
        org, app = (list(names) + [""])[:2]
        return (fmt_ini, scope, org, app, *parent)
    if isinstance(rest[0], real.Format) and rest[0] == real.Format.NativeFormat:
        return (fmt_ini, *rest[1:], *parent)
    return tuple(args)


def _looks_like_file(s: str) -> bool:
    return s.lower().endswith((".ini", ".conf")) or "/" in s or "\\" in s
