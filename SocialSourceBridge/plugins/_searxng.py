"""Shared SearXNG-backed public index plugin implementation."""

from __future__ import annotations

import os
from typing import Any

from OpportunityEngine.adapters.searxng import SearXNGAdapter
from OpportunityEngine.engine_config import load_engine_shortcuts
from SocialSourceBridge.base import SocialSourcePlugin


def create_index_adapter() -> SearXNGAdapter:
    """Create a client that explicitly selects general engines, never social wrappers.

    Explicit general-engine bangs prevent a social JSON engine from recursively
    invoking itself when this plugin queries the same local SearXNG instance.
    """
    try:
        from config import SEARXNG_BASE_URL, SEARXNG_TIMEOUT
    except Exception:
        SEARXNG_BASE_URL = os.getenv(
            "SEARXNG_BASE_URL", "http://127.0.0.1:8888"
        )
        SEARXNG_TIMEOUT = int(os.getenv("SEARXNG_TIMEOUT", "20"))

    shortcuts = load_engine_shortcuts()
    if not shortcuts:
        configured = os.getenv(
            "BETTAFISH_SOCIAL_INDEX_ENGINE_SHORTCUTS",
            "bi,br,ddg,go,goc,qw,yh,szn,nvr",
        )
        shortcuts = tuple(
            part.strip().lower().lstrip("!")
            for part in configured.split(",")
            if part.strip()
        )
    return SearXNGAdapter(
        base_url=SEARXNG_BASE_URL,
        timeout=SEARXNG_TIMEOUT,
        engine_shortcuts=shortcuts,
    )


class SearXNGIndexPlugin(SocialSourcePlugin):
    """Base class for platform-scoped public search-engine index adapters."""

    capabilities = frozenset({"search"})

    def __init__(self, adapter: Any | None = None):
        self.adapter = adapter or create_index_adapter()

    def is_configured(self) -> bool:
        return bool(getattr(self.adapter, "base_url", ""))

    def health_check(self) -> dict[str, Any]:
        # Avoid running one external SearXNG query per plugin when the local
        # /plugins endpoint is opened. Real upstream reachability is checked
        # when search() is called and reported in that plugin's diagnostics.
        configured = self.is_configured()
        return {
            "ok": configured,
            "status": "ready" if configured else "not_configured",
            "message": (
                "SearXNG endpoint configured; upstream reachability is checked on search."
                if configured else "SearXNG endpoint is not configured."
            ),
        }

    def queries(self, query: str) -> list[str]:
        raise NotImplementedError

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        cap = max(1, min(int(limit), 50))
        results = []
        seen = set()
        errors = []
        for search_query in self.queries(query):
            try:
                batch = self.adapter.search(search_query, limit=cap)
                for item in batch:
                    if not isinstance(item, dict):
                        continue
                    url = str(item.get("url") or "").strip()
                    if not url or url in seen:
                        continue
                    seen.add(url)
                    normalized = dict(item)
                    normalized.setdefault("source", "searxng-public-index")
                    results.append(normalized)
                    if len(results) >= cap:
                        break
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {str(exc)[:160]}")
            if len(results) >= cap:
                break
        status = (
            "partial" if results and errors else
            "error" if errors and not results else
            "ok" if results else "empty"
        )
        return {
            "results": results,
            "status": status,
            "error": "; ".join(errors[:3])[:400] or None,
            "message": None,
            "targets": {"queries": self.queries(query)},
        }
