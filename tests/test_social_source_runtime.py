"""HTTP integration and lifecycle tests for the managed social-source bridge."""

from __future__ import annotations

import threading
from contextlib import contextmanager

import pytest
import requests
from flask import Flask, jsonify, request
from werkzeug.serving import make_server

from SocialSourceBridge.app import create_app
from SocialSourceBridge.base import SocialSourcePlugin
from SocialSourceBridge.integration import check_social_integrations
from SocialSourceBridge.registry import PluginRegistry
from SocialSourceBridge.runtime import SocialSourceBridgeRuntime
from SocialSourceBridge.service import SocialSourceService


@contextmanager
def serve_http(application):
    server = make_server("127.0.0.1", 0, application, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class SearchPlugin(SocialSourcePlugin):
    capabilities = frozenset({"search"})
    description = "Local HTTP integration fixture."

    def __init__(self, plugin_id, platform):
        self.plugin_id = plugin_id
        self.platform = platform

    def is_installed(self):
        return True

    def is_configured(self):
        return True

    def health_check(self):
        return {"ok": True, "status": "ready"}

    def search(self, query, limit=20):
        return {
            "status": "ok",
            "results": [{
                "title": f"{self.platform.title()} integration result",
                "url": (
                    "https://www.facebook.com/example/posts/1"
                    if self.platform == "facebook"
                    else "https://www.linkedin.com/posts/example-activity-1"
                ),
                "snippet": f"HTTP integration result for {query}.",
            }],
        }

    def extract(self, url):
        return {"status": "empty"}


def make_bridge_app():
    registry = PluginRegistry()
    registry.register(SearchPlugin("facebook_search_index", "facebook"))
    registry.register(SearchPlugin("linkedin_search_index", "linkedin"))
    return create_app(SocialSourceService(registry))


def make_searxng_http_app(bridge_url):
    """Model SearXNG's JSON API boundary while making real HTTP calls to bridge."""
    application = Flask("searxng-http-integration")

    @application.get("/search")
    def search():
        query = request.args.get("q", "")
        if query.startswith("!fbsocial "):
            provider = "facebook"
        elif query.startswith("!lisocial "):
            provider = "linkedin"
        else:
            return jsonify({"results": [], "unresponsive_engines": []})

        response = requests.get(
            f"{bridge_url}/search",
            params={
                "provider": provider,
                "query": query.split(" ", 1)[1],
                "limit": 10,
            },
            timeout=3,
        )
        response.raise_for_status()
        payload = response.json()
        return jsonify({
            "query": query,
            "results": payload.get("results", []),
            "unresponsive_engines": [],
        })

    return application


def test_managed_runtime_starts_serves_and_stops_its_own_bridge():
    runtime = SocialSourceBridgeRuntime(port=0, startup_timeout=3)

    started = runtime.ensure_running()
    assert started["ok"] is True
    assert started["status"] == "started"
    assert started["ownership"] == "managed"

    health = requests.get(f"{runtime.base_url}/health", timeout=2)
    assert health.status_code == 200
    assert health.json()["provider"] == "social-source-bridge"

    again = runtime.ensure_running()
    assert again["ok"] is True
    assert again["status"] == "running"
    assert runtime._server is not None

    stopped = runtime.stop()
    assert stopped["status"] == "stopped"
    with pytest.raises(requests.RequestException):
        requests.get(f"{runtime.base_url}/health", timeout=0.5)


def test_runtime_reuses_external_bridge_and_never_stops_it():
    owned_runtime = SocialSourceBridgeRuntime(port=0, startup_timeout=3)
    started = owned_runtime.ensure_running()
    assert started["ok"] is True

    external_runtime = SocialSourceBridgeRuntime(
        port=owned_runtime.port,
        startup_timeout=3,
    )
    reused = external_runtime.ensure_running()
    assert reused["ok"] is True
    assert reused["status"] == "already_running"
    assert reused["ownership"] == "external"
    assert external_runtime._server is None

    stopped = external_runtime.stop()
    assert stopped["status"] == "external_preserved"
    assert requests.get(f"{owned_runtime.base_url}/health", timeout=2).status_code == 200

    owned_runtime.stop()


def test_runtime_does_not_take_over_a_port_owned_by_another_http_service():
    unrelated = Flask("unrelated-service")

    @unrelated.get("/health")
    def health():
        return jsonify({"provider": "not-social-source-bridge"})

    with serve_http(unrelated) as url:
        port = int(url.rsplit(":", 1)[1])
        runtime = SocialSourceBridgeRuntime(port=port, startup_timeout=1)
        result = runtime.ensure_running()

    assert result["ok"] is False
    assert result["status"] == "port_conflict"
    assert runtime._server is None


def test_runtime_rejects_an_outdated_separately_started_bridge():
    outdated = Flask("outdated-social-source-bridge")

    @outdated.get("/health")
    def health():
        return jsonify({"provider": "social-source-bridge"})

    with serve_http(outdated) as url:
        port = int(url.rsplit(":", 1)[1])
        runtime = SocialSourceBridgeRuntime(port=port, startup_timeout=1)
        result = runtime.ensure_running()

    assert result["ok"] is False
    assert result["status"] == "port_conflict"
    assert "outdated bridge" in result["error"]


def test_live_searxng_json_route_reaches_bridge_over_real_http():
    bridge_application = make_bridge_app()
    with serve_http(bridge_application) as bridge_url:
        searxng_application = make_searxng_http_app(bridge_url)
        with serve_http(searxng_application) as searxng_url:
            result = check_social_integrations(
                searxng_base_url=searxng_url,
                bridge_base_url=bridge_url,
                timeout=3,
            )

            assert result["ok"] is True
            assert result["status"] == "ready"
            assert result["engines"]["facebook"]["status"] == "ready"
            assert result["engines"]["linkedin"]["status"] == "ready"
            assert result["engines"]["facebook"]["bridge_request_observed"] is True
            assert result["engines"]["linkedin"]["bridge_request_observed"] is True

            health = requests.get(f"{bridge_url}/health", timeout=2).json()
            assert health["search_request_counts"] == {
                "facebook": 1,
                "linkedin": 1,
            }




def test_live_route_check_reports_engine_http_failure_before_bridge_miss():
    bridge_application = make_bridge_app()
    with serve_http(bridge_application) as bridge_url:
        failing_searxng = Flask("searxng-http-rejected")

        @failing_searxng.get("/search")
        def search():
            return jsonify({
                "results": [],
                "unresponsive_engines": [[
                    "bettafish-facebook-social",
                    "HTTP scheme is disabled for this engine; set enable_http: true",
                ]],
            })

        with serve_http(failing_searxng) as searxng_url:
            result = check_social_integrations(
                searxng_base_url=searxng_url,
                bridge_base_url=bridge_url,
                timeout=3,
            )

    facebook = result["engines"]["facebook"]
    assert facebook["status"] == "engine_upstream_error"
    assert facebook["bridge_request_observed"] is False
    assert facebook["unresponsive_engine_errors"]
    assert "enable_http: true" in facebook["unresponsive_engine_errors"][0]
    assert "enable_http: true" in facebook["error"]

def test_live_route_check_distinguishes_unregistered_engine():
    bridge_application = make_bridge_app()
    with serve_http(bridge_application) as bridge_url:
        unrelated = Flask("no-social-engine")

        @unrelated.get("/search")
        def search():
            # Simulate unrelated concurrent bridge use. The health check must
            # not mistake a counter increment for successful !bang routing.
            requests.get(
                f"{bridge_url}/search",
                params={"provider": "facebook", "query": "ordinary concurrent search"},
                timeout=3,
            ).raise_for_status()
            return jsonify({"results": [], "unresponsive_engines": []})

        with serve_http(unrelated) as searxng_url:
            result = check_social_integrations(
                searxng_base_url=searxng_url,
                bridge_base_url=bridge_url,
                timeout=3,
            )
            assert result["ok"] is False
            assert result["engines"]["facebook"]["status"] == "engine_not_invoked"
            assert result["engines"]["facebook"]["bridge_request_count_delta"] == 1
            assert result["engines"]["facebook"]["bridge_request_observed"] is False
            assert result["engines"]["linkedin"]["status"] == "engine_not_invoked"
            assert result["engines"]["facebook"]["shortcut"] == "!fbsocial"
            assert result["engines"]["facebook"]["engine_name"] == "bettafish-facebook-social"
            assert "enable_http: true" in result["engines"]["facebook"]["error"]
            assert "!fbsocial" in result["engines"]["facebook"]["error"]
