"""Provider-neutral contract for optional social-source plugins."""

from __future__ import annotations

from typing import Any


class SocialSourcePlugin:
    """Base class for independently optional social-source plugins."""

    plugin_id = "unnamed"
    platform = "unknown"
    description = ""
    capabilities: frozenset[str] = frozenset()
    allowed_domains: tuple[str, ...] = ()
    # Lower values run first when the bridge aggregates multiple search sources.
    search_priority = 100

    def is_installed(self) -> bool:
        return True

    def is_configured(self) -> bool:
        return True

    def health_check(self) -> dict[str, Any]:
        ready = self.is_installed() and self.is_configured()
        return {
            "ok": ready,
            "status": "ready" if ready else "not_configured",
            "message": "Plugin is ready." if ready else "Plugin is not configured.",
        }

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        return {"results": [], "status": "unsupported", "message": "Search is not supported."}

    def extract(self, url: str) -> dict[str, Any]:
        return {"status": "unsupported", "message": "Extraction is not supported."}
