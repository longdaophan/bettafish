"""Adapter and guest-reader tests for bundled public social-source plugins."""

from __future__ import annotations

import pytest
import requests

from SocialSourceBridge.plugins.facebook_page_discovery import FacebookPageDiscoveryPlugin
from SocialSourceBridge.plugins.facebook_public_scraper import FacebookPublicScraperPlugin
from SocialSourceBridge.plugins.facebook_search_index import FacebookSearchIndexPlugin
from SocialSourceBridge.plugins.linkedin_company_discovery import (
    LinkedInCompanyBridgePlugin,
    LinkedInCompanyDiscoveryPlugin,
)
from SocialSourceBridge.plugins.linkedin_search_index import LinkedInSearchIndexPlugin
from SocialSourceBridge.plugins.facebook_guest_reader import FacebookGuestReaderPlugin
from SocialSourceBridge.plugins.linkedin_guest_reader import LinkedInGuestReaderPlugin
from SocialSourceBridge.registry import PluginRegistry
from SocialSourceBridge.service import SocialSourceService


class FakeIndex:
    base_url = "http://127.0.0.1:8888"

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.queries = []

    def health_check(self):
        return {"ok": True, "status": "ready", "message": "fake index ready"}

    def search(self, query, limit=20):
        self.queries.append((query, limit))
        index = len(self.queries) - 1
        return self.responses[index] if index < len(self.responses) else []


def test_facebook_search_index_targets_public_post_urls():
    index = FakeIndex([[
        {
            "title": "Acme Facebook update",
            "url": "https://facebook.com/acme/posts/123",
            "snippet": "Acme seeks SAP implementation support.",
        }
    ]])
    plugin = FacebookSearchIndexPlugin(index)
    result = plugin.search("SAP implementation support", 10)

    assert "site:facebook.com/posts" in index.queries[0][0]
    assert "SAP implementation support" in index.queries[0][0]
    assert result["status"] == "ok"
    assert result["results"][0]["url"].endswith("/123")


def test_facebook_page_discovery_search_is_separate_from_post_search():
    index = FakeIndex([[]])
    plugin = FacebookPageDiscoveryPlugin(index)
    plugin.search("SAP consulting", 5)

    assert "site:facebook.com" in index.queries[0][0]
    assert "company OR official OR business OR page" in index.queries[0][0]


def test_linkedin_index_queries_both_public_posts_and_feed_updates():
    index = FakeIndex([
        [{
            "title": "LinkedIn post",
            "url": "https://www.linkedin.com/posts/acme_sap-123",
            "snippet": "Our team requests an SAP partner.",
        }],
        [{
            "title": "LinkedIn feed update",
            "url": "https://www.linkedin.com/feed/update/urn:li:activity:99",
            "snippet": "We need SAP migration services.",
        }],
    ])
    plugin = LinkedInSearchIndexPlugin(index)
    result = plugin.search("SAP partner", 10)

    assert len(index.queries) == 2
    assert "site:linkedin.com/posts" in index.queries[0][0]
    assert "site:linkedin.com/feed/update" in index.queries[1][0]
    assert result["status"] == "ok"
    assert len(result["results"]) == 2


def test_linkedin_company_discovery_uses_public_company_pages():
    index = FakeIndex([[
        {
            "title": "Acme company",
            "url": "https://www.linkedin.com/company/acme/",
            "snippet": "SAP integration partner.",
        }
    ]])
    plugin = LinkedInCompanyDiscoveryPlugin(index)
    result = plugin.search("SAP integration", 5)

    assert "site:linkedin.com/company" in index.queries[0][0]
    assert result["status"] == "ok"
    assert result["results"][0]["url"].endswith("/acme/")


def test_linkedin_company_bridge_is_skipped_when_not_configured():
    class Bridge:
        enabled = False

        def health_check(self):
            return {"enabled": False, "status": "not configured"}

        def expand(self, *args, **kwargs):
            pytest.fail("Unconfigured bridge must not be called.")

    index = FakeIndex([[]])
    plugin = LinkedInCompanyBridgePlugin(bridge=Bridge(), index_adapter=index)
    registry = PluginRegistry()
    registry.register(plugin)
    result = SocialSourceService(registry).search("linkedin", "SAP consulting")

    assert result["status"] == "not_configured"
    assert result["plugins"][0]["status"] == "not_configured"
    assert index.queries == []


def test_linkedin_company_bridge_expands_discovered_company_page():
    class Bridge:
        enabled = True

        def __init__(self):
            self.candidates = None

        def health_check(self):
            return {"enabled": True, "status": "ready"}

        def expand(self, candidates, query_plan, query, limit):
            self.candidates = candidates
            return {
                "results": [{
                    "title": "Acme procurement update",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:123",
                    "snippet": "Acme requests SAP implementation proposals.",
                    "company": "Acme",
                }],
                "status": "ok",
            }

    bridge = Bridge()
    index = FakeIndex([[
        {
            "title": "Acme company",
            "url": "https://www.linkedin.com/company/acme/",
            "snippet": "SAP implementation.",
        }
    ]])
    plugin = LinkedInCompanyBridgePlugin(bridge=bridge, index_adapter=index)
    result = plugin.search("SAP implementation", 5)

    assert bridge.candidates[0]["url"] == "https://www.linkedin.com/company/acme/"
    assert result["status"] == "ok"
    assert result["results"][0]["url"].endswith("activity:123")


def test_facebook_public_scraper_wrapper_exposes_missing_dependency():
    class Adapter:
        enabled = False

        def health_check(self):
            return {"enabled": False, "status": "not installed"}

    plugin = FacebookPublicScraperPlugin(Adapter())
    assert plugin.is_installed() is False
    assert plugin.is_configured() is True
    assert plugin.health_check()["status"] == "not installed"


def test_facebook_public_scraper_wrapper_preserves_access_block_status():
    class Adapter:
        enabled = True

        def health_check(self):
            return {"enabled": True, "status": "ready"}

        def expand(self, candidates, query_plan, query, limit):
            return {
                "results": [],
                "status": "blocked",
                "error": "HTTP 403",
                "targets": {"blocked_http_status": 403, "requests_stopped": True},
            }

    result = FacebookPublicScraperPlugin(Adapter()).search("SAP consulting", 5)
    assert result["status"] == "blocked"
    assert result["targets"]["requests_stopped"] is True


class FakeResponse:
    def __init__(self, status_code=200, text="", headers=None, url=None):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {"Content-Type": "text/html; charset=utf-8"}
        self.url = url or "https://www.facebook.com/acme/posts/123"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


def test_guest_readers_extract_public_meta_and_text_without_redirects(monkeypatch):
    response = FakeResponse(
        text=(
            '<html><head><meta property="og:title" content="Acme update">'
            '<meta property="og:description" content="We need SAP help.">'
            '<meta property="article:published_time" content="2026-12-20">'
            '</head><body><article><p>Requesting an implementation partner.</p>'
            '</article><script>private_noise()</script></body></html>'
        )
    )
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return response

    monkeypatch.setattr(
        "SocialSourceBridge.plugins._public_reader.requests.get",
        fake_get,
    )
    result = FacebookGuestReaderPlugin().extract(
        "https://www.facebook.com/acme/posts/123"
    )

    assert result["status"] == "ok"
    assert result["title"] == "Acme update"
    assert "Requesting an implementation partner." in result["content"]
    assert "private_noise" not in result["content"]
    assert result["published_at"] == "2026-12-20"
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][1]["timeout"] == 12


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [(403, "blocked"), (401, "blocked"), (429, "rate_limited"), (302, "blocked")],
)
def test_guest_reader_reports_access_restrictions_and_does_not_follow_redirects(
    monkeypatch, status_code, expected
):
    response = FakeResponse(
        status_code=status_code,
        url="https://www.facebook.com/login",
    )

    def fake_get(url, **kwargs):
        assert kwargs["allow_redirects"] is False
        return response

    monkeypatch.setattr(
        "SocialSourceBridge.plugins._public_reader.requests.get",
        fake_get,
    )
    result = FacebookGuestReaderPlugin().extract(
        "https://www.facebook.com/acme/posts/123"
    )
    assert result["status"] == expected


def test_linkedin_guest_reader_detects_login_wall(monkeypatch):
    response = FakeResponse(
        text="<html><body><div>Join now. Log in to view this post.</div></body></html>",
        url="https://www.linkedin.com/posts/acme_update",
    )
    monkeypatch.setattr(
        "SocialSourceBridge.plugins._public_reader.requests.get",
        lambda url, **kwargs: response,
    )
    result = LinkedInGuestReaderPlugin().extract(
        "https://www.linkedin.com/posts/acme_update"
    )
    assert result["status"] == "blocked"
    assert "login wall" in result["message"]


def test_guest_reader_rejects_cross_host_redirect_result(monkeypatch):
    response = FakeResponse(
        text="<html><body><p>Public text</p></body></html>",
        url="https://attacker.example/content",
    )
    monkeypatch.setattr(
        "SocialSourceBridge.plugins._public_reader.requests.get",
        lambda url, **kwargs: response,
    )
    result = LinkedInGuestReaderPlugin().extract(
        "https://www.linkedin.com/posts/acme_update"
    )
    assert result["status"] == "blocked"
    assert "different host" in result["message"]


def test_guest_reader_returns_empty_when_html_contains_no_public_text(monkeypatch):
    response = FakeResponse(
        text="<html><body><script>hidden()</script></body></html>"
    )
    monkeypatch.setattr(
        "SocialSourceBridge.plugins._public_reader.requests.get",
        lambda url, **kwargs: response,
    )
    result = FacebookGuestReaderPlugin().extract(
        "https://www.facebook.com/acme/posts/123"
    )
    assert result["status"] == "empty"
