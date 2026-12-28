from __future__ import annotations

import json

import pytest
from flask import Flask

from OpportunityEngine.adapters.searxng import SearXNGAdapter, SearXNGError
from OpportunityEngine.flask_interface import create_opportunities_blueprint
from OpportunityEngine.models import Opportunity, canonicalize_url
from OpportunityEngine.repository import OpportunityRepository
from OpportunityEngine.service import (
    OpportunityService,
    build_search_query,
    build_search_queries,
    score_result,
)


class FakeAdapter:
    def __init__(self, results=None):
        self.results = results or []
        self.queries = []

    def search(self, query, limit=20):
        self.queries.append((query, limit))
        return self.results[:limit]

    def health_check(self):
        return {"ok": True, "provider": "fake", "message": "ready"}


def make_service(tmp_path, results=None):
    adapter = FakeAdapter(results)
    repository = OpportunityRepository(tmp_path / "opportunities.sqlite3")
    return OpportunityService(adapter, repository), adapter, repository


def test_job_query_plan_adds_job_intent_and_location():
    planned = build_search_query("jobs", "Data Engineer Python", "Vietnam Remote")
    assert "Data Engineer Python" in planned
    assert "jobs careers vacancies hiring remote" in planned
    assert '"Vietnam Remote"' in planned


def test_lead_query_plan_adds_purchase_intent():
    planned = build_search_query("leads", "Databricks consulting", "Singapore")
    assert "Databricks consulting" in planned
    assert "request for proposal" in planned
    assert '"Singapore"' in planned


def test_query_plan_rejects_unknown_kind():
    with pytest.raises(ValueError, match="kind"):
        build_search_query("other", "anything")


def test_job_scoring_explains_job_signals_and_query_matches():
    score, signals = score_result(
        "jobs", "Python Databricks", "Remote Data Engineer - Apply now",
        "Full-time role using Python and Databricks", "https://jobs.example.com/role",
    )
    assert score >= 70
    assert "apply now" in signals
    assert "full-time" in signals
    assert "query match: python" in signals


def test_lead_scoring_penalizes_job_seeker_language():
    qualified_score, qualified_signals = score_result(
        "leads", "Databricks migration services", "Need an implementation partner",
        "Request for proposal for a Databricks migration", "https://company.example.com/rfp",
    )
    seeker_score, seeker_signals = score_result(
        "leads", "Databricks migration services", "Looking for a job",
        "Seeking employment; please review my resume", "https://profile.example.com/about",
    )
    assert qualified_score > seeker_score
    assert any("request for proposal" in signal for signal in qualified_signals)
    assert any(signal.startswith("negative:") for signal in seeker_signals)


def test_unsafe_and_malformed_urls_are_rejected():
    assert canonicalize_url("javascript:alert(1)") is None
    assert canonicalize_url("file:///etc/passwd") is None
    assert canonicalize_url("https://user:pass@example.com/path") is None
    assert canonicalize_url("https://example.com:99999/path") is None
    assert canonicalize_url("https://Example.com/path#fragment") == "https://example.com/path"


def test_search_deduplicates_and_persists_results(tmp_path):
    service, adapter, repository = make_service(
        tmp_path,
        [
            {"title": "Remote Data Engineer", "url": "https://example.com/job#top", "snippet": "Python full-time remote", "source": "test"},
            {"title": "Duplicate listing", "url": "https://example.com/job#another", "snippet": "Python role", "source": "test"},
            {"title": "Unsafe result", "url": "javascript:alert(1)", "snippet": "ignored"},
        ],
    )
    first = service.search("jobs", "Python Data Engineer", "Vietnam", 10)
    assert len(first) == 1
    assert first[0]["url"] == "https://example.com/job"
    assert first[0]["location"] == "Vietnam"
    assert adapter.queries[0][1] == 10
    saved = repository.list_recent(kind="jobs", limit=10)
    assert len(saved) == 1
    assert saved[0]["title"] == "Remote Data Engineer"


def test_repeated_search_updates_one_saved_record(tmp_path):
    service, adapter, repository = make_service(
        tmp_path,
        [{"title": "Data Engineer", "url": "https://example.com/job", "snippet": "Python job", "source": "first"}],
    )
    service.search("jobs", "Python")
    adapter.results = [{"title": "Updated Data Engineer", "url": "https://example.com/job", "snippet": "Python and SQL job", "source": "second"}]
    service.search("jobs", "Python SQL")
    saved = repository.list_recent(kind="jobs", limit=10)
    assert len(saved) == 1
    assert saved[0]["title"] == "Updated Data Engineer"
    assert saved[0]["source"] == "second"


def test_result_limit_and_validation(tmp_path):
    service, adapter, _ = make_service(tmp_path)
    assert service.search("jobs", "Python", limit=500) == []
    assert adapter.queries[-1][1] == 50
    with pytest.raises(ValueError, match="300 characters"):
        service.search("jobs", "x" * 301)
    with pytest.raises(ValueError, match="kind"):
        service.search("not-a-kind", "Python")
    with pytest.raises(ValueError, match="Enter"):
        service.search("jobs", "   ")


def test_repository_filters_kind_and_bounds_limit(tmp_path):
    repository = OpportunityRepository(tmp_path / "db.sqlite3")
    repository.save_many([
        Opportunity(kind="jobs", title="Job", url="https://example.com/j", score=80),
        Opportunity(kind="leads", title="Lead", url="https://example.com/l", score=70),
    ])
    assert len(repository.list_recent(kind="jobs", limit=1000)) == 1
    assert repository.list_recent(kind="jobs")[0]["kind"] == "jobs"


def test_searxng_adapter_sends_json_params_and_normalizes_results():
    class Response:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {"results": [
                {"title": "Example job", "url": "https://Example.com/job#top", "content": "Python role", "engine": "test-engine", "publishedDate": "2026-12-01"},
                {"title": "Unsafe", "url": "javascript:alert(1)", "content": "blocked"},
            ]}

    class Session:
        def __init__(self): self.call = None
        def get(self, url, params, timeout):
            self.call = (url, params, timeout)
            return Response()

    session = Session()
    adapter = SearXNGAdapter("http://localhost:8888/", timeout=9, session=session)
    results = adapter.search("data jobs", limit=5)
    assert session.call[0] == "http://localhost:8888/search"
    assert session.call[1]["format"] == "json"
    assert session.call[1]["q"] == "data jobs"
    assert session.call[2] == 9
    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/job"
    assert results[0]["published_at"] == "2026-12-01"


def test_searxng_adapter_explains_disabled_json_format():
    class Response:
        status_code = 403
    class Session:
        def get(self, *args, **kwargs): return Response()
    with pytest.raises(SearXNGError, match="Enable json"):
        SearXNGAdapter(session=Session()).search("jobs")


def test_api_validation_search_and_history(tmp_path):
    service, adapter, repository = make_service(
        tmp_path,
        [{"title": "Remote Data Engineer", "url": "https://example.com/job", "snippet": "Python job", "source": "test"}],
    )
    app = Flask(__name__)
    app.register_blueprint(create_opportunities_blueprint(service), url_prefix="/api/opportunities")
    client = app.test_client()

    invalid = client.post("/api/opportunities/search", json={"kind": "unknown", "query": "Python"})
    assert invalid.status_code == 400
    assert invalid.get_json()["success"] is False

    response = client.post("/api/opportunities/search", json={"kind": "jobs", "query": "Python", "location": "Remote"})
    assert response.status_code == 200
    assert response.get_json()["count"] == 1

    history = client.get("/api/opportunities/?kind=jobs&limit=5")
    assert history.status_code == 200
    assert history.get_json()["results"][0]["title"] == "Remote Data Engineer"

    health = client.get("/api/opportunities/health")
    assert health.status_code == 200
    assert health.get_json()["provider"] == "fake"


def test_api_maps_provider_errors_to_502(tmp_path):
    class BrokenAdapter(FakeAdapter):
        def search(self, query, limit=20):
            raise SearXNGError("SearXNG unavailable")
    service = OpportunityService(BrokenAdapter(), OpportunityRepository(tmp_path / "db.sqlite3"))
    app = Flask(__name__)
    app.register_blueprint(create_opportunities_blueprint(service), url_prefix="/api/opportunities")
    response = app.test_client().post("/api/opportunities/search", json={"kind": "jobs", "query": "Python"})
    assert response.status_code == 502
    assert "SearXNG unavailable" in response.get_json()["error"]



def test_customer_query_plan_targets_facebook_and_linkedin_public_posts():
    plans = build_search_queries(
        "leads",
        "Databricks migration",
        "Vietnam",
        sources=["facebook", "linkedin"],
    )
    by_source = {plan["source"]: plan for plan in plans}
    assert set(by_source) == {"facebook", "linkedin"}
    assert "site:facebook.com" in by_source["facebook"]["query"]
    assert "site:linkedin.com/posts" in by_source["linkedin"]["query"]
    assert "Databricks migration" in by_source["facebook"]["query"]
    assert '"Vietnam"' in by_source["linkedin"]["query"]


def test_customer_search_uses_only_results_from_the_selected_social_platforms(tmp_path):
    service, adapter, repository = make_service(
        tmp_path,
        [
            {
                "title": "Can anyone recommend a Databricks migration partner?",
                "url": "https://www.facebook.com/groups/data/posts/123",
                "snippet": "We need help with a Databricks migration.",
                "source": "google",
                "author": "Public Facebook group",
            },
            {
                "title": "Request for proposal: Databricks migration",
                "url": "https://www.linkedin.com/posts/example_databricks-migration-123",
                "snippet": "Our company is seeking an implementation partner for Databricks.",
                "source": "google",
                "author": "Company page",
            },
            {
                "title": "Looking for a Databricks migration partner",
                "url": "https://unrelated.example.com/discussion",
                "snippet": "Can anyone recommend a provider?",
                "source": "google",
            },
        ],
    )

    result = service.search_detailed(
        "leads",
        "Databricks migration",
        location="Vietnam",
        limit=20,
        sources=["facebook", "linkedin"],
    )

    assert len(adapter.queries) == 2
    query_by_source = {query for query, _ in adapter.queries}
    assert any("site:facebook.com" in query for query in query_by_source)
    assert any("site:linkedin.com/posts" in query for query in query_by_source)
    assert {item["platform"] for item in result["results"]} == {"Facebook", "LinkedIn"}
    assert {item["discovery_source"] for item in result["results"]} == {"facebook", "linkedin"}
    assert {item["url"] for item in result["results"]} == {
        "https://www.facebook.com/groups/data/posts/123",
        "https://www.linkedin.com/posts/example_databricks-migration-123",
    }
    assert result["source_coverage"]["facebook"]["result_count"] == 1
    assert result["source_coverage"]["linkedin"]["result_count"] == 1
    assert len(repository.list_recent(kind="leads", limit=10)) == 2


def test_customer_search_excludes_job_seeker_posts_even_when_social_source_matches(tmp_path):
    service, _, _ = make_service(
        tmp_path,
        [
            {
                "title": "Looking for a job in Databricks",
                "url": "https://www.linkedin.com/posts/person_open-to-work-123",
                "snippet": "Seeking employment. Please review my CV.",
                "source": "google",
            },
            {
                "title": "Potential vendor request on a member profile",
                "url": "https://www.linkedin.com/in/private-person",
                "snippet": "Our company is requesting a proposal for a Databricks migration.",
                "source": "google",
            },
        ],
    )
    result = service.search_detailed(
        "leads",
        "Databricks",
        sources=["linkedin"],
    )
    assert result["results"] == []
    assert result["source_coverage"]["linkedin"]["result_count"] == 0


def test_customer_intent_regexes_match_buyer_phrases():
    score, signals = score_result(
        "leads",
        "AI automation",
        "Can anyone recommend an AI automation company?",
        "We need help with AI automation for our business.",
        "https://www.linkedin.com/posts/company_ai-automation-123",
    )
    assert score > 0
    assert any(signal == "buyer intent: requesting recommendations" for signal in signals)
    assert any(signal == "buyer intent: asking who can help" for signal in signals)
    assert any(signal == "query match: automation" for signal in signals)



def test_ai_query_planner_creates_valid_source_specific_queries():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    class FakeLLM:
        def invoke(self, system_prompt, user_prompt, **kwargs):
            return json.dumps({
                "normalized_service": "Databricks migration consulting",
                "related_terms": ["lakehouse migration", "data platform modernization"],
                "buyer_intent_phrases": ["seeking an implementation partner"],
                "facebook_hashtags": ["#Databricks", "data engineering"],
                "search_queries": {
                    "web": "Databricks migration consulting RFP Vietnam",
                    "facebook": "Databricks migration buyer request Vietnam",
                    "linkedin": "site:linkedin.com/company Databricks implementation partner",
                },
            })

    planner = OpportunityQueryPlanner(FakeLLM())
    plan = planner.plan("leads", "Databricks migration", "Vietnam")
    assert plan["mode"] == "AI"
    assert plan["normalized_service"] == "Databricks migration consulting"
    assert plan["facebook_hashtags"] == ["Databricks", "dataengineering"]
    assert "site:facebook.com" in plan["search_queries"]["facebook"]
    assert "site:linkedin.com" in plan["search_queries"]["linkedin"]
    assert '"Vietnam"' in plan["search_queries"]["linkedin"]


def test_ai_query_planner_classifies_evidence_with_original_indexes():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    class FakeLLM:
        def invoke(self, system_prompt, user_prompt, **kwargs):
            return json.dumps({
                "items": [
                    {
                        "index": 0,
                        "relevant": True,
                        "buyer_intent": True,
                        "confidence": "high",
                        "reason": "The organization explicitly requests a vendor proposal.",
                    },
                    {
                        "index": 1,
                        "relevant": False,
                        "buyer_intent": False,
                        "confidence": "high",
                        "reason": "This is a job seeker.",
                    },
                ]
            })

    planner = OpportunityQueryPlanner(FakeLLM())
    reviewed = planner.classify_results("leads", "Databricks migration", [
        {"title": "Request for proposal", "snippet": "Seeking a provider", "url": "https://example.com/rfp"},
        {"title": "Open to work", "snippet": "Looking for a job", "url": "https://linkedin.com/in/user"},
    ])
    assert reviewed[0]["relevant"] is True
    assert reviewed[0]["buyer_intent"] is True
    assert reviewed[0]["confidence"] == "high"
    assert reviewed[1]["buyer_intent"] is False


def test_build_search_queries_prefers_ai_source_plan_and_keeps_domain_guard():
    ai_plan = {
        "search_queries": {
            "facebook": "Databricks migration proposal Vietnam",
            "linkedin": "site:linkedin.com/company Databricks buyer organization",
        }
    }
    plans = build_search_queries(
        "leads", "Databricks", "Vietnam",
        sources=["facebook", "linkedin"],
        query_plan=ai_plan,
    )
    by_source = {item["source"]: item["query"] for item in plans}
    assert by_source["facebook"].startswith("site:facebook.com")
    assert "Databricks migration proposal" in by_source["facebook"]
    assert "Vietnam" in by_source["facebook"]
    assert "site:linkedin.com/company" in by_source["linkedin"]
    assert "site:linkedin.com/posts" in by_source["linkedin"]
    assert "( OR )" not in by_source["linkedin"]


def test_facebook_public_scraper_adapter_uses_public_iterators_only(monkeypatch):
    import sys
    import types

    calls = []
    fake_module = types.ModuleType("facebook_scraper")
    fake_module.unset_cookies = lambda: calls.append(("unset_cookies", {}))

    def fake_get_posts(**kwargs):
        calls.append(("get_posts", kwargs))
        return iter([{
            "post_url": "https://www.facebook.com/example-page/posts/123",
            "text": "Our company needs a Databricks migration partner. Can anyone recommend one?",
            "timestamp": 1790000000,
        }])

    fake_module.get_posts = fake_get_posts
    monkeypatch.setitem(sys.modules, "facebook_scraper", fake_module)
    monkeypatch.setenv("FACEBOOK_PUBLIC_PAGES", "example-page")

    from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter

    result = FacebookPublicScraperAdapter().expand(
        [
            {"url": "https://www.facebook.com/example-page/posts/123"},
            {"url": "https://www.facebook.com/example-page/"},
            {"url": "https://www.facebook.com/groups/private-group/posts/999"},
        ],
        {"facebook_hashtags": ["Databricks"]},
        "Databricks migration",
        5,
    )
    assert result["status"] == "ok"
    assert len(result["results"]) == 1
    assert result["results"][0]["source"] == "facebook-scraper"
    assert result["targets"]["hashtags"] == ["Databricks"]
    assert any(name == "unset_cookies" for name, _ in calls)
    post_calls = [kwargs for name, kwargs in calls if name == "get_posts"]
    assert any("hashtag" in kwargs for kwargs in post_calls)
    assert any("post_urls" in kwargs for kwargs in post_calls)
    assert any(kwargs.get("account") == "example-page" for kwargs in post_calls)
    assert all("groups/private-group" not in str(kwargs) for kwargs in post_calls)
    assert all("credentials" not in kwargs and "cookies" not in kwargs for kwargs in post_calls)


def test_linkedin_bridge_adapter_only_targets_company_urls():
    from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter

    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [{
                    "title": "Company update",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:123",
                    "snippet": "Our organization is evaluating data modernization partners.",
                    "published_at": "2026-12-01",
                }]
            }

    def fake_post(url, json, timeout):
        calls.append((url, json, timeout))
        return Response()

    adapter = LinkedInBridgeAdapter("http://127.0.0.1:8765", http_post=fake_post)
    result = adapter.expand(
        [
            {"url": "https://www.linkedin.com/company/example-company/"},
            {"url": "https://www.linkedin.com/in/some-member/"},
        ],
        None,
        "data modernization",
        5,
    )
    assert len(calls) == 1
    assert calls[0][1]["company_url"] == "https://www.linkedin.com/company/example-company/"
    assert result["status"] == "ok"
    assert result["results"][0]["source"] == "linkedin-scraper-company-feed"


def test_linkedin_bridge_adapter_is_disabled_without_endpoint():
    from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter

    result = LinkedInBridgeAdapter(base_url="").expand([], None, "data engineering", 5)
    assert result["status"] == "disabled"
    assert result["results"] == []


def test_service_integrates_ai_review_and_facebook_scraper_results(tmp_path):
    class FakePlanner:
        def plan(self, kind, query, location):
            return {
                "mode": "AI",
                "normalized_service": "Databricks migration consulting",
                "related_terms": ["lakehouse migration"],
                "buyer_intent_phrases": ["request for proposal"],
                "facebook_hashtags": ["Databricks"],
                "search_queries": {
                    "facebook": "site:facebook.com Databricks migration proposal Vietnam"
                },
            }

        def classify_results(self, kind, query, results):
            return {
                index: {
                    "relevant": True,
                    "buyer_intent": True,
                    "confidence": "high",
                    "reason": "The text explicitly requests a service provider.",
                }
                for index, _ in enumerate(results)
            }

    class FakeScraper:
        enabled = True

        def expand(self, candidates, query_plan, query, limit):
            return {
                "status": "ok",
                "error": None,
                "results": [{
                    "title": "Need a Databricks implementation partner",
                    "url": "https://www.facebook.com/example/posts/456",
                    "snippet": "Our company is looking for a vendor for a Databricks migration.",
                    "source": "facebook-scraper",
                }],
            }

    service, adapter, _ = make_service(tmp_path, [{
        "title": "Request for proposal: Databricks migration",
        "url": "https://www.facebook.com/example/posts/123",
        "snippet": "Our company is seeking an implementation partner for a Databricks migration.",
        "source": "searxng",
    }])
    service.query_planner = FakePlanner()
    service.social_adapters = {"facebook": FakeScraper()}

    result = service.search_detailed(
        "leads", "Databricks migration", location="Vietnam", sources=["facebook"]
    )
    assert len(adapter.queries) == 1
    assert "site:facebook.com" in adapter.queries[0][0]
    assert result["query_plan"]["mode"] == "AI"
    assert result["query_plan"]["normalized_service"] == "Databricks migration consulting"
    assert {item["url"] for item in result["results"]} == {
        "https://www.facebook.com/example/posts/123",
        "https://www.facebook.com/example/posts/456",
    }
    assert result["searches"][0]["scraper_status"] == "ok"
    assert result["searches"][0]["scraper_result_count"] == 1
