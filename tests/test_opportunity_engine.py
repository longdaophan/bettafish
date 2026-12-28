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
