"""
SSL/TLS certificate checker.

For each open HTTPS port found (443, 8443), fetches the certificate and
returns expiry date, issuer, subject, and whether it is self-signed.
No admin or raw sockets required — uses the standard ssl module.
"""

import ipaddress
import ssl
import logging
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Optional

from cryptography import x509
from modules.error_text import reason as _reason
from cryptography.x509.oid import NameOID

_log = logging.getLogger(__name__)

_TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
_LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal", ".home.arpa", ".localdomain")


@dataclass
class CertInfo:
    host: str
    port: int
    subject: str = ""
    issuer: str = ""
    not_before: str = ""
    not_after: str = ""
    days_remaining: int = 0
    is_self_signed: bool = False
    is_expired: bool = False
    error: str = ""
    verdict: str = ""
    not_testable:        bool = False
    not_testable_reason: str  = ""


def _name_text(name: x509.Name) -> str:
    """Common name, else organisation, of a subject or issuer; "" when it has neither."""
    for oid in (NameOID.COMMON_NAME, NameOID.ORGANIZATION_NAME):
        for attribute in name.get_attributes_for_oid(oid):
            return str(attribute.value)
    return ""


def is_local_self_signed(host: str, self_signed: bool) -> bool:
    """A self-signed certificate on a device on the user's own network: what routers, NAS
    boxes and printers ship with. Nobody can renew it, so it is no finding or alert."""
    if not self_signed:
        return False
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return "." not in host or host.lower().rstrip(".").endswith(_LOCAL_SUFFIXES)


def read_certificate(info: CertInfo, der: bytes, now: datetime) -> None:
    """Fill ``info`` from a DER certificate. Times are UTC, as in the certificate."""
    cert = x509.load_der_x509_certificate(der)
    info.subject = _name_text(cert.subject)
    info.issuer = _name_text(cert.issuer)
    starts, expires = cert.not_valid_before_utc, cert.not_valid_after_utc
    info.not_before = starts.strftime(_TIME_FORMAT)
    info.not_after = expires.strftime(_TIME_FORMAT)
    info.days_remaining = (expires - now).days
    info.is_expired = expires <= now
    info.is_self_signed = cert.issuer == cert.subject   # full names: many have no common name

    where = f"{info.host}:{info.port}"
    if info.is_expired:
        info.verdict = f"🔴 EXPIRED cert on {where} (expired {info.not_after})"
    elif starts > now:
        info.verdict = (f"🟡 Cert on {where} is not valid until {info.not_before}. "
                        "Check the clock on this PC and on the device")
    elif info.days_remaining < 14:
        info.verdict = f"🟡 Cert expiring soon: {info.days_remaining} days left on {where}"
    elif info.is_self_signed:
        info.verdict = f"🟡 Self-signed cert on {where} — not trusted by browsers"
    else:
        info.verdict = (f"✅ Cert on {where} is in date — {info.days_remaining} days remaining, "
                        f"issued by {info.issuer or 'an unnamed issuer'}")


def check_cert(host: str, port: int = 443, timeout: float = 5.0) -> CertInfo:
    """Retrieve and analyse the TLS certificate for host:port."""
    info = CertInfo(host=host, port=port)
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode    = ssl.CERT_NONE   # we inspect manually — cert is evaluated in code below
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2  # lgtm[py/insecure-protocol] — TLS 1.2+ enforced; CERT_NONE is intentional for manual inspection  # still require TLS 1.2+
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with ctx.wrap_socket(raw, server_hostname=host) as tls:
                # The bytes, not the parsed form: with CERT_NONE Python leaves that one empty,
                # which read as "presented no certificate" for every host.
                der = tls.getpeercert(binary_form=True)

        if not der:
            info.not_testable = True
            info.not_testable_reason = (
                f"{host}:{port} completed a TLS handshake but presented no certificate to "
                "inspect, so this scan cannot confirm anything about its certificate."
            )
            info.error   = "No certificate returned"
            info.verdict = f"⚠ Could not test {host}:{port} — {info.not_testable_reason}"
            return info

        read_certificate(info, der, datetime.now(timezone.utc))
    except ssl.SSLError as exc:
        _log.info("TLS error on %s:%s: %s", host, port, exc)
        info.error   = "TLS handshake failed"
        info.verdict = (
            f"🟡 {host}:{port} answered, but no encrypted connection could be agreed. It may only "
            "support old encryption, or not use encryption on this port. If it is your own "
            "device, look for a firmware update."
        )
    except (ConnectionRefusedError, OSError) as exc:
        # The host was never reached (refused, unreachable, timed out, or
        # unresolvable) -- distinct from ssl.SSLError above, which means the
        # host WAS reached and responded with a genuine TLS-level problem.
        info.error   = "Connection refused"
        info.not_testable = True
        info.not_testable_reason = (
            f"Could not connect to {host}:{port}. {_reason(exc)} This scan cannot confirm "
            "anything about its certificate."
        )
        info.verdict = f"⚠ Could not test {host}:{port} — {info.not_testable_reason}"
    except Exception as exc:
        info.error   = "Check failed"
        info.verdict = f"Could not check {host}:{port}. {_reason(exc)}"

    return info


def check_host_certs(
    host: str,
    ports: Optional[List[int]] = None,
    progress_cb=None,
) -> List[CertInfo]:
    """Check TLS certificates on all specified ports for a host."""
    _cb    = progress_cb or (lambda m: None)
    ports  = ports or [443, 8443]
    results: List[CertInfo] = []
    for port in ports:
        _cb(f"Checking TLS cert on {host}:{port}…")
        info = check_cert(host, port)
        # CertInfo-drop bug (Sprint 5b C): a not_testable result must never be
        # silently discarded, even on the rare path where verdict wasn't set.
        if not info.error or info.verdict or info.not_testable:
            results.append(info)
    return results
