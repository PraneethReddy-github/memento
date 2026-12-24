"""Network configuration and the participant server itself."""

from __future__ import annotations

import http.client
import socket
import ssl
import stat
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from memento.app import App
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
