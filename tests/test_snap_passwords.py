"""modules/snap_passwords.py: a snap may not open the desktop's key ring, so nothing that needs a password worked there."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="snaps are for Linux")

keyring_errors = pytest.importorskip("keyring.errors")
from modules import snap_passwords as sp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SECRET = bytes(range(64))


@pytest.fixture
def store(monkeypatch, tmp_path):
    """The store with a desktop that answers. `asked` counts how often."""
    asked = []
    monkeypatch.setattr(sp, "get_app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(sp, "_from_the_desktop", lambda: asked.append(1) or SECRET)
    made = sp.SnapPasswords()
    made.asked = asked
    return made


# ── The store ─────────────────────────────────────────────────────────────────

def test_a_password_comes_back_after_a_restart(store, tmp_path):
    store.set_password("NetSentinel", "notif/email_pass", "blåbär 1")
    store.set_password("NetSentinel/hardware", "192.168.1.1", "second")
    store.set_password("NetSentinel", "notif/email_pass", "blåbär 2")
    again = sp.SnapPasswords()
    assert again.get_password("NetSentinel", "notif/email_pass") == "blåbär 2"
    assert again.get_password("NetSentinel/hardware", "192.168.1.1") == "second"
    assert again.get_password("NetSentinel", "192.168.1.1") is None
    again.delete_password("NetSentinel", "notif/email_pass")
    assert sp.SnapPasswords().get_password("NetSentinel", "notif/email_pass") is None
    with pytest.raises(keyring_errors.PasswordDeleteError):
        again.delete_password("NetSentinel", "notif/email_pass")


def test_nobody_else_can_read_the_file(store, tmp_path):
    store.set_password("NetSentinel", "notif/email_pass", "blueberries")
    [file] = tmp_path.iterdir()
    first = file.read_bytes()
    assert b"blueberries" not in first and b"email_pass" not in first
    assert file.stat().st_mode & 0o777 == 0o600
    store.set_password("NetSentinel", "notif/email_pass", "blueberries")
    assert file.read_bytes() != first, "the same words never look the same"


def test_with_another_secret_there_is_no_password_and_a_new_one_can_be_saved(store, monkeypatch):
    """The user has made a new key ring. What the old one kept is lost, as it is for every program."""
    store.set_password("NetSentinel", "mqtt", "old")
    monkeypatch.setattr(sp, "_from_the_desktop", lambda: b"another secret of the desktop")
    again = sp.SnapPasswords()
    assert again.get_password("NetSentinel", "mqtt") is None
    again.set_password("NetSentinel", "mqtt", "new")
    assert again.get_password("NetSentinel", "mqtt") == "new"


def test_the_desktop_is_asked_once(store):
    for _ in range(3):
        store.get_password("NetSentinel", "mqtt")
    assert store.asked == [], "without a file there is nothing to open"
    store.set_password("NetSentinel", "mqtt", "one")
    for _ in range(3):
        store.get_password("NetSentinel", "mqtt")
    assert store.asked == [1]


def test_after_a_no_only_the_user_makes_it_ask_again(store, monkeypatch):
    """At the start eight passwords are read. That would be eight windows that ask to unlock the key ring."""
    store.set_password("NetSentinel", "mqtt", "one")
    asked = []

    def no():
        asked.append(1)
        raise keyring_errors.KeyringLocked("closed by the user")
    monkeypatch.setattr(sp, "_from_the_desktop", no)
    again = sp.SnapPasswords()
    for _ in range(3):
        with pytest.raises(keyring_errors.KeyringError):
            again.get_password("NetSentinel", "mqtt")
    assert asked == [1]
    with pytest.raises(keyring_errors.KeyringError):
        again.set_password("NetSentinel", "mqtt", "two")
    assert asked == [1, 1]


def test_two_threads_do_not_lose_each_others_password(store):
    threads = [threading.Thread(target=store.set_password, args=("NetSentinel", str(n), str(n))) for n in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert [sp.SnapPasswords().get_password("NetSentinel", str(n)) for n in range(20)] == [str(n) for n in range(20)]


@pytest.mark.parametrize("program, store", [
    ("/snap/netsentinel/1/usr/lib/netsentinel/NetSentinel", "SnapPasswords"), ("/usr/lib/netsentinel/NetSentinel", "other")])
def test_only_the_snap_uses_it(tmp_path, program, store):
    """From the first line of the app on, and not where $SNAP is that of the terminal it was started in."""
    code = (f"import sys; sys.frozen, sys.executable, sys._MEIPASS = True, {program!r}, {str(ROOT)!r}\n"
            "import app, keyring; print(type(keyring.get_keyring()).__name__)")
    env = {**os.environ, "SNAP": "/snap/netsentinel/1", "SNAP_COMMON": str(tmp_path), "SNAP_USER_COMMON": str(tmp_path),
           "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path), "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring"}
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert done.stdout.split()[-1:] == [store if store != "other" else "Keyring"], done.stderr[-800:]


# ── The question to the desktop, over a real bus ──────────────────────────────

_BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={path}</listen>
<policy context="default"><allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>"""


@pytest.fixture
def bus(tmp_path, monkeypatch):
    if not shutil.which("dbus-daemon"):
        pytest.skip("needs dbus-daemon")
    (tmp_path / "bus.conf").write_text(_BUS.format(path=tmp_path / "bus"))
    p = subprocess.Popen(["dbus-daemon", f"--config-file={tmp_path / 'bus.conf'}", "--nofork", "--print-address"],
                         stdout=subprocess.PIPE, text=True)
    address = p.stdout.readline().strip()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    yield address
    p.terminate()
    p.wait(5)
    p.stdout.close()


def _portal(address: str, code: int) -> threading.Thread:
    """Answers one question, as xdg-desktop-portal does."""
    from jeepney import DBusAddress, HeaderFields, message_bus, new_method_return, new_signal
    from jeepney.io.blocking import Proxy, open_dbus_connection
    connection = open_dbus_connection(bus=address, enable_fds=True)
    Proxy(message_bus, connection).RequestName("org.freedesktop.portal.Desktop")

    def serve():
        with connection:
            while True:
                question = connection.receive(timeout=10)
                if question.header.fields.get(HeaderFields.member) == "RetrieveSecret":
                    break
            pipe, options = question.body
            sender = question.header.fields[HeaderFields.sender][1:].replace(".", "_")
            request = f"/org/freedesktop/portal/desktop/request/{sender}/{options['handle_token'][1]}"
            connection.send(new_method_return(question, "o", (request,)))
            if code == 0:
                os.write(pipe.fileno(), SECRET)
            pipe.close()
            connection.send(new_signal(DBusAddress(request, interface="org.freedesktop.portal.Request"),
                                       "Response", "ua{sv}", (code, {})))
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread


def test_the_desktop_hands_over_the_secret_of_this_snap(bus):
    there = _portal(bus, 0)
    assert sp._from_the_desktop() == SECRET
    there.join(5)


def test_a_key_ring_that_the_user_did_not_open(bus):
    there = _portal(bus, 1)
    with pytest.raises(keyring_errors.KeyringLocked):
        sp._from_the_desktop()
    there.join(5)


def test_a_desktop_that_cannot_do_it(bus, monkeypatch):
    with pytest.raises(keyring_errors.NoKeyringError):
        sp._from_the_desktop()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere")
    with pytest.raises(keyring_errors.NoKeyringError):
        sp._from_the_desktop()
