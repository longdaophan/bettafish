"""Live HTTP checks for the SearXNG-to-SocialSourceBridge integration."""

from __future__ import annotations

import os
import uuid
from typing import Any

import requests


_SOCIAL_ENGINES = {
    "facebook": {
        "shortcut": "fbsocial",
        "engine": "bettafish-facebook-social",
        "plugin": "facebook_search_index",
    },
    "linkedin": {
        "shortcut": "lisocial",
        "engine": "bettafish-linkedin-social",
        "plugin": "linkedin_search_index",
    },
}


def _get_json(
    session: requests.Session,
    url: str,
    *,
    timeout: float,
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        response = session.get(url, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return None, "Endpoint returned a non-object JSON response."
        return payload, None
    except requests.Timeout:
        return None, "HTTP request timed out."
    except requests.RequestException as exc:
        return None, f"HTTP connection failed ({type(exc).__name__})."
    except ValueError:
        return None, "Endpoint did not return valid JSON."


def _engine_failures(payload: dict[str, Any], expected_name: str) -> list[str]:
    failures = payload.get("unresponsive_engines", [])
    if not isinstance(failures, list):
        return []
    output = []
    expected = expected_name.casefold()
    for item in failures:
        if isinstance(item, dict):
            name = str(item.get("engine") or item.get("name") or "")
            error = str(item.get("error") or item.get("message") or "engine error")
        elif isinstance(item, (list, tuple)):
            name = str(item[0] if item else "")
            error = str(item[1] if len(item) > 1 else "engine error")
        else:
            name, error = str(item), "engine error"
        if expected in name.casefold():
            output.append(f"{name}: {error}"[:300])
    return output


def check_social_integrations(
    *,
    searxng_base_url: str | None = None,
    bridge_base_url: str | None = None,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Execute each custom !bang through live HTTP and verify the bridge was hit.

    The bridge exposes monotonic per-provider request counters. Comparing those
    counters before and after an explicit SearXNG !bang distinguishes an engine
    that is actually registered and routed from a bridge that merely happens
    to be running on its port.
    """
    selected_searxng = (
        searxng_base_url
        or os.getenv("SEARXNG_BASE_URL")
        or "http://127.0.0.1:8888"
    ).rstrip("/")
    port = os.getenv("BETTAFISH_SOCIAL_BRIDGE_PORT", "8766")
    selected_bridge = (
        bridge_base_url
        or os.getenv("BETTAFISH_SOCIAL_BRIDGE_URL")
        or f"http://127.0.0.1:{port}"
    ).rstrip("/")
    request_timeout = max(1.0, min(float(timeout), 30.0))
    client = session or requests.Session()
    close_client = session is None

    try:
        bridge_health, bridge_error = _get_json(
            client, f"{selected_bridge}/health", timeout=request_timeout
        )
        if (
            bridge_health is None
            or bridge_health.get("provider") != "social-source-bridge"
            or bridge_health.get("api_version") != 2
            or not isinstance(bridge_health.get("search_probe_ids"), dict)
        ):
            return {
                "ok": False,
                "status": "bridge_unavailable",
                "searxng_url": selected_searxng,
                "bridge_url": selected_bridge,
                "error": bridge_error or "The configured URL is not SocialSourceBridge.",
                "engines": {},
            }

        bridge_plugins, plugin_error = _get_json(
            client, f"{selected_bridge}/plugins", timeout=request_timeout
        )
        if bridge_plugins is None:
            return {
                "ok": False,
                "status": "bridge_diagnostics_unavailable",
                "searxng_url": selected_searxng,
                "bridge_url": selected_bridge,
                "error": plugin_error,
                "engines": {},
            }

        plugin_items = bridge_plugins.get("plugins", [])
        plugin_statuses = {
            item.get("plugin_id"): item
            for item in plugin_items
            if isinstance(item, dict) and item.get("plugin_id")
        } if isinstance(plugin_items, list) else {}
        baseline_counts = bridge_health.get("search_request_counts", {})
        if not isinstance(baseline_counts, dict):
            baseline_counts = {}

        engine_results: dict[str, dict[str, Any]] = {}
        for provider, config in _SOCIAL_ENGINES.items():
            plugin = plugin_statuses.get(config["plugin"])
            plugin_status = str(plugin.get("status") if plugin else "missing")
            plugin_ready = plugin_status in {"ready", "available", "degraded"}
            before = int(baseline_counts.get(provider, 0) or 0)

            probe_id = uuid.uuid4().hex
            query = (
                f"!{config['shortcut']} "
                f"bettafish-social-bridge-health-check-{probe_id}"
            )
            search_payload: dict[str, Any] | None = None
            search_error: str | None = None
            # Keep the query as a real SearXNG search parameter. This exercises
            # the same custom JSON engine route used by Opportunity Engine.
            try:
                response = client.get(
                    f"{selected_searxng}/search",
                    params={
                        "q": query,
                        "format": "json",
                        "language": "all",
                        "safesearch": 0,
                    },
                    timeout=request_timeout,
                )
                response.raise_for_status()
                search_payload = response.json()
                if not isinstance(search_payload, dict) or not isinstance(search_payload.get("results", []), list):
                    search_error = "SearXNG returned an unexpected JSON response."
                else:
                    search_error = None
            except requests.Timeout:
                search_payload, search_error = None, "SearXNG search timed out."
            except requests.RequestException as exc:
                search_payload, search_error = None, f"SearXNG connection failed ({type(exc).__name__})."
            except ValueError:
                search_payload, search_error = None, "SearXNG did not return valid JSON."

            latest_health, latest_error = _get_json(
                client, f"{selected_bridge}/health", timeout=request_timeout
            )
            latest_counts = (
                latest_health.get("search_request_counts", {})
                if isinstance(latest_health, dict) else {}
            )
            after = int(latest_counts.get(provider, 0) or 0) if isinstance(latest_counts, dict) else before
            latest_probes = (
                latest_health.get("search_probe_ids", {})
                if isinstance(latest_health, dict) else {}
            )
            provider_probes = (
                latest_probes.get(provider, [])
                if isinstance(latest_probes, dict) else []
            )
            request_reached_bridge = (
                isinstance(provider_probes, list) and probe_id in provider_probes
            )
            failures = (
                _engine_failures(search_payload, config["engine"])
                if isinstance(search_payload, dict) else []
            )

            if search_error:
                state = "searxng_error"
            elif failures:
                # SearXNG can register and invoke the JSON engine but reject
                # its HTTP request before it reaches the bridge. Surface that
                # engine-level failure instead of mislabeling it as uninvoked.
                state = "engine_upstream_error"
            elif not request_reached_bridge:
                state = "engine_not_invoked"
            elif not plugin_ready:
                state = "plugin_not_ready"
            else:
                state = "ready"

            route_error = None
            if state == "engine_not_invoked":
                route_error = (
                    f"SearXNG did not dispatch '!{config['shortcut']}' to the "
                    f"'{config['engine']}' JSON engine. Its search_url targets "
                    "the local HTTP bridge (http://127.0.0.1), so the engine "
                    "must explicitly set enable_http: true. Also verify that "
                    "the engine is enabled, its shortcut is unique, and the "
                    "running SearXNG process has reloaded settings.yml. "
                    "Reapply the BettaFish profile and restart SearXNG."
                )

            engine_results[provider] = {
                "status": state,
                "engine_name": config["engine"],
                "shortcut": f"!{config['shortcut']}",
                "plugin_id": config["plugin"],
                "plugin_status": plugin_status,
                "plugin_ready": plugin_ready,
                "bridge_request_observed": request_reached_bridge,
                "bridge_request_count_delta": max(0, after - before),
                "result_count": len(search_payload.get("results", []))
                    if isinstance(search_payload, dict) else 0,
                "unresponsive_engine_errors": failures,
                "error": search_error or latest_error or route_error or ("; ".join(failures[:3]) if failures else None),
            }

        success = all(item["status"] == "ready" for item in engine_results.values())
        return {
            "ok": success,
            "status": "ready" if success else "degraded",
            "searxng_url": selected_searxng,
            "bridge_url": selected_bridge,
            "bridge_status": bridge_health.get("status"),
            "engines": engine_results,
        }
    finally:
        if close_client:
            client.close()
