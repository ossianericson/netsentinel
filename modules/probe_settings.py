"""Shared diagnostic destinations. Never modifies system networking."""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ProbeSettings:
    ping_hosts: tuple[str, ...] = ("8.8.8.8", "1.1.1.1", "google.com")
    tcp_hosts: tuple[str, ...] = ("www.speedtest.net", "www.cloudflare.com", "www.google.com")
    dns_name: str = "www.google.com"
    dns_servers: tuple[str, ...] = ("1.1.1.1", "8.8.8.8", "9.9.9.9")
    web_url: str = "http://www.msftconnecttest.com/connecttest.txt"
    logger_http_url: str = "http://connectivitycheck.gstatic.com/generate_204"

    @property
    def quick_ping_host(self) -> str:
        return "1.1.1.1" if self.ping_hosts == DEFAULTS.ping_hosts else self.ping_hosts[0]

    @property
    def availability_hosts(self) -> tuple[str, ...]:
        return ("8.8.8.8", "1.1.1.1") if self.ping_hosts == DEFAULTS.ping_hosts else self.ping_hosts


DEFAULTS = ProbeSettings()


def _host(value: str, *, ipv4: bool = True) -> str:
    value = value.strip().rstrip(".").lower()
    if ipv4:
        try:
            return str(ipaddress.IPv4Address(value))
        except ValueError:
            pass
    try:
        value = value.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Enter a valid hostname.") from exc
    if len(value) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in value.split(".")
    ) or not any(c.isalpha() for c in value):
        raise ValueError(f"Invalid hostname: {value}")
    return value


def _url(value: str) -> str:
    url = urlsplit(value)
    if url.scheme not in ("http", "https") or not url.hostname or url.username is not None:
        raise ValueError("Enter an HTTP or HTTPS URL with no username or password.")
    _host(url.hostname)
    _ = url.port
    return value


def parse_probe_settings(values: dict[str, str]) -> ProbeSettings:
    def hosts(key, parse=_host):
        items = tuple(dict.fromkeys(parse(x.strip()) for x in values[key].split(",") if x.strip()))
        if not 1 <= len(items) <= 5:
            raise ValueError("Enter 1 to 5 comma-separated hosts or resolver addresses.")
        return items
    return ProbeSettings(
        ping_hosts=hosts("ping_hosts"),
        tcp_hosts=hosts("tcp_hosts"),
        dns_name=_host(values["dns_name"], ipv4=False),
        dns_servers=hosts("dns_servers", lambda s: str(ipaddress.IPv4Address(s))),
        web_url=_url(values["web_url"].strip()),
        logger_http_url=_url(values["logger_http_url"].strip()),
    )


def settings_fields(settings: ProbeSettings) -> dict[str, str]:
    return {k: ", ".join(v) if isinstance(v, tuple) else v for k, v in asdict(settings).items()}


def _path() -> Path:
    from modules.utils import get_app_data_dir

    return get_app_data_dir() / "probe-settings.json"


def load_probe_settings() -> ProbeSettings:
    try:
        values = json.loads(_path().read_text(encoding="utf-8"))
        if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
            return DEFAULTS
        return parse_probe_settings({**settings_fields(DEFAULTS), **values})
    except (OSError, ValueError, UnicodeError):
        return DEFAULTS


def save_probe_settings(settings: ProbeSettings) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(settings_fields(settings), out, indent=2)
            out.write("\n")
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
