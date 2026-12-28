from __future__ import annotations

import os
import re
import ssl

import certifi
import pytest

from scripts.build_windows_ca_bundle import (
    SERVER_AUTH_OID,
    build_windows_ca_bundle,
    merge_trusted_certificates,
)


_CERTIFICATE = re.compile(
    rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
    re.DOTALL,
)


def test_ca_merge_keeps_certifi_roots_and_deduplicates_windows_roots():
    certifi_bundle = open(certifi.where(), "rb").read()
    first = _CERTIFICATE.findall(certifi_bundle)[0]
    der = ssl.PEM_cert_to_DER_cert(first.decode("ascii"))

    merged, added = merge_trusted_certificates(
        certifi_bundle,
        [
            (der, "x509_asn", True),
            (der, "x509_asn", {SERVER_AUTH_OID}),
            (der, "x509_asn", False),
            (der, "pkcs_7_asn", True),
        ],
    )

    assert added == 0
    assert merged.startswith(certifi_bundle.rstrip())
    ssl.create_default_context(cadata=merged.decode("ascii"))


def test_ca_merge_rejects_an_empty_or_invalid_certifi_bundle():
    with pytest.raises(ValueError, match="empty"):
        merge_trusted_certificates(b"", [])
    with pytest.raises(ValueError, match="valid PEM"):
        merge_trusted_certificates(b"not a PEM CA bundle", [])


@pytest.mark.skipif(os.name != "nt", reason="Windows trust-store integration test")
def test_windows_trusted_stores_can_be_exported_to_a_verified_bundle(tmp_path):
    output, added = build_windows_ca_bundle(tmp_path / "windows-ca-bundle.pem")
    assert output.is_file()
    assert output.stat().st_size > 0
    assert added >= 0
    ssl.create_default_context(cafile=str(output))
