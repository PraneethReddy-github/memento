"""Backend process. Started by the desktop app, or by hand for development.

The desktop app writes one JSON line to stdin: ``{"token": ..., "master_key": base64 | null, "protection": ...}``.
Secrets never appear on the command line or in the environment. The process answers with one JSON line on stdout
that contains the port, and ends when stdin is closed, so it cannot outlive the app.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import logging
import logging.handlers
import os
import secrets
import signal
import socket
import sys
import threading
from contextlib import nullcontext
from pathlib import Path
from typing import Any


def _configure_logging(folder: Path, verbose: bool) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "backend.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if verbose:
        root.addHandler(logging.StreamHandler(sys.stderr))
    logging.getLogger("uvicorn.access").disabled = True


def _say(message: dict) -> None:
    # The desktop app may already be gone when the last message is due.
    with contextlib.suppress(BrokenPipeError):
        sys.stdout.write(json.dumps(message) + "\n")
        sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser(prog="memento-backend")
    parser.add_argument("--data", type=Path, required=True, help="data folder")
    parser.add_argument("--port", type=int, default=0, help="host API port; 0 chooses a free one")
    parser.add_argument("--models", type=Path, help="folder with model files, default DATA/models")
    parser.add_argument("--portal", type=Path, help="built participant website")
    parser.add_argument(
        "--dev-token", help="development only: fixed token instead of reading secrets from stdin"
    )
    args = parser.parse_args()
    _configure_logging(args.data / "logs", args.dev_token is not None)
    log = logging.getLogger("memento")

    if args.dev_token:
        hello: dict[str, Any] = {"token": args.dev_token, "master_key": None, "protection": "file"}
    else:
        try:
            hello = json.loads(sys.stdin.readline())
        except ValueError:
            _say({"event": "error", "code": "protocol", "message": "No launch parameters received."})
            return 2

    import uvicorn

    from .api.admin import create_admin_app
    from .app import App
    from .util import MementoError

    try:
        key = base64.b64decode(hello["master_key"]) if hello.get("master_key") else None
        core = App(
            args.data,
            master_key=key,
            key_protection=hello.get("protection") or "keychain",
            models=args.models,
            portal_dist=args.portal,
        )
    except MementoError as exc:
        log.error("Start failed: %s", exc.message)
        _say({"event": "error", "code": exc.code, "message": exc.message})
        return 1
    except Exception as exc:
        log.exception("Start failed")
        _say({"event": "error", "code": "start_failed", "message": f"{type(exc).__name__}: {exc}"})
        return 1

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", args.port))
    # Listening from now on: requests that arrive before the server runs wait instead of being refused.
    listener.listen(128)
    port = listener.getsockname()[1]
    token = hello.get("token") or secrets.token_urlsafe(32)
    server = uvicorn.Server(
        uvicorn.Config(
            create_admin_app(core, token, port),
            log_level="warning",
            access_log=False,
            server_header=False,
            timeout_graceful_shutdown=3,
            ws="none",
            lifespan="off",
        )
    )

    def stop(*_: object) -> None:
        server.should_exit = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    server.capture_signals = nullcontext  # type: ignore[assignment, method-assign]

    if not args.dev_token:

        def watch_parent() -> None:
            sys.stdin.read()  # returns when the desktop app closes the pipe or dies
            stop()
            # A stuck request must not keep files locked after the app is gone.
            threading.Timer(25, os._exit, (1,)).start()

        threading.Thread(target=watch_parent, name="parent-watch", daemon=True).start()

    core.start()
    _say({"event": "ready", "port": port})
    log.info("Host API ready on port %s", port)
    try:
        server.run(sockets=[listener])
    finally:
        core.stop()
        _say({"event": "stopped"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
