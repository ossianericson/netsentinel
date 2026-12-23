"""
Notification delivery helpers — per-channel send functions.

Extracted from modules/notification_router.py (S20-3 sprint split).
All public names remain importable from modules.notification_router for
backwards compatibility via re-exports in that module.
"""

from __future__ import annotations

import html
import http.client
import json
import logging
import re
import smtplib
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from email.header import Header
from typing import Callable

_log = logging.getLogger(__name__)

from modules.alert_engine import AlertFired
from modules.error_text import reason as _reason


# ── Payload builder ───────────────────────────────────────────────────────────

def _build_payload(alert: AlertFired) -> dict:
    """Canonical JSON-serialisable dict for webhook / email bodies."""
    return {
        "ts":        alert.ts,
        "rule_name": alert.rule_name,
        "rule_type": alert.rule_type,
        "host":      alert.host,
        "severity":  alert.severity,
        "message":   alert.message,
        "value":     alert.value,
    }


# ── Webhook formats ───────────────────────────────────────────────────────────

_SEVERITY_LABEL = {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Warning",
                   "WARNING": "Warning", "INFO": "Info", "HEALTHY": "Recovered"}

_DISCORD_HOSTS = ("discord.com", "discordapp.com")
#: Teams webhooks made with the Workflows app, and the older webhook.office.com ones.
_TEAMS_HOSTS = ("logic.azure.com", "api.powerplatform.com", "webhook.office.com")
#: Discord refuses a longer message as a whole.
_DISCORD_MAX = 2000


def _on_host(host: str, domains: tuple) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _webhook_service(url: str) -> str:
    """"slack", "discord", "teams", or "" for any other address."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:  # e.g. an unclosed [ — _post() reports it
        return ""
    host = parts.hostname or ""
    if host in ("hooks.slack.com", "hooks.slack-gov.com") and parts.path.startswith("/services/"):
        return "slack"
    if _on_host(host, _DISCORD_HOSTS) and parts.path.startswith("/api/") and "/webhooks/" in parts.path:
        # Discord takes Slack's format at the same address with /slack at the end.
        return "slack" if parts.path.rstrip("/").endswith("/slack") else "discord"
    return "teams" if _on_host(host, _TEAMS_HOSTS) else ""


def _webhook_body(url: str, alert: AlertFired) -> dict:
    """The message in the form the service at ``url`` accepts.

    Slack refuses a message without ``text``, Discord one without ``content`` and Teams
    one without a card. Every other address gets the plain JSON of _build_payload().
    """
    service = _webhook_service(url)
    severity = _SEVERITY_LABEL.get(alert.severity, alert.severity.title())
    if service == "slack":
        def esc(text: str) -> str:
            return html.escape(text, quote=False)
        return {"text": f"*NetSentinel — {esc(alert.rule_name)}* ({severity})\n"
                        f"{esc(alert.host)}: {esc(alert.message)}"}
    if service == "discord":
        def esc(text: str) -> str:
            return re.sub(r"([\\*_~`|])", r"\\\1", text)
        text = (f"**NetSentinel — {esc(alert.rule_name)}** ({severity})\n"
                f"{esc(alert.host)}: {esc(alert.message)}")
        # A device can call itself "@everyone".
        return {"content": text[:_DISCORD_MAX], "allowed_mentions": {"parse": []}}
    if service == "teams":
        card = {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "type": "AdaptiveCard",
            "version": "1.2",
            "body": [
                {"type": "TextBlock", "text": f"NetSentinel — {alert.rule_name}",
                 "weight": "Bolder", "size": "Medium", "wrap": True},
                {"type": "TextBlock", "text": f"{alert.host}: {alert.message}", "wrap": True},
                {"type": "TextBlock", "text": f"Severity: {severity}", "isSubtle": True, "wrap": True},
            ],
        }
        # A private Logic App has the same kind of address: it still finds the plain fields.
        return {**_build_payload(alert), "type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "contentUrl": None,
            "content": card,
        }]}
    return _build_payload(alert)


def _telegram_body(chat_id: str, alert: AlertFired) -> dict:
    # HTML, not Markdown: one "_" in a device name makes Telegram refuse a Markdown message.
    severity = _SEVERITY_LABEL.get(alert.severity, alert.severity.title())
    return {
        "chat_id": chat_id,
        "text": (f"<b>NetSentinel — {html.escape(alert.rule_name)}</b>\n"
                 f"Severity: {severity}\n"
                 f"Host: <code>{html.escape(alert.host)}</code>\n"
                 f"{html.escape(alert.message)}"),
        "parse_mode": "HTML",
    }


# ── Sending, and why it did not work ──────────────────────────────────────────

class _NotSent(Exception):
    """The message did not go out; the text is written for the user."""


_BAD_ADDRESS = "That is not a complete web address. Copy it again; it starts with https://"
_MAIL_PORT = ("The mail server does not work with this port or login method. "
              "Use port 587 (STARTTLS) or port 465 (SSL), as your mail provider says.")


def _post(url: str, data: bytes, headers: dict, timeout: float) -> None:
    """POST ``data``. Returns only when the server at ``url`` took the message."""
    try:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise _NotSent(_BAD_ADDRESS)
        # Discord turns Python's own User-Agent away.
        req = urllib.request.Request(
            url, data=data, headers={"User-Agent": "NetSentinel", **headers}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            landed = resp.geturl()
    except (ValueError, http.client.InvalidURL) as exc:
        raise _NotSent(_BAD_ADDRESS) from exc
    if not isinstance(landed, str) or landed == url:
        return
    # A redirect is followed with a GET, without the message. To another address that is how
    # some services show their result; to the same one (http:// to https://) nothing arrived.
    end = urllib.parse.urlsplit(landed)
    if (end.hostname, end.path.rstrip("/")) == (parts.hostname, parts.path.rstrip("/")):
        raise _NotSent("The server moved this address, and the message was lost on the way. "
                       f"Use this address instead: {end.scheme}://{end.netloc}{end.path}")


def _why(exc: Exception, hint: str = "Check that the address is complete.",
         not_found: str = "") -> str:
    """Why a message was not sent and what to do, in plain words."""
    if isinstance(exc, _NotSent):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 404 and not_found:
            return not_found
        if 400 <= exc.code < 500 and exc.code not in (401, 403, 404, 429):
            _log.info("notification refused: HTTP %s", exc.code)
            return f"The service did not accept the message (HTTP {exc.code}). {hint}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server refused the recipient. Check the To address."
    if isinstance(exc, (smtplib.SMTPNotSupportedError, smtplib.SMTPServerDisconnected)) or (
            isinstance(exc, ssl.SSLError) and not isinstance(exc, ssl.SSLCertVerificationError)):
        _log.info("%s: %s", type(exc).__name__, exc)
        return _MAIL_PORT
    return _reason(exc)


def send_plain_email(channel, subject: str, body: str, subtype: str = "plain",
                     on_err: Callable[[Exception], None] = lambda exc: None) -> bool:
    """Send an arbitrary subject/body email via an already-configured EmailChannel.

    Unlike ``_deliver_email_tracked``, this is not tied to an AlertFired — used by
    on-demand "email me this" actions (e.g. the weekly report card, S8-3).
    ``subtype`` is "html" for a body that is a web page: as "plain" the reader sees its source.
    Returns True on a successful send, False otherwise; ``on_err`` then gets what went wrong.
    """
    from email.mime.text import MIMEText
    if not channel.smtp_host or not channel.to_addrs:
        on_err(smtplib.SMTPRecipientsRefused({}))
        return False
    msg = MIMEText(body, subtype)
    msg["Subject"] = subject
    msg["From"]    = channel.from_addr or channel.username
    msg["To"]      = ", ".join(channel.to_addrs)
    try:
        ctx = ssl.create_default_context()
        if channel.use_tls:
            with smtplib.SMTP(channel.smtp_host, channel.smtp_port,
                              timeout=channel.timeout_s) as smtp:
                smtp.ehlo()
                smtp.starttls(context=ctx)
                if channel.username:
                    smtp.login(channel.username, channel.password)
                smtp.sendmail(msg["From"], channel.to_addrs, msg.as_string())
        else:
            with smtplib.SMTP_SSL(channel.smtp_host, channel.smtp_port,
                                   context=ctx, timeout=channel.timeout_s) as smtp:
                if channel.username:
                    smtp.login(channel.username, channel.password)
                smtp.sendmail(msg["From"], channel.to_addrs, msg.as_string())
        return True
    except (smtplib.SMTPException, OSError) as exc:
        _log.debug("email delivery failed: %s", exc)
        on_err(exc)
        return False


# ── Senders ───────────────────────────────────────────────────────────────────
# Used by the router and by the "Send Test" buttons alike. Each calls on_ok or on_err once.

def _deliver_pushover_tracked(
    channel,
    alert: AlertFired,
    entry: dict,
    on_ok: Callable,
    on_err: Callable,
) -> None:
    """POST to Pushover API with success/failure callbacks."""
    if not channel.api_token or not channel.user_key:
        on_err(entry, "Enter the Pushover app token and user key first.")
        return
    priority = {"INFO": -1, "HEALTHY": -1, "WARNING": 0, "CRITICAL": 1}.get(alert.severity, 0)
    payload = json.dumps({
        "token":    channel.api_token,
        "user":     channel.user_key,
        "title":    f"NetSentinel — {alert.rule_name}",
        "message":  f"{alert.host}: {alert.message}",
        "priority": priority,
    }).encode()
    try:
        _post("https://api.pushover.net/1/messages.json", payload,
              {"Content-Type": "application/json"}, channel.timeout_s)
    except Exception as exc:
        on_err(entry, _why(exc, "Check the app token and the user key."))
    else:
        on_ok(entry)


def _deliver_ntfy_tracked(
    channel,
    alert: AlertFired,
    entry: dict,
    on_ok: Callable,
    on_err: Callable,
) -> None:
    """POST to ntfy.sh (or self-hosted) with success/failure callbacks."""
    if not channel.topic_url:
        on_err(entry, "Enter the ntfy topic address first.")
        return
    priority = {"INFO": "2", "HEALTHY": "2", "WARNING": "3", "CRITICAL": "5"}.get(alert.severity, "3")
    headers = {
        # A header holds Latin-1 only, so "—" stopped every message. ntfy reads RFC 2047.
        "Title":    Header(f"NetSentinel — {alert.rule_name}", "utf-8", maxlinelen=10_000).encode(),
        "Priority": priority,
        "Tags":     f"netsentinel,{alert.severity.lower()}",
    }
    if channel.access_token:
        headers["Authorization"] = f"Bearer {channel.access_token}"
    body = f"{alert.host}: {alert.message}".encode()
    try:
        _post(channel.topic_url, body, headers, channel.timeout_s)
    except Exception as exc:
        on_err(entry, _why(exc, "Check the topic address."))
    else:
        on_ok(entry)


def _deliver_telegram_tracked(
    channel,
    alert: AlertFired,
    entry: dict,
    on_ok: Callable,
    on_err: Callable,
) -> None:
    """POST to Telegram Bot API with success/failure callbacks."""
    if not channel.bot_token or not channel.chat_id:
        on_err(entry, "Enter the Telegram bot token and chat ID first.")
        return
    payload = json.dumps(_telegram_body(channel.chat_id, alert)).encode()
    try:
        _post(f"https://api.telegram.org/bot{channel.bot_token}/sendMessage", payload,
              {"Content-Type": "application/json"}, channel.timeout_s)
    except Exception as exc:
        on_err(entry, _why(
            exc, "Check the chat ID, and send your bot a message first so it may write to you.",
            not_found="Telegram does not know this bot. Check the bot token."))
    else:
        on_ok(entry)


def _deliver_webhook_tracked(
    channel,
    alert: AlertFired,
    entry: dict,
    on_ok: Callable,
    on_err: Callable,
) -> None:
    payload = json.dumps(_webhook_body(channel.url, alert)).encode()
    try:
        _post(channel.url, payload, {"Content-Type": "application/json", **channel.headers},
              channel.timeout_s)
    except Exception as exc:
        on_err(entry, _why(exc, "Check that the address is complete and was made for incoming messages."))
    else:
        on_ok(entry)


def _deliver_email_tracked(
    channel,
    alert: AlertFired,
    entry: dict,
    on_ok: Callable,
    on_err: Callable,
) -> None:
    if not channel.smtp_host or not channel.to_addrs:
        on_err(entry, "Enter the SMTP host and a To address first.")
        return
    import smtplib as _smtplib
    import ssl as _ssl
    from email.mime.text import MIMEText as _MIMEText
    subject = f"[NetSentinel {alert.severity}] {alert.rule_name} — {alert.host}"
    body = (
        f"Alert: {alert.rule_name}\nSeverity: {alert.severity}\n"
        f"Host: {alert.host}\nMessage: {alert.message}\n"
        f"Time: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(alert.ts))}\n"
    )
    msg = _MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = channel.from_addr or channel.username
    msg["To"] = ", ".join(channel.to_addrs)
    try:
        ctx = _ssl.create_default_context()
        if channel.use_tls:
            with _smtplib.SMTP(channel.smtp_host, channel.smtp_port, timeout=channel.timeout_s) as s:
                s.ehlo(); s.starttls(context=ctx)
                if channel.username:
                    s.login(channel.username, channel.password)
                s.sendmail(msg["From"], channel.to_addrs, msg.as_string())
        else:
            with _smtplib.SMTP_SSL(channel.smtp_host, channel.smtp_port, context=ctx, timeout=channel.timeout_s) as s:
                if channel.username:
                    s.login(channel.username, channel.password)
                s.sendmail(msg["From"], channel.to_addrs, msg.as_string())
    except Exception as exc:
        on_err(entry, _why(exc))
    else:
        on_ok(entry)
