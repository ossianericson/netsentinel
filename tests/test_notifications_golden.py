"""Notifications tell the truth (trust work, session E1).

The senders talk to a real local server here. It answers the way the service does: Slack
refuses a message without `text`, Discord one without `content`, Teams one without a card.
The mocked tests never saw that nothing arrived.
"""
from __future__ import annotations

import email.header
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from modules.alert_types import AlertFired
from modules import notification_channels as nc
from modules.notification_router import (
    EmailChannel, NotificationRouter, NtfyChannel, PushoverChannel, TelegramChannel,
    WebhookChannel,
)

RAW = ("[Errno", "[WinError", "Traceback", "Exception", "urlopen error", "unexpected error")


def _alert(**kw) -> AlertFired:
    base = dict(rule_name="Host Down", rule_type="HOST_DOWN", host="living_room_tv",
                message="No answer for <2> checks & counting", severity="CRITICAL",
                ts=1700000000)
    return AlertFired(**{**base, **kw})


class _Server:
    """Records each request; `answer(path, headers, body)` gives (status, extra headers)."""

    def __init__(self, answer=lambda *_a: (200, {})):
        outer = self
        self.requests: list = []

        class _Handler(BaseHTTPRequestHandler):
            def _handle(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append((self.command, self.path, self.headers, body))
                status, extra = answer(self.path, self.headers, body)
                self.send_response(status)
                for k, v in extra.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = _handle

            def log_message(self, *_a):
                pass

        self._httpd = HTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self._httpd.server_port
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def url(self, path="/hook", host="127.0.0.1"):
        return f"http://{host}:{self.port}{path}"

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture
def serve(monkeypatch):
    """Start servers, and make every host name lead to this PC."""
    monkeypatch.setenv("no_proxy", "*")
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, *a, **k: real("127.0.0.1", *a, **k))
    started: list = []

    def _start(*args):
        started.append(_Server(*args))
        return started[-1]

    yield _start
    for s in started:
        s.close()


def _send(fn, channel, alert=None):
    """(delivered, why not)."""
    out: list = []
    fn(channel, alert or _alert(), {},
       lambda _e: out.append((True, "")), lambda _e, why: out.append((False, why)))
    assert len(out) == 1, "exactly one verdict per message"
    return out[0]


def _hook(url):
    return WebhookChannel(enabled=True, url=url, timeout_s=3)


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ── Each service gets the form it accepts ─────────────────────────────────────

def _slack(_path, _headers, body):
    return (200, {}) if json.loads(body).get("text") else (400, {})


def _discord(_path, headers, body):
    if headers.get("User-Agent", "").startswith("Python-urllib"):
        return 403, {}  # Cloudflare in front of Discord: error 1010
    text = json.loads(body).get("content")
    return (204, {}) if text and len(text) <= 2000 else (400, {})


def _teams(_path, _headers, body):
    data = json.loads(body)
    cards = data.get("attachments") or []
    ok = data.get("type") == "message" and cards and all(
        c["contentType"] == "application/vnd.microsoft.card.adaptive"
        and c["content"]["type"] == "AdaptiveCard" and c["content"]["body"] for c in cards)
    return (202, {}) if ok else (400, {})


@pytest.mark.parametrize("host, path, service", [
    ("hooks.slack.com", "/services/T0/B0/xyz", _slack),
    ("discord.com", "/api/webhooks/1/abc", _discord),
    ("discordapp.com", "/api/webhooks/1/abc", _discord),
    ("canary.discord.com", "/api/v10/webhooks/1/abc", _discord),
    ("discord.com", "/api/webhooks/1/abc/slack", _slack),
    ("prod-1.westeurope.logic.azure.com", "/workflows/ab/triggers/manual/paths/invoke?sig=x", _teams),
    ("x.1.environment.api.powerplatform.com", "/powerautomate/workflows/ab/invoke?sig=x", _teams),
    ("contoso.webhook.office.com", "/webhookb2/ab", _teams),
])
def test_the_service_accepts_the_message(serve, host, path, service):
    srv = serve(service)
    assert _send(nc._deliver_webhook_tracked, _hook(srv.url(path, host))) == (True, "")
    body = srv.requests[0][3].decode()
    assert "Host Down" in body and "No answer for" in body


def test_slack_text_is_readable_and_escaped():
    text = nc._webhook_body("https://hooks.slack.com/services/T/B/x", _alert())["text"]
    assert "living_room_tv" in text and "Critical" in text
    assert "&lt;2&gt; checks &amp; counting" in text


def test_a_device_name_cannot_ping_everyone_or_break_discord():
    body = nc._webhook_body("https://discord.com/api/webhooks/1/a",
                            _alert(host="@everyone", message="x" * 5000))
    assert body["allowed_mentions"] == {"parse": []}
    assert len(body["content"]) <= 2000


@pytest.mark.parametrize("url", [
    "https://example.com/hook",
    "http://192.168.1.5:8123/api/webhook/abc",
    "https://hooks.zapier.com/hooks/catch/1/2",
    "https://discord.com.example.net/api/webhooks/1/a",
    "https://example.com/hooks.slack.com/services/T/B/x",
])
def test_every_other_address_gets_todays_json(url):
    assert nc._webhook_body(url, _alert()) == nc._build_payload(_alert())


def test_a_logic_app_still_finds_todays_fields():
    # A private Logic App and a Teams workflow have the same kind of address.
    body = nc._webhook_body("https://prod-1.eu.logic.azure.com/workflows/a", _alert())
    assert nc._build_payload(_alert()).items() <= body.items()


# ── ntfy and Telegram: alerts that never arrived ──────────────────────────────

def test_ntfy_title_reaches_the_server(serve):
    # The "—" in the title cannot go into an HTTP header as it is: nothing was ever sent.
    srv = serve()
    assert _send(nc._deliver_ntfy_tracked, NtfyChannel(topic_url=srv.url("/topic"))) == (True, "")
    raw, charset = email.header.decode_header(srv.requests[0][2]["Title"])[0]
    assert raw.decode(charset) == "NetSentinel — Host Down"


def test_telegram_accepts_names_with_markdown_characters():
    # One "_" in a device name is an unclosed italic in Markdown: Telegram answers 400.
    body = nc._telegram_body("42", _alert(message="my_tv is down"))
    assert body["parse_mode"] == "HTML"
    assert "my_tv is down" in body["text"]
    assert "&lt;2&gt;" in nc._telegram_body("42", _alert())["text"]


# ── A message that did not arrive is reported, in plain words ─────────────────

def _is_plain(why: str) -> bool:
    return bool(why) and not any(r in why for r in RAW)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410, 429, 500])
@pytest.mark.parametrize("fn, channel", [
    (nc._deliver_webhook_tracked, _hook),
    (nc._deliver_ntfy_tracked, lambda url: NtfyChannel(topic_url=url)),
])
def test_a_refusal_is_not_sent(serve, fn, channel, status):
    ok, why = _send(fn, channel(serve(lambda *_a: (status, {})).url()))
    assert not ok and _is_plain(why)


@pytest.mark.parametrize("url", [
    "", "443", "hooks.slack.com/services/T/B/x", "https://", "http://exa mple.com/x y",
    "http://127.0.0.1:port/", "file:///etc/hosts", "https://exämple..com/x",
])
def test_not_a_web_address(url):
    ok, why = _send(nc._deliver_webhook_tracked, _hook(url))
    assert not ok and _is_plain(why)
    assert "address" in why


def test_closed_port():
    ok, why = _send(nc._deliver_webhook_tracked, _hook(f"http://127.0.0.1:{_closed_port()}/x"))
    assert not ok and _is_plain(why)


def test_a_redirect_that_drops_the_message_is_not_sent(serve):
    # http:// to https://: Python follows with a GET, so the page answers and the alert is gone.
    target = serve()
    front = serve(lambda path, *_a: (301, {"Location": target.url(path)}))
    ok, why = _send(nc._deliver_ntfy_tracked, NtfyChannel(topic_url=front.url("/topic")))
    assert target.requests[0][0] == "GET"
    assert not ok and _is_plain(why)


def test_a_redirect_to_the_result_page_is_sent(serve):
    # Google Apps Script runs the POST, then sends the caller on to the result.
    result = serve()
    front = serve(lambda *_a: (302, {"Location": result.url("/echo", "localhost")}))
    assert _send(nc._deliver_webhook_tracked, _hook(front.url("/exec"))) == (True, "")


@pytest.mark.parametrize("fn, channel", [
    (nc._deliver_pushover_tracked, PushoverChannel()),
    (nc._deliver_telegram_tracked, TelegramChannel()),
    (nc._deliver_ntfy_tracked, NtfyChannel()),
    (nc._deliver_email_tracked, EmailChannel()),
])
def test_nothing_filled_in(fn, channel):
    ok, why = _send(fn, channel)
    assert not ok and _is_plain(why)
    assert "_" not in why, "a setting's name in the code means nothing to the user"


class _PlainSmtp:
    """A mail server without encryption, as on port 25."""

    def __init__(self):
        self._sock = socket.create_server(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            conn, _ = self._sock.accept()
            with conn, conn.makefile("rb") as lines:
                conn.sendall(b"220 test\r\n")
                for line in lines:
                    conn.sendall(b"221 bye\r\n" if line.upper().startswith(b"QUIT") else b"250 ok\r\n")
        except OSError:
            pass  # the client hung up; the test looks at what the client reports
        finally:
            self._sock.close()


def test_mail_server_without_encryption_names_the_port():
    ch = EmailChannel(smtp_host="127.0.0.1", smtp_port=_PlainSmtp().port, to_addrs=["a@b.c"], timeout_s=3)
    ok, why = _send(nc._deliver_email_tracked, ch)
    assert not ok and _is_plain(why)
    assert "587" in why and "465" in why


def test_a_refused_recipient_is_named_as_such():
    import smtplib
    why = nc._why(smtplib.SMTPRecipientsRefused({"a@b.c": (550, b"no such user")}))
    assert _is_plain(why) and "To address" in why


# ── Background delivery stays non-fatal and is recorded ───────────────────────

def test_router_records_the_failure_and_goes_on():
    router = NotificationRouter()
    router.set_channels([_hook("443")])
    router.dispatch(_alert())
    deadline = time.time() + 5
    while time.time() < deadline and router.get_delivery_log()[0]["status"] == "PENDING":
        time.sleep(0.02)
    entry = router.get_delivery_log()[0]
    assert entry["status"] == "FAILED" and _is_plain(entry["error"])


# ── The page ──────────────────────────────────────────────────────────────────

@pytest.fixture
def page(qt_app):
    pytest.importorskip("PyQt6")
    from ui.pages.notifications_page import NotificationsPage
    p = NotificationsPage()
    yield p
    p.deleteLater()


def _press(page, key, press, seconds=5.0):
    from PyQt6.QtWidgets import QApplication
    press()
    deadline = time.time() + seconds
    while time.time() < deadline and not page._test_btns[key].isEnabled():
        QApplication.processEvents()
        time.sleep(0.01)
    assert page._test_btns[key].isEnabled(), "the test never ended"
    return page._test_labels[key].text()


def test_button_says_sent_only_when_it_was(page, serve):
    page._webhook_url.setText(serve().url())
    assert "✓ Sent" in _press(page, "webhook", page._test_webhook)


@pytest.mark.parametrize("url", ["", "443", "refused", "closed"])
def test_button_says_not_sent(page, serve, url):
    url = {"refused": serve(lambda *_a: (400, {})).url(),
           "closed": f"http://127.0.0.1:{_closed_port()}/x"}.get(url, url)
    page._webhook_url.setText(url)
    text = _press(page, "webhook", page._test_webhook)
    assert "✗ Not sent" in text and "✓" not in text
    assert page._test_labels["webhook"].wordWrap(), "the reason must not be cut off"


def test_an_old_success_does_not_wipe_the_next_failure(page, serve, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    from ui.pages import notif_channel_panels as panels
    timers: list = []

    class _Timer:
        def __init__(self, _s, fn):
            timers.append(fn)

        def start(self):
            pass

    page._webhook_url.setText(serve().url())
    monkeypatch.setattr(panels.threading, "Timer", _Timer)
    _press(page, "webhook", page._test_webhook)
    page._webhook_url.setText("443")
    _press(page, "webhook", page._test_webhook)
    timers[0]()
    QApplication.processEvents()
    assert "Not sent" in page._test_labels["webhook"].text()
    assert not page._test_labels["webhook"].isHidden()


@pytest.mark.parametrize("press, attrs", [
    ("_test_email", ["password"]),
    ("_test_pushover", ["api_token", "user_key"]),
    ("_test_ntfy", ["access_token"]),
    ("_test_telegram", ["bot_token"]),
])
def test_after_a_restart_the_test_uses_the_stored_secret(page, monkeypatch, press, attrs):
    # The field is empty then and shows dots; the password is in the OS keychain.
    from ui.pages import notif_channel_panels as panels
    monkeypatch.setattr(panels, "_load_secret", lambda key: f"stored:{key}")
    for key, field in ((panels._KR_EMAIL_PASS_KEY, page._email_pass),
                       (panels._KR_PUSHOVER_TOKEN_KEY, page._pushover_token),
                       (panels._KR_PUSHOVER_USER_KEY, page._pushover_user),
                       (panels._KR_NTFY_TOKEN_KEY, page._ntfy_token),
                       (panels._KR_TELEGRAM_TOKEN_KEY, page._telegram_token)):
        page._kr_restore_field(key, field)
    seen: list = []
    monkeypatch.setattr(page, "_run_test", lambda _k, _fn, ch, _a: seen.append(ch))
    getattr(page, press)()
    assert all(getattr(seen[0], a).startswith("stored:") for a in attrs)


def test_page_and_help_make_the_same_promise(page):
    from PyQt6.QtWidgets import QLabel
    from ui.help import _PAGE_HELP
    on_page = " ".join(w.text() for w in page.findChildren(QLabel))
    in_help = " ".join(_PAGE_HELP["Notifications"]["hidden"])
    for service in ("Slack", "Teams", "Discord"):
        assert service in on_page and service in in_help
    assert "relay" not in in_help, "help said Slack and Discord need one"
    assert "connector" not in on_page, "Microsoft retired Teams connectors in May 2026"
