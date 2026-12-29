"""Public Facebook Page discovery through the configured general web index."""

from __future__ import annotations

from SocialSourceBridge.plugins._searxng import SearXNGIndexPlugin


class FacebookPageDiscoveryPlugin(SearXNGIndexPlugin):
    plugin_id = "facebook_page_discovery"
    platform = "facebook"
    description = "Discover publicly indexed Facebook Pages and business profiles."
    allowed_domains = ("facebook.com",)

    def queries(self, query: str) -> list[str]:
        return [
            "site:facebook.com "
            + query
            + " (company OR official OR business OR page)"
        ]


PLUGIN = FacebookPageDiscoveryPlugin()
