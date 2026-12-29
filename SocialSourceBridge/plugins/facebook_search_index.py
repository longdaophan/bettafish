"""Public Facebook post discovery through the configured general web index."""

from __future__ import annotations

from SocialSourceBridge.plugins._searxng import SearXNGIndexPlugin


class FacebookSearchIndexPlugin(SearXNGIndexPlugin):
    plugin_id = "facebook_search_index"
    platform = "facebook"
    description = "Find publicly indexed Facebook posts through SearXNG."
    allowed_domains = ("facebook.com",)

    def queries(self, query: str) -> list[str]:
        return ["site:facebook.com/posts " + query]


PLUGIN = FacebookSearchIndexPlugin()
