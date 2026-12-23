"""The system's password store can refuse: none on a small Linux desktop, locked, or the text is too
long for Windows (trust work, session 27).

In v2.8.0 a refusal closed the app: when a notification channel, the AbuseIPDB key or the REST API
key was saved or shown. And a store that was locked at the start counted as empty, so the next
change on the page deleted the password in it.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QSettings  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


class Store:
    """A password store: ``answers`` is False while it is locked, ``keeps`` is False when it refuses to store."""

    def __init__(self):
        self.held, self.answers, self.keeps = {}, True, True

    def get_password(self, _service, key):
        if not self.answers:
            raise RuntimeError("Failed to unlock the collection!")
        return self.held.get(key)

    def set_password(self, _service, key, value):
        if not (self.answers and self.keeps):
            raise RuntimeError("(1783, 'CredWrite', 'The stub received bad data')")
        self.held[key] = value

    def delete_password(self, _service, key):
        if not self.answers or key not in self.held:
            raise RuntimeError("not found")
        del self.held[key]


@pytest.fixture
def store(monkeypatch):
    from modules import rest_api
    from ui.pages import notif_channel_panels
    app = QApplication.instance() or QApplication([])
    fake = Store()
    for module in (rest_api, notif_channel_panels):
        monkeypatch.setattr(module, "_keyring", fake)
        monkeypatch.setattr(module, "_KEYRING_OK", True)
    monkeypatch.setattr(rest_api, "_session_key", "")
    settings = QSettings("NetSentinel", "NetSentinel")
    settings.remove("notif")
    settings.remove("threat")
    yield fake
    settings.remove("notif")
    settings.remove("threat")
    del app


@pytest.fixture
def said(monkeypatch):
    from ui.widgets import toast
    out: list = []
    monkeypatch.setattr(toast.ToastManager, "show", lambda text, *a, **k: out.append(text))
    return out


@pytest.fixture(params=["refuses to keep it", "is locked"])
def refusing(request, store):
    store.keeps = False
    store.answers = request.param != "is locked"
    return store


# ── Notifications ────────────────────────────────────────────────────────────

def test_a_refused_token_is_told_once_and_works_until_the_app_closes(refusing, said):
    from ui.pages.notif_channel_panels import _KR_TELEGRAM_TOKEN_KEY
    from ui.pages.notifications_page import NotificationsPage
    page = NotificationsPage()
    page._telegram_token.setText("123:abc")
    page._spin_escalation_wait.setValue(17)
    page._save()
    page._save()
    assert len(said) == 1 and "could not be saved to the OS keychain" in said[0]
    assert page._kr_value(_KR_TELEGRAM_TOKEN_KEY, page._telegram_token) == "123:abc"
    assert int(QSettings("NetSentinel", "NetSentinel").value("notif/escalation_wait")) == 17, (
        "the settings after the token must be stored as well")


def test_an_old_plain_text_password_stays_until_the_store_takes_it(refusing, said):
    from ui.pages.notifications_page import NotificationsPage
    settings = QSettings("NetSentinel", "NetSentinel")
    settings.setValue("notif/email_pass", "old")
    NotificationsPage()
    assert settings.value("notif/email_pass") == "old"
    refusing.keeps = refusing.answers = True
    NotificationsPage()
    assert not settings.contains("notif/email_pass") and refusing.held["notif/email_pass"] == "old"


def test_a_store_that_was_locked_at_the_start_loses_nothing(store, said):
    from ui.pages.notif_channel_panels import _KR_EMAIL_PASS_KEY
    from ui.pages.notifications_page import NotificationsPage
    from ui.pages.threat_intel_page import _KR_ABUSE_API, ThreatIntelPage
    store.held = {_KR_EMAIL_PASS_KEY: "mail", _KR_ABUSE_API: "key"}
    store.answers = False
    pages = NotificationsPage(), ThreatIntelPage()
    store.answers = True
    pages[0]._chk_toast.toggle()
    pages[0]._save()
    pages[1]._consent_chk.toggle()
    pages[1]._save_settings()
    assert store.held == {_KR_EMAIL_PASS_KEY: "mail", _KR_ABUSE_API: "key"} and not said


def test_clearing_a_password_still_removes_it(store, said):
    from ui.pages.notif_channel_panels import _KR_NTFY_TOKEN_KEY
    from ui.pages.notifications_page import NotificationsPage
    from ui.pages.threat_intel_page import _KR_ABUSE_API, ThreatIntelPage
    store.held = {_KR_NTFY_TOKEN_KEY: "t", _KR_ABUSE_API: "key"}
    page = NotificationsPage()
    page._unlock_kr_field(_KR_NTFY_TOKEN_KEY, page._ntfy_token, page._kr_change_btns[_KR_NTFY_TOKEN_KEY])
    page._save()
    threat = ThreatIntelPage()
    threat._api_key_field.setText("")
    threat._save_settings()
    assert store.held == {} and not said


# ── Threat Intel ─────────────────────────────────────────────────────────────

def test_a_refused_abuseipdb_key_is_told_once_and_used(refusing, said, monkeypatch):
    from ui.pages import threat_intel_page as module
    used = []

    class Asked(Exception):
        pass

    class Worker:
        def __init__(self, ip, api_key):
            used.append(api_key)
            raise Asked

    monkeypatch.setattr(module, "AbuseIpDbWorker", Worker)
    page = module.ThreatIntelPage()
    page._consent_chk.setChecked(True)
    page._api_key_field.setText("my-key")
    page._save_settings()
    page._save_settings()
    assert len(said) == 1 and said[0].startswith("The AbuseIPDB key could not be saved")
    page._lookup_field.setText("203.0.113.7")
    with pytest.raises(Asked):
        page._run_lookup()
    assert used == ["my-key"]


def test_the_abuseipdb_key_survives_a_restart(store, said):
    """v2.8.0 ticked the consent box before it read the key, and ticking it saved the empty field."""
    from ui.pages.threat_intel_page import _KR_ABUSE_API, ThreatIntelPage
    page = ThreatIntelPage()
    page._consent_chk.setChecked(True)
    page._api_key_field.setText("my-key")
    page._save_settings()
    for _start in range(2):
        page = ThreatIntelPage()
        assert page._consent_chk.isChecked() and page._api_key_field.text() == "my-key"
        assert store.held == {_KR_ABUSE_API: "my-key"}


# ── REST API ─────────────────────────────────────────────────────────────────

def test_the_rest_api_works_with_a_key_the_store_refused(refusing, said, monkeypatch):
    pytest.importorskip("flask")
    from modules import rest_api
    from ui.pages.rest_api_page import RestApiPage
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    page = RestApiPage()
    page._show_api_key()
    first = page._txt_api_key.text()
    assert len(first) == 64 and said == [
        "The API key could not be saved to the OS keychain. It works until NetSentinel closes."]
    page._regen_api_key()
    second = page._txt_api_key.text()
    assert second != first and len(said) == 2

    class Nothing:
        def __getattr__(self, _name):
            return lambda *a, **k: None

    client = rest_api.create_app(Nothing()).test_client()
    assert client.get("/grade", headers={"X-API-Key": second}).status_code == 200
    assert client.get("/grade", headers={"X-API-Key": first}).status_code == 401
    assert client.get("/grade", headers={"X-API-Key": ""}).status_code == 401


def test_a_key_the_store_keeps_is_not_announced(store, said):
    from modules import rest_api
    from ui.pages.rest_api_page import RestApiPage
    page = RestApiPage()
    page._show_api_key()
    assert store.held == {"rest_api/api_key": page._txt_api_key.text()} and not said
    assert rest_api.api_key_is_kept()


# ── Guard over the whole program ─────────────────────────────────────────────

def test_no_password_store_call_is_unprotected():
    bare: list = []

    def walk(node, name, safe):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            name, safe = getattr(node, "name", name), False
        if isinstance(node, ast.Try):
            for child in node.body:
                walk(child, name, True)
            for child in [c for h in node.handlers for c in h.body] + node.orelse + node.finalbody:
                walk(child, name, safe)
            return
        if isinstance(node, ast.Call) and not safe and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("get_password", "set_password", "delete_password"):
                bare.append(name)
        for child in ast.iter_child_nodes(node):
            walk(child, name, safe)

    files = [REPO / "app.py", REPO / "cli.py", REPO / "svc.py"]
    for folder in ("modules", "ui", "workers", "plugins"):
        files += sorted((REPO / folder).rglob("*.py"))
    for path in files:
        walk(ast.parse(path.read_text(encoding="utf-8")), path.name, False)
    assert not bare, bare
