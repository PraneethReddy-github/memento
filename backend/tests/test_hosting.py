"""Network configuration and the participant server itself."""

from __future__ import annotations

import http.client
import http.server
import socket
import ssl
import stat
import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from memento.app import App
from memento.services.network import check_redirect
from memento.util import Conflict, MementoError

from .conftest import World


@pytest.fixture
def port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pretend that the loopback interface is the Wi-Fi, so that tests need no network."""
    address = {
        **{"address": "127.0.0.1", "interface": "wlan0"},
        **{"private": True, "virtual": False, "default": True},
    }
    monkeypatch.setattr("memento.services.network.local_addresses", lambda: [address])


def wait(condition, seconds: float = 8) -> None:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.03)


@pytest.mark.usefixtures("loopback")
def test_start_check_and_stop(core: App, port: int) -> None:
    core.settings.patch({"hosting": {"port": port}})
    status = core.hosting.start()
    assert (status["running"], status["ready"], status["url"]) == (True, True, f"http://127.0.0.1:{port}")
    checks = {c["key"]: c["state"] for c in core.hosting.diagnose()}
    assert checks["server"] == "ok"
    core.hosting.stop()
    assert core.hosting.status()["running"] is False
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), 1).close()
    actions = [a["action"] for a in core.audit.list(sensitive=True)]
    assert actions[:2] == ["hosting.stopped", "hosting.started"]


@pytest.mark.usefixtures("loopback")
def test_a_busy_port_is_explained(core: App, port: int) -> None:
    core.settings.patch({"hosting": {"port": port}})
    with socket.socket() as other:
        other.bind(("127.0.0.1", port))
        other.listen()
        with pytest.raises(Conflict, match="already in use"):
            core.hosting.start()
        assert {c["key"]: c["state"] for c in core.hosting.diagnose()}["port"] == "error"


def test_no_network(core: App, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("memento.services.network.local_addresses", list)
    with pytest.raises(MementoError, match="not connected"):
        core.hosting.start()


@pytest.mark.usefixtures("loopback")
def test_https_in_the_local_network(core: App, port: int) -> None:
    core.settings.patch({"hosting": {"port": port, "lan_https": True}})
    status = core.hosting.start()
    assert status["url"].startswith("https://")
    fingerprint = status["certificate_fingerprint"]
    assert fingerprint
    context = ssl.create_default_context(cafile=core.paths.secure / "lan-cert.pem")
    context.check_hostname = False
    connection = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
    connection.request("GET", "/healthz")
    assert connection.getresponse().status == 200
    assert stat.S_IMODE((core.paths.secure / "lan-key.pem").stat().st_mode) == 0o600


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"mode": "custom", "custom_url": "http://photos.example.com"}, "https"),
        ({"mode": "custom", "custom_url": "https://photos.example.com/path"}, "https"),
        ({"tunnel_hostname": "not a host"}, "hostname"),
        ({"trusted_proxies": ["0.0.0.0/0"]}, "forge"),
        ({"port": 80}, ""),
        ({"mode": "public"}, ""),
        ({"unknown": 1}, ""),
    ],
)
def test_unsafe_settings_are_refused(admin: TestClient, patch: dict, message: str) -> None:
    before = admin.get("/api/settings").json()
    response = admin.patch("/api/settings", json={"hosting": patch})
    assert response.status_code == 400
    assert message in response.json()["error"]["message"]
    assert admin.get("/api/settings").json() == before


def test_remote_modes_need_their_configuration(core: App, monkeypatch: pytest.MonkeyPatch) -> None:
    core.settings.patch({"hosting": {"mode": "custom"}})
    with pytest.raises(MementoError, match="public address"):
        core.hosting.start()
    monkeypatch.setattr("memento.services.tunnel.shutil.which", lambda name: None)
    core.settings.patch({"hosting": {"mode": "tunnel"}})
    with pytest.raises(MementoError, match="cloudflared"):
        core.hosting.start()


def fake_cloudflared(folder: Path, body: str) -> Path:
    path = folder / "cloudflared"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


def test_quick_tunnel(world: World, port: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binary = fake_cloudflared(
        tmp_path,
        f'echo "$@" > "{tmp_path}/args"\n'
        'echo "INF |  https://calm-river-demo.trycloudflare.com  |" >&2\n'
        'echo "INF Registered tunnel connection connIndex=0" >&2\nexec sleep 30',
    )
    monkeypatch.setenv("MEMENTO_CLOUDFLARED", str(binary))
    core = world.core
    event = world.event()
    core.settings.patch({"hosting": {"mode": "tunnel", "port": port}})
    core.hosting.start()
    wait(lambda: core.hosting.status()["ready"])
    assert core.hosting.public_url() == "https://calm-river-demo.trycloudflare.com"
    assert (tmp_path / "args").read_text().split()[-1] == f"http://127.0.0.1:{port}"
    assert "Cloudflare" in " ".join(core.participants.notice(event)["general"])
    # Without the forwarded HTTPS header nothing but the health check is answered.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/", headers={"host": "calm-river-demo.trycloudflare.com"})
    assert connection.getresponse().status == 403
    process = core.hosting.tunnel._process
    assert process
    core.hosting.stop()
    assert process.poll() is not None
    assert core.hosting.status()["tunnel"]["state"] == "stopped"


def test_a_named_tunnel_hides_its_token(core: App, port: int, tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    token = "eyJ" + "a" * 90
    binary = fake_cloudflared(
        tmp_path,
        f'echo "$@" > "{tmp_path}/args"; echo "ERR token $TUNNEL_TOKEN: Unauthorized" >&2; exit 1',
    )
    monkeypatch.setenv("MEMENTO_CLOUDFLARED", str(binary))
    core.hosting.set_tunnel_token(f"cloudflared service install {token}")
    assert token not in "\n".join(core.db.conn.iterdump())
    core.settings.patch(
        {
            "hosting": {
                "mode": "tunnel",
                "tunnel": "named",
                "tunnel_hostname": "photos.example.com",
                "port": port,
            }
        }
    )
    core.hosting.start()
    wait(lambda: core.hosting.tunnel.error)
    status = core.hosting.status()
    assert "rejected" in status["tunnel"]["error"]
    assert not status["ready"]
    assert token not in str(status)
    assert token not in (tmp_path / "args").read_text()
    with pytest.raises(MementoError):
        core.hosting.set_tunnel_token("nonsense")


def test_bandwidth_limit(core: App) -> None:
    traffic = core.hosting.traffic
    assert traffic.account(10_000_000) == 0
    traffic.set_limit(8)  # one megabyte per second
    waits = [traffic.account(250_000) for _ in range(8)]
    assert waits[-1] == pytest.approx(2, abs=0.4)


def test_invitation_links_keep_the_secret_in_the_fragment(
    world: World, admin: TestClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    core = world.core
    core.settings.patch({"hosting": {"mode": "custom", "custom_url": "https://photos.example.com"}})
    event = world.event()
    created = admin.post(f"/api/events/{event}/invitations", json={"kind": "event"}).json()
    assert created["url"].startswith("https://photos.example.com/join#")
    qr = admin.get(f"/api/invitations/{created['id']}/qr")
    assert qr.headers["content-type"] == "image/svg+xml"
    assert admin.get(f"/api/invitations/{created['id']}/qr", params={"kind": "png"}).content[:4] == b"\x89PNG"
    listed = admin.get(f"/api/events/{event}/invitations").json()
    assert "token" not in listed[0]


FAKE_TAILSCALED = 'echo "$@" > "$0.args"; exec sleep 30'
#: Answers like the real program 1.104: signed out, then without permission for Funnel, then public.
FAKE_TAILSCALE = """
here=$(dirname "$0"); shift
case "$1" in
status)
    if [ -e "$here/signed-in" ]; then
        echo '{"BackendState":"Running","AuthURL":"","Self":{"DNSName":"memento.tail1.ts.net.","Online":true}}'
    else
        echo '{"BackendState":"NeedsLogin","AuthURL":"https://login.tailscale.com/a/123","Self":{"DNSName":""}}'
    fi ;;
up) exec sleep 30 ;;
funnel)
    echo "$@" > "$here/funnel.args"
    if [ -e "$here/refused" ]; then echo "Funnel is out of order."; exit 1; fi
    if [ ! -e "$here/allowed" ]; then
        printf 'Funnel is not enabled on your tailnet.\\nTo enable, visit:\\n\\n\\thttps://login.tailscale.com/f/funnel?node=n1\\n'
        while [ ! -e "$here/allowed" ]; do sleep 0.1; done
    fi
    printf 'Available on the internet:\\n\\nhttps://memento.tail1.ts.net/\\n|-- proxy\\n\\nPress Ctrl+C to exit.\\n'
    exec sleep 30 ;;
esac
"""


@pytest.fixture
def tailscale(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "tailscale-programs"
    folder.mkdir()
    for name, body in (("tailscaled", FAKE_TAILSCALED), ("tailscale", FAKE_TAILSCALE)):
        (folder / name).write_text(f"#!/bin/sh\n{body}\n")
        (folder / name).chmod(0o755)
    monkeypatch.setenv("MEMENTO_TAILSCALE", str(folder))
    return folder


def test_tailscale_from_sign_in_to_public(tailscale: Path, world: World, port: int) -> None:
    core = world.core
    event = world.event()
    core.settings.patch({"hosting": {"mode": "tunnel", "tunnel": "tailscale", "port": port}})
    core.hosting.start()
    tunnel = core.hosting.tailscale
    wait(lambda: tunnel.action)
    assert tunnel.action and tunnel.action["url"] == "https://login.tailscale.com/a/123"
    assert not core.hosting.status()["ready"] and core.hosting.public_url() is None

    (tailscale / "signed-in").touch()
    wait(lambda: tunnel.action and "Allow Funnel" in tunnel.action["text"])
    assert tunnel.action["url"] == "https://login.tailscale.com/f/funnel?node=n1"
    assert not core.hosting.status()["ready"]

    (tailscale / "allowed").touch()
    wait(lambda: core.hosting.status()["ready"])
    status = core.hosting.status()
    assert status["url"] == "https://memento.tail1.ts.net" and status["tunnel"]["action"] is None
    assert (tailscale / "funnel.args").read_text().split()[-1] == f"http://127.0.0.1:{port}"
    assert "--no-logs-no-support" in (tailscale / "tailscaled.args").read_text()
    notice = " ".join(core.participants.notice(event)["general"])
    assert "Tailscale" in notice and "Cloudflare" not in notice

    # Invitations use the address that forwards here, at once and only with Tailscale.
    assert core.hosting.link("t") == "https://memento.tail1.ts.net/join#t"
    core.settings.patch({"hosting": {"link_address": "https://party.web.app/"}})
    assert core.hosting.link("t") == "https://party.web.app/join#t"
    assert core.hosting.status()["restart_required"] is False

    processes = list(tunnel._processes.values())
    assert len(processes) == 3
    core.hosting.stop()
    assert all(p.poll() is not None for p in processes)
    assert core.hosting.status()["tunnel"]["state"] == "stopped"


def test_a_refusal_of_tailscale_is_shown(tailscale: Path, core: App, port: int) -> None:
    (tailscale / "signed-in").touch()
    (tailscale / "refused").touch()
    core.settings.patch({"hosting": {"mode": "tunnel", "tunnel": "tailscale", "port": port}})
    core.hosting.start()
    wait(lambda: core.hosting.tailscale.error)
    assert "Funnel is out of order." in str(core.hosting.tailscale.error)
    core.hosting.stop()


@pytest.mark.parametrize(("kind", "seen"), [("tailscale", "203.0.113.9"), ("quick", "6.6.6.6")])
def test_only_cloudflare_may_name_visitors_in_its_header(core: App, kind: str, seen: str) -> None:
    from memento.api.portal import Gate

    core.hosting._active = {"mode": "tunnel", "tunnel": kind, "port": 1}
    core.settings.patch({"hosting": {"mode": "tunnel", "tunnel": kind}})
    headers = {"cf-connecting-ip": "6.6.6.6", "x-forwarded-for": "203.0.113.9", "x-forwarded-proto": "https"}
    assert Gate(None, core)._client({"client": ("127.0.0.1", 1)}, headers) == (seen, True)


def test_tailscale_needs_the_container(core: App, port: int, monkeypatch: pytest.MonkeyPatch) -> None:
    core.settings.patch({"hosting": {"mode": "tunnel", "tunnel": "tailscale", "port": port}})
    with pytest.raises(MementoError, match="container"):
        core.hosting.start()
    assert core.hosting.running is False


@pytest.mark.parametrize(
    ("location", "problem"),
    [
        ("https://a.ts.net/join", None),
        ("https://old.ts.net/join", "instead of https://a.ts.net/join"),
        ("https://a.ts.net", "instead of https://a.ts.net/join"),
        (None, "does not forward"),
    ],
)
def test_the_forwarding_address_is_checked(monkeypatch, location: str | None, problem: str | None) -> None:  # type: ignore[no-untyped-def]
    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(302 if location else 404)
            if location:
                self.send_header("location", location)
            self.end_headers()

        def log_message(self, *args: object) -> None: ...

    with http.server.HTTPServer(("127.0.0.1", 0), Site) as site:
        threading.Thread(target=site.handle_request, daemon=True).start()
        monkeypatch.setattr(
            "memento.services.network.http.client.HTTPSConnection", http.client.HTTPConnection
        )
        answer = check_redirect(f"https://127.0.0.1:{site.server_port}", "https://a.ts.net")
    assert answer is None if problem is None else problem in str(answer)
