"""Tests for application-level TLS trust-store configuration."""

from __future__ import annotations

import os
import subprocess
import sys
import types
from pathlib import Path


def test_system_certificate_bootstrap_uses_truststore_when_installed(monkeypatch):
    calls = []
    fake_truststore = types.ModuleType("truststore")
    fake_truststore.inject_into_ssl = lambda: calls.append("injected")
    monkeypatch.setitem(sys.modules, "truststore", fake_truststore)

    from tls_bootstrap import install_system_certificate_store

    assert install_system_certificate_store() is True
    assert calls == ["injected"]


def test_system_certificate_bootstrap_is_optional(monkeypatch):
    # A missing optional package must preserve the interpreter's default TLS
    # behavior and must not prevent BettaFish from starting.
    monkeypatch.setitem(sys.modules, "truststore", None)

    from tls_bootstrap import install_system_certificate_store

    assert install_system_certificate_store() is False


def test_app_bootstraps_system_certificates_before_http_clients():
    repository_root = Path(__file__).resolve().parents[1]
    source = (repository_root / "app.py").read_text(encoding="utf-8")
    bootstrap_call = source.index(
        "SYSTEM_CERTIFICATE_STORE_ENABLED = install_system_certificate_store()"
    )

    # truststore must run before third-party packages that may bind ssl.SSLContext.
    for import_statement in (
        "from flask import",
        "from flask_socketio import",
        "import requests",
        "from ReportEngine.",
        "from OpportunityEngine.",
    ):
        assert bootstrap_call < source.index(import_statement)


def test_real_truststore_injection_works_in_a_clean_interpreter():
    repository_root = Path(__file__).resolve().parents[1]
    code = (
        "import ssl\n"
        "from tls_bootstrap import install_system_certificate_store\n"
        "assert install_system_certificate_store() is True\n"
        "import truststore\n"
        "assert ssl.SSLContext is truststore.SSLContext\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=repository_root,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
