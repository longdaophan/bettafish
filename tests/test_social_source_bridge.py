"""Unit and HTTP API tests for the optional social-source plugin runtime."""

from __future__ import annotations

import pytest

from SocialSourceBridge.app import create_app
from SocialSourceBridge.base import SocialSourcePlugin
from SocialSourceBridge.registry import PluginRegistry, discover_plugins
from SocialSourceBridge.service import SocialSourceService


class FakePlugin(SocialSourcePlugin):
    plugin_id = "fake_search"
    platform = "facebook"
    description = "Test provider."
    capabilities = frozenset({"search", "extract"})
    allowed_domains = ("facebook.com",)

    def __init__(self, *, configured=True, installed=True, items=None, error=None):
        self.configured = configured
        self.installed = installed
        self.items = items or []
        self.error = error

    def is_installed(self):
        return self.installed

    def is_configured(self):
        return self.configured

    def search(self, query, limit=20):
        if self.error:
            raise self.error
        return {
            "results": self.items[:limit],
            "status": "ok" if self.items else "empty",
        }

    def extract(self, url):
        return {"status": "ok", "title": "Public post", "content": "public text"}


def test_registry_rejects_duplicate_ids_and_invalid_contracts():
    registry = PluginRegistry()
    registry.register(FakePlugin())
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(FakePlugin())
    bad_id = type("BadId", (FakePlugin,), {"plugin_id": "Bad ID"})()
    with pytest.raises(ValueError, match="plugin_id"):
        registry.register(bad_id)


def test_plugin_status_distinguishes_missing_dependency_and_configuration():
    registry = PluginRegistry()
    registry.register(FakePlugin(installed=False))
    registry.register(type("NotConfigured", (FakePlugin,), {
        "plugin_id": "not_configured",
    })(configured=False))
    statuses = {
        item["status"] for item in registry.diagnostics(include_health=False)
    }
    assert statuses == {"not_installed", "not_configured"}


def test_search_isolates_errors_and_normalizes_only_matching_public_urls():
    registry = PluginRegistry()
    registry.register(FakePlugin(error=RuntimeError("blocked upstream")))
    good = type("GoodPlugin", (FakePlugin,), {
        "plugin_id": "good_plugin",
        "search": lambda self, query, limit=20: {
            "results": [
                {
                    "title": "Acme post",
                    "url": "https://www.facebook.com/acme/posts/123",
                    "snippet": "Acme requests SAP services.",
                },
                {
                    "title": "Wrong host",
                    "url": "https://example.com/post",
                    "snippet": "must be dropped",
                },
                {
                    "title": "Duplicate",
                    "url": "https://www.facebook.com/acme/posts/123",
                    "snippet": "duplicate",
                },
            ],
            "status": "ok",
        },
    })()
    registry.register(good)

    result = SocialSourceService(registry).search(
        "facebook", "SAP services", limit=5
    )
    assert result["status"] == "partial"
    assert result["count"] == 1
    assert result["results"][0]["url"] == "https://www.facebook.com/acme/posts/123"
    assert [item["status"] for item in result["plugins"]] == ["error", "ok"]


@pytest.mark.parametrize("provider", ["facebook", "linkedin"])
def test_startup_health_probe_is_recorded_without_running_upstream_search(provider):
    plugin = FakePlugin(items=[])
    plugin.plugin_id = f"{provider}_probe_plugin"
    plugin.platform = provider
    calls = []

    def unexpected_search(query, limit=20):
        calls.append((query, limit))
        raise AssertionError("A health probe must not launch an upstream search.")

    plugin.search = unexpected_search
    registry = PluginRegistry()
    registry.register(plugin)
    service = SocialSourceService(registry)
    token = "a" * 32

    result = service.search(
        provider,
        f"bettafish-social-bridge-health-check-{token}",
        limit=10,
    )

    assert result["status"] == "ok"
    assert result["count"] == 0
    assert result["results"] == []
    assert result["plugins"] == []
    assert result["probe"] is True
    assert calls == []
    assert service.search_request_counts()[provider] == 1
    assert service.search_probe_ids()[provider] == [token]


def test_linkedin_post_search_has_priority_over_company_feed_results():
    class LinkedInResultPlugin(SocialSourcePlugin):
        platform = "linkedin"
        capabilities = frozenset({"search"})

        def __init__(self, plugin_id, priority, url):
            self.plugin_id = plugin_id
            self.search_priority = priority
            self.url = url
            self.called = False

        def is_installed(self):
            return True

        def is_configured(self):
            return True

        def search(self, query, limit=20):
            self.called = True
            return {
                "status": "ok",
                "results": [{
                    "title": self.plugin_id,
                    "url": self.url,
                    "snippet": "A public LinkedIn post relevant to the search.",
                }],
            }

        def extract(self, url):
            return {"status": "empty"}

    company_feed = LinkedInResultPlugin(
        "linkedin_company_bridge",
        80,
        "https://www.linkedin.com/posts/company_update-123",
    )
    public_post_index = LinkedInResultPlugin(
        "linkedin_search_index",
        10,
        "https://www.linkedin.com/posts/member_update-456",
    )
    registry = PluginRegistry()
    # Deliberately register company enrichment first to prove ordering is
    # determined by search_priority, not import/registration order.
    registry.register(company_feed)
    registry.register(public_post_index)

    result = SocialSourceService(registry).search(
        "linkedin", "SAP implementation partner", limit=1
    )

    assert result["count"] == 1
    assert result["results"][0]["url"].endswith("member_update-456")
    assert public_post_index.called is True
    assert company_feed.called is False


def test_unconfigured_plugin_is_skipped_without_raising():
    registry = PluginRegistry()
    registry.register(FakePlugin(configured=False))

    result = SocialSourceService(registry).search("facebook", "keyword")
    assert result["status"] == "not_configured"
    assert result["plugins"][0]["status"] == "not_configured"


def test_extract_rejects_unsupported_domains_and_credentials():
    registry = PluginRegistry()
    registry.register(FakePlugin())
    service = SocialSourceService(registry)

    with pytest.raises(ValueError, match="public facebook URL"):
        service.extract("facebook", "https://example.com/anything")
    with pytest.raises(ValueError):
        service.extract("facebook", "https://user:pass@facebook.com/post")

    result = service.extract(
        "facebook", "https://www.facebook.com/acme/posts/123"
    )
    assert result["status"] == "ok"
    assert result["content"] == "public text"


def test_flask_api_validation_and_routes():
    registry = PluginRegistry()
    registry.register(FakePlugin(items=[{
        "title": "Public post",
        "url": "https://www.facebook.com/acme/posts/123",
        "snippet": "A public Facebook post.",
    }]))
    client = create_app(SocialSourceService(registry)).test_client()

    assert client.get("/health").status_code == 200
    assert client.get("/plugins").json["plugins"][0]["status"] == "ready"
    assert client.get("/search?provider=facebook&query=SAP").json["count"] == 1
    assert client.get("/health").json["search_request_counts"] == {
        "facebook": 1,
        "linkedin": 0,
    }
    assert client.get("/health").json["search_probe_ids"] == {
        "facebook": [],
        "linkedin": [],
    }
    assert client.get("/search?provider=not-real&query=SAP").status_code == 400
    assert client.get("/search?provider=facebook&query=").status_code == 400

    extracted = client.post("/extract", json={
        "provider": "facebook",
        "url": "https://www.facebook.com/acme/posts/123",
    })
    assert extracted.status_code == 200
    assert extracted.json["status"] == "ok"


def test_loopback_guard_rejects_remote_client():
    client = create_app(SocialSourceService(PluginRegistry())).test_client()
    response = client.get(
        "/health", environ_overrides={"REMOTE_ADDR": "192.0.2.10"}
    )
    assert response.status_code == 403


def test_custom_plugin_path_missing_directory_is_diagnostic(monkeypatch, tmp_path):
    missing = tmp_path / "plugins-that-do-not-exist"
    monkeypatch.setenv("BETTAFISH_SOCIAL_PLUGIN_PATH", str(missing))
    registry = discover_plugins()
    assert any(item["source"] == str(missing) for item in registry.load_errors)


def test_plugin_factory_discovery_includes_bundled_plugins():
    registry = discover_plugins()
    ids = {plugin.plugin_id for plugin in registry.all()}
    assert {
        "facebook_search_index",
        "facebook_page_discovery",
        "facebook_public_scraper",
        "facebook_guest_reader",
        "linkedin_guest_reader",
        "linkedin_search_index",
        "linkedin_company_discovery",
        "linkedin_company_bridge",
        "linkedin_rss",
    }.issubset(ids)
    assert not registry.load_errors
