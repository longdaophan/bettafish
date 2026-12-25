"""Flask API for Opportunity Intelligence."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from OpportunityEngine.adapters.searxng import SearXNGError
from OpportunityEngine.service import OpportunityService, create_default_service


def create_opportunities_blueprint(service: OpportunityService | None = None) -> Blueprint:
    """Create a testable API blueprint; inject a service in tests if needed."""
    blueprint = Blueprint("opportunity_intelligence", __name__)
    selected_service = service or create_default_service()

    @blueprint.get("/health")
    def health():
        result = selected_service.health_check()
        return jsonify({"success": bool(result.get("ok")), **result}), (200 if result.get("ok") else 503)

    @blueprint.post("/search")
    def search():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400
        try:
            results = selected_service.search(
                kind=payload.get("kind", ""),
                query=payload.get("query", ""),
                location=payload.get("location"),
                limit=payload.get("limit", 20),
            )
            return jsonify({
                "success": True,
                "kind": payload.get("kind"),
                "query": " ".join(str(payload.get("query", "")).split()),
                "count": len(results),
                "results": results,
            })
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        except SearXNGError as exc:
            return jsonify({"success": False, "error": str(exc)}), 502
        except Exception:
            return jsonify({"success": False, "error": "Opportunity search failed. Check the application log."}), 500

    @blueprint.get("/")
    def list_opportunities():
        kind = request.args.get("kind")
        raw_limit = request.args.get("limit", "20")
        try:
            records = selected_service.list_recent(kind=kind, limit=raw_limit)
            return jsonify({"success": True, "count": len(records), "results": records})
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    return blueprint
