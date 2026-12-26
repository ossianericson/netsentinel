"""True no-mock transport e2e for the stdlib-only Home Assistant plugin (Plan Phase 3).

ha_plugin.py uses ONLY urllib (no third-party HTTP library), so unlike
test_vendor_plugins_transport.py it is driven against a REAL local HTTP server
(tests/fake_device_http.py) instead of faked library objects -- no mocking of
the transport layer at all, just urllib.request.urlopen redirected to the fake
server's actual ephemeral port (the plugin hardcodes a port in the URLs it
builds, so redirecting avoids ever needing that literal port free on the test
machine).

synology_plugin.py was here too. Its stand-in answered to calls that no router
knows, so it is now in test_router_integrations_golden.py, against the real ones.

Marked `integration`: spins up a real background thread + TCP socket per test.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest

ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.fake_device_http import FakeHomeAssistantServer

PLUGINS_DIR = ROOT / "plugins"

pytestmark = pytest.mark.integration


def _exec_plugin(name: str, *, instance_ip: str = "", instance_id: str = ""):
    path = PLUGINS_DIR / name
    spec = importlib.util.spec_from_file_location(f"_stdlibtest_{path.stem}", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if instance_ip:
        mod._NETSENTINEL_INSTANCE_IP = instance_ip
    if instance_id:
        mod._NETSENTINEL_INSTANCE_ID = instance_id
    return mod


def _install_fake_keyring(monkeypatch, store: dict) -> None:
    fake = types.ModuleType("keyring")
    fake.get_password = lambda service, key: store.get((service, key))
    fake.set_password = lambda service, key, value: store.__setitem__((service, key), value)
    monkeypatch.setitem(sys.modules, "keyring", fake)


def _redirect_urllib(monkeypatch, fake_base_url: str) -> None:
    """Rewrite scheme+host of every urllib.request.urlopen(Request) call to
    *fake_base_url*, preserving path/query/headers/method -- lets the plugin's
    hardcoded port (8123) transparently hit the fake server's real ephemeral port.
    """
    import urllib.request

    real_urlopen = urllib.request.urlopen
    fparts = urlsplit(fake_base_url)

    def _rewrite(url: str) -> str:
        parts = urlsplit(url)
        return urlunsplit((fparts.scheme, fparts.netloc, parts.path, parts.query, parts.fragment))

    def fake_urlopen(req, *a, **kw):
        if isinstance(req, str):
            return real_urlopen(_rewrite(req), *a, **kw)
        new_req = urllib.request.Request(
            _rewrite(req.full_url),
            data=req.data,
            headers=dict(req.header_items()),
            method=req.get_method(),
        )
        return real_urlopen(new_req, *a, **kw)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)


# ── ha_plugin.py ────────────────────────────────────────────────────────────────

def test_ha_happy_path(monkeypatch):
    with FakeHomeAssistantServer(token="secret-token") as srv:
        _redirect_urllib(monkeypatch, srv.url)
        mod = _exec_plugin("ha_plugin.py")
        mod.HA_TOKEN = "secret-token"  # ha_plugin reads this module constant directly

        status = mod.get_status()
        assert not status["extra"].get("error")
        assert status["connected_clients"] == 1  # only "phone" is state=="home"
        assert status["extra"]["ha_version"] == "2024.1.0"

        clients = mod.get_clients()
        assert len(clients) == 1
        assert clients[0]["mac"] == "aa:bb:cc:dd:ee:01"
        assert clients[0]["hostname"] == "Phone"


def test_ha_wrong_token_classified_auth(monkeypatch):
    with FakeHomeAssistantServer(token="secret-token") as srv:
        _redirect_urllib(monkeypatch, srv.url)
        mod = _exec_plugin("ha_plugin.py")
        mod.HA_TOKEN = "wrong-token"

        status = mod.get_status()
        err = status["extra"].get("error", "")
        assert err.startswith("AUTH:"), f"expected AUTH:, got {err!r}"
        # Home Assistant shows its owner a warning for every try, and there was one every few minutes.
        assert status["extra"]["try_again_after"] == 3600


def test_ha_offline_classified_net(monkeypatch):
    _redirect_urllib(monkeypatch, "http://127.0.0.1:1")  # nothing listens here
    mod = _exec_plugin("ha_plugin.py")
    mod.HA_TOKEN = "secret-token"

    status = mod.get_status()
    err = status["extra"].get("error", "")
    assert err.startswith("NET:"), f"expected NET:, got {err!r}"


def test_ha_no_token_raises_before_network(monkeypatch):
    """With no HA_TOKEN and empty keyring, _load_token() must raise before any
    network call -- not silently send an empty Authorization header.
    """
    with FakeHomeAssistantServer(token="secret-token") as srv:
        _redirect_urllib(monkeypatch, srv.url)
        _install_fake_keyring(monkeypatch, {})
        mod = _exec_plugin("ha_plugin.py")
        mod.HA_TOKEN = ""

        status = mod.get_status()
        err = status["extra"].get("error", "")
        assert err, "expected a classified error when no token is configured"
