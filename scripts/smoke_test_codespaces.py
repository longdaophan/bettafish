#!/usr/bin/env python3
"""End-to-end checks for the Codespaces Docker stack; run inside bettafish."""
from __future__ import annotations

import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Direct script execution sets sys.path[0] to /app/scripts, not /app.
# Add the repository root so the SocialSourceBridge package is importable.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def fetch_json(url: str, timeout: float = 12.0) -> dict[str, Any]:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        import json
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise AssertionError(f"Expected a JSON object from {url}.")
    return payload


def check(name: str, operation) -> None:
    operation()
    print(f"[PASS] {name}", flush=True)


def check_http_endpoints() -> None:
    with urllib.request.urlopen("http://127.0.0.1:5000/", timeout=10) as response:
        assert response.status == 200
        assert response.read(1)


def check_searxng_json() -> None:
    # Use a bridge health-probe bang rather than a generic query. A generic
    # query fans out to every live upstream engine (including CAPTCHA-prone
    # providers), which makes a liveness check noisy and unnecessarily costly.
    probe = "bettafish-social-bridge-health-check-" + ("0" * 32)
    query = urllib.parse.urlencode({
        "q": f"!fbsocial {probe}",
        "format": "json",
    })
    payload = fetch_json(f"http://127.0.0.1:8080/search?{query}", timeout=30)
    if not isinstance(payload.get("results"), list):
        raise AssertionError("SearXNG did not return a results array for format=json.")


def check_social_bridge() -> None:
    health = fetch_json("http://127.0.0.1:8766/health")
    assert health.get("provider") == "social-source-bridge", health
    assert health.get("api_version") == 2, health
    plugins = fetch_json("http://127.0.0.1:8766/plugins")
    statuses = {
        item.get("plugin_id"): item.get("status")
        for item in plugins.get("plugins", [])
        if isinstance(item, dict)
    }
    for plugin_id in ("facebook_search_index", "linkedin_search_index"):
        assert statuses.get(plugin_id) in {"ready", "available", "degraded"}, statuses


def check_real_social_routes() -> None:
    # This does not just test that both containers start. It sends the real
    # SearXNG !fbsocial / !lisocial JSON-engine probes and verifies that each
    # custom engine calls the loopback-only SocialSourceBridge.
    from SocialSourceBridge.integration import check_social_integrations

    result = check_social_integrations(
        searxng_base_url="http://127.0.0.1:8080",
        bridge_base_url="http://127.0.0.1:8766",
        timeout=20,
    )
    if not result.get("ok"):
        raise AssertionError(str(result)[:4000])
    for provider in ("facebook", "linkedin"):
        engine = result.get("engines", {}).get(provider, {})
        assert engine.get("status") == "ready", engine
        assert engine.get("bridge_request_observed") is True, engine


def check_public_application_integration_route() -> None:
    request = urllib.request.Request(
        "http://127.0.0.1:5000/api/integrations/social-sources",
        headers={"Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        import json
        payload = json.loads(response.read().decode("utf-8"))
    assert payload.get("ok") is True, payload
    assert payload.get("engines", {}).get("facebook", {}).get("status") == "ready", payload
    assert payload.get("engines", {}).get("linkedin", {}).get("status") == "ready", payload


def check_streamlit_processes() -> None:
    payload = fetch_json("http://127.0.0.1:5000/api/status")
    for name in ("insight", "media", "query"):
        status = payload.get(name, {}).get("status")
        if status != "running":
            raise AssertionError(f"Streamlit {name} app is not running: {payload.get(name)}")


def check_mysql_schema() -> None:
    import pymysql

    connection = pymysql.connect(
        host=os.getenv("DB_HOST", "mysql"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.getenv("DB_NAME", "mindspider"),
        connect_timeout=10,
        read_timeout=10,
        write_timeout=10,
    )
    required = {
        "daily_news", "daily_topics", "topic_news_relation", "crawling_tasks",
        "v_topic_crawling_stats", "v_daily_summary",
    }
    try:
        with connection.cursor() as cursor:
            cursor.execute("SHOW FULL TABLES")
            actual = {row[0] for row in cursor.fetchall()}
        missing = sorted(required - actual)
        if missing:
            raise AssertionError(f"MySQL schema is missing objects: {missing}")
    finally:
        connection.close()


def check_persistent_directories() -> None:
    directories = (
        Path("/app/logs"),
        Path("/app/final_reports"),
        Path("/app/insight_engine_streamlit_reports"),
        Path("/app/media_engine_streamlit_reports"),
        Path("/app/query_engine_streamlit_reports"),
    )
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".codespaces-smoke-", dir=directory, delete=True):
            pass


def main() -> int:
    checks = [
        ("BettaFish Flask HTTP endpoint", check_http_endpoints),
        ("SearXNG JSON API", check_searxng_json),
        ("SocialSourceBridge health and plugin registry", check_social_bridge),
        ("SearXNG !fbsocial and !lisocial dispatch to bridge", check_real_social_routes),
        ("BettaFish social integration API", check_public_application_integration_route),
        ("Insight, Media and Query Streamlit processes", check_streamlit_processes),
        ("MySQL 8.4 initialized schema", check_mysql_schema),
        ("Persistent logs and report volumes are writable", check_persistent_directories),
    ]
    failed = []
    for name, operation in checks:
        try:
            check(name, operation)
        except Exception as exc:
            failed.append((name, f"{type(exc).__name__}: {exc}"))
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    if failed:
        print("\nDeployment smoke tests failed:", file=sys.stderr)
        for name, message in failed:
            print(f"- {name}: {message}", file=sys.stderr)
        return 1
    print("\nAll Codespaces Docker deployment checks passed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
