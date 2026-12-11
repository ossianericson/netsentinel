"""Shared diagnostic destinations. Never modifies system networking."""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProbeSettings:
    ping_hosts: tuple[str, ...] = ("8.8.8.8", "1.1.1.1", "google.com")
    tcp_hosts: tuple[str, ...] = ("www.speedtest.net", "www.cloudflare.com", "www.google.com")
    dns_name: str = "www.google.com"
    dns_servers: tuple[str, ...] = ("1.1.1.1", "8.8.8.8", "9.9.9.9")
    web_url: str = "http://www.msftconnecttest.com/connecttest.txt"
    logger_http_url: str = "http://connectivitycheck.gstatic.com/generate_204"

    extra_http_urls: tuple[str, ...] = ("https://1.1.1.1", "http://captive.apple.com/hotspot-detect.html")
    ipv6_ping_host: str = "2606:4700:4700::1111"
    ipv6_fallback_host: str = "www.google.com"
    download_url: str = "https://speed.cloudflare.com/__down?bytes=2097152"
    load_url: str = "https://speed.cloudflare.com/__down?bytes=25000000"
    public_ip_urls: tuple[str, ...] = ("https://api.ipify.org", "https://icanhazip.com",
                                       "https://ifconfig.me/ip", "https://ipinfo.io/ip")
    leak_base_url: str = "https://bash.ws/dnsleak/test/"
    leak_domain: str = "bash.ws"

    @property
    def quick_ping_host(self) -> str:
        return self.ping_hosts[1] if self.ping_hosts == DEFAULTS.ping_hosts else self.ping_hosts[0]

    @property
    def availability_hosts(self) -> tuple[str, ...]:
        return self.ping_hosts[:2] if self.ping_hosts == DEFAULTS.ping_hosts else self.ping_hosts

    @property
    def internet_reference_hosts(self) -> tuple[str, ...]:
        # Reads tcp_hosts only (port 443 checks); the default list keeps v2.6.2's hosts.
        if self.tcp_hosts == DEFAULTS.tcp_hosts:
            return ("1.1.1.1", "8.8.8.8")
        return self.tcp_hosts

    @property
    def isp_reference_resolvers(self) -> tuple[str, ...]:
        if self.dns_servers == DEFAULTS.dns_servers:
            return (self.dns_servers[1], self.dns_servers[0], "208.67.222.222")
        return self.dns_servers

    @property
    def route_reference(self) -> str:
        return self.dns_servers[1] if self.dns_servers == DEFAULTS.dns_servers else self.dns_servers[0]

    @property
    def diagnostic_ping_hosts(self) -> tuple[str, ...]:
        if self.ping_hosts == DEFAULTS.ping_hosts:
            return tuple(reversed(self.ping_hosts[:2])) + (
                self.ping_hosts[2], "cloudflare.com",
            )
        return self.ping_hosts

    @property
    def comparison_domains(self) -> tuple[str, ...]:
        if (self.dns_name, self.tcp_hosts) == (DEFAULTS.dns_name, DEFAULTS.tcp_hosts):
            return ("google.com", "cloudflare.com", "amazon.com", "microsoft.com", "github.com")
        return tuple(dict.fromkeys((self.dns_name, *self.tcp_hosts)))


DEFAULTS = ProbeSettings()


class ProbeSettingsError(ValueError):
    """An invalid Probe Targets value; ``field`` is the ProbeSettings field it belongs to."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _host(value: str, *, ipv4: bool = True) -> str:
    original = value.strip()
    value = original.rstrip(".").lower()
    if ipv4:
        try:
            return str(ipaddress.IPv4Address(value))
        except ValueError:
            pass  # Not an IPv4 literal; validate it as a hostname below.
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError(f"'{original}' is not a valid hostname.") from exc
    if len(value) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in value.split(".")
    ) or not any(c.isalpha() for c in value):
        raise ValueError(f"'{original}' is not a valid hostname.")
    return value


def _ipv4(value: str) -> str:
    try:
        return str(ipaddress.IPv4Address(value.strip()))
    except ValueError as exc:
        raise ValueError(f"'{value.strip()}' is not an IPv4 address.") from exc


def _ipv6(value: str) -> str:
    try:
        return str(ipaddress.IPv6Address(value.strip()))
    except ValueError as exc:
        raise ValueError(f"'{value.strip()}' is not an IPv6 address.") from exc


def _url(value: str) -> str:
    message = f"'{value}' is not an HTTP or HTTPS URL (without a username or password)."
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
            raise ValueError(message)
        if ":" in url.hostname:
            ipaddress.IPv6Address(url.hostname)
        else:
            _host(url.hostname)
        _ = url.port
    except ValueError as exc:
        raise ValueError(message) from exc
    return value


def parse_probe_settings(values: dict[str, str]) -> ProbeSettings:
    """Validate form or file values; raises ProbeSettingsError naming the bad field."""
    values = {**settings_fields(DEFAULTS), **values}

    def field(key, parse):
        try:
            return parse(values[key])
        except ProbeSettingsError:
            raise
        except ValueError as exc:
            raise ProbeSettingsError(key, str(exc)) from exc

    def entries(text: str, parse) -> tuple[str, ...]:
        return tuple(dict.fromkeys(parse(x.strip()) for x in text.split(",") if x.strip()))

    def hosts(parse=_host):
        def run(text: str) -> tuple[str, ...]:
            items = entries(text, parse)
            if not 1 <= len(items) <= 5:
                raise ValueError("Enter 1 to 5 comma-separated entries.")
            return items
        return run

    def urls(text: str) -> tuple[str, ...]:
        items = entries(text, _url)
        if len(items) > 5:
            raise ValueError("Enter up to 5 comma-separated URLs.")
        return items

    def optional_url(text: str) -> str:
        return _url(text.strip()) if text.strip() else ""

    def leak_url(text: str) -> str:
        url = optional_url(text)
        if url and (urlsplit(url).query or urlsplit(url).fragment):
            raise ValueError("The base URL must not have a query or fragment.")
        return url

    return ProbeSettings(
        ping_hosts=field("ping_hosts", hosts()),
        tcp_hosts=field("tcp_hosts", hosts()),
        dns_name=field("dns_name", lambda v: _host(v, ipv4=False)),
        dns_servers=field("dns_servers", hosts(_ipv4)),
        web_url=field("web_url", lambda v: _url(v.strip())),
        logger_http_url=field("logger_http_url", lambda v: _url(v.strip())),
        extra_http_urls=field("extra_http_urls", urls),
        ipv6_ping_host=field("ipv6_ping_host", _ipv6),
        ipv6_fallback_host=field("ipv6_fallback_host", lambda v: _host(v, ipv4=False)),
        download_url=field("download_url", optional_url),
        load_url=field("load_url", optional_url),
        public_ip_urls=field("public_ip_urls", urls),
        leak_base_url=field("leak_base_url", leak_url),
        leak_domain=field("leak_domain", lambda v: _host(v, ipv4=False)),
    )


def settings_fields(settings: ProbeSettings) -> dict[str, str]:
    return {k: ", ".join(v) if isinstance(v, tuple) else v for k, v in asdict(settings).items()}


def _path() -> Path:
    from modules.app_paths import get_app_data_dir   # not modules.utils: cycle (RULE-LINT5)

    return get_app_data_dir() / "probe-settings.json"


FILE_FORMAT = 2   # {"format": 2, <fields that differ from DEFAULTS>}; v2.6.2 wrote all, no key


def read_probe_settings(path: Path) -> ProbeSettings:
    """Read a format-2 (sparse) or v2.6.2 (full, no "format") file; refuse anything else."""
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict):
        raise ValueError("Probe settings must be a JSON object.")
    if "format" in values:
        fmt = values.pop("format")
        if type(fmt) is not int or fmt != FILE_FORMAT:
            raise ValueError(f"Unsupported probe settings format: {fmt!r}")
    unknown = sorted(set(values) - set(settings_fields(DEFAULTS)))
    if unknown:
        raise ValueError(f"Unknown probe settings: {', '.join(unknown)}")
    if not all(isinstance(v, str) for v in values.values()):
        raise ValueError("Probe settings must contain string values.")
    return parse_probe_settings(values)


@dataclass(frozen=True)
class ProbeSettingsStatus:
    """Whether the saved file was usable. ``message`` is for the UI; ``detail`` is raw."""
    ok: bool = True
    message: str = ""
    detail: str = ""


_UNREADABLE = ("Your saved probe targets could not be read, so the defaults are in use. "
               "Saving here replaces the file.")
_lock = threading.Lock()
_cache: tuple[tuple, ProbeSettings, ProbeSettingsStatus] | None = None


def _forget_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def load_probe_settings() -> ProbeSettings:
    """The effective profile; the file is re-read only when its mtime or size changes.

    A damaged file yields DEFAULTS, one warning in the app log per file version, and a
    ``probe_settings_status()`` the Probe Targets card shows (audit F1/F4, A1).
    """
    global _cache
    path = _path()
    try:
        st = path.stat()
        key: tuple = (str(path), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        key = (str(path), None)
    except OSError as exc:
        key = (str(path), "stat-error", type(exc).__name__)
    with _lock:
        if _cache is not None and _cache[0] == key:
            return _cache[1]
    status = ProbeSettingsStatus()
    settings = DEFAULTS
    if key[1] is not None:
        try:
            settings = read_probe_settings(path)
        except (OSError, ValueError) as exc:
            _log.warning("Probe settings file %s is unusable; using defaults: %s", path, exc)
            status = ProbeSettingsStatus(ok=False, message=_UNREADABLE, detail=str(exc))
    with _lock:
        _cache = (key, settings, status)
    return settings


def probe_settings_status() -> ProbeSettingsStatus:
    """Status of the file behind the last ``load_probe_settings()`` (loads if needed)."""
    load_probe_settings()
    with _lock:
        return _cache[2] if _cache is not None else ProbeSettingsStatus()


def save_probe_settings(settings: ProbeSettings) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            defaults = settings_fields(DEFAULTS)
            changed = {k: v for k, v in settings_fields(settings).items() if v != defaults[k]}
            json.dump({"format": FILE_FORMAT, **changed}, out, indent=2)
            out.write("\n")
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
            _forget_cache()
