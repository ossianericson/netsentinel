"""
Passwords in the snap: a file of its own, encrypted with a secret that the desktop keeps.

The key ring of the desktop holds the passwords of every program, so a snap may not look into it. Instead the desktop
gives each snap one secret that is only its own (the Secret portal, which GNOME has since 2020 and KDE since 2024).
The rest of the app goes on asking `keyring`: this is one more store behind it, as the Credential Manager is on Windows.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import select
import threading
from typing import Dict, Optional, Tuple

import keyring
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, KeyringLocked, NoKeyringError, PasswordDeleteError

from modules.app_paths import get_app_data_dir

_log = logging.getLogger(__name__)

_FILE = "passwords"
_KIND = b"NetSentinel passwords 1\n"
_START_S, _UNLOCK_S = 15.0, 60.0         # the desktop has to answer; then it may ask the user to unlock the key ring
_PORTAL = "/org/freedesktop/portal/desktop"

_Passwords = Dict[Tuple[str, str], str]


def use() -> None:
    """Once, at the start of the snap, before anything asks for a password (app.py)."""
    keyring.set_keyring(SnapPasswords())


def _from_the_desktop() -> bytes:
    """The secret of this snap, which is the same each time."""
    from jeepney import DBusAddress, DBusErrorResponse, MatchRule, message_bus, new_method_call
    from jeepney.io.blocking import Proxy, open_dbus_connection
    from jeepney.wrappers import unwrap_msg

    ours, theirs = os.pipe()
    try:
        with open_dbus_connection(enable_fds=True) as bus:
            word = f"netsentinel{secrets.token_hex(8)}"
            sender = bus.unique_name[1:].replace(".", "_")
            answer = MatchRule(type="signal", interface="org.freedesktop.portal.Request", member="Response",
                               path=f"{_PORTAL}/request/{sender}/{word}")
            Proxy(message_bus, bus).AddMatch(answer)
            with bus.filter(answer) as answers:
                there = DBusAddress(_PORTAL, "org.freedesktop.portal.Desktop", "org.freedesktop.portal.Secret")
                unwrap_msg(bus.send_and_get_reply(
                    new_method_call(there, "RetrieveSecret", "ha{sv}", (theirs, {"handle_token": ("s", word)})),
                    timeout=_START_S))
                code = bus.recv_until_filtered(answers, timeout=_UNLOCK_S).body[0]
        if code:
            raise KeyringLocked("the desktop did not open its key ring")
        os.close(theirs)
        theirs = -1
        secret = b""
        while select.select([ours], [], [], 5)[0] and (more := os.read(ours, 4096)):
            secret += more
        if not secret:
            raise KeyringLocked("the desktop's answer was empty")
        return secret
    except TimeoutError as exc:
        raise KeyringLocked("the desktop did not answer") from exc
    except (DBusErrorResponse, OSError, KeyError, ValueError) as exc:
        raise NoKeyringError(f"this desktop keeps no secret for a snap: {exc}") from exc
    finally:
        os.close(ours)
        if theirs >= 0:
            os.close(theirs)


class SnapPasswords(KeyringBackend):
    priority = -1            # type: ignore[assignment]  # never by itself: use() chooses it

    def __init__(self) -> None:
        super().__init__()
        self._lock = threading.RLock()
        self._secret: Optional[bytes] = None
        self._no: Optional[KeyringError] = None

    # ── What keyring asks ─────────────────────────────────────────────────────

    def get_password(self, service: str, username: str) -> Optional[str]:
        with self._lock:
            return self._read().get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        with self._lock:
            self._no = None                          # a click: it may ask the user once more
            found = self._read()
            found[service, username] = password
            self._write(found)

    def delete_password(self, service: str, username: str) -> None:
        with self._lock:
            found = self._read()
            if found.pop((service, username), None) is None:
                raise PasswordDeleteError("there is no such password")
            self._write(found)

    # ── The file ──────────────────────────────────────────────────────────────

    def _cipher(self):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        if self._no is not None:
            raise self._no
        if self._secret is None:
            try:
                self._secret = _from_the_desktop()
            except KeyringError as exc:
                _log.warning("the desktop gave no secret for the passwords: %s", exc)
                self._no = exc
                raise
        return AESGCM(HKDF(hashes.SHA256(), 32, None, _KIND).derive(self._secret))

    def _read(self) -> _Passwords:
        from cryptography.exceptions import InvalidTag
        try:
            data = (get_app_data_dir() / _FILE).read_bytes()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise KeyringError(f"the passwords could not be read: {exc}") from exc
        cipher, body = self._cipher(), data[len(_KIND):]
        try:
            if not data.startswith(_KIND):
                raise ValueError("no file of ours")
            return {(service, name): word for service, name, word in json.loads(cipher.decrypt(body[:12], body[12:], _KIND))}
        except (InvalidTag, ValueError):
            _log.warning("the saved passwords belong to another key ring, so they have to be typed once more")
            return {}

    def _write(self, passwords: _Passwords) -> None:
        nonce = secrets.token_bytes(12)
        rows = json.dumps([[*key, word] for key, word in passwords.items()]).encode()
        data = _KIND + nonce + self._cipher().encrypt(nonce, rows, _KIND)
        file = get_app_data_dir() / _FILE
        new = file.with_name(f"{_FILE}.new")
        try:
            with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(new, file)
        except OSError as exc:
            raise KeyringError(f"the password could not be saved: {exc}") from exc
