"""
Speed test data types and backend implementations (Ookla CLI, speedtest-cli, pure-Python HTTP).

Extracted from modules/speed_tester.py (S20-7 sprint split).
Server discovery and geolocation live in modules/speed_tester_servers.py (S20-7b split).
All public names remain importable from modules.speed_tester for backwards compatibility.
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import logging
import os
import platform
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

_log = logging.getLogger(__name__)
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Callable, List, Optional, TypeVar

_T = TypeVar("_T")


# ── Data classes (public) ─────────────────────────────────────────────────────

@dataclass
class SpeedServer:
    id: str
    name: str
    city: str
    country: str
    host: str
    latency_ms: float


@dataclass
class SpeedTestResult:
    download_mbps: float
    upload_mbps: float
    ping_ms: float
    server_name: str
    server_city: str
    server_country: str
    backend: str = ""
    timestamp: str = field(
        default_factory=lambda: datetime.datetime.now().isoformat(timespec="seconds")
    )
    modem_signal: Optional[dict] = None


#: SpeedTestResult.backend of the last-resort backend.
PURE_PYTHON_BACKEND = "Pure-Python"


class PinnedServerUnavailable(RuntimeError):
    """The requested server ID is not offered any more (Ookla retires and renumbers
    servers). run_test() answers it by retrying the same backend with no server ID."""


class SpeedServersUnreachable(RuntimeError):
    """No speed test server could be reached: the server list could not be fetched, or no
    server answered. The speed is unknown, not zero — the caller shows "could not test"
    (the internet may be down, or this network blocks speedtest.net; regional plan R6)."""


class SpeedTestStopped(Exception):
    """The app closes, or the automatic test was switched off: no result, and no other backend. Not a RuntimeError,
    which means everywhere here that this backend failed."""


_STOP_POLL_S = 0.1


def raise_if_stopped(should_stop: Optional[Callable[[], bool]]) -> None:
    if should_stop is not None and should_stop():
        raise SpeedTestStopped()


def run_until_stopped(work: Callable[[], _T], should_stop: Optional[Callable[[], bool]],
                      stop_event: Optional[threading.Event] = None) -> _T:
    """``work()``, and SpeedTestStopped as soon as ``should_stop`` says so (RULE-SHUT1).

    A request that waits for its server looks at no flag for up to 30 s. So the work gets a thread of its own, and a stop
    sets ``stop_event``, which ends the streams at their next piece, and leaves the thread behind. Without ``should_stop``
    (the Run button) nothing of this happens.
    """
    if should_stop is None:
        return work()
    raise_if_stopped(should_stop)
    done: "concurrent.futures.Future[_T]" = concurrent.futures.Future()

    def _run() -> None:
        try:
            done.set_result(work())
        except Exception as exc:      # raised again below, on the thread that waits
            done.set_exception(exc)
        except BaseException as exc:  # such as SystemExit: without an answer the caller would wait forever
            done.set_exception(exc)
            raise

    threading.Thread(target=_run, name="speed-test", daemon=True).start()
    while not concurrent.futures.wait([done], timeout=_STOP_POLL_S).done:
        if should_stop():
            if stop_event is not None:
                stop_event.set()
            raise SpeedTestStopped()
    raise_if_stopped(should_stop)
    return done.result()


# A test whose server stopped responding reports ~0 Mbps and a 30-minute ping
# (1,800,000 ms). That is "nothing was measured", not a slow connection, so it must
# never enter history, averages, ranks or baselines. metric_store_queries_metrics
# filters saved rows on these same two limits.
FAILED_PING_MS = 10_000.0


def is_failed_speed_test(download_mbps: float, ping_ms: Optional[float]) -> bool:
    """True when a speed test measured nothing: no download, or a ping over 10 s."""
    if download_mbps is None or download_mbps <= 0:
        return True
    return ping_ms is not None and ping_ms > FAILED_PING_MS


# ─────────────────────────────────────────────────────────────────────────────
# BACKEND 1 — Ookla CLI binary
# ─────────────────────────────────────────────────────────────────────────────

def _find_ookla_cli() -> Optional[Path]:
    """
    Locate the Ookla CLI binary (speedtest.exe / speedtest).

    Search order:
      1. Directory of the running executable (portable / PyInstaller)
      2. %LOCALAPPDATA%\\NetSentinel\\           (manual drop-in)
      3. %LOCALAPPDATA%\\Microsoft\\WinGet\\Links\\ (winget per-user symlink dir)
      4. %LOCALAPPDATA%\\Microsoft\\WinGet\\Packages\\Ookla.*\\ (version-suffixed)
      5. C:\\Program Files\\Ookla\\Speedtest CLI\\  (MSI machine-wide)
      6. C:\\Program Files (x86)\\Ookla\\Speedtest CLI\\ (MSI 32-bit)
      7. /usr/local/bin, /opt/homebrew/bin, /usr/bin (macOS / Linux)
      8. shutil.which() (anything else on PATH)
    """
    is_windows = platform.system() == "Windows"
    exe_name = "speedtest.exe" if is_windows else "speedtest"

    candidates: List[Path] = []

    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / exe_name)
    else:
        candidates.append(Path(__file__).resolve().parent.parent / exe_name)

    if is_windows:
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            la = Path(localappdata)
            candidates.append(la / "NetSentinel" / exe_name)
            candidates.append(la / "Microsoft" / "WinGet" / "Links" / exe_name)
            winget_pkg_base = la / "Microsoft" / "WinGet" / "Packages"
            if winget_pkg_base.is_dir():
                for pkg_dir in winget_pkg_base.glob("Ookla.*"):
                    candidates.append(pkg_dir / exe_name)
        candidates.append(Path("C:/Program Files/Ookla/Speedtest CLI") / exe_name)
        candidates.append(Path("C:/Program Files (x86)/Ookla/Speedtest CLI") / exe_name)
    else:
        for unix_dir in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin"):
            candidates.append(Path(unix_dir) / exe_name)

    found = shutil.which(exe_name)
    if found:
        candidates.append(Path(found))

    for p in candidates:
        try:
            if p.exists() and p.is_file():
                return p
        except OSError as exc:
            _log.debug("CLI path check failed for %s: %s", p, exc)
    return None


def _run_ookla_cli(
    binary: Path,
    server_id: Optional[str],
    on_progress: Optional[Callable[[str, str], None]],
    on_sample: Optional[Callable[[float, str], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> SpeedTestResult:
    """Execute the Ookla CLI and parse its streaming JSON-Lines output."""
    import queue as _queue

    def _cb(phase: str, msg: str) -> None:
        if on_progress:
            on_progress(phase, msg)

    cmd = [str(binary), "--format=jsonl", "--accept-license", "--accept-gdpr"]
    if server_id:
        cmd += ["--server-id", str(server_id)]

    _cb("connecting", "Connecting via Ookla CLI…")

    popen_kwargs: dict = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if platform.system() == "Windows":
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

    try:
        # Explicit UTF-8: the CLI emits JSON-Lines in UTF-8, not the OEM console
        # codepage the app-wide default assumes, and server names carry accents
        # ("Bogotá", "Malmö"). errors="replace" keeps a mangled server name from
        # taking down the whole run.
        proc = subprocess.Popen(
            cmd, text=True, encoding="utf-8", errors="replace", **popen_kwargs
        )
    except FileNotFoundError:
        raise RuntimeError(f"Ookla CLI binary not found: {binary}")

    line_q: _queue.Queue = _queue.Queue()

    def _reader(pipe: object, q: _queue.Queue) -> None:
        # The sentinel must be delivered on every exit path. If this thread dies
        # mid-iteration (a decode error used to do exactly that), the consumer
        # below would never see None and would spin to its 130 s deadline, then
        # report a bogus "Ookla CLI timed out" instead of the real failure.
        try:
            for ln in pipe:  # type: ignore[union-attr]
                q.put(ln)
        except Exception as exc:  # noqa: BLE001 — surfaced via the sentinel below
            _log.debug("Ookla CLI reader thread stopped early: %s", exc)
        finally:
            q.put(None)

    reader = threading.Thread(target=_reader, args=(proc.stdout, line_q), daemon=True)
    reader.start()

    result_data: dict = {}
    current_phase = "connecting"
    deadline = time.monotonic() + 130
    stderr_text = ""

    try:
        while True:
            if should_stop is not None and should_stop():
                proc.kill()     # before the cleanup below, which waits for the end of its output
                raise SpeedTestStopped()
            try:
                raw = line_q.get(timeout=1.0 if should_stop is None else _STOP_POLL_S)
            except _queue.Empty:
                if time.monotonic() > deadline:
                    raise RuntimeError("Ookla CLI timed out (>120 s)")
                continue

            if raw is None:
                break

            line = raw.strip()
            if not line:
                continue

            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            event_type = obj.get("type", "")

            if event_type == "testStart":
                srv = obj.get("server") or {}
                _cb("ping", f"Server: {srv.get('name', '')} ({srv.get('location', '')})")
            elif event_type == "ping":
                ping_ms = float((obj.get("ping") or {}).get("latency") or 0)
                _cb("ping", f"Ping: {ping_ms:.0f} ms")
            elif event_type == "download":
                if current_phase != "download":
                    current_phase = "download"
                    _cb("download", "Measuring download speed…")
                bw = float((obj.get("download") or {}).get("bandwidth") or 0)
                mbps = bw * 8 / 1_000_000
                if mbps > 0 and on_sample:
                    on_sample(mbps, "download")
            elif event_type == "upload":
                if current_phase != "upload":
                    current_phase = "upload"
                    _cb("upload", "Measuring upload speed…")
                bw = float((obj.get("upload") or {}).get("bandwidth") or 0)
                mbps = bw * 8 / 1_000_000
                if mbps > 0 and on_sample:
                    on_sample(mbps, "upload")
            elif event_type == "result":
                result_data = obj
                _cb("done", "Test complete")
            elif event_type == "error":
                raise RuntimeError(f"Ookla CLI error: {obj.get('message') or line}")

        proc.wait(timeout=5)

    finally:
        reader.join(timeout=2)
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass  # non-fatal — best-effort reap after a forced kill
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            try:
                stderr_text = proc.stderr.read()
            except Exception:
                pass  # non-fatal — pipe may already be at EOF/closed
            proc.stderr.close()

    if not result_data:
        if server_id and "NoServersException" in stderr_text:
            raise PinnedServerUnavailable(f"Ookla CLI does not offer server {server_id}")
        raise RuntimeError(f"Ookla CLI returned no result. stderr: {stderr_text[:300]}")

    ping_ms = float((result_data.get("ping") or {}).get("latency") or 0)
    dl_bps  = float((result_data.get("download") or {}).get("bandwidth") or 0)
    ul_bps  = float((result_data.get("upload")   or {}).get("bandwidth") or 0)
    srv     = result_data.get("server") or {}

    return SpeedTestResult(
        download_mbps=round(dl_bps * 8 / 1_000_000, 2),
        upload_mbps=round(ul_bps * 8 / 1_000_000, 2),
        ping_ms=round(ping_ms, 1),
        server_name=srv.get("name") or "",
        server_city=srv.get("location") or srv.get("name") or "",
        server_country=srv.get("country") or "",
        backend="Ookla CLI",
    )


# ─────────────────────────────────────────────────────────────────────────────
# BACKEND 2 — speedtest-cli library
# ─────────────────────────────────────────────────────────────────────────────

def _patch_ssl_for_312() -> None:
    """Restore ssl.wrap_socket() removed in Python 3.12 for speedtest-cli 2.1.x."""
    if not hasattr(ssl, "wrap_socket"):
        def _wrap_shim(sock, *args, **kwargs):  # type: ignore[override]
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            server_hostname = kwargs.pop("server_hostname", None)
            return ctx.wrap_socket(sock, server_hostname=server_hostname, **kwargs)
        ssl.wrap_socket = _wrap_shim  # type: ignore[attr-defined]


def _run_speedtest_cli(
    server_id: Optional[str],
    on_progress: Optional[Callable[[str, str], None]],
    on_sample: Optional[Callable[[float, str], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> SpeedTestResult:
    """Run speedtest-cli with 8 download / 4 upload threads."""
    # The library looks at its shutdown_event between two pieces of a stream, and nowhere else.
    stop = threading.Event() if should_stop is not None else None
    return run_until_stopped(partial(_speedtest_cli_test, server_id, on_progress, on_sample, stop), should_stop, stop)


def _speedtest_cli_test(
    server_id: Optional[str],
    on_progress: Optional[Callable[[str, str], None]],
    on_sample: Optional[Callable[[float, str], None]],
    stop: Optional[threading.Event],
) -> SpeedTestResult:
    try:
        import speedtest as _st
    except ImportError:
        raise RuntimeError("speedtest-cli is not installed (pip install speedtest-cli)")

    _patch_ssl_for_312()

    def _cb(phase: str, msg: str) -> None:
        if on_progress:
            on_progress(phase, msg)

    import socket as _socket
    _prev = _socket.getdefaulttimeout()
    _socket.setdefaulttimeout(30)
    try:
        _cb("connecting", "Connecting to Speedtest servers…")
        stoppable = {} if stop is None else {"shutdown_event": stop}
        try:
            client = _st.Speedtest(secure=True, **stoppable)
        except AttributeError:
            client = _st.Speedtest(secure=False, **stoppable)

        if server_id:
            try:
                client.get_servers([int(server_id)])
            except _st.NoMatchedServers as exc:
                raise PinnedServerUnavailable(
                    f"speedtest-cli does not offer server {server_id}"
                ) from exc
        else:
            client.get_servers()

        best = client.get_best_server()
        _cb("ping", f"Ping: {best.get('latency', 0):.0f} ms → {best.get('sponsor', '')} ({best.get('name', '')})")

        # One TRUE sample per phase, at phase completion — never a synthesised curve.
        #
        # The gauge is driven solely by on_sample(mbps, phase); without these calls it
        # stays frozen at zero for the whole test, which is what every user without the
        # Ookla CLI saw (speedtest-cli is bundled, the Ookla CLI deliberately is not —
        # RULE-R3 — so this backend is the DEFAULT path on a fresh install).
        #
        # A live intra-phase curve is not possible here: speedtest-cli's callback is
        # only ever invoked as callback(index, request_count, start=True|end=True) and
        # carries no byte counts (verified against 2.1.3), so there is nothing truthful
        # to derive a running Mbps from. Tier 1 (Ookla) and tier 3 (pure-Python) stream
        # real throughput samples and do animate. Do NOT fabricate a curve to make the
        # needle move — a made-up number on a speed gauge is worse than a still one.
        _cb("download", "Measuring download speed (8 streams)…")
        dl_bps = client.download(threads=8)
        if on_sample and dl_bps > 0:
            on_sample(dl_bps / 1_000_000, "download")

        _cb("upload", "Measuring upload speed (4 streams)…")
        ul_bps = client.upload(threads=4, pre_allocate=False)
        if on_sample and ul_bps > 0:
            on_sample(ul_bps / 1_000_000, "upload")

        _cb("done", "Test complete")

        res = client.results
        return SpeedTestResult(
            download_mbps=round(dl_bps / 1_000_000, 2),
            upload_mbps=round(ul_bps / 1_000_000, 2),
            ping_ms=round(float(res.ping), 1),
            server_name=best.get("sponsor") or "",
            server_city=best.get("name") or "",
            server_country=best.get("country") or "",
            backend="speedtest-cli",
        )
    except PinnedServerUnavailable:
        raise
    except AttributeError as exc:
        raise RuntimeError(f"Speed test socket error: {exc}") from exc
    except Exception as exc:
        raise RuntimeError(f"speedtest-cli failed: {exc}") from exc
    finally:
        _socket.setdefaulttimeout(_prev)


# ─────────────────────────────────────────────────────────────────────────────
# BACKEND 3 — Pure-Python multithreaded HTTP streams
# ─────────────────────────────────────────────────────────────────────────────

_HTTP_UA    = "speedtest-cli/2.1.3"
_HTTP_TIMEOUT = 20
_SSL_CTX: Optional[ssl.SSLContext] = None


def _get_ssl_ctx() -> ssl.SSLContext:
    global _SSL_CTX
    if _SSL_CTX is None:
        _SSL_CTX = ssl.create_default_context()
        _SSL_CTX.check_hostname = False
        _SSL_CTX.verify_mode = ssl.CERT_NONE
        _SSL_CTX.minimum_version = ssl.TLSVersion.TLSv1_2
    return _SSL_CTX


def _http_get(url: str, timeout: int = _HTTP_TIMEOUT) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _HTTP_UA})
    with urllib.request.urlopen(req, context=_get_ssl_ctx(), timeout=timeout) as r:
        return r.read()


def _download_worker(url: str, stop_event: threading.Event, deadline: float, counter: list) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": _HTTP_UA})
    while not stop_event.is_set() and time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(req, context=_get_ssl_ctx(), timeout=15) as resp:
                while not stop_event.is_set() and time.monotonic() < deadline:
                    chunk = resp.read(131_072)
                    if not chunk:
                        break
                    counter[0] += len(chunk)
        except Exception:
            if not stop_event.is_set():
                time.sleep(0.1)


def _upload_worker(url: str, stop_event: threading.Event, deadline: float, counter: list) -> None:
    payload = os.urandom(1_048_576)
    while not stop_event.is_set() and time.monotonic() < deadline:
        try:
            req = urllib.request.Request(
                url, data=payload,
                headers={"Content-Type": "application/octet-stream", "User-Agent": _HTTP_UA},
                method="POST",
            )
            with urllib.request.urlopen(req, context=_get_ssl_ctx(), timeout=15):
                counter[0] += len(payload)
        except Exception:
            if not stop_event.is_set():
                time.sleep(0.1)


def _measure_download_python(
    server_host: str,
    num_threads: int = 16,
    duration_s: float = 10.0,
    on_sample: Optional[Callable[[float], None]] = None,
    stop: Optional[threading.Event] = None,
) -> float:
    """Download with `num_threads` parallel TCP streams. Returns Mbps. ``stop`` ends it early."""
    hostname = server_host.split(":")[0]
    port     = server_host.split(":")[1] if ":" in server_host else "8080"
    base_url = f"https://{hostname}:{port}"

    urls = [
        f"{base_url}/download?nocache={int(time.time())+i}&size={350 * (1 + i % 8) * 1024}"
        for i in range(num_threads)
    ]

    stop     = stop or threading.Event()
    total    = [0]
    t0       = time.monotonic()
    deadline = t0 + duration_s

    def _sampler() -> None:
        last_bytes = 0
        last_t     = time.monotonic()
        while not stop.is_set() and time.monotonic() < deadline:
            time.sleep(0.3)
            now   = time.monotonic()
            cur   = total[0]
            dt    = now - last_t
            if dt > 0:
                mbps = max(0.0, ((cur - last_bytes) * 8) / dt / 1_000_000)
                on_sample(mbps)
            last_bytes = cur
            last_t     = now

    if on_sample:
        threading.Thread(target=_sampler, daemon=True).start()

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as ex:
        futs = [ex.submit(_download_worker, urls[i], stop, deadline, total)
                for i in range(num_threads)]
        concurrent.futures.wait(futs, timeout=duration_s + 5)
        stop.set()

    elapsed = max(time.monotonic() - t0, 0.001)
    return round((total[0] * 8) / elapsed / 1_000_000, 2)


def _measure_upload_python(
    server_host: str,
    num_threads: int = 8,
    duration_s: float = 8.0,
    on_sample: Optional[Callable[[float], None]] = None,
    stop: Optional[threading.Event] = None,
) -> float:
    """Upload with `num_threads` parallel TCP streams. Returns Mbps. ``stop`` ends it early."""
    hostname = server_host.split(":")[0]
    port     = server_host.split(":")[1] if ":" in server_host else "8080"
    url      = f"https://{hostname}:{port}/upload"

    stop     = stop or threading.Event()
    total    = [0]
    t0       = time.monotonic()
    deadline = t0 + duration_s

    def _sampler() -> None:
        last_bytes = 0
        last_t     = time.monotonic()
        while not stop.is_set() and time.monotonic() < deadline:
            time.sleep(0.3)
            now   = time.monotonic()
            cur   = total[0]
            dt    = now - last_t
            if dt > 0:
                mbps = max(0.0, ((cur - last_bytes) * 8) / dt / 1_000_000)
                on_sample(mbps)
            last_bytes = cur
            last_t     = now

    if on_sample:
        threading.Thread(target=_sampler, daemon=True).start()

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_threads) as ex:
        futs = [ex.submit(_upload_worker, url, stop, deadline, total)
                for _ in range(num_threads)]
        concurrent.futures.wait(futs, timeout=duration_s + 5)
        stop.set()

    elapsed = max(time.monotonic() - t0, 0.001)
    return round((total[0] * 8) / elapsed / 1_000_000, 2)


def _run_python_test(
    server_id: Optional[str],
    on_progress: Optional[Callable[[str, str], None]],
    on_sample: Optional[Callable[[float, str], None]] = None,
    *,
    fetch_servers: Callable[..., List[SpeedServer]],
    should_stop: Optional[Callable[[], bool]] = None,
) -> SpeedTestResult:
    """Pure-Python 16-stream speed test — no binary dependencies.

    ``fetch_servers`` is ``speed_tester_servers._fetch_servers_python``, passed in by
    the cascade: that module imports this one, so importing it back here would be a
    cycle (CodeQL py/cyclic-import counts function-level imports, RULE-LINT5).
    """
    def _cb(phase: str, msg: str) -> None:
        if on_progress:
            on_progress(phase, msg)

    _cb("connecting", "Fetching nearest Ookla servers…")

    try:
        servers = run_until_stopped(lambda: fetch_servers(limit=10), should_stop)
    except RuntimeError as exc:  # _fetch_servers_python wraps every fetch failure in one
        raise SpeedServersUnreachable("The speed test server list could not be fetched.") from exc
    if not servers:
        raise SpeedServersUnreachable("No speed test server answered.")

    server = None
    if server_id:
        server = next((s for s in servers if s.id == server_id), None)
    server = server or servers[0]

    ping_ms = server.latency_ms if server.latency_ms < 9999 else 0.0
    _cb("ping", f"Ping: {ping_ms:.0f} ms → {server.name} ({server.city})")

    dl_sample = (lambda mbps: on_sample(mbps, "download")) if on_sample else None
    ul_sample = (lambda mbps: on_sample(mbps, "upload"))   if on_sample else None

    _cb("download", "Measuring download speed (16 streams)…")
    stop = threading.Event()
    dl = run_until_stopped(partial(_measure_download_python, server.host, num_threads=16, duration_s=10.0,
                                   on_sample=dl_sample, stop=stop), should_stop, stop)

    _cb("upload", "Measuring upload speed (8 streams)…")
    stop = threading.Event()
    ul = run_until_stopped(partial(_measure_upload_python, server.host, num_threads=8, duration_s=8.0,
                                   on_sample=ul_sample, stop=stop), should_stop, stop)

    _cb("done", "Test complete")

    return SpeedTestResult(
        download_mbps=dl,
        upload_mbps=ul,
        ping_ms=round(ping_ms, 1),
        server_name=server.name,
        server_city=server.city,
        server_country=server.country,
        backend=PURE_PYTHON_BACKEND,
    )
