"""
https_trust.py — the certificates that NetSentinel trusts: those Windows has, and certifi's.

Windows downloads a root certificate only when its own code meets a site that needs it. Edge and
Chrome bring a list of their own, so on many PCs the Windows store holds few, and Python, which
reads nothing else, called valid public sites untrusted (RULE-NET3): downloads failed, and
What's Wrong? blamed the line for "packets lost in the secure handshake".

Pure Python — no PyQt imports.
"""
from __future__ import annotations

import logging
import ssl
from typing import Any, Optional

__all__ = ["https_context", "public_context", "trust_public_roots"]

_log = logging.getLogger(__name__)

_context: Optional[ssl.SSLContext] = None


def public_context() -> ssl.SSLContext:
    """A new verifying context that knows the system's roots and certifi's."""
    ctx = ssl.create_default_context()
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
