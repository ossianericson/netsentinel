"""
hub_helpers.py — Pure data-persistence and utility helpers extracted from hub_card.py.

No widget-level logic lives here — no Qt widget classes, no QPushButton, no QFrame.
Imported by hub_card.py to keep that file focused on widget implementations.
"""
from __future__ import annotations

import ast
import hashlib
import json
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from PyQt6.QtCore import QSettings

from ui.widgets.hub_plugin_template import _TEMPLATE
from ui import styles as _s

# _TEMPLATE is re-exported here for hub_card.py / plugin_guide.py / plugin_wizard_mixin.py
# and the plugin tests. Declaring it in __all__ marks the re-export as intentional so
# CodeQL/ruff don't flag the import as unused. hub_helpers is never used with
# `from hub_helpers import *`; all other helpers are imported explicitly by name.
__all__ = ["_TEMPLATE", "plugin_error_text"]

_SETTINGS_KEY      = "hardware/custom_scripts"
_SETTINGS_RESULT   = "hardware/last_result/{}"   # .format(path_hash)
_SETTINGS_INSTANCES = "hardware/instances"        # JSON list of instance dicts
_SETTINGS_CONFIG   = "hardware/config/{}"         # .format(instance_id) — CONFIG_SCHEMA values


def can_add_libraries() -> bool:
    """False in the installed app: it is built with the libraries it has. What pip installs into some
    other Python on the PC does not reach it. From source, pip installs into the Python that runs it."""
    return not getattr(sys, "frozen", False)


def missing_library_text(package: str) -> str:
    if can_add_libraries():
        return f"Missing library: {package}\nRun: pip install {package}"
    return (f"This plugin needs the library {package}, which the installed app does not contain. "
            "NetSentinel started from source can add it.")

# ── Helpers ───────────────────────────────────────────────────────────────────

def _path_hash(path: str) -> str:
    return hashlib.md5(path.encode()).hexdigest()[:12]


def _parse_dict_literal(node: ast.Dict) -> dict:
    """Shallow-parse an AST Dict literal into a plain Python dict.

    Keys must be string constants.  Values may be constants or nested dicts.
    Used to extract CONFIG_SCHEMA without importing the plugin.
    """
    result: dict = {}
    for k, v in zip(node.keys, node.values):
        if not isinstance(k, ast.Constant) or not isinstance(k.value, str):
            continue
        if isinstance(v, ast.Constant):
            result[k.value] = v.value
        elif isinstance(v, ast.Dict):
            inner: dict = {}
            for ik, iv in zip(v.keys, v.values):
                if isinstance(ik, ast.Constant) and isinstance(iv, ast.Constant):
                    inner[ik.value] = iv.value
            result[k.value] = inner
    return result


def _validate_script(path: str) -> tuple[bool, str, dict]:
    try:
        source = Path(path).read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source, filename=path)
    except SyntaxError as exc:
        return False, f"Syntax error: {exc}", {}
    except Exception as exc:
        return False, str(exc), {}

    top_names: dict[str, object] = {}
    func_names: set[str] = set()

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    if isinstance(node.value, ast.Constant):
                        top_names[target.id] = node.value.value
                    elif isinstance(node.value, ast.Dict):
                        top_names[target.id] = _parse_dict_literal(node.value)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_names.add(node.name)

    missing = ({"HARDWARE_NAME", "HARDWARE_TYPE", "get_info", "get_status"}
               - (set(top_names) | func_names))
    if missing:
        return False, f"Missing: {', '.join(sorted(missing))}", {}

    icon_path = str(top_names.get("ICON_PATH", ""))
    # Also look for icon.png / icon.jpg alongside the plugin file
    if not icon_path:
        for ext in ("icon.png", "icon.jpg", "icon.svg"):
            candidate = Path(path).parent / ext
            if candidate.exists():
                icon_path = str(candidate)
                break

    raw_schema = top_names.get("CONFIG_SCHEMA")
    config_schema = raw_schema if isinstance(raw_schema, dict) else {}

    return True, "OK", {
        "name":             str(top_names.get("HARDWARE_NAME", Path(path).stem)),
        "type":             str(top_names.get("HARDWARE_TYPE", "unknown")),
        "ip":               str(top_names.get("HARDWARE_IP", "")),
        "username":         str(top_names.get("USERNAME", "")),
        "description":      str(top_names.get("DESCRIPTION", "")),
        "credential_label": str(top_names.get("CREDENTIAL_LABEL", "Password")),
        "pypi_package":     str(top_names.get("PYPI_PACKAGE", "")),
        "icon_path":        icon_path,
        "config_schema":    config_schema,
    }


def _load_paths() -> list[str]:
    s = QSettings("NetSentinel", "NetSentinel")
    raw = s.value(_SETTINGS_KEY, [])
    if isinstance(raw, str):
        raw = [raw]
    return [p for p in (raw or []) if p]


def _save_paths(paths: list[str]) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(_SETTINGS_KEY, paths)


# ── Instance registry (P2-1 multi-instance) ───────────────────────────────────
# Each entry: {"id": str, "path": str, "ip": str, "name": str}
# "id" is a short UUID fragment used as the keyring key.

def _resolve_path(p: str) -> str:
    """Return a stable AppData copy path if *p* no longer exists (e.g. stale _MEI path)."""
    if Path(p).exists():
        return p
    try:
        from modules.utils import get_app_data_dir as _gad
        appdata_copy = _gad() / "plugins" / Path(p).name
        if appdata_copy.exists():
            return str(appdata_copy)
    except Exception:
        pass  # non-fatal — AppData lookup failure
    return p


def _load_instances() -> list[dict]:
    s = QSettings("NetSentinel", "NetSentinel")
    raw = s.value(_SETTINGS_INSTANCES, None)
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                # Resolve any stale paths (e.g. PyInstaller _MEI temp dirs that are gone)
                changed = False
                for inst in data:
                    resolved = _resolve_path(inst.get("path", ""))
                    if resolved != inst.get("path", ""):
                        inst["path"] = resolved
                        changed = True
                if changed:
                    _save_instances(data)

                # Auto-remove entries whose plugin file lives in a temp/pytest
                # directory.  Pytest artifacts escape into QSettings when tests
                # don't fully isolate their QSettings writes.  Real user plugins
                # on USB drives or network shares never have "pytest-of-" in
                # their path, so the pattern match is safe to apply silently.
                # Case-insensitive string comparison avoids relative_to() failures
                # on Windows when paths have mixed case or symlink components.
                import tempfile as _tf
                _tmp_str = str(Path(_tf.gettempdir()).resolve()).lower().replace("\\", "/")
                def _is_temp_artifact(inst: dict) -> bool:
                    p = Path(inst.get("path", ""))
                    p_str = str(p).lower().replace("\\", "/")
                    # Always remove pytest-generated temp paths, even if the file
                    # still exists (it may be a live test runner session).
                    if "pytest-of-" in p_str or "/pytest-" in p_str:
                        return True
                    if p.exists():
                        return False
                    # Remove any missing path that is under the system temp dir.
                    return p_str.startswith(_tmp_str)
                clean = [i for i in data if not _is_temp_artifact(i)]
                if len(clean) != len(data):
                    _save_instances(clean)
                    data = clean

                return data
        except Exception:
            pass  # corrupted QSettings value — fall through to migration path
    # Migrate from legacy custom_scripts list on first access
    legacy = _load_paths()
    if not legacy:
        return []
    instances = []
    for p in legacy:
        p = _resolve_path(p)  # resolve stale _MEI paths before saving
        ok, _, meta = _validate_script(p)
        instances.append({
            "id":   _path_hash(p)[:12],
            "path": p,
            "ip":   meta.get("ip", "") if ok else "",
            "name": meta.get("name", Path(p).stem) if ok else Path(p).stem,
        })
    _save_instances(instances)
    # Delete the legacy key now that instances have been promoted
    QSettings("NetSentinel", "NetSentinel").remove(_SETTINGS_KEY)
    return instances


def _save_instances(instances: list[dict]) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(
        _SETTINGS_INSTANCES, json.dumps(instances)
    )


_SETTINGS_USER = "hardware/user/{}"               # .format(instance_id) — the name to sign in with


def _load_user(instance_id: str) -> str:
    """The user name entered for this device, or "" for the one that the plugin comes with."""
    return str(QSettings("NetSentinel", "NetSentinel").value(_SETTINGS_USER.format(instance_id), "") or "")


def _save_user(instance_id: str, user: str) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(_SETTINGS_USER.format(instance_id), user)


def _instance_of(path: str, ip: str = "") -> dict:
    """The integration that uses this plugin file, of several the one at ``ip``; {} when there is none."""
    found = [i for i in _load_instances() if i.get("path") == path]
    return next((i for i in found if i.get("ip") == ip), found[0] if found else {})


def store_password(instance_id: str, ip: str, password: str) -> str:
    """Save it wherever a check looks: under the integration's own id first, then the address.
    Returns why the keychain did not take it, "" when it did.

    The fields on the card and on the device page saved it under the address alone. They said
    "Saved", and every check went on with the old one.
    """
    try:
        import keyring
        if instance_id:
            keyring.set_password("NetSentinel/plugin", instance_id, password)
        if ip:
            keyring.set_password("NetSentinel/hardware", ip, password)
        return ""
    except Exception as exc:
        return str(exc) or type(exc).__name__


def forget_password(instance_id: str, ip: str) -> None:
    """Delete every copy that a plugin might read."""
    import keyring
    for service, name in (("NetSentinel/plugin", instance_id), ("NetSentinel/hardware", ip),
                          ("NetSentinel/modem", ip), ("NetSentinel/mesh", ip)):
        try:
            keyring.delete_password(service, name)
        except Exception:
            pass  # nothing was saved there


@contextmanager
def lend_password(ip: str, password: str) -> Iterator[str]:
    """For the check of a typed password: saved wherever a plugin looks, and gone when the check is over.
    Gives the id to check with.

    A plugin asks for its own id first. Without one, two of them found what an older version had saved
    elsewhere, and that was checked instead. Under the address it is for plugins that know no id; what
    was saved there comes back, because it may be the only copy: a typing error had deleted it.
    """
    own_id, before = f"check-{uuid.uuid4().hex}", ""
    try:
        import keyring
        before = keyring.get_password("NetSentinel/hardware", ip) or ""
    except Exception:
        pass  # keyring unavailable — the plugin reads from its own field
    store_password(own_id, ip, password)
    try:
        yield own_id
    finally:
        for service, name, was in (("NetSentinel/plugin", own_id, ""), ("NetSentinel/hardware", ip, before)):
            try:
                import keyring
                if was:
                    keyring.set_password(service, name, was)
                else:
                    keyring.delete_password(service, name)
            except Exception:
                pass  # nothing was saved there


def _adopt_credentials(instance_id: str, saved_under: str) -> None:
    """Give an instance what the credential dialog saved under the id that path and address make.

    The two differ once the device has another address or the plugin file has moved, and a check asks
    for its own id first: it would go on with the old password.
    """
    if instance_id == saved_under:
        return
    _save_user(instance_id, _load_user(saved_under))
    try:
        import keyring
        password = keyring.get_password("NetSentinel/plugin", saved_under)
        if password:
            keyring.set_password("NetSentinel/plugin", instance_id, password)
    except Exception:
        pass  # keyring unavailable — the dialog could not save anything either


def _instance_id(path: str, ip: str) -> str:
    """Stable ID for a (path, ip) pair — used as keyring key."""
    import hashlib
    return hashlib.sha256(f"{path}:{ip}".encode()).hexdigest()[:16]


# ── P4-1 unsigned plugin consent tracking ─────────────────────────────────────
_CONSENTED_HASHES_KEY = "hardware/consented_hashes"


def _is_consented(path: str) -> bool:
    """Return True if the user has previously consented to run this plugin content."""
    try:
        h = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except Exception:
        return True  # unreadable file — don't block on consent; validation will catch it
    s = QSettings("NetSentinel", "NetSentinel")
    try:
        consented = set(json.loads(s.value(_CONSENTED_HASHES_KEY, "[]") or "[]"))
    except Exception:
        consented = set()
    return h in consented


def _record_consent(path: str) -> None:
    """Persist a sha256 hash of the plugin file so the warning is not shown again."""
    try:
        h = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except Exception:
        return
    s = QSettings("NetSentinel", "NetSentinel")
    try:
        consented = set(json.loads(s.value(_CONSENTED_HASHES_KEY, "[]") or "[]"))
    except Exception:
        consented = set()
    consented.add(h)
    s.setValue(_CONSENTED_HASHES_KEY, json.dumps(sorted(consented)))


def _superseded_versions() -> dict[str, list[str]]:
    """{file name: hashes of the versions that earlier releases shipped}."""
    source = Path(__file__).parent.parent.parent / "data" / "plugin_hashes_superseded.json"
    try:
        return json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refresh_stale_bundled_plugins(bundled_dir: "Path | None" = None) -> list[str]:
    """Re-deploy a bundled plugin whose AppData copy was left behind by an upgrade.

    A release that updates a bundled plugin also updates
    ``data/plugin_hashes.json``, but the deployed copy under
    ``get_app_data_dir()/plugins/`` is only ever written when it is *absent* —
    ``_resolve_path()`` and ``_migrate_stale_paths()`` both take an existing copy
    as-is. The recorded hash then matches the BUNDLED file while the deployed
    copy still holds the previous release's bytes, so ``verify_signature()``
    reports "HASH MISMATCH — possible tampering" and
    ``_start_poll_worker_inst()`` returns before creating the worker. That
    device silently stops being polled: no signal history, no
    INFRA_UNREACHABLE, and no surface outside the Hardware page card.

    Observed live 2026-08-06 — a ZTE modem plugin updated in the repo on
    2026-08-03 left the deployed copy stale and modem monitoring dead for three
    days, discovered only because an unrelated alert test failed.

    A file is replaced only when it is BOTH mismatched AND has a bundled sibling
    whose hash is exactly the recorded one, so the only thing ever written back
    is content this release signed. The stale copy is preserved as
    ``<name>.stale.bak`` — a user edit is quarantined, never destroyed.

    The installed app has no recorded hashes, so an edited plugin goes on working
    there (editing it was the only way to another user name). Without them no
    correction ever reached a plugin that had been added once. There a file is
    replaced when it is, to the byte, one that an earlier release shipped.

    Returns the filenames refreshed.
    """
    import shutil as _sh
    from modules.plugin_tools import _file_hash, _load_hash_db
    from modules.utils import get_app_data_dir as _gad

    if bundled_dir is None:
        bundled_dir = Path(__file__).parent.parent.parent / "plugins"

    refreshed: list[str] = []
    try:
        # The second folder is where "Suggested for your network" put them until v2.9.2.
        folders = [_gad() / "plugins", Path.home() / ".netsentinel" / "plugins"]
        db = _load_hash_db()
        superseded = _superseded_versions()
    except Exception:
        return refreshed  # non-fatal — never block startup on this

    for deployed in [f for folder in folders for f in sorted(folder.glob("*.py"))]:
        recorded = db.get(deployed.name)
        try:
            src = bundled_dir / deployed.name
            if recorded is None:
                if _file_hash(deployed) not in superseded.get(deployed.name, ()) or not src.exists():
                    continue  # the user's own file, or their own version of ours — leave it
            elif _file_hash(deployed) == recorded:
                continue  # already current
            elif not src.exists() or _file_hash(src) != recorded:
                continue  # no source whose hash this release signed — restore nothing
            _sh.copy2(deployed, deployed.parent / (deployed.name + ".stale.bak"))
            _sh.copy2(src, deployed)
            refreshed.append(deployed.name)
        except Exception:
            continue  # one unreadable file must not stop the others being repaired
    return refreshed


def _migrate_stale_paths() -> None:
    """Module-level function: replace stale _MEI* paths with stable AppData copies.

    PyInstaller extracts to a new _MEI<n> dir on every launch; paths saved from
    a previous run are immediately invalid.  This copies the plugin once to
    get_app_data_dir()/plugins/ and updates QSettings so subsequent launches
    work without user action.

    Also fixes stale paths in the hardware/instances key (the current registry)
    so plugin device pages built at startup see valid paths.

    Extracted from the page method so tests can import and call it directly.
    """
    import shutil as _sh
    from modules.utils import get_app_data_dir as _gad

    # ── Fix legacy hardware/custom_scripts key ────────────────────────────────
    paths = _load_paths()
    changed = False
    new_paths = []
    for p in paths:
        if Path(p).exists():
            new_paths.append(p)
            continue
        # Try to find the same filename in AppData plugins dir
        appdata_copy = _gad() / "plugins" / Path(p).name
        if appdata_copy.exists():
            new_paths.append(str(appdata_copy))
            changed = True
            continue
        # Plugin source is still accessible (running from source after a bundle
        # run): copy from the source plugins/ dir if available
        src_candidate = Path(__file__).parent.parent.parent / "plugins" / Path(p).name
        if src_candidate.exists():
            try:
                appdata_copy.parent.mkdir(parents=True, exist_ok=True)
                _sh.copy2(src_candidate, appdata_copy)
                new_paths.append(str(appdata_copy))
                changed = True
                continue
            except Exception:
                pass  # copy failed — keep original path so the card shows the error
        # Path is genuinely gone — keep it so the card can show the error
        new_paths.append(p)
    if changed:
        _save_paths(new_paths)

    # ── Fix hardware/instances paths (current registry) ───────────────────────
    # _load_instances() already calls _resolve_path() on every read, but calling
    # it here ensures the QSettings value is written back before tabs.py reads
    # instances at dashboard init time.
    _load_instances()


def _load_last_result(path: str) -> Optional[dict]:
    s = QSettings("NetSentinel", "NetSentinel")
    raw = s.value(_SETTINGS_RESULT.format(_path_hash(path)), None)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def _save_last_result(path: str, data: dict) -> None:
    s = QSettings("NetSentinel", "NetSentinel")
    try:
        s.setValue(_SETTINGS_RESULT.format(_path_hash(path)), json.dumps(data, default=str))
    except Exception:
        pass  # QSettings write failure (e.g. serialisation error) is non-critical — skip silently


# ── Plugin health tracking ────────────────────────────────────────────────────
_HEALTH_KEY = "hardware/health/{}"   # .format(path_hash)
_CIRCUIT_BREAK_THRESHOLD = 10        # consecutive errors → auto-disable
_DEGRADED_HOURS          = 24        # hours without success → amber


def _health_key(path: str) -> str:
    return _HEALTH_KEY.format(_path_hash(path))


def _load_health(path: str) -> dict:
    s = QSettings("NetSentinel", "NetSentinel")
    raw = s.value(_health_key(path), None)
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass  # non-fatal
    return {"success": 0, "errors": 0, "consecutive": 0,
            "last_ok": 0.0, "last_err": "", "disabled": False}


def _save_health(path: str, h: dict) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(
        _health_key(path), json.dumps(h, default=str)
    )


def _record_success(path: str) -> dict:
    import time as _t
    h = _load_health(path)
    h["success"]    += 1
    h["consecutive"] = 0
    h["last_ok"]     = _t.time()
    h["disabled"]    = False
    _save_health(path, h)
    return h


def _record_error(path: str, msg: str) -> dict:
    h = _load_health(path)
    h["errors"] += 1
    # AUTH errors are not transient — wrong credentials won't fix themselves by
    # retrying.  Don't count them toward the consecutive circuit-breaker so the
    # card stays in the "Re-enter Password" state rather than auto-disabling.
    # Neither is a device that is off a fault of the plugin. The check goes on, every
    # 5 minutes at most: a router that was off for half an hour stayed unwatched until
    # the next start of the app.
    if msg.startswith(("AUTH:", "NET:")):
        h["consecutive"] = 0
    else:
        h["consecutive"] = h.get("consecutive", 0) + 1
    h["last_err"] = msg
    if h["consecutive"] >= _CIRCUIT_BREAK_THRESHOLD:
        h["disabled"] = True
    _save_health(path, h)
    return h


def _reset_health(path: str) -> None:
    """Re-enable a disabled plugin and clear the circuit breaker."""
    h = _load_health(path)
    h["consecutive"] = 0
    h["disabled"]    = False
    _save_health(path, h)


# ── P2-2 CONFIG_SCHEMA per-instance config storage ────────────────────────────

def _load_instance_config(instance_id: str) -> dict:
    s = QSettings("NetSentinel", "NetSentinel")
    raw = s.value(_SETTINGS_CONFIG.format(instance_id), None)
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            pass  # non-fatal
    return {}


def _save_instance_config(instance_id: str, cfg: dict) -> None:
    QSettings("NetSentinel", "NetSentinel").setValue(
        _SETTINGS_CONFIG.format(instance_id), json.dumps(cfg)
    )


def _safe_set_text(lbl: "QLabel", text: str) -> None:
    try:
        lbl.setText(text)
    except RuntimeError:
        pass  # Qt widget deleted before the timer/worker callback fired — safe to ignore


def _age_str(ts: float) -> str:
    if ts <= 0:
        return "never"
    age = int(time.time() - ts)
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{age // 60} min ago"
    if age < 86400:
        return f"{age // 3600} h ago"
    return f"{age // 86400} d ago"


def _rsrp_color(v) -> str:
    if v is None:
        return _s.TEXT_MUTED
    try:
        f = float(v)
    except (TypeError, ValueError):
        return _s.TEXT_MUTED
    if f >= -80:
        return _s.GREEN
    if f >= -100:
        return _s.AMBER
    return _s.RED


def _sinr_color(v) -> str:
    if v is None:
        return _s.TEXT_MUTED
    try:
        f = float(v)
    except (TypeError, ValueError):
        return _s.TEXT_MUTED
    if f >= 13:
        return _s.GREEN
    if f >= 5:
        return _s.AMBER
    return _s.RED


def _partial_clients_text(extra: dict) -> str:
    """Plain-English note for a mesh client list missing some nodes' clients, or "".

    Reads ``status["extra"]["failed_nodes"]`` (error-surfacing S4.4d, set by the Deco
    plugin). Absent means complete — older plugin copies never send it (RULE-SURF1).
    """
    nodes = [str(n) for n in ((extra or {}).get("failed_nodes") or []) if n]
    if not nodes:
        return ""
    return (
        f"Client list incomplete — no answer from {', '.join(nodes)}. Devices connected "
        f"to {'that node' if len(nodes) == 1 else 'those nodes'} are missing until it "
        "answers; it retries on the next poll."
    )


def waiting_text(extra: dict) -> str:
    """What to add to a refused sign-in: the app holds back, and why. "" for anything else."""
    wait = extra.get("try_again_after")
    if not isinstance(wait, (int, float)) or not str(extra.get("error", "")).startswith("AUTH:"):
        return ""
    if wait > 86400:
        return (". It is not tried again until you enter another one: after a few wrong passwords "
                "this router lets nobody in.")
    return ". It is tried again in an hour, or as soon as you enter another one."


def plugin_error_text(msg: str) -> Optional[str]:
    """The sentence to show for a plugin error, or ``None`` when nothing here recognises it.

    ``None`` means ``msg`` is unclassified — usually a raw exception string from the plugin — so
    the caller shows a fixed message and keeps ``msg`` as detail (RULE-A2). Protocol text after a
    prefix is the plugin author's own wording and is returned as written.

    Handles structured prefixes emitted by plugin _fmt_err() helpers:
      FILE: <msg>  — plugin file not found (moved / deleted)
      DEPS: <msg>  — missing library
      AUTH: <msg>  — authentication failure
      NET:  <msg>  — network / connectivity failure
      ERR:  <msg>  — other error
    Also parses unstructured legacy messages for backwards compatibility.
    """
    import re
    # Structured prefixes from plugin _fmt_err()
    if msg.startswith("FILE:"):
        return "Plugin file was moved or deleted — re-import it to restore functionality."
    if msg.startswith("DEPS:"):
        body = msg[5:].strip()
        m = re.search(r"pip install\s+(\S+)", body)
        if m is None and not can_add_libraries():
            m = re.search(r"No module named '([^']+)'", body)
        if m:
            return missing_library_text(m.group(1))
        return f"Missing dependency — {body}"
    if msg.startswith("AUTH:"):
        return f"Authentication failed — {msg[5:].strip()}"
    if msg.startswith("NET:"):
        return f"Cannot reach the device — {msg[4:].strip()}"
    if msg.startswith("ERR:"):
        return msg[4:].strip()
    # Legacy / unstructured fallback
    m = re.search(r"pip install\s+(\S+)", msg)
    if m:
        return missing_library_text(m.group(1))
    low = msg.lower()
    if "wrong password" in low or "auth" in low or "login" in low or "401" in low:
        return "Authentication failed — check your password."
    if "connection refused" in low or "timed out" in low or "unreachable" in low:
        return "Cannot reach the device — check the IP address and that the device is online."
    if "no saved password" in low or "no password" in low:
        return "No password saved — enter a password and try again."
    return None


def _classify_error(msg: str) -> str:
    """``plugin_error_text``, falling back to ``msg`` itself — for callers that key on the text."""
    text = plugin_error_text(msg)
    return msg if text is None else text
