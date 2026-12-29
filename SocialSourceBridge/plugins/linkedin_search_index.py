"""Publicly indexed LinkedIn posts and feed-update search."""

from __future__ import annotations

from SocialSourceBridge.plugins._searxng import SearXNGIndexPlugin


class LinkedInSearchIndexPlugin(SearXNGIndexPlugin):
    plugin_id = "linkedin_search_index"
    platform = "linkedin"
    description = "Find publicly indexed LinkedIn posts and feed updates through SearXNG."
    allowed_domains = ("linkedin.com",)
    search_priority = 10

    def queries(self, query: str) -> list[str]:
        # Fetch both public post URL families in one SearXNG request. Separate
        # sequential requests can exceed the parent SearXNG JSON-engine timeout
        # while this bridge is itself being called by SearXNG.
        return [
            "("
            "site:linkedin.com/posts OR "
            "site:linkedin.com/feed/update OR "
            "site:linkedin.com/pulse"
            ") " + query,
        ]


PLUGIN = LinkedInSearchIndexPlugin()
