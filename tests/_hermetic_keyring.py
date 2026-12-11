"""Keep the test suite out of the developer's real keyring (RULE-T8).

Production code keeps secrets in the OS keyring (RULE 22-A): on Windows, Credential
Manager. Nothing in the suite replaced it, and a recorded full run made 530 reads and
695 deletes against it (tests/test_keyring_isolation.py has the detail).

`install()` puts `MemoryKeyring` in place for this process with `keyring.set_keyring()`, and
exports PYTHON_KEYRING_BACKEND so that every subprocess child inheriting the environment
resolves the same class. keyring reads that variable before its config file and
auto-detection. If a child cannot import this module, keyring raises on every call rather
than fall back to the real store.

Imported by tests/conftest.py at import time, and by the subprocess children
(tests/_*_child.py), which run outside pytest and so never load conftest.
"""
from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

import keyring
from keyring.backend import KeyringBackend
from keyring.compat import properties
from keyring.errors import PasswordDeleteError

BACKEND_NAME = "tests._hermetic_keyring.MemoryKeyring"


class MemoryKeyring(KeyringBackend):
    """A keyring that keeps secrets in a dict for the life of the process."""

    @properties.classproperty
    def priority(self) -> float:  # a classproperty: `self` is the class, as in KeyringBackend
        # Outranks every real backend AND keyring's ChainerBackend (priority 10
        # when several backends are registered), whose get_password() tries each
        # backend in turn, the real store included. So even a re-detection inside
        # the test process (keyring.core.init_backend()) picks this class.
        return 100

    def __init__(self) -> None:
        super().__init__()
        self._store: Dict[Tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> Optional[str]:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        try:
            del self._store[(service, username)]
        except KeyError:
            # The real backends raise this for a missing entry; callers rely on it.
            raise PasswordDeleteError(f"no password for {username!r} in {service!r}") from None


def install() -> None:
    """Point keyring at MemoryKeyring here and in every child. Idempotent."""
    os.environ["PYTHON_KEYRING_BACKEND"] = BACKEND_NAME
    if not isinstance(keyring.get_keyring(), MemoryKeyring):
        keyring.set_keyring(MemoryKeyring())
