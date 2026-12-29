"""Public LinkedIn company Page discovery and optional feed expansion."""

from __future__ import annotations

from typing import Any

from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter
from SocialSourceBridge.plugins._searxng import create_index_adapter
from SocialSourceBridge.base import SocialSourcePlugin


class LinkedInCompanyDiscoveryPlugin(SocialSourcePlugin):
    plugin_id = "linkedin_company_discovery"
    platform = "linkedin"
    description = "Discover public LinkedIn company Pages with SearXNG."
    # This discovers company profile URLs, not posts. It is intentionally
    # excluded from the default LinkedIn post-search aggregation.
    capabilities = frozenset({"company_discovery"})
    allowed_domains = ("linkedin.com",)

    def __init__(self, adapter: Any | None = None):
        self.adapter = adapter or create_index_adapter()

    def is_configured(self) -> bool:
        return bool(getattr(self.adapter, "base_url", ""))

    def health_check(self) -> dict[str, Any]:
        return self.adapter.health_check()

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        search_query = "site:linkedin.com/company " + query
        results = self.adapter.search(
            search_query, limit=max(1, min(int(limit), 50))
        )
        return {
            "results": list(results),
            "status": "ok" if results else "empty",
            "targets": {"queries": [search_query]},
        }


class LinkedInCompanyBridgePlugin(SocialSourcePlugin):
    plugin_id = "linkedin_company_bridge"
    platform = "linkedin"
    description = "Optional company-feed expansion through the separate local LinkedIn bridge."
    capabilities = frozenset({"search"})
    search_priority = 80
    allowed_domains = ("linkedin.com",)

    def __init__(self, bridge: Any | None = None, index_adapter: Any | None = None):
        self.bridge = bridge or LinkedInBridgeAdapter()
        self.index_adapter = index_adapter or create_index_adapter()

    def is_configured(self) -> bool:
        return bool(getattr(self.bridge, "enabled", False))

    def health_check(self) -> dict[str, Any]:
        return self.bridge.health_check()

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        candidates = self.index_adapter.search(
            "site:linkedin.com/company " + query,
            limit=min(max(int(limit), 1), 20),
        )
        result = self.bridge.expand(list(candidates), None, query, limit)
        if not isinstance(result, dict):
            raise ValueError("LinkedIn company bridge returned an invalid response.")
        return result


def create_plugins() -> list[SocialSourcePlugin]:
    """Return both independent LinkedIn company-page plugins."""
    return [LinkedInCompanyDiscoveryPlugin(), LinkedInCompanyBridgePlugin()]
