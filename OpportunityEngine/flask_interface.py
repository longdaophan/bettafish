"""Flask API for source-aware Opportunity Intelligence."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from flask import Blueprint, current_app, jsonify, request

from OpportunityEngine.adapters.searxng import SearXNGError
from OpportunityEngine.service import OpportunityService, create_default_service


logger = logging.getLogger(__name__)


class OpportunitySearchTaskManager:
    """Run slow multi-provider searches outside the browser-facing request."""

    def __init__(self, service: OpportunityService):
        self.service = service
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="opportunity-search",
        )
        self._lock = threading.RLock()
        self._tasks: dict[str, dict] = {}

    def submit(self, payload: dict) -> dict | None:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            if any(task["status"] in {"queued", "running"} for task in self._tasks.values()):
                return None

            task_id = uuid4().hex
            task = {
                "task_id": task_id,
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "result": None,
                "error": None,
            }
            self._tasks[task_id] = task
            # The worker may start immediately, but it blocks on the same lock
            # until the queued state has been committed.
            self._executor.submit(self._run, task_id, dict(payload))
            return self._public_task(task)

    def _run(self, task_id: str, payload: dict) -> None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                return
            task["status"] = "running"
            task["updated_at"] = time.monotonic()

        try:
            result = self.service.search_detailed(
                kind=payload["kind"],
                query=payload["query"],
                location=payload.get("location"),
                limit=payload.get("limit", 20),
                sources=payload.get("sources"),
            )
        except Exception as exc:
            logger.exception("Opportunity search task %s failed.", task_id)
            with self._lock:
                task = self._tasks.get(task_id)
                if task is not None:
                    task["status"] = "failed"
                    task["error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
                    task["updated_at"] = time.monotonic()
        else:
            with self._lock:
                task = self._tasks.get(task_id)
                if task is not None:
                    task["status"] = "completed"
                    task["result"] = result
                    task["updated_at"] = time.monotonic()

    def get(self, task_id: str) -> dict | None:
        with self._lock:
            self._prune_locked(time.monotonic())
            task = self._tasks.get(task_id)
            return self._public_task(task) if task is not None else None

    def _prune_locked(self, now: float) -> None:
        expired = [
            task_id for task_id, task in self._tasks.items()
            if task["status"] not in {"queued", "running"}
            and now - task["created_at"] > 3600
        ]
        for task_id in expired:
            self._tasks.pop(task_id, None)

    @staticmethod
    def _public_task(task: dict) -> dict:
        return {
            "task_id": task["task_id"],
            "status": task["status"],
            "result": task["result"],
            "error": task["error"],
        }


def create_opportunities_blueprint(service: OpportunityService | None = None) -> Blueprint:
    """Create a testable API blueprint; inject a service in tests if needed."""
    blueprint = Blueprint("opportunity_intelligence", __name__)
    selected_service = service or create_default_service()
    task_manager = OpportunitySearchTaskManager(selected_service)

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

        kind = str(payload.get("kind") or "").strip().lower()
        query = " ".join(str(payload.get("query") or "").split())
        location = " ".join(str(payload.get("location") or "").split()) or None
        if kind not in {"jobs", "leads"}:
            return jsonify({"success": False, "error": "kind must be 'jobs' or 'leads'."}), 400
        if not query:
            return jsonify({"success": False, "error": "Enter a search query."}), 400
        if len(query) > 300:
            return jsonify({"success": False, "error": "Search query must be 300 characters or fewer."}), 400
        if location and len(location) > 120:
            return jsonify({"success": False, "error": "Location must be 120 characters or fewer."}), 400

        sources = payload.get("sources")
        if sources is not None and not isinstance(sources, list):
            return jsonify({"success": False, "error": "sources must be a JSON array."}), 400
        if sources is not None and any(not isinstance(source, str) for source in sources):
            return jsonify({"success": False, "error": "Each source must be a string."}), 400
        try:
            limit = int(payload.get("limit", 20))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "limit must be an integer."}), 400

        task = task_manager.submit({
            "kind": kind,
            "query": query,
            "location": location,
            "limit": limit,
            "sources": sources,
        })
        if task is None:
            return jsonify({
                "success": False,
                "error": "Another opportunity search is already queued or running. Wait for it to finish before starting another.",
            }), 409
        return jsonify({
            "success": True,
            "task_id": task["task_id"],
            "status": task["status"],
            "message": "Opportunity search accepted.",
        }), 202

    @blueprint.get("/search/<task_id>")
    def search_status(task_id: str):
        task = task_manager.get(task_id)
        if task is None:
            return jsonify({
                "success": False,
                "status": "not_found",
                "error": "Search task does not exist or has expired.",
            }), 404

        if task["status"] == "failed":
            return jsonify({
                "success": False,
                "task_id": task_id,
                "status": "failed",
                "error": task["error"] or "Opportunity search failed.",
            }), 200
        if task["status"] != "completed":
            return jsonify({
                "success": True,
                "task_id": task_id,
                "status": task["status"],
            }), 200

        result = task["result"] or {}
        return jsonify({
            "success": True,
            "task_id": task_id,
            "status": "completed",
            "kind": result.get("kind"),
            "results": result.get("results", []),
            "count": len(result.get("results", [])),
            "source_coverage": result.get("source_coverage", {}),
            "searches": result.get("searches", []),
            "query_plan": result.get("query_plan", {"mode": "rules", "ai_enabled": False}),
            "warnings": result.get("warnings", []),
        }), 200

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
