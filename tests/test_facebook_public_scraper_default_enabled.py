from __future__ import annotations

from SocialSourceBridge.plugins.facebook_public_scraper import FacebookPublicScraperPlugin
from SocialSourceBridge.registry import PluginRegistry
from SocialSourceBridge.service import SocialSourceService


class FakeAdapter:
    enabled = True

    def __init__(self):
        self.called = False

    def health_check(self):
        return {"enabled": True, "status": "ready"}

    def expand(self, candidates, query_plan, query, limit):
        self.called = True
        return {"results": [], "status": "empty"}


def test_facebook_public_scraper_is_enabled_by_default(monkeypatch):
    monkeypatch.delenv("FACEBOOK_PUBLIC_SCRAPER_ENABLED", raising=False)
    adapter = FakeAdapter()
    plugin = FacebookPublicScraperPlugin(adapter)
    registry = PluginRegistry()
    registry.register(plugin)

    result = SocialSourceService(registry).search("facebook", "public post")

    assert plugin.is_installed() is True
    assert plugin.is_configured() is True
    assert result["plugins"][0]["status"] == "empty"
    assert adapter.called is True


def test_facebook_public_scraper_can_be_explicitly_disabled(monkeypatch):
    monkeypatch.setenv("FACEBOOK_PUBLIC_SCRAPER_ENABLED", "false")
    adapter = FakeAdapter()
    plugin = FacebookPublicScraperPlugin(adapter)
    registry = PluginRegistry()
    registry.register(plugin)

    result = SocialSourceService(registry).search("facebook", "public post")

    assert plugin.is_configured() is False
    assert result["plugins"][0]["status"] == "not_configured"
    assert adapter.called is False
