"""Loopback-only HTTP API consumed by local SearXNG JSON engines."""

from __future__ import annotations

from typing import Any

from flask import Flask, jsonify, request

from SocialSourceBridge.registry import discover_plugins
from SocialSourceBridge.service import SocialSourceService


def create_app(service: SocialSourceService | None = None) -> Flask:
    selected = service or SocialSourceService(discover_plugins())
    app = Flask(__name__)
    app.config["SOCIAL_SOURCE_SERVICE"] = selected

    @app.before_request
    def restrict_to_loopback():
        address = request.remote_addr or ""
        if address not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            return jsonify({
                "status": "blocked",
                "error": "Loopback requests only.",
            }), 403
        return None

    @app.get("/health")
    def health():
        return jsonify(selected.health_check()), 200

    @app.get("/plugins")
    def plugins():
        return jsonify({"plugins": selected.plugin_statuses()}), 200

    @app.route("/search", methods=["GET", "POST"])
    def search():
        payload: Any = (
            request.get_json(silent=True)
            if request.method == "POST" else request.args
        )
        if not hasattr(payload, "get"):
            return jsonify({
                "status": "error",
                "error": "Request must contain provider and query.",
            }), 400
        try:
            result = selected.search(
                provider=payload.get("provider", ""),
                query=payload.get("query", ""),
                limit=payload.get("limit", 20),
            )
            return jsonify(result), 200
        except ValueError as exc:
            return jsonify({
                "status": "error",
                "error": str(exc),
                "results": [],
            }), 400
        except Exception:
            app.logger.exception("Social source search failed.")
            return jsonify({
                "status": "error",
                "error": "Social source search failed.",
                "results": [],
            }), 500

    @app.route("/extract", methods=["GET", "POST"])
    def extract():
        payload: Any = (
            request.get_json(silent=True)
            if request.method == "POST" else request.args
        )
        if not hasattr(payload, "get"):
            return jsonify({
                "status": "error",
                "error": "Request must contain provider and url.",
            }), 400
        try:
            result = selected.extract(
                payload.get("provider", ""),
                payload.get("url", ""),
            )
            return jsonify(result), 200
        except ValueError as exc:
            return jsonify({"status": "error", "error": str(exc)}), 400
        except Exception:
            app.logger.exception("Social source extraction failed.")
            return jsonify({
                "status": "error",
                "error": "Social source extraction failed.",
            }), 500

    return app


app = create_app()
