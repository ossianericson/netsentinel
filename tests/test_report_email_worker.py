"""Home → weekly report → "Email me this report" (trust work, session 27).

Two faults of v2.8.0: the mail was sent by the window's own thread, so the app stood still until
the mail server had answered, or for its whole time limit; and the report, which is a web page,
went out as plain text, so the reader got its source.
"""
from __future__ import annotations

import email
import smtplib
import threading
import time

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from modules.metric_store import MetricStore  # noqa: E402
from modules.notification_router import EmailChannel  # noqa: E402
from ui.widgets.weekly_report_card import email_weekly_report  # noqa: E402
from workers.base_worker import running_threads  # noqa: E402
from workers.report_email_worker import ReportEmailWorker  # noqa: E402


class _MailServer:
    """What smtplib.SMTP talks to. It answers when ``open_`` is set."""

    def __init__(self):
        self.open_ = threading.Event()
        self.mails: list = []
        self.refuses: Exception | None = None

    def __call__(self, *_args, **_kwargs):
        assert self.open_.wait(20)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, _user, _password):
        if self.refuses:
            raise self.refuses

    def sendmail(self, _sender, _to, text):
        self.mails.append(email.message_from_string(text))


@pytest.fixture
def world(monkeypatch, tmp_path):
    """(press the button, the mail server, what the window said)"""
    qt = QApplication.instance() or QApplication([])
    server, said = _MailServer(), []
    monkeypatch.setattr(smtplib, "SMTP", server)
    monkeypatch.setattr("ui.widgets.toast.ToastManager.show",
                        staticmethod(lambda text, kind="info", *_a, **_k: said.append((kind, text))))
    channel = EmailChannel(enabled=True, smtp_host="mail.example.com", username="me",
                           password="secret", from_addr="me@example.com", to_addrs=["me@example.com"])
    router = type("Router", (), {"get_channels": lambda self: [channel]})()
    store = MetricStore(db_path=tmp_path / "t.db")

    def on_its_way():
        return [t for t in running_threads() if isinstance(t, ReportEmailWorker)]

    def finished():
        limit = time.monotonic() + 30
        while on_its_way() and time.monotonic() < limit:
            qt.processEvents()
            time.sleep(0.01)
        qt.processEvents()
        assert not on_its_way()

    yield (lambda: email_weekly_report(store, router)), server, said, finished
    server.open_.set()
    finished()
    store.close()


def test_the_window_does_not_wait_for_the_mail_server(world):
    press, server, said, finished = world
    began = time.monotonic()
    press()
    press()                                     # nothing seems to happen, so press again
    assert time.monotonic() - began < 5         # the server above keeps silent for 20
    assert said == [("info", "Sending the weekly report…")]

    server.open_.set()
    finished()
    assert len(server.mails) == 1
    assert said[1:] == [("success", "Weekly report emailed.")]


def test_the_report_arrives_as_a_page_and_not_as_its_source(world):
    press, server, _said, finished = world
    server.open_.set()
    press()
    finished()
    (mail,) = server.mails
    assert mail.get_content_type() == "text/html"
    text = mail.get_payload(decode=True).decode(mail.get_content_charset())
    assert "<h1>NetSentinel Weekly Digest</h1>" in text and " – " in text


def test_a_refused_sign_in_is_named(world):
    press, server, said, finished = world
    server.open_.set()
    server.refuses = smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials")
    press()
    finished()
    (kind, text) = said[-1]
    assert kind == "error" and "not sent" in text and "password" in text
    assert "535" not in text and not server.mails


def test_a_password_that_the_protocol_cannot_carry_is_not_a_crash(world):
    press, server, said, finished = world
    server.open_.set()
    server.refuses = UnicodeEncodeError("ascii", "sö", 1, 2, "ordinal not in range(128)")
    press()
    finished()
    assert said[-1][0] == "error" and "codec" not in said[-1][1]


def test_the_report_counts_like_the_pages(tmp_path):
    """Nobody could read this report before, so nobody saw that a recovery counted as an alert, a
    solved CVE as a CVE, and 99.97 % as 100."""
    import re

    from modules.digest_builder import build_digest_html
    store = MetricStore(db_path=tmp_path / "t.db")
    now = int(time.time())
    try:
        for is_back in (False, True):
            store.record_alert_fired(rule_name="Host Down", host="10.0.0.5", message="m", ts=now - 60,
                                     severity="HEALTHY" if is_back else "CRITICAL",
                                     rule_type="HOST_DOWN", is_resolution=is_back)
        for cve in ("CVE-2024-1", "CVE-2024-2", "CVE-2024-3"):
            store.upsert_cve_lifecycle(cve, "ssh", "10.0.0.5", 7.5, "HIGH", "d")
        solved = store.list_cve_lifecycles()[0]
        store.update_cve_state(solved["id"], "Remediated")
        for n in range(12):                                     # .11 missed one check of 4,000
            checks = [{"ip": f"10.0.0.{n}", "mac": None, "hostname": None, "rtt_ms": None, "ts": now - i,
                       "state": "DOWN" if n == 11 and i == 5 else "UP"} for i in range(4000 if n == 11 else 3)]
            store.record_availability_cycle([], checks)
        page = re.sub(r"<style>.*?</style>", "", build_digest_html(store), flags=re.S)
    finally:
        store.close()
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert " Alerts 1 " in text and " Host Down 1 " in text
    assert " Open CVEs 2 " in text
    assert "10.0.0.11 — 99.9%" in text and "The 10 lowest of 12 devices." in text
