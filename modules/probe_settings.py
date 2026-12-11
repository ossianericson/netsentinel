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
        return tuple(reversed(self.ping_hosts[:2])) if self == DEFAULTS else self.tcp_hosts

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
        if (self.dns_name, self.tcp_hosts, self.ping_hosts) == (
            DEFAULTS.dns_name, DEFAULTS.tcp_hosts, DEFAULTS.ping_hosts
        ):
            return (self.ping_hosts[2], "cloudflare.com", "amazon.com", "microsoft.com", "github.com")
        return tuple(dict.fromkeys((self.dns_name, *self.tcp_hosts)))


DEFAULTS = ProbeSettings()


def _host(value: str, *, ipv4: bool = True) -> str:
    value = value.strip().rstrip(".").lower()
    if ipv4:
        try:
            return str(ipaddress.IPv4Address(value))
        except ValueError:
            pass  # Not an IPv4 literal; validate it as a hostname below.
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
    if ":" in url.hostname:
        ipaddress.IPv6Address(url.hostname)
    else:
        _host(url.hostname)
    _ = url.port
    return value


def parse_probe_settings(values: dict[str, str]) -> ProbeSettings:
    values = {**settings_fields(DEFAULTS), **values}

    def hosts(key, parse=_host):
        items = tuple(dict.fromkeys(parse(x.strip()) for x in values[key].split(",") if x.strip()))
        if not 1 <= len(items) <= 5:
            raise ValueError("Enter 1 to 5 comma-separated hosts or resolver addresses.")
        return items

    def urls(key: str) -> tuple[str, ...]:
        items = tuple(dict.fromkeys(_url(x.strip()) for x in values[key].split(",") if x.strip()))
        if len(items) > 5:
            raise ValueError("Enter up to 5 comma-separated URLs.")
        return items

    def optional_url(key: str) -> str:
        value = values[key].strip()
        return _url(value) if value else ""

    leak_base_url = optional_url("leak_base_url")
    if leak_base_url and (urlsplit(leak_base_url).query or urlsplit(leak_base_url).fragment):
        raise ValueError("Leak endpoint base URL must not have a query or fragment.")
    return ProbeSettings(
        ping_hosts=hosts("ping_hosts"),
        tcp_hosts=hosts("tcp_hosts"),
        dns_name=_host(values["dns_name"], ipv4=False),
        dns_servers=hosts("dns_servers", lambda s: str(ipaddress.IPv4Address(s))),
        web_url=_url(values["web_url"].strip()),
        logger_http_url=_url(values["logger_http_url"].strip()),
        extra_http_urls=urls("extra_http_urls"),
        ipv6_ping_host=str(ipaddress.IPv6Address(values["ipv6_ping_host"].strip())),
        ipv6_fallback_host=_host(values["ipv6_fallback_host"], ipv4=False),
        download_url=optional_url("download_url"),
        load_url=optional_url("load_url"),
        public_ip_urls=urls("public_ip_urls"),
        leak_base_url=leak_base_url,
        leak_domain=_host(values["leak_domain"], ipv4=False),
    )


def settings_fields(settings: ProbeSettings) -> dict[str, str]:
    return {k: ", ".join(v) if isinstance(v, tuple) else v for k, v in asdict(settings).items()}


def _path() -> Path:
    from modules.utils import get_app_data_dir

    return get_app_data_dir() / "probe-settings.json"


def read_probe_settings(path: Path) -> ProbeSettings:
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
        raise ValueError("Probe settings must contain string values.")
    return parse_probe_settings(values)


def load_probe_settings() -> ProbeSettings:
    try:
        return read_probe_settings(_path())
    except (OSError, ValueError):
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
