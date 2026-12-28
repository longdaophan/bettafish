"""Regression tests for Facebook access blocks and LinkedIn bridge dispatch."""

from __future__ import annotations

import sys
import types

import pytest
import requests

from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter
from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter
from OpportunityEngine.repository import OpportunityRepository
from OpportunityEngine.service import OpportunityService


@pytest.mark.parametrize(
    ("http_status", "expected_status"),
    [(403, "blocked"), (429, "rate_limited"), (401, "blocked")],
)
def test_facebook_stops_all_anonymous_requests_after_access_block(
    monkeypatch, http_status, expected_status
):
    calls = []
    fake_module = types.ModuleType("facebook_scraper")
    fake_module.unset_cookies = lambda: calls.append(("unset_cookies", None))

    response = requests.Response()
    response.status_code = http_status
    error = requests.HTTPError(f"{http_status} Client Error", response=response)

    def blocked_keyword_search(word, **kwargs):
        calls.append(("keyword", word))
        raise error

    def unexpected_get_posts(**kwargs):
        calls.append(("get_posts", kwargs))
        pytest.fail("No hashtag, post-URL, or Page request should follow an access block.")

    fake_module.get_posts_by_search = blocked_keyword_search
    fake_module.get_posts = unexpected_get_posts
    monkeypatch.setitem(sys.modules, "facebook_scraper", fake_module)
    monkeypatch.setenv("FACEBOOK_PUBLIC_PAGES", "example-page")

    result = FacebookPublicScraperAdapter().expand(
        candidates=[
            {"url": "https://www.facebook.com/example-page/posts/123"}
        ],
        query_plan={"facebook_hashtags": ["SAPconsulting", "SAPpartners"]},
        query="SAP consulting services",
        limit=10,
    )

    assert result["status"] == expected_status
    assert result["results"] == []
    assert result["targets"]["blocked_http_status"] == http_status
    assert result["targets"]["requests_stopped"] is True
    assert "stopped further Facebook requests" in result["error"]
    assert [name for name, _value in calls] == ["unset_cookies", "keyword"]


def test_facebook_stops_after_tls_certificate_verification_failure(monkeypatch):
    calls = []
    fake_module = types.ModuleType("facebook_scraper")
    fake_module.unset_cookies = lambda: calls.append("unset_cookies")

    def certificate_failure(word, **kwargs):
        calls.append(("keyword", word))
        raise requests.exceptions.SSLError(
            "certificate verify failed: self-signed certificate in certificate chain"
        )

    def unexpected_extra_request(**kwargs):
        pytest.fail("A TLS trust failure must stop hashtags, post URLs, and Page requests.")

    fake_module.get_posts_by_search = certificate_failure
    fake_module.get_posts = unexpected_extra_request
    monkeypatch.setitem(sys.modules, "facebook_scraper", fake_module)
    monkeypatch.setenv("FACEBOOK_PUBLIC_PAGES", "example-page")

    result = FacebookPublicScraperAdapter().expand(
        candidates=[{"url": "https://www.facebook.com/example-page/posts/123"}],
        query_plan={"facebook_hashtags": ["SAPimplementation", "SAPPARTNER"]},
        query="SAP consulting services",
        limit=10,
    )

    assert result["status"] == "error"
    assert result["results"] == []
    assert result["targets"]["tls_verification_failed"] is True
    assert result["targets"]["requests_stopped"] is True
    assert "TLS certificate verification failed" in result["error"]
    assert "SSL verification remains enabled" in result["error"]
    assert calls == ["unset_cookies", ("keyword", "SAP consulting services")]


def test_facebook_keeps_public_search_candidates_when_scraper_is_blocked(tmp_path):
    class SearchAdapter:
        def search(self, query, limit=20):
            return [{
                "title": "SAP implementation RFP",
                "url": "https://www.facebook.com/acme/posts/456",
                "snippet": "Our company requests proposals for SAP implementation services.",
                "source": "searxng",
            }]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    class Planner:
        def plan(self, kind, query, location):
            return {"mode": "AI", "search_queries": {}}

        def classify_results(self, kind, query, evidence):
            return {
                index: {
                    "relevant": True,
                    "buyer_intent": True,
                    "confidence": "high",
                    "reason": "The page describes an SAP implementation RFP.",
                }
                for index, _item in enumerate(evidence)
            }

    class BlockedFacebook:
        def expand(self, candidates, query_plan, query, limit):
            return {
                "results": [],
                "status": "blocked",
                "error": "Facebook returned HTTP 403.",
                "targets": {"blocked_http_status": 403, "requests_stopped": True},
            }

    service = OpportunityService(
        SearchAdapter(),
        OpportunityRepository(tmp_path / "facebook-blocked-fallback.sqlite3"),
        query_planner=Planner(),
        social_adapters={"facebook": BlockedFacebook()},
    )

    result = service.search_detailed(
        "leads", "SAP implementation services", sources=["facebook"]
    )

    assert len(result["results"]) == 1
    assert result["results"][0]["url"] == "https://www.facebook.com/acme/posts/456"
    assert result["searches"][0]["scraper_status"] == "blocked"
    assert "HTTP 403" in result["searches"][0]["scraper_error"]
    assert any("Facebook" in warning and "HTTP 403" in warning for warning in result["warnings"])


def test_linkedin_configured_company_url_sends_scrape_post(monkeypatch):
    calls = []
    monkeypatch.setenv(
        "LINKEDIN_COMPANY_URLS",
        "https://www.linkedin.com/company/acme-sap/,"
        "https://www.linkedin.com/in/not-a-company/",
    )

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [{
                    "title": "Company feed update",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:998877",
                    "snippet": "Acme SAP consulting services update.",
                    "company": "acme-sap",
                }]
            }

    def fake_post(url, json, timeout):
        calls.append((url, json, timeout))
        return Response()

    adapter = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=fake_post,
    )
    result = adapter.expand([], None, "SAP consulting services", 5)

    assert len(calls) == 1
    assert calls[0][0] == "http://127.0.0.1:8765/scrape/company-posts"
    assert calls[0][1] == {
        "company_url": "https://www.linkedin.com/company/acme-sap/",
        "limit": 5,
    }
    assert result["status"] == "ok"
    assert result["targets"]["configured_company_urls"] == 1
    assert result["targets"]["discovered_company_urls"] == 0
    assert result["targets"]["bridge_requests"] == 1


def test_linkedin_no_target_explains_health_only_and_does_not_post(monkeypatch):
    monkeypatch.delenv("LINKEDIN_COMPANY_URLS", raising=False)
    post_calls = []

    def unexpected_post(*args, **kwargs):
        post_calls.append((args, kwargs))
        pytest.fail("A scrape POST must not be sent without a company-page target.")

    adapter = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=unexpected_post,
    )
    result = adapter.expand(
        [{"url": "https://www.linkedin.com/posts/some-member-update/"}],
        None,
        "SAP consulting services",
        5,
    )

    assert result["status"] == "no_targets"
    assert result["targets"]["bridge_requests"] == 0
    assert result["error"] is None
    assert "public LinkedIn posts are searched separately" in result["message"]
    assert post_calls == []


def test_linkedin_service_reports_no_scrape_post_when_search_finds_no_company_page(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("LINKEDIN_COMPANY_URLS", raising=False)

    class SearchAdapter:
        def search(self, query, limit=20):
            return [{
                "title": "SAP consulting discussion",
                "url": "https://www.linkedin.com/posts/example-user_sap-consulting-123",
                "snippet": "A discussion mentioning SAP consulting.",
                "source": "searxng",
            }]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    def unexpected_post(*args, **kwargs):
        pytest.fail("No LinkedIn company URL was discovered; no POST is expected.")

    bridge = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=unexpected_post,
    )
    service = OpportunityService(
        SearchAdapter(),
        OpportunityRepository(tmp_path / "linkedin-no-target.sqlite3"),
        social_adapters={"linkedin": bridge},
    )

    result = service.search_detailed(
        "leads", "SAP consulting services", sources=["linkedin"]
    )

    detail = result["searches"][0]
    assert detail["scraper_status"] == "no_targets"
    assert detail["scraper_targets"]["bridge_requests"] == 0
    assert detail["scraper_error"] is None
    assert "company-feed enrichment" in detail["scraper_message"]
    # The one public LinkedIn result was still indexed, despite there being no
    # company page for the optional bridge and no buyer-intent evidence.
    assert detail["indexed_result_count"] == 1
    assert detail["matched_result_count"] == 0
    assert result["source_coverage"]["linkedin"]["indexed_result_count"] == 1


def test_linkedin_broad_company_query_is_generated_for_discovery():
    from OpportunityEngine.service import build_search_queries

    plans = build_search_queries(
        "leads",
        "SAP consulting services",
        sources=["linkedin"],
        query_plan={
            "normalized_service": "SAP consulting services",
            "related_terms": ["SAP implementation", "SAP support"],
            "search_queries": {
                "linkedin": '"looking for SAP consultant partners"'
            },
        },
    )
    assert len(plans) == 1
    queries = plans[0]["additional_queries"]
    assert any(
        query == "site:linkedin.com/company SAP consulting"
        for query in queries
    )

def test_linkedin_deep_search_discovers_company_and_calls_bridge_without_manual_urls(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("LINKEDIN_COMPANY_URLS", raising=False)

    class SearchAdapter:
        def __init__(self):
            self.queries = []

        def search(self, query, limit=20):
            self.queries.append(query)
            if "site:linkedin.com/company" in query:
                return [{
                    "title": "Acme SAP company page",
                    "url": "https://www.linkedin.com/company/acme-sap/",
                    "snippet": "SAP consulting and implementation services.",
                    "source": "searxng",
                }]
            return [{
                "title": "Need an implementation partner for SAP",
                "url": "https://www.linkedin.com/posts/acme-procurement_sap-partner-request-123",
                "snippet": "Our organization issued a request for proposal for SAP consulting and implementation services.",
                "source": "searxng",
            }]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [{
                    "title": "Acme is requesting SAP consulting proposals",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:123456",
                    "snippet": "Our procurement team issued a request for proposal for SAP implementation and support.",
                    "published_at": "2026-12-20",
                    "company": "Acme SAP",
                }]
            }

    bridge_calls = []

    def fake_post(url, json, timeout):
        bridge_calls.append({"url": url, "json": json, "timeout": timeout})
        return Response()

    search_adapter = SearchAdapter()
    bridge = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=fake_post,
    )
    service = OpportunityService(
        search_adapter,
        OpportunityRepository(tmp_path / "linkedin-deep-search.sqlite3"),
        social_adapters={"linkedin": bridge},
    )

    result = service.search_detailed(
        "leads", "SAP consulting services", sources=["linkedin"]
    )

    assert len(search_adapter.queries) == 6  # distinct post, buyer-intent, feed-update and company queries
    assert any("site:linkedin.com/posts" in query for query in search_adapter.queries)
    assert any("site:linkedin.com/feed/update" in query for query in search_adapter.queries)
    assert any("site:linkedin.com/company SAP consulting" in query for query in search_adapter.queries)
    assert len(bridge_calls) == 1
    assert bridge_calls[0]["url"] == "http://127.0.0.1:8765/scrape/company-posts"
    assert bridge_calls[0]["json"]["company_url"] == "https://www.linkedin.com/company/acme-sap/"
    assert result["searches"][0]["scraper_status"] == "ok"
    assert result["searches"][0]["scraper_targets"]["discovered_company_urls"] == 1
    assert result["searches"][0]["scraper_targets"]["configured_company_urls"] == 0
    assert result["searches"][0]["scraper_targets"]["bridge_requests"] == 1
    assert {item["url"] for item in result["results"]} == {
        "https://www.linkedin.com/posts/acme-procurement_sap-partner-request-123",
        "https://www.linkedin.com/feed/update/urn:li:activity:123456",
    }
