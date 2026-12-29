"""Managed, loopback-only lifecycle for the local SocialSourceBridge HTTP API."""

from __future__ import annotations

import os
import socket
import threading
import time
from typing import Any

import requests
from werkzeug.serving import make_server


class SocialSourceBridgeRuntime:
    """Start one bridge server per BettaFish process and reuse external instances.

    The server runs in a daemon thread inside the main BettaFish process. If a
    compatible bridge already owns the configured port, it is reused and is
    deliberately not stopped by this manager.
    """

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int | None = None,
        startup_timeout: float = 5.0,
        application: Any | None = None,
    ) -> None:
        if host not in {"127.0.0.1", "::1"}:
            raise ValueError("SocialSourceBridge must bind to a loopback address.")
        selected_port = (
            int(port) if port is not None
            else int(os.getenv("BETTAFISH_SOCIAL_BRIDGE_PORT", "8766"))
        )
        if not 0 <= selected_port <= 65535:
            raise ValueError("SocialSourceBridge port must be from 0 to 65535.")

        if application is None:
            from SocialSourceBridge.app import app as bridge_application
            application = bridge_application

        self.host = host
        self.port = selected_port
        self.startup_timeout = max(0.5, float(startup_timeout))
        self.application = application
        self._lock = threading.RLock()
        self._server = None
        self._thread: threading.Thread | None = None
        self._ownership = "stopped"
        self._last_error: str | None = None

    @property
    def base_url(self) -> str:
        display_host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{display_host}:{self.port}"

    def _read_health(self, timeout: float = 0.5) -> dict[str, Any] | None:
        try:
            response = requests.get(f"{self.base_url}/health", timeout=timeout)
            if response.status_code != 200:
                return None
            payload = response.json()
            if not isinstance(payload, dict):
                return None
            if payload.get("provider") != "social-source-bridge":
                return None
            if payload.get("api_version") != 2 or not isinstance(payload.get("search_probe_ids"), dict):
                return None
            return payload
        except (requests.RequestException, ValueError):
            return None

    def _port_accepts_connections(self) -> bool:
        """Detect an occupied port even on Windows, where SO_REUSEADDR differs."""
        try:
            with socket.create_connection((self.host, self.port), timeout=0.25):
                return True
        except OSError:
            return False

    def ensure_running(self) -> dict[str, Any]:
        """Return health after reusing or starting the local bridge."""
        with self._lock:
            if self._server is not None and self._thread is not None:
                if self._thread.is_alive():
                    health = self._read_health()
                    if health is not None:
                        return self._result(True, "running", health=health)
                self._close_owned_server()

            # A manually started bridge is valid. Reuse it but do not assume
            # ownership or stop it when the main application exits.
            if self.port != 0:
                health = self._read_health()
                if health is not None:
                    self._ownership = "external"
                    self._last_error = None
                    return self._result(True, "already_running", health=health)
                if self._port_accepts_connections():
                    self._ownership = "conflict"
                    self._last_error = (
                        "The SocialSourceBridge port is occupied by another service "
                        "or an outdated bridge. Stop that process and restart BettaFish."
                    )
                    return self._result(False, "port_conflict", error=self._last_error)

            try:
                self._server = make_server(
                    self.host,
                    self.port,
                    self.application,
                    threaded=True,
                )
                self.port = int(self._server.server_port)
                self._ownership = "managed"
                self._last_error = None
                self._thread = threading.Thread(
                    target=self._server.serve_forever,
                    name="bettafish-social-source-bridge",
                    daemon=True,
                )
                self._thread.start()
            except (OSError, SystemExit):
                self._server = None
                self._thread = None
                self._ownership = "conflict"
                self._last_error = (
                    "The SocialSourceBridge port is already occupied by a "
                    "service that did not identify itself as SocialSourceBridge."
                )
                return self._result(False, "port_conflict", error=self._last_error)

            deadline = time.monotonic() + self.startup_timeout
            while time.monotonic() < deadline:
                health = self._read_health()
                if health is not None:
                    return self._result(True, "started", health=health)
                if self._thread is None or not self._thread.is_alive():
                    break
                time.sleep(0.05)

            self._last_error = "SocialSourceBridge did not pass its HTTP health check."
            self._close_owned_server()
            return self._result(False, "startup_failed", error=self._last_error)

    def status(self) -> dict[str, Any]:
        """Inspect the bridge without starting or stopping it."""
        with self._lock:
            health = self._read_health()
            running = health is not None
            state = (
                "running" if running and self._ownership == "managed"
                else "external" if running
                else "stopped"
            )
            return self._result(running, state, health=health, error=self._last_error)

    def stop(self) -> dict[str, Any]:
        """Stop only the server started by this instance."""
        with self._lock:
            if self._server is None:
                # A separately launched bridge belongs to its original process.
                state = "external_preserved" if self._ownership == "external" else "already_stopped"
                return self._result(True, state)
            self._close_owned_server()
            return self._result(True, "stopped")

    def _close_owned_server(self) -> None:
        server = self._server
        thread = self._thread
        self._server = None
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
            finally:
                server.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._ownership = "stopped"

    def _result(
        self,
        ok: bool,
        status: str,
        *,
        health: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        result = {
            "ok": bool(ok),
            "status": status,
            "url": self.base_url,
            "host": self.host,
            "port": self.port,
            "ownership": self._ownership,
        }
        if health is not None:
            result["health"] = health
        if error or self._last_error:
            result["error"] = error or self._last_error
        return result
