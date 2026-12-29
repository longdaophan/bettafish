"""Build a verified CA bundle from certifi and the Windows trusted CA stores."""
from __future__ import annotations

import hashlib
import os
import re
import ssl
import sys
from pathlib import Path
from typing import Iterable


SERVER_AUTH_OID = "1.3.6.1.5.5.7.3.1"
CERT_PATTERN = re.compile(
    rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
    re.DOTALL,
)


def _is_server_trusted(trust: object) -> bool:
    if trust is True:
        return True
    if isinstance(trust, (set, frozenset, list, tuple)):
        return SERVER_AUTH_OID in trust
    return False


def merge_trusted_certificates(
    certifi_bundle: bytes,
    windows_certificates: Iterable[tuple[bytes, str, object]],
) -> tuple[bytes, int]:
    """Merge certifi roots with Windows certificates trusted for TLS servers."""
    if not certifi_bundle.strip():
        raise ValueError("The certifi CA bundle is empty.")
    try:
        ssl.create_default_context(cadata=certifi_bundle.decode("ascii"))
    except (UnicodeDecodeError, ssl.SSLError) as exc:
        raise ValueError("The certifi CA bundle is not valid PEM data.") from exc

    seen: set[str] = set()
    for block in CERT_PATTERN.findall(certifi_bundle):
        try:
            der = ssl.PEM_cert_to_DER_cert(block.decode("ascii"))
        except (UnicodeDecodeError, ValueError):
            continue
        seen.add(hashlib.sha256(der).hexdigest())

    output = [certifi_bundle.rstrip()]
    added = 0
    for certificate_der, encoding, trust in windows_certificates:
        if encoding != "x509_asn" or not _is_server_trusted(trust):
            continue
        fingerprint = hashlib.sha256(certificate_der).hexdigest()
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        output.append(ssl.DER_cert_to_PEM_cert(certificate_der).encode("ascii").rstrip())
        added += 1

    merged = b"\n\n".join(output) + b"\n"
    try:
        ssl.create_default_context(cadata=merged.decode("ascii"))
    except (UnicodeDecodeError, ssl.SSLError) as exc:
        raise ValueError("The merged Windows CA bundle failed PEM validation.") from exc
    return merged, added


def build_windows_ca_bundle(destination: str | Path) -> tuple[Path, int]:
    if os.name != "nt" or not hasattr(ssl, "enum_certificates"):
        raise RuntimeError("Windows certificate-store export requires Windows Python.")

    try:
        import certifi
    except ImportError as exc:
        raise RuntimeError("certifi is missing from the SearXNG virtual environment.") from exc

    certifi_path = Path(certifi.where())
    certifi_bytes = certifi_path.read_bytes()
    windows_certificates = []
    for store_name in ("ROOT", "CA"):
        try:
            windows_certificates.extend(ssl.enum_certificates(store_name))
        except OSError as exc:
            raise RuntimeError(
                f"Could not read the Windows {store_name} certificate store: {exc}"
            ) from exc

    merged, added = merge_trusted_certificates(certifi_bytes, windows_certificates)
    output_path = Path(destination).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(merged)
    return output_path, added


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: build_windows_ca_bundle.py OUTPUT_PEM", file=sys.stderr)
        return 2
    try:
        output, added = build_windows_ca_bundle(sys.argv[1])
    except Exception as exc:  # noqa: BLE001 - print actionable launcher error
        print(
            f"[ERROR] Could not build Windows CA bundle: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 1
    print(f"Created verified CA bundle: {output}")
    print(f"Added {added} trusted Windows certificate(s) to certifi roots.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
