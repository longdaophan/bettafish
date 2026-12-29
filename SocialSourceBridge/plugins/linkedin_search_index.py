"""Publicly indexed LinkedIn posts and feed-update search."""

from __future__ import annotations

from SocialSourceBridge.plugins._searxng import SearXNGIndexPlugin


class LinkedInSearchIndexPlugin(SearXNGIndexPlugin):
    plugin_id = "linkedin_search_index"
    platform = "linkedin"
    description = "Find publicly indexed LinkedIn posts and feed updates through SearXNG."
    allowed_domains = ("linkedin.com",)

    def queries(self, query: str) -> list[str]:
        return [
            "site:linkedin.com/posts " + query,
            "site:linkedin.com/feed/update " + query,
        ]


PLUGIN = LinkedInSearchIndexPlugin()
