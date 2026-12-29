"""Optional anonymous public post expansion using facebook-scraper."""

from __future__ import annotations

from typing import Any

from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter
from SocialSourceBridge.base import SocialSourcePlugin


class FacebookPublicScraperPlugin(SocialSourcePlugin):
    plugin_id = "facebook_public_scraper"
    platform = "facebook"
    description = "Optional anonymous public post search using facebook-scraper."
    capabilities = frozenset({"search"})
    allowed_domains = ("facebook.com",)

    def __init__(self, adapter: Any | None = None):
        self.adapter = adapter or FacebookPublicScraperAdapter()

    def is_installed(self) -> bool:
        return bool(getattr(self.adapter, "enabled", False))

    def is_configured(self) -> bool:
        return True

    def health_check(self) -> dict[str, Any]:
        return self.adapter.health_check()

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        result = self.adapter.expand([], None, query, limit)
        if not isinstance(result, dict):
            raise ValueError("Facebook public scraper returned an invalid response.")
        return result


PLUGIN = FacebookPublicScraperPlugin()
