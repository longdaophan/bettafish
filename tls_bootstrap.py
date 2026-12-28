"""Application-level TLS trust-store configuration.

This is deliberately kept at the repository root so app.py can enable the
platform trust store before importing Flask, Requests, urllib3, or other HTTP
clients. Do not call inject_into_ssl() from a reusable library module.
"""

from __future__ import annotations


def install_system_certificate_store() -> bool:
    """Use the operating system's trusted CA store when truststore is installed.

    Returns False when the optional dependency is absent, leaving Python's
    default TLS verification behavior unchanged. Certificate verification is
    never disabled.
    """
    try:
        import truststore
    except ImportError:
        return False

    truststore.inject_into_ssl()
    return True
