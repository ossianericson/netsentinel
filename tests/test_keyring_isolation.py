"""Tests must never read, write or delete the developer's real keyring (RULE-T8, keyring half).

Production code keeps secrets in the OS keyring (RULE 22-A): on Windows, Credential
Manager. Nothing in the suite replaced it, so every test that built or saved a page with a
secret field reached the real store. A full run with a recording backend in its place
(2026-12-10) logged 1,225 calls: 530 reads (notif/*, mqtt/password, snmp/community,
threat/abuseipdb_key, a hardware plugin password) and 695 deletes. `NotificationsPage._save()`
deletes every secret whose field is empty, and 18 tests save. Against the real store, those
reads put the developer's secrets into test widgets, and each save writes back or deletes
whatever the field holds.

`tests/_hermetic_keyring.py::install()` puts an in-memory backend in place. conftest calls it
at import, before any production module, and it exports PYTHON_KEYRING_BACKEND so every
subprocess child resolves the same class. The tests below check the backend type BEFORE
writing anything, so if the redirect is ever missing they fail without touching the real
store. Check for leaks by credential target name (`cmdkey /list`), never by reading values.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

keyring = pytest.importorskip("keyring")

_TESTS_DIR = Path(__file__).resolve().parent
_REPO = _TESTS_DIR.parent
_MEMORY = "tests._hermetic_keyring.MemoryKeyring"
_PROBE = (
    "import keyring\n"
    "b = keyring.get_keyring()\n"
    "print(type(b).__module__ + '.' + type(b).__name__)\n"
)


def _qualname(obj) -> str:
    return f"{type(obj).__module__}.{type(obj).__name__}"


def _require_memory_backend():
    """The active backend, after failing if it is not the in-memory one.

    Call this before any write: it is what keeps a broken redirect from reaching
    the developer's real secrets.
    """
    backend = keyring.get_keyring()
    assert _qualname(backend) == _MEMORY, (
        f"keyring resolves to {_qualname(backend)}, the developer's real secret store. "
        "tests/conftest.py must call tests._hermetic_keyring.install() before any "
        "production import (RULE-T8)."
    )
    return backend


def _run_child(code: str, **env) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code], cwd=str(_REPO), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", **env},
    )


def test_the_in_process_backend_is_the_memory_keyring():
    _require_memory_backend()


def test_a_production_secret_write_lands_in_memory():
    backend = _require_memory_backend()
    from ui.pages import notif_channel_panels as panels

    key = f"notif/isolation_probe_{uuid.uuid4().hex[:8]}"
    panels._save_secret(key, "probe-value")
    try:
        assert backend.get_password(panels._KR_SERVICE, key) == "probe-value"
        assert panels._load_secret(key) == "probe-value"
    finally:
        panels._save_secret(key, "")        # the delete path the notification tests take
    assert backend.get_password(panels._KR_SERVICE, key) is None


def test_a_redetection_inside_the_test_process_still_picks_the_memory_keyring(monkeypatch):
    # With several backends registered, keyring's chainer has priority 10, and its
    # reads fall through to the next backend: the real store. The memory backend
    # must outrank it so that even keyring.core.init_backend() cannot reach the
    # real store.
    original = _require_memory_backend()
    monkeypatch.delenv("PYTHON_KEYRING_BACKEND")
    try:
        keyring.core.init_backend()
        assert _qualname(keyring.get_keyring()) == _MEMORY
    finally:
        keyring.set_keyring(original)


def test_a_subprocess_child_resolves_the_memory_keyring():
    # tests/_*_child.py and the app.py launches never load conftest; they inherit
    # PYTHON_KEYRING_BACKEND through env={**os.environ, ...}.
    r = _run_child(_PROBE)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().splitlines()[-1] == _MEMORY, (
        "a subprocess child resolves the developer's real keyring; conftest must export "
        "PYTHON_KEYRING_BACKEND (tests._hermetic_keyring.install())."
    )


def test_an_unimportable_backend_name_fails_closed():
    # If the module named in PYTHON_KEYRING_BACKEND cannot be imported (a child
    # started outside the repo root), keyring raises on every call. It never falls
    # back to the real store.
    code = (
        "import keyring\n"
        "try:\n"
        "    keyring.get_keyring()\n"
        "except ImportError:\n"
        "    print('raised')\n"
        "else:\n"
        "    print('resolved a backend')\n"
    )
    r = _run_child(code, PYTHON_KEYRING_BACKEND="tests._no_such_module.MemoryKeyring")
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.strip().splitlines()[-1] == "raised"


def test_memory_keyring_behaves_like_a_real_backend():
    from keyring.errors import PasswordDeleteError

    from tests._hermetic_keyring import MemoryKeyring

    kr = MemoryKeyring()
    assert kr.get_password("svc", "user") is None
    kr.set_password("svc", "user", "pw")
    assert kr.get_password("svc", "user") == "pw"
    kr.delete_password("svc", "user")
    assert kr.get_password("svc", "user") is None
    with pytest.raises(PasswordDeleteError):
        kr.delete_password("svc", "user")


def _child_scripts():
    return sorted(_TESTS_DIR.glob("_*_child.py"))


@pytest.mark.parametrize("child", _child_scripts(), ids=lambda p: p.name)
def test_subprocess_children_install_the_memory_keyring_before_qt_or_ui(child):
    # Children run outside pytest, so conftest never loads there. They inherit the
    # environment variable when the suite starts them; installing it themselves
    # covers running one by hand.
    src = child.read_text(encoding="utf-8")
    install_at = re.search(r"^_install_hermetic_keyring\(", src, re.M)
    first_import = re.search(r"^(from|import) (PyQt6|ui|modules)\b", src, re.M)
    assert install_at is not None, (
        f"{child.name} must call tests._hermetic_keyring.install() (RULE-T8)")
    assert first_import is None or install_at.start() < first_import.start(), (
        f"{child.name} installs the memory keyring after importing Qt, ui or modules")
