"""
https_trust.py — the certificates that NetSentinel trusts: those the system has, and certifi's.

Windows downloads a root certificate only when its own code meets a site that needs it. Edge and
Chrome bring a list of their own, so on many PCs the Windows store holds few, and Python, which
reads nothing else, called valid public sites untrusted (RULE-NET3): downloads failed, and
What's Wrong? blamed the line for "packets lost in the secure handshake".

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import os
import ssl
from typing import Any, Optional

__all__ = ["https_context", "public_context", "trust_public_roots"]

_log = logging.getLogger(__name__)

_context: Optional[ssl.SSLContext] = None

#: Where a Linux keeps what it trusts: Debian, Ubuntu and Arch · Fedora · older Fedora and Red Hat · openSUSE.
_LINUX_LISTS = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
                "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem")


def _list_that_openssl_misses() -> Optional[str]:
    """OpenSSL looks where the machine that built it has the list. The AppImage is built on Ubuntu, so on Fedora
    it would not know the root of the user's own company, which that PC trusts."""
    looked = ssl.get_default_verify_paths()
    if looked.cafile or looked.capath:
        return None
    return next((path for path in _LINUX_LISTS if os.path.isfile(path)), None)


def public_context() -> ssl.SSLContext:
    """A new verifying context that knows the system's roots and certifi's."""
    ctx = ssl.create_default_context()
    missed = _list_that_openssl_misses()
    if missed:
        try:
            ctx.load_verify_locations(cafile=missed)
        except (OSError, ssl.SSLError):
            _log.info("cannot read the certificates that this system trusts: %s", missed, exc_info=True)
    try:
        import certifi
        ctx.load_verify_locations(cafile=certifi.where())
    except Exception:
        _log.debug("certifi roots unavailable; using the system's only", exc_info=True)
    return ctx


def https_context(*_args: Any, **_kwargs: Any) -> ssl.SSLContext:
    """One for all web requests, because reading the list takes some 30 ms. It says "http/1.1",
    which a mail server may refuse: other protocols take a ``public_context()``."""
    global _context
    if _context is None:
        ctx = public_context()
        ctx.set_alpn_protocols(["http/1.1"])
        # http.client does the same before every connection. That frees the list which another
        # thread, opening a connection with this context, may be reading.
        setattr(ctx, "set_alpn_protocols", lambda _protocols: None)
        _context = ctx
    return _context


def trust_public_roots() -> None:
    """Every ``urlopen("https://…")`` that brings no context of its own uses ``https_context()``.
    Called once by each entry point (app, command line, service)."""
    setattr(ssl, "_create_default_https_context", https_context)
