"""Starts and stops the participant server, the tunnel and everything around them."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Any

import uvicorn

from ..util import Conflict, MementoError, new_id
from . import network
from .tailscale import Tailscale
from .tunnel import Tunnel

if TYPE_CHECKING:
    from ..app import App


ANY = "0.0.0.0"  # noqa: S104


class Traffic:
    """Counts transfers and enforces the shared bandwidth limit."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.active = 0
        self.streams = 0
        self.bytes_total = 0
        self._window: deque[tuple[float, int]] = deque()
        self._people: dict[str, float] = {}
        self._limit = 0.0
        self._allowance = 0.0
        self._stamp = time.monotonic()

    def set_limit(self, mbps: float) -> None:
        with self._lock:
            self._limit = mbps * 125_000
            self._allowance = min(self._allowance, self._limit)

    def seen(self, participant_id: str) -> None:
        with self._lock:
            self._people[participant_id] = time.monotonic()

    def account(self, size: int) -> float:
        """Register outgoing bytes and return how long the sender has to wait."""
        now = time.monotonic()
        with self._lock:
            self.bytes_total += size
            self._window.append((now, size))
            while self._window and now - self._window[0][0] > 5:
                self._window.popleft()
            if not self._limit:
                return 0.0
            # Token bucket with a quarter second of burst, shared by all connections.
            self._allowance = min(self._limit / 4, self._allowance + (now - self._stamp) * self._limit)
            self._stamp = now
            self._allowance -= size
            return max(0.0, -self._allowance / self._limit)

    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            self._people = {k: v for k, v in self._people.items() if now - v < 300}
            recent = [(t, n) for t, n in self._window if now - t <= 5]
            return {
                "requests": self.active,
                "streams": self.streams,
                "people": len(self._people),
                "people_ids": sorted(self._people),
                "bytes_per_second": round(sum(n for _, n in recent) / 5),
                "bytes_total": self.bytes_total,
            }


class _Server(uvicorn.Server):
    def install_signal_handlers(self) -> None:  # the main thread owns signal handling
        return


class Hosting:
    TOKEN_KEY = "tunnel_token"  # noqa: S105

    def __init__(self, app: App) -> None:
        self._app = app
        self.instance = new_id()
        self.traffic = Traffic()
        self.tunnel = Tunnel(app.paths.bin, lambda: app.bus.publish("hosting"))
        self.tailscale = Tailscale(app.paths.root / "tailscale", lambda: app.bus.publish("hosting"))
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._started: float | None = None
        self._fingerprint: str | None = None
        self._address: str | None = None
        self._active: dict[str, Any] = {}
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self._server is not None and self._server.started

    @property
    def active_mode(self) -> str | None:
        return self._active.get("mode") if self.running else None

    @property
    def relay(self) -> str | None:
        """The company whose servers pass the traffic on, if any."""
        config = self._active if self.running else self._app.settings.current.hosting.model_dump()
        if config["mode"] != "tunnel":
            return None
        return "Tailscale" if config["tunnel"] == "tailscale" else "Cloudflare"

    @property
    def _tunnel(self) -> Tunnel | Tailscale:
        return self.tailscale if self.relay == "Tailscale" else self.tunnel

    # -- tunnel token ----------------------------------------------------------------------------

    def set_tunnel_token(self, token: str | None) -> None:
        settings = self._app.settings
        if not token:
            settings.delete_raw(self.TOKEN_KEY)
            return
        token = token.strip()
        # The dashboard shows a complete command; accept it and keep the token only.
        token = token.split()[-1]
        if (
            not 60 <= len(token) <= 1000
            or not token.replace("=", "").replace("-", "").replace("_", "").isalnum()
        ):
            raise MementoError("This does not look like a Cloudflare tunnel token.")
        sealed = self._app.keyring.seal(token, "tunnel-token")
        settings.put_raw(self.TOKEN_KEY, json.dumps(sealed.hex()))
        self._app.audit.record("hosting.tunnel_token_changed", sensitive=True)

    def _tunnel_token(self) -> str | None:
        raw = self._app.settings.get_raw(self.TOKEN_KEY)
        return self._app.keyring.open(bytes.fromhex(json.loads(raw)), "tunnel-token") if raw else None

    # -- start and stop --------------------------------------------------------------------------

    def _addresses(self) -> list[dict[str, Any]]:
        """A container only sees its own inner network, which is of no use to participants."""
        return [] if self._app.folders is not None else network.local_addresses()

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self.running:
                return self.status()
            config = self._app.settings.current.hosting
            addresses = self._addresses()
            contained = self._app.folders is not None
            certificate: dict[str, Any] = {}
            token = None
            self._fingerprint = None
            if config.mode == "lan":
                chosen = {a["address"] for a in addresses}
                self._address = (
                    config.lan_address
                    if contained or config.lan_address in chosen
                    else next((a["address"] for a in addresses), None)
                )
                if self._address is None and contained:
                    raise MementoError("Enter the address of this computer in your network first.")
                if self._address is None:
                    raise MementoError(
                        "This computer is not connected to a network. Connect to Wi-Fi or Ethernet first."
                    )
                bind = ANY if contained else self._address
                if config.lan_https:
                    cert, key, self._fingerprint = network.ensure_certificate(
                        self._app.paths.secure, [self._address]
                    )
                    certificate = {"ssl_certfile": str(cert), "ssl_keyfile": str(key)}
            elif config.mode == "tunnel":
                # Reachable for the tunnel process only, never for the local network.
                bind = "127.0.0.1"
                if config.tunnel != "tailscale" and self.tunnel.binary() is None:
                    raise MementoError("Install cloudflared first.", code="cloudflared_missing")
                if config.tunnel == "named":
                    token = self._tunnel_token()
                    if not token or not config.tunnel_hostname:
                        raise MementoError("Enter the tunnel token and its public hostname first.")
            else:
                if not config.custom_url:
                    raise MementoError("Enter the public address of your reverse proxy first.")
                bind = ANY if contained or config.custom_bind_all else "127.0.0.1"
            if not network.port_free(bind, config.port):
                raise Conflict(
                    f"Port {config.port} is already in use. Choose another port in the hosting settings."
                )
            self.traffic.set_limit(config.bandwidth_mbps)
            self._active = {**config.model_dump(), "bind": bind}
            self._launch(bind, config.port, config.max_connections, certificate)
            self._started = time.time()
            self.error = None
            if config.mode == "tunnel":
                try:
                    if config.tunnel == "tailscale":
                        self.tailscale.start(config.port)
                    else:
                        self.tunnel.start(
                            config.port, token=token, hostname=config.tunnel_hostname if token else None
                        )
                except MementoError:
                    self._shutdown()
                    raise
            self._app.audit.record("hosting.started", sensitive=True, mode=config.mode, port=config.port)
        self._app.bus.publish("hosting")
        return self.status()

    def _launch(self, bind: str, port: int, max_connections: int, certificate: dict[str, Any]) -> None:
        from ..api.portal import create_portal_app

        server = _Server(
            uvicorn.Config(
                create_portal_app(self._app),
                host=bind,
                port=port,
                log_level="warning",
                access_log=False,
                server_header=False,
                date_header=True,
                proxy_headers=False,  # evaluated by our own middleware, which knows the trusted proxies
                limit_concurrency=max_connections,
                timeout_keep_alive=20,
                timeout_graceful_shutdown=8,
                h11_max_incomplete_event_size=32 * 1024,
                ws="none",
                lifespan="off",
                **certificate,
            )
        )
        failure: list[BaseException] = []

        def run() -> None:
            try:
                asyncio.run(server.serve())
            except (Exception, SystemExit) as exc:
                failure.append(exc)

        thread = threading.Thread(target=run, name="portal-server", daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            server.should_exit = True
            raise MementoError(f"The server could not be started on port {port}.", status=500)
        self._server, self._thread = server, thread

    def _shutdown(self) -> None:
        self.tunnel.stop()
        self.tailscale.stop()
        if self._server:
            self._server.should_exit = True  # finishes running requests, then closes
        if self._thread:
            self._thread.join(12)
            if self._thread.is_alive() and self._server:
                self._server.force_exit = True
                self._thread.join(5)
        self._server = self._thread = None
        self._started = None

    def stop(self, *, record: bool = True) -> dict[str, Any]:
        with self._lock:
            was_running = self.running
            self._shutdown()
            if was_running and record:
                self._app.audit.record("hosting.stopped", sensitive=True)
        self._app.bus.publish("hosting")
        return self.status()

    # -- status ----------------------------------------------------------------------------------

    def public_url(self) -> str | None:
        """Base address for invitation links in the current mode, or the expected one while stopped."""
        config = self._app.settings.current.hosting
        mode = self.active_mode or config.mode
        if mode == "tunnel":
            if self.running:
                return self._tunnel.url
            return (
                f"https://{config.tunnel_hostname}"
                if config.tunnel == "named" and config.tunnel_hostname
                else None
            )
        if mode == "custom":
            return config.custom_url
        address = (
            self._address
            if self.running
            else (config.lan_address or next((a["address"] for a in self._addresses()), None))
        )
        if not address:
            return None
        https = self._active.get("lan_https") if self.running else config.lan_https
        port = self._active.get("port") if self.running else config.port
        return f"{'https' if https else 'http'}://{address}:{port}"

    def allowed_hosts(self) -> set[str] | None:
        """Host headers the participant server answers to, which defeats DNS rebinding. None before start."""
        if not self._active:
            return None
        mode, port = self._active["mode"], self._active["port"]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if mode == "lan":
            hosts |= {f"{self._address}:{port}"}
        elif mode == "tunnel":
            if url := self._tunnel.url:
                hosts.add(url.removeprefix("https://"))
        elif self._active["custom_url"]:
            host = self._active["custom_url"].removeprefix("https://")
            hosts |= {host, host.partition(":")[0]}
        return hosts

    def requires_https(self) -> bool:
        return self._active.get("mode") in ("tunnel", "custom")

    def trusted_proxies(self) -> list[str]:
        if self._active.get("mode") == "tunnel":
            # shortcut: devices in the host's own Tailscale network also arrive from this address and could claim
            # another one to avoid the limits against guessing. Listen on a Unix socket if that ever matters.
            return ["127.0.0.1/32"]
        return self._active.get("trusted_proxies", []) if self._active.get("mode") == "custom" else []

    def status(self) -> dict[str, Any]:
        config = self._app.settings.current.hosting
        running = self.running
        pending = running and any(
            self._active.get(k) != v
            for k, v in config.model_dump().items()
            if k not in ("keep_awake", "bandwidth_mbps", "link_address")
        )
        url = self.public_url()
        return {
            "running": running,
            "mode": self.active_mode or config.mode,
            "url": url,
            "ready": bool(
                running and url and (self.active_mode != "tunnel" or self._tunnel.state == "connected")
            ),
            "started_at": int(self._started * 1000) if self._started else None,
            "error": self.error,
            "restart_required": pending,
            "certificate_fingerprint": self._fingerprint if running else None,
            "addresses": self._addresses(),
            "tunnel": self._tunnel.status(),
            "has_tailscale": self.tailscale.installed,
            "has_tunnel_token": self._app.settings.get_raw(self.TOKEN_KEY) is not None,
            "traffic": self.traffic.status(),
        }

    def diagnose(self) -> list[dict[str, Any]]:
        """Step-by-step checks from this computer outwards."""
        config = self._app.settings.current.hosting
        out: list[dict[str, Any]] = []

        def add(key: str, title: str, state: str, detail: str) -> None:
            out.append({"key": key, "title": title, "state": state, "detail": detail})

        addresses = self._addresses()
        if self._app.folders is not None:
            pass  # the network of the computer cannot be seen from inside a container
        elif addresses:
            add(
                "network",
                "Network connection",
                "ok",
                f"Connected as {addresses[0]['address']} ({addresses[0]['interface']}).",
            )
        else:
            add(
                "network",
                "Network connection",
                "error",
                "This computer has no network address. Connect to Wi-Fi or Ethernet.",
            )
        if not self.running:
            free = network.port_free("127.0.0.1", config.port)
            add(
                "port",
                f"Port {config.port}",
                "ok" if free else "error",
                "The port is available."
                if free
                else "Another program is using this port. Choose a different one.",
            )
            add(
                "server",
                "Participant server",
                "idle",
                "Sharing is off. Start it to run the remaining checks.",
            )
            return out
        scheme = "https" if self._active.get("lan_https") and self.active_mode == "lan" else "http"
        host = self._active["bind"] if self._active["bind"] != ANY else "127.0.0.1"
        local = network.check_url(f"{scheme}://{host}:{self._active['port']}", self.instance, insecure=True)
        add(
            "server",
            "Participant server",
            "ok" if local["ok"] else "error",
            "The server answers on this computer." if local["ok"] else local["reason"],
        )
        if self.active_mode == "lan":
            add(
                "reach",
                "Reachable from other devices",
                "info",
                f"Open {self.public_url()} on a phone in the same Wi-Fi. If it does not load, allow incoming connections "
                f"on port {self._active['port']} in this computer’s firewall and check that the Wi-Fi does not isolate guests.",
            )
            if not self._active.get("lan_https"):
                add(
                    "camera",
                    "Live camera",
                    "info",
                    "Browsers only allow the live camera over HTTPS. Participants can still take a photo with their camera app.",
                )
            return out
        if self.active_mode == "tunnel":
            tunnel = self._tunnel.status()
            add(
                "tunnel",
                "Tailscale Funnel" if self.relay == "Tailscale" else "Cloudflare Tunnel",
                {"connected": "ok", "starting": "info"}.get(tunnel["state"], "error"),
                tunnel["error"]
                or (tunnel["action"] or {}).get("text")
                or f"The tunnel is {tunnel['state']}.",
            )
        url = self.public_url()
        if url:
            public = network.check_url(url, self.instance)
            add(
                "reach",
                "Public address",
                "ok" if public["ok"] else "error",
                f"{url} reaches this computer over HTTPS." if public["ok"] else f"{url}: {public['reason']}",
            )
        else:
            add("reach", "Public address", "error", "There is no public address yet.")
        front = self._front()
        if url and front:
            problem = network.check_redirect(front, url)
            add(
                "front",
                "Address in invitations",
                "error" if problem else "ok",
                problem or f"{front} forwards to this computer.",
            )
        return out

    def _front(self) -> str | None:
        return self._app.settings.current.hosting.link_address if self.relay == "Tailscale" else None

    def link(self, token: str) -> str | None:
        """Invitation link. The secret sits in the fragment, which browsers never send to any server or proxy."""
        base = self._front() or self.public_url()
        return f"{base}/join#{token}" if base else None
