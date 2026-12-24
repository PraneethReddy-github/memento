"""Local addresses, self-signed certificates and reachability checks."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psutil

from ..util import write_private

_VIRTUAL = (
    "docker",
    "br-",
    "veth",
    "virbr",
    "vmnet",
    "vboxnet",
    "zt",
    "tailscale",
    "utun",
    "tun",
    "tap",
    "wg",
    "vethernet",
)


def default_route_address() -> str | None:
    """Source address of the default route. Connecting a UDP socket sends no packets."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
        except OSError:
            return None
    return None if address.startswith("127.") or address == "0.0.0.0" else address  # noqa: S104


def local_addresses() -> list[dict[str, Any]]:
    """IPv4 addresses other devices could use, most likely one first."""
    stats = psutil.net_if_stats()
    preferred = default_route_address()
    out = []
    for name, addresses in psutil.net_if_addrs().items():
        if name in stats and not stats[name].isup:
            continue
        for item in addresses:
            if item.family != socket.AF_INET:
                continue
            ip = ipaddress.ip_address(item.address)
            if ip.is_loopback or ip.is_link_local:
                continue
            virtual = name.lower().startswith(_VIRTUAL)
            out.append(
                {
                    "address": item.address,
                    "interface": name,
                    "private": ip.is_private,
                    "virtual": virtual,
                    "default": item.address == preferred,
                }
            )
    out.sort(key=lambda a: (not a["default"], a["virtual"], not a["private"], a["interface"]))
    return out


def port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def _alternative(name: str) -> Any:
    from cryptography import x509

    try:
        return x509.IPAddress(ipaddress.ip_address(name))
    except ValueError:
        return x509.DNSName(name)


def ensure_certificate(folder: Path, names: list[str]) -> tuple[Path, Path, str]:
    """Self-signed certificate for camera access inside a LAN. Returns certificate, key and fingerprint."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    cert_path, key_path = folder / "lan-cert.pem", folder / "lan-key.pem"
    wanted = [_alternative(name) for name in sorted({*names, "127.0.0.1", "localhost"})]
    if cert_path.exists() and key_path.exists():
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        current = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if all(name in current for name in wanted) and cert.not_valid_after_utc > datetime.now(
            UTC
        ) + timedelta(days=14):
            return cert_path, key_path, _fingerprint(cert)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Memento on this computer")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=397))
        .add_extension(x509.SubjectAlternativeName(wanted), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    write_private(
        key_path,
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ),
    )
    write_private(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path, _fingerprint(cert)


def _fingerprint(cert: Any) -> str:
    from cryptography.hazmat.primitives import hashes

    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def check_url(url: str, instance: str, *, insecure: bool = False, timeout: float = 8) -> dict[str, Any]:
    """Request ``/healthz`` and verify that this Memento instance answered, not some other server."""
    parts = urllib.parse.urlsplit(url)
    host, port = parts.hostname or "", parts.port
    connection: http.client.HTTPConnection
    try:
        if parts.scheme == "https":
            context = ssl.create_default_context()
            if insecure:  # our own certificate on our own address
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=context)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=timeout)
        connection.request("GET", "/healthz", headers={"User-Agent": "Memento-Check"})
        response = connection.getresponse()
        body = response.read(2048)
        connection.close()
    except ssl.SSLCertVerificationError:
        return {"ok": False, "reason": "The HTTPS certificate of this address is not valid."}
    except socket.gaierror:
        return {"ok": False, "reason": "The hostname could not be resolved."}
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        return {"ok": False, "reason": f"No connection ({type(exc).__name__})."}
    try:
        answered = json.loads(body).get("instance")
    except (ValueError, AttributeError):
        answered = None
    if answered == instance:
        return {"ok": True, "reason": None}
    return {"ok": False, "reason": f"Another service answered at this address (HTTP {response.status})."}


def check_redirect(front: str, target: str) -> str | None:
    """What is wrong with an address that should redirect to ``target``, or None. Its path has to be kept."""
    connection = http.client.HTTPSConnection(front.removeprefix("https://"), timeout=8)
    try:
        connection.request("GET", "/join", headers={"User-Agent": "Memento-Check"})
        response = connection.getresponse()
        location = response.headers.get("location")
    except OSError as exc:
        return f"{front} does not answer ({type(exc).__name__})."
    except http.client.HTTPException:
        return f"{front} does not answer correctly."
    finally:
        connection.close()
    if location == f"{target}/join":
        return None
    if location:
        return f"{front} forwards to {location} instead of {target}/join."
    return f"{front} does not forward to {target} (HTTP {response.status})."
