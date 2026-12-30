"""Flask API for source-aware Opportunity Intelligence."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from OpportunityEngine.adapters.searxng import SearXNGError
from OpportunityEngine.service import OpportunityService, create_default_service


def create_opportunities_blueprint(service: OpportunityService | None = None) -> Blueprint:
    """Create a testable API blueprint; inject a service in tests if needed."""
    blueprint = Blueprint("opportunity_intelligence", __name__)
    selected_service = service or create_default_service()

    @blueprint.get("/health")
    def health():
        try:
            result = selected_service.health_check()
            return jsonify({"success": bool(result.get("ok")), **result}), (200 if result.get("ok") else 503)
        except Exception:
            current_app.logger.exception("Opportunity health check failed.")
            return jsonify({
                "success": False,
                "ok": False,
                "error": "Opportunity health check failed. Check the BettaFish application log.",
            }), 500

    @blueprint.post("/search")
    def search():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"success": False, "error": "Request body must be a JSON object."}), 400
        try:
            sources = payload.get("sources")
            if sources is not None and not isinstance(sources, list):
                return jsonify({"success": False, "error": "sources must be a JSON array."}), 400
            result = selected_service.search_detailed(
                kind=payload.get("kind", ""),
                query=payload.get("query", ""),
                location=payload.get("location"),
                limit=payload.get("limit", 20),
                sources=sources,
            )
            normalized_query = " ".join(str(payload.get("query", "")).split())
            return jsonify({
                "success": True,
                "kind": payload.get("kind"),
                "query": normalized_query,
                "count": len(result["results"]),
                "results": result["results"],
                "source_coverage": result["source_coverage"],
                "searches": result["searches"],
                "query_plan": result.get("query_plan", {"mode": "rules", "ai_enabled": False}),
                "warnings": result["warnings"],
            })
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        except SearXNGError as exc:
            return jsonify({"success": False, "error": str(exc)}), 502
        except Exception:
            current_app.logger.exception("Opportunity search failed.")
            return jsonify({"success": False, "error": "Opportunity search failed. Check the BettaFish application log."}), 500

    @blueprint.get("/")
    def list_opportunities():
        kind = request.args.get("kind")
        raw_limit = request.args.get("limit", "20")
        try:
            records = selected_service.list_recent(kind=kind, limit=raw_limit)
            return jsonify({"success": True, "count": len(records), "results": records})
        except ValueError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400
        except Exception:
            current_app.logger.exception("Could not load saved opportunities.")
            return jsonify({
                "success": False,
                "error": "Could not load saved opportunities. Check the BettaFish application log.",
            }), 500

    return blueprint
