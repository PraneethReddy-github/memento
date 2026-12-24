"""The host interface in a container: password, sessions, folders and media sent from a browser."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from memento import crypto
from memento.server import Server, create_web_app

from .conftest import jpeg

PASSWORD = "a long enough password"
KEY = "0123456789abcdef" * 2


@pytest.fixture(autouse=True)
def quick_kdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real parameters cost a quarter of a second and 256 MiB for every sign-in."""
    monkeypatch.setattr(crypto, "passphrase_key", lambda p, salt: crypto.derive(p.encode() + salt, "test"))


class Host:
    def __init__(self, server: Server, base: str = "http://localhost:8480") -> None:
        self.server = server
        self.http = TestClient(create_web_app(server), base_url=base, raise_server_exceptions=False)
        self.origin = {"origin": base}

    def __call__(self, method: str, path: str, **options: Any) -> Any:
        return self.http.request(
            method, path, headers={**self.origin, **options.pop("headers", {})}, **options
        )

    def set_up(self) -> Host:
        answer = self("POST", "/auth/setup", json={"code": self.server.setup_code, "password": PASSWORD})
        assert answer.json() == {"state": "ready"}
        return self

    def sign_in(self, password: str = PASSWORD) -> Any:
        return self("POST", "/auth/sign-in", json={"password": password})


@pytest.fixture
def shared(tmp_path: Path) -> Path:
    folder = tmp_path / "import"
    folder.mkdir()
    return folder


@pytest.fixture
def server(tmp_path: Path, shared: Path) -> Iterator[Server]:
    server = Server(tmp_path / "data", folders=[shared])
    yield server
    server.stop()


def test_only_the_setup_code_claims_a_new_library(server: Server) -> None:
    host = Host(server)
    assert host("GET", "/auth/state").json() == {"state": "new"}
    assert host("POST", "/auth/setup", json={"code": "guess", "password": PASSWORD}).status_code == 403
    assert (
        host("POST", "/auth/setup", json={"code": server.setup_code, "password": "short"}).status_code == 422
    )
    host.set_up()
    assert host("GET", "/api/status").json()["key_protection"] == "password"
    second = Host(server)
    assert second("POST", "/auth/setup", json={"code": "", "password": PASSWORD}).status_code == 409
    assert second("GET", "/auth/state").json() == {"state": "locked"}


def test_nothing_is_readable_without_a_session(server: Server) -> None:
    Host(server).set_up()
    stranger = Host(server)
    for path in (
        "/api/status",
        "/api/settings",
        "/media/x/thumb",
        "/faces/x",
        "/references/x",
        "/now",
        "/log",
    ):
        assert stranger("GET", path).status_code == 401, path
    # The token of the internal API is of no use from outside.
    assert (
        stranger("GET", "/api/status", headers={"authorization": f"Bearer {server._token}"}).status_code
        == 401
    )
    assert stranger("POST", "/auth/restart").status_code == 401


def test_a_restart_locks_everything_until_the_password_is_entered(server: Server, tmp_path: Path) -> None:
    host = Host(server).set_up()
    event = host("POST", "/api/events", json={"name": "Trip"}).json()["id"]
    server.stop()
    stored = (tmp_path / "data/secure/master.json").read_text()
    assert set(json.loads(stored)) == {"version", "salt", "key"}
    assert not (tmp_path / "data/secure/master.key").exists()

    again = Server(tmp_path / "data")
    try:
        assert again.state == "locked" and again.core is None and again.setup_code is None
        host = Host(again)
        assert host.sign_in("a different password").json()["error"]["code"] == "wrong_password"
        assert again.core is None
        assert host.sign_in().json() == {"state": "ready"}
        assert [e["id"] for e in host("GET", "/api/events").json()] == [event]
    finally:
        again.stop()


def test_guessing_passwords_is_slowed_down(server: Server) -> None:
    Host(server).set_up()
    guest = Host(server)
    codes = [guest.sign_in(f"wrong password {n}").status_code for n in range(10)]
    assert codes[0] == 403 and codes[-1] == 429


def test_other_websites_cannot_use_the_session(server: Server) -> None:
    host = Host(server).set_up()
    body = {"name": "Planted"}
    # Another program on the same computer shares the cookies of "localhost", but not the port.
    for origin in ("http://localhost:8420", "https://evil.example", "null", ""):
        assert host("POST", "/api/events", json=body, headers={"origin": origin}).status_code == 403
    assert host("GET", "/api/events", headers={"sec-fetch-site": "same-site"}).status_code == 403
    assert host("GET", "/api/events", headers={"host": "evil.example:8480"}).status_code == 421
    assert host("GET", "/api/events").json() == []


def test_the_password_can_be_changed_and_signs_out_everywhere(server: Server) -> None:
    host, other = Host(server).set_up(), Host(server)
    other.sign_in()
    change = {"password": "not the old one", "new_password": "another long password"}
    assert host("POST", "/auth/password", json=change).status_code == 403
    assert host("POST", "/auth/password", json={**change, "password": PASSWORD}).status_code == 200
    assert host("GET", "/api/status").status_code == 200
    assert other("GET", "/api/status").status_code == 401
    assert other.sign_in().status_code == 403
    assert other.sign_in("another long password").status_code == 200
    host("POST", "/auth/sign-out")
    assert host("GET", "/api/status").status_code == 401


def test_requests_before_signing_in_stay_small(server: Server) -> None:
    host = Host(server)
    assert host("POST", "/auth/setup", content=b"x" * 5000).status_code == 413
    assert host("POST", "/auth/setup", content=iter([b"x"])).status_code == 413


def test_https_is_used_for_other_devices(tmp_path: Path) -> None:
    server = Server(tmp_path / "data", names=["192.168.1.20"])
    try:
        host = Host(server, "https://192.168.1.20:8480").set_up()
        assert "Secure" in host.sign_in().headers["set-cookie"]
        assert host("GET", "/api/status").status_code == 200
        assert Host(server, "https://192.168.1.99:8480")("GET", "/auth/state").status_code == 421
    finally:
        server.stop()


def test_only_shared_folders_can_be_used(server: Server, shared: Path, tmp_path: Path) -> None:
    host = Host(server).set_up()
    event = host("POST", "/api/events", json={"name": "Trip"}).json()["id"]
    (shared / "day 1").mkdir()
    (shared / "a.jpg").write_bytes(jpeg(1))
    (shared / "notes.txt").write_text("private")
    outside = tmp_path / "outside"
    outside.mkdir()
    (shared / "link").symlink_to(outside)
    assert host("GET", "/api/folders").json()["folders"] == [str(shared)]
    listed = host("GET", "/api/folders", params={"path": str(shared), "files": "media"}).json()
    assert listed["files"] == [str(shared / "a.jpg")] and str(shared / "day 1") in listed["folders"]
    for path in ("/", "/etc", str(outside), str(shared / "link"), str(shared / ".."), str(tmp_path / "data")):
        assert host("GET", "/api/folders", params={"path": path}).status_code == 400, path
        assert host("POST", f"/api/events/{event}/imports", json={"paths": [path]}).status_code == 400, path
        assert host("POST", f"/api/events/{event}/watches", json={"path": path}).status_code == 400, path
        assert host("POST", f"/api/events/{event}/export", json={"path": path}).status_code == 400, path
    assert host("POST", f"/api/events/{event}/imports", json={"paths": [str(shared)]}).status_code == 200


def test_media_sent_from_a_browser_continues_after_an_interruption(server: Server) -> None:
    host = Host(server).set_up()
    event = host("POST", "/api/events", json={"name": "Trip"}).json()["id"]
    picture, address = jpeg(5), f"/api/events/{event}/files/{KEY}"
    about = {"name": "beach.jpg", "size": len(picture), "modified": 1_750_000_000_000}

    def send(offset: int, part: bytes, **changes: Any) -> Any:
        return host("PUT", address, params={**about, "offset": offset, **changes}, content=part)

    assert send(0, picture[:1000]).json() == {"received": 1000, "outcome": None}
    assert send(0, picture[:1000]).json()["error"]["code"] == "wrong_offset"
    assert host("GET", address).json() == {"received": 1000}
    assert send(1000, picture[1000:]).json() == {"received": len(picture), "outcome": "added"}
    assert host("GET", address).json() == {"received": 0}
    assert send(0, picture).json()["outcome"] == "duplicate"
    assert send(0, b"text", name="notes.txt", size=4).status_code == 415
    assert send(0, b"text", name="fake.jpg", size=4).json()["outcome"] == "unsupported"
    assert send(0, picture, size=10).status_code == 413
    assert host("POST", "/api/assets/ids", json={"event_id": event}).json().__len__() == 1
    assert Host(server)("PUT", address, params={**about, "offset": 0}, content=picture).status_code == 401


def test_a_container_needs_to_be_told_its_address(server: Server) -> None:
    host = Host(server).set_up()
    assert host("GET", "/api/hosting").json()["addresses"] == []
    assert "Enter the address" in host("POST", "/api/hosting/start").json()["error"]["message"]
    for wrong in ("http://192.168.1.5", "a b", "x/y"):
        assert host("PATCH", "/api/settings", json={"hosting": {"lan_address": wrong}}).status_code == 400
    host("PATCH", "/api/settings", json={"hosting": {"lan_address": "Laptop.local"}})
    assert host("GET", "/api/hosting").json()["url"] == "http://laptop.local:8420"


def test_the_password_is_stretched_with_real_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    slot = crypto.lock_master(b"m" * 32, PASSWORD)
    assert crypto.unlock_master(slot, PASSWORD) == b"m" * 32
    with pytest.raises(crypto.KeyError_):
        crypto.unlock_master(slot, PASSWORD + " ")


@pytest.mark.parametrize("path", ["/log", "/api/events", "//api/events", "/api/../log", "/%6cog"])
def test_no_spelling_of_an_address_avoids_the_sign_in(server: Server, path: str) -> None:
    Host(server).set_up()
    stranger = Host(server)
    for host in ("localhost:8480", "localhost:8480/x?", "localhost:8480/x#"):
        answer = stranger("GET", path, headers={"host": host})
        # At most the website, which this test does not install
        assert answer.status_code in (401, 421) or "website is not installed" in answer.text


def test_other_devices_in_the_tailscale_network_do_not_reach_the_host(server: Server) -> None:
    host = Host(server).set_up()
    assert server.core
    inside = TestClient(create_web_app(server), base_url="http://localhost:8480", client=("127.0.0.1", 5))
    assert inside.get("/auth/state").status_code == 200
    server.core.hosting.tailscale._thread = threading.Thread()  # as while sharing
    assert inside.get("/auth/state").status_code == 403
    assert host("GET", "/api/events").status_code == 200
    server.core.hosting.tailscale._thread = None
