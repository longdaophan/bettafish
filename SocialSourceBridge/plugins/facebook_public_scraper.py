"""Anonymous public post expansion using facebook-scraper."""

from __future__ import annotations

import os
from typing import Any

from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter
from SocialSourceBridge.base import SocialSourcePlugin


class FacebookPublicScraperPlugin(SocialSourcePlugin):
    plugin_id = "facebook_public_scraper"
    platform = "facebook"
    description = "Anonymous public post search using facebook-scraper."
    capabilities = frozenset({"search"})
    allowed_domains = ("facebook.com",)

    def __init__(self, adapter: Any | None = None):
        self.adapter = adapter or FacebookPublicScraperAdapter()

    def is_installed(self) -> bool:
        return bool(getattr(self.adapter, "enabled", False))

    def is_configured(self) -> bool:
        # Enabled by default as part of Facebook's public-source search path.
        # Set FACEBOOK_PUBLIC_SCRAPER_ENABLED=false to disable this legacy
        # anonymous HTML adapter without disabling indexed Facebook discovery.
        return os.getenv("FACEBOOK_PUBLIC_SCRAPER_ENABLED", "true").strip().lower() in {
            "1", "true", "yes", "on",
        }

    def health_check(self) -> dict[str, Any]:
        if not self.is_configured():
            return {
                "enabled": False,
                "status": "not_configured",
                "message": (
                    "The anonymous Facebook scraper is explicitly disabled. "
                    "Set FACEBOOK_PUBLIC_SCRAPER_ENABLED=true to re-enable it."
                ),
            }
        return self.adapter.health_check()

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        result = self.adapter.expand([], None, query, limit)
        if not isinstance(result, dict):
            raise ValueError("Facebook public scraper returned an invalid response.")
        return result


PLUGIN = FacebookPublicScraperPlugin()
