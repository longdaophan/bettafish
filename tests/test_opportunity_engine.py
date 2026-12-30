from __future__ import annotations

import json
import threading
import time
from pathlib import Path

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


ROOT = Path(__file__).resolve().parents[1]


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


def wait_for_search_task(client, task_id, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/opportunities/search/{task_id}")
        assert response.status_code == 200
        payload = response.get_json()
        if payload["status"] in {"completed", "failed", "not_found"}:
            return payload
        time.sleep(0.01)
    raise AssertionError(f"Search task {task_id} did not finish within {timeout} seconds.")


def test_job_query_plan_adds_job_intent_and_location():
    planned = build_search_query("jobs", "Data Engineer Python", "Vietnam Remote")
    assert "Data Engineer Python" in planned
    assert "jobs careers vacancies hiring remote" in planned
    assert '"Vietnam Remote"' in planned



def test_job_search_strips_user_supplied_searxng_engine_bangs_before_dispatch(tmp_path):
    service, adapter, _ = make_service(
        tmp_path,
        [{"title": "Python Data Engineer", "url": "https://example.com/job", "snippet": "Python full-time role"}],
    )

    service.search("jobs", "!ddg Python Data Engineer !!google", "Vietnam")

    dispatched_query = adapter.queries[0][0]
    assert "!ddg" not in dispatched_query
    assert "!!google" not in dispatched_query
    assert "Python Data Engineer" in dispatched_query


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
    results = adapter.search("!ddg data jobs !!wikipedia", limit=5)
    assert session.call[0] == "http://localhost:8888/search"
    assert session.call[1]["format"] == "json"
    assert session.call[1]["q"] == "data jobs"
    assert session.call[1]["safesearch"] == 0
    assert session.call[2] == 9
    assert len(results) == 1
    assert results[0]["url"] == "https://example.com/job"
    assert results[0]["published_at"] == "2026-12-01"
    assert results.diagnostics["result_count"] == 1
    assert results.diagnostics["unresponsive_engines"] == []





def test_searxng_adapter_reads_launcher_engine_list_on_every_request(tmp_path):
    import json

    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"results": []}

    class Session:
        def __init__(self):
            self.queries = []

        def get(self, url, params, timeout):
            self.queries.append(params["q"])
            return Response()

    config_path = tmp_path / "searxng-engine-config.json"
    config_path.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [
            {"name": "bing", "shortcut": "bi"},
            {"name": "yahoo", "shortcut": "yh"},
        ],
    }), encoding="utf-8")
    session = Session()
    adapter = SearXNGAdapter(session=session, engine_config_path=config_path)

    adapter.search("!ddg first query")
    config_path.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [{"name": "brave", "shortcut": "br"}],
    }), encoding="utf-8")
    adapter.search("!google second query")

    assert session.queries == [
        "!bi !yh first query",
        "!br second query",
    ]


def test_searxng_adapter_rejects_a_query_that_contains_only_bang_directives():
    class Session:
        def get(self, *args, **kwargs):
            raise AssertionError("SearXNG must not receive an empty query.")

    with pytest.raises(ValueError, match="after removing SearXNG bang directives"):
        SearXNGAdapter(session=Session()).search("!ddg !!wikipedia")


def test_searxng_adapter_allows_a_configured_engine_shortcut_list(monkeypatch):
    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"results": []}

    class Session:
        def __init__(self):
            self.params = None

        def get(self, url, params, timeout):
            self.params = params
            return Response()

    session = Session()
    adapter = SearXNGAdapter(
        session=session,
        engine_shortcuts=("bi", "yh"),
    )
    adapter.search("!ddg local search")
    assert session.params["q"] == "!bi !yh local search"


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
    assert response.status_code == 202
    accepted = response.get_json()
    assert accepted["success"] is True
    assert accepted["status"] == "queued"

    completed = wait_for_search_task(client, accepted["task_id"])
    assert completed["status"] == "completed"
    assert completed["count"] == 1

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
    client = app.test_client()
    response = client.post("/api/opportunities/search", json={"kind": "jobs", "query": "Python"})
    assert response.status_code == 202
    task = wait_for_search_task(client, response.get_json()["task_id"])
    assert task["status"] == "failed"
    assert "SearXNG unavailable" in task["error"]



def test_api_returns_json_when_health_check_raises(tmp_path):
    class BrokenHealthAdapter(FakeAdapter):
        def health_check(self):
            raise RuntimeError("simulated health failure")

    service = OpportunityService(
        BrokenHealthAdapter(),
        OpportunityRepository(tmp_path / "health-failure.sqlite3"),
    )
    app = Flask(__name__)
    app.register_blueprint(create_opportunities_blueprint(service), url_prefix="/api/opportunities")

    response = app.test_client().get("/api/opportunities/health")

    assert response.status_code == 500
    assert response.is_json
    assert response.get_json()["success"] is False
    assert "Opportunity health check failed" in response.get_json()["error"]


def test_api_returns_json_when_history_repository_raises(tmp_path):
    class BrokenRepository:
        def list_recent(self, kind=None, limit=20):
            raise RuntimeError("simulated database failure")

    service = OpportunityService(FakeAdapter(), BrokenRepository())
    app = Flask(__name__)
    app.register_blueprint(create_opportunities_blueprint(service), url_prefix="/api/opportunities")

    response = app.test_client().get("/api/opportunities/?kind=jobs&limit=5")

    assert response.status_code == 500
    assert response.is_json
    assert response.get_json()["success"] is False
    assert "Could not load saved opportunities" in response.get_json()["error"]


def test_opportunities_ui_reports_endpoint_for_empty_or_invalid_json():
    template = (ROOT / "templates" / "opportunities.html").read_text(encoding="utf-8")
    assert "async function readApiJson(response, endpoint)" in template
    assert "returned an empty response (HTTP " in template
    assert "GET /api/opportunities/health" in template
    assert "POST /api/opportunities/search" in template
    assert "async function waitForSearch(taskId)" in template
    assert "GET ' + endpoint" in template
    assert "response.json()" not in template

    dashboard = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
    assert "async function readApiJson(response)" in dashboard
    assert "returned an empty response (HTTP " in dashboard
    assert "response.json()" not in dashboard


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
    assert len(by_source["linkedin"]["additional_queries"]) >= 3
    assert any(
        "site:linkedin.com/company" in query
        for query in by_source["linkedin"]["additional_queries"]
    )
    assert any(
        '"looking for"' in query
        for query in by_source["linkedin"]["additional_queries"]
    )
    assert "Databricks migration" in by_source["facebook"]["query"]
    assert '"Vietnam"' in by_source["linkedin"]["query"]
    assert all('"Vietnam"' in query for query in by_source["linkedin"]["additional_queries"])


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

    assert len(adapter.queries) == 9  # one Facebook query plus eight LinkedIn discovery queries
    query_by_source = {query for query, _ in adapter.queries}
    assert any("site:facebook.com" in query for query in query_by_source)
    assert any("site:linkedin.com/posts" in query for query in query_by_source)
    assert any("site:linkedin.com/company" in query for query in query_by_source)
    assert any('"looking for"' in query for query in query_by_source)
    assert any('"request for proposal"' in query for query in query_by_source)
    assert any('"need a partner"' in query for query in query_by_source)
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
                    "web": "!ddg Databricks migration consulting RFP Vietnam !!google",
                    "facebook": "Databricks migration buyer request Vietnam",
                    "linkedin": "site:linkedin.com/company Databricks implementation partner",
                },
            })

    planner = OpportunityQueryPlanner(FakeLLM())
    plan = planner.plan("leads", "Databricks migration", "Vietnam")
    assert plan["mode"] == "AI"
    assert plan["normalized_service"] == "Databricks migration consulting"
    assert "!ddg" not in plan["search_queries"]["web"]
    assert "!!google" not in plan["search_queries"]["web"]
    assert plan["facebook_hashtags"] == ["Databricks", "dataengineering"]
    assert "site:facebook.com" in plan["search_queries"]["facebook"]
    assert "site:linkedin.com" in plan["search_queries"]["linkedin"]
    assert '"Vietnam"' in plan["search_queries"]["linkedin"]


def test_ai_query_planner_uses_bounded_single_attempt_client():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    class FakeLLM:
        def __init__(self):
            self.calls = []

        def invoke(self, *args, **kwargs):
            raise AssertionError("Opportunity planner must not use the retrying invoke method.")

        def invoke_once(self, system_prompt, user_prompt, **kwargs):
            self.calls.append((system_prompt, user_prompt, kwargs))
            return json.dumps({
                "normalized_service": "Python engineering",
                "search_queries": {"web": "Python engineering jobs"},
            })

    llm = FakeLLM()
    planner = OpportunityQueryPlanner(llm, request_timeout=7)
    plan = planner.plan("jobs", "Python engineer")

    assert plan["mode"] == "AI"
    assert len(llm.calls) == 1
    assert llm.calls[0][2]["timeout"] == 7


def test_ai_query_planner_classifies_with_bounded_single_attempt_client():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    class FakeLLM:
        def __init__(self):
            self.kwargs = None

        def invoke_once(self, system_prompt, user_prompt, **kwargs):
            self.kwargs = kwargs
            return json.dumps({"items": [{
                "index": 0, "relevant": True, "buyer_intent": False,
                "confidence": "high", "reason": "Matched evidence.",
            }]})

        def invoke(self, *args, **kwargs):
            raise AssertionError("Opportunity classifier must not use long retries.")

    llm = FakeLLM()
    planner = OpportunityQueryPlanner(llm, request_timeout=9)
    result = planner.classify_results("jobs", "Python", [{
        "title": "Python job", "snippet": "Seeking a Python engineer",
        "url": "https://example.com/job",
    }])

    assert result[0]["relevant"] is True
    assert llm.kwargs["timeout"] == 9


def test_service_skips_second_llm_call_after_planner_timeout(tmp_path):
    service, adapter, _ = make_service(
        tmp_path,
        [{
            "title": "Python Data Engineer",
            "url": "https://example.com/python-job",
            "snippet": "Full-time Python engineer vacancy",
            "source": "test",
        }],
    )

    class TimedOutPlanner:
        def plan(self, kind, query, location):
            raise TimeoutError("planning timed out")

        def classify_results(self, kind, query, results):
            raise AssertionError("Classification should be skipped after planning times out.")

    service.query_planner = TimedOutPlanner()
    result = service.search_detailed("jobs", "Python Data Engineer")

    assert result["query_plan"]["mode"] == "rules"
    assert "TimeoutError: planning timed out" in result["query_plan"]["error"]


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
    by_source = {item["source"]: item for item in plans}
    assert by_source["facebook"]["query"].startswith("site:facebook.com")
    assert "Databricks migration proposal" in by_source["facebook"]["query"]
    assert "Vietnam" in by_source["facebook"]["query"]
    assert by_source["linkedin"]["query"].startswith("site:linkedin.com/posts")
    assert by_source["linkedin"]["additional_queries"]
    assert any(
        "site:linkedin.com/company" in value
        for value in by_source["linkedin"]["additional_queries"]
    )
    assert any(
        "site:linkedin.com/posts" in value
        for value in by_source["linkedin"]["additional_queries"]
    )
    assert "( OR )" not in by_source["linkedin"]["query"]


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

    def fake_get_posts_by_search(word, **kwargs):
        calls.append(("get_posts_by_search", {"word": word, **kwargs}))
        return iter([{
            "post_url": "https://www.facebook.com/example-page/posts/123",
            "text": "Our company needs a Databricks migration partner. Can anyone recommend one?",
            "timestamp": 1790000000,
        }])

    fake_module.get_posts_by_search = fake_get_posts_by_search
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
    assert result["targets"]["keyword_queries"] == ["Databricks migration"]
    assert any(name == "unset_cookies" for name, _ in calls)
    post_calls = [kwargs for name, kwargs in calls if name == "get_posts"]
    keyword_calls = [kwargs for name, kwargs in calls if name == "get_posts_by_search"]
    assert keyword_calls and keyword_calls[0]["word"] == "Databricks migration"
    assert keyword_calls[0]["page_limit"] == 3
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
    assert result["targets"]["company_urls"] == [
        "https://www.linkedin.com/company/example-company/"
    ]
    assert result["targets"]["discovered_company_urls"] == 1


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



def test_facebook_keyword_search_works_without_optional_pages_or_hashtags(monkeypatch):
    import sys
    import types

    calls = []
    fake_module = types.ModuleType("facebook_scraper")
    fake_module.unset_cookies = lambda: calls.append(("unset_cookies", {}))

    def fake_keyword_search(word, **kwargs):
        calls.append(("keyword", {"word": word, **kwargs}))
        return iter([{
            "post_url": "https://www.facebook.com/acme/posts/987",
            "text": "Our company needs a data migration partner. Can anyone recommend one?",
            "time": None,
        }])

    fake_module.get_posts_by_search = fake_keyword_search
    fake_module.get_posts = lambda **kwargs: iter([])
    monkeypatch.setitem(sys.modules, "facebook_scraper", fake_module)
    monkeypatch.delenv("FACEBOOK_PUBLIC_PAGES", raising=False)

    from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter

    result = FacebookPublicScraperAdapter().expand(
        candidates=[],
        query_plan={},
        query="Databricks migration consulting",
        limit=10,
    )

    assert result["status"] == "ok"
    assert len(result["results"]) == 1
    assert result["results"][0]["url"] == "https://www.facebook.com/acme/posts/987"
    keyword_calls = [payload for name, payload in calls if name == "keyword"]
    assert keyword_calls
    assert keyword_calls[0]["word"] == "Databricks migration consulting"
    assert keyword_calls[0]["page_limit"] == 3
    assert keyword_calls[0]["options"] == {"allow_extra_requests": False}
    assert result["targets"]["public_pages"] == 0
    assert result["targets"]["hashtags"] == []


def test_facebook_keyword_queries_use_ai_normalization_and_related_terms():
    from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter

    queries = FacebookPublicScraperAdapter._keyword_queries(
        {
            "normalized_service": "Databricks migration consulting",
            "related_terms": ["lakehouse migration", "data platform modernization", "extra term"],
        },
        "Need a company for Databricks",
    )

    assert queries == [
        "Databricks migration consulting",
        "Need a company for Databricks",
        "Databricks migration consulting lakehouse migration data platform modernization",
    ]
    assert len(queries) <= 3


def test_linkedin_company_discovery_query_reaches_bridge_and_targets_are_reported(tmp_path):
    class Planner:
        def plan(self, kind, query, location):
            return {
                "mode": "AI",
                "normalized_service": "Databricks migration consulting",
                "related_terms": ["lakehouse modernization"],
                "facebook_hashtags": [],
                "search_queries": {
                    "linkedin": "site:linkedin.com/posts Databricks migration provider Vietnam"
                },
            }

        def classify_results(self, kind, query, evidence):
            self.classified_urls = [item["url"] for item in evidence]
            return {
                index: {
                    "relevant": True,
                    "buyer_intent": True,
                    "confidence": "high",
                    "reason": "The post requests an implementation provider.",
                }
                for index, _item in enumerate(evidence)
            }

    class SearchAdapter:
        def __init__(self):
            self.queries = []

        def search(self, search_query, limit=20):
            self.queries.append(search_query)
            if "site:linkedin.com/company" in search_query and "site:linkedin.com/posts" not in search_query:
                return [{
                    "title": "Acme company page",
                    "url": "https://www.linkedin.com/company/acme-data/",
                    "snippet": "Data platform company",
                    "source": "searxng",
                }]
            return [{
                "title": "Requesting a Databricks migration partner",
                "url": "https://www.linkedin.com/posts/acme-data_databricks-request-123",
                "snippet": "Our organization is seeking an implementation partner for Databricks migration.",
                "source": "searxng",
            }]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    class LinkedInAdapter:
        def __init__(self):
            self.candidates = []

        def expand(self, candidates, query_plan, query, limit):
            self.candidates = candidates
            return {
                "status": "ok",
                "error": None,
                "targets": {
                    "company_urls": ["https://www.linkedin.com/company/acme-data/"],
                    "discovered_company_urls": 1,
                    "configured_company_urls": 0,
                },
                "results": [{
                    "title": "Acme needs a Databricks migration partner",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:987654",
                    "snippet": "We are requesting proposals from Databricks migration providers.",
                    "source": "linkedin-scraper-company-feed",
                }],
            }

    search_adapter = SearchAdapter()
    linkedin_adapter = LinkedInAdapter()
    planner = Planner()
    service = OpportunityService(
        search_adapter,
        OpportunityRepository(tmp_path / "linkedin-company-discovery.sqlite3"),
        query_planner=planner,
        social_adapters={"linkedin": linkedin_adapter},
    )

    result = service.search_detailed(
        "leads", "Databricks migration consulting", "Vietnam", 20, ["linkedin"]
    )

    assert len(search_adapter.queries) == 10
    assert any("site:linkedin.com/posts" in value for value in search_adapter.queries)
    assert any("site:linkedin.com/feed/update" in value for value in search_adapter.queries)
    assert any(
        "site:linkedin.com/company" in value and "site:linkedin.com/posts" not in value
        for value in search_adapter.queries
    )
    assert any(
        item["url"] == "https://www.linkedin.com/company/acme-data/"
        for item in linkedin_adapter.candidates
    )
    assert "https://www.linkedin.com/company/acme-data/" not in planner.classified_urls
    assert {item["url"] for item in result["results"]} == {
        "https://www.linkedin.com/posts/acme-data_databricks-request-123",
        "https://www.linkedin.com/feed/update/urn:li:activity:987654",
    }
    assert result["searches"][0]["scraper_targets"]["company_urls"] == [
        "https://www.linkedin.com/company/acme-data/"
    ]
    assert len(result["searches"][0]["queries"]) == 10


def test_classification_sampling_does_not_starve_social_sources(tmp_path):
    class SearchAdapter:
        def search(self, search_query, limit=20):
            if "site:facebook.com" in search_query:
                return [{
                    "title": "Need a Databricks migration partner",
                    "url": "https://www.facebook.com/acme/posts/123",
                    "snippet": "Can anyone recommend a provider for Databricks migration?",
                }]
            return [
                {
                    "title": f"Web result {index}",
                    "url": f"https://example.com/result/{index}",
                    "snippet": "Databricks migration service provider information",
                }
                for index in range(45)
            ]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    class Planner:
        def __init__(self):
            self.classified_urls = []

        def plan(self, kind, query, location):
            return {"mode": "AI", "search_queries": {}}

        def classify_results(self, kind, query, evidence):
            self.classified_urls = [item["url"] for item in evidence]
            return {
                index: {
                    "relevant": True,
                    "buyer_intent": True,
                    "confidence": "high",
                    "reason": "Buyer request in supplied evidence.",
                }
                for index, _item in enumerate(evidence)
            }

    planner = Planner()
    service = OpportunityService(
        SearchAdapter(),
        OpportunityRepository(tmp_path / "balanced-classification.sqlite3"),
        query_planner=planner,
    )

    service.search_detailed("leads", "Databricks migration", sources=["web", "facebook"])

    assert len(planner.classified_urls) == 40
    assert "https://www.facebook.com/acme/posts/123" in planner.classified_urls


def test_json_parser_accepts_fenced_json_with_surrounding_text_and_rejects_truncation():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    parsed = OpportunityQueryPlanner._parse_json(
        'Model response:\n```json\n{"items":[{"index":0,"relevant":true}]}\n```\nEnd.'
    )
    assert parsed == {"items": [{"index": 0, "relevant": True}]}
    assert OpportunityQueryPlanner._parse_json('{"items":[{"index":0') is None


def test_classification_malformed_model_output_uses_empty_assessment_fallback():
    from OpportunityEngine.query_planner import OpportunityQueryPlanner

    class FakeLLM:
        def invoke(self, system_prompt, user_prompt, **kwargs):
            return '{"items":[{"index":0,"relevant":true'

    planner = OpportunityQueryPlanner(FakeLLM())
    assert planner.classify_results("leads", "Databricks migration", [
        {"title": "Request for proposal", "snippet": "Need a provider", "url": "https://example.com/rfp"}
    ]) == {}


def test_vietnamese_buyer_intent_and_service_terms_match_without_diacritics():
    buyer_score, buyer_signals = score_result(
        "leads",
        "dịch vụ Databricks migration",
        "Cần tìm nhà cung cấp triển khai Databricks",
        "Doanh nghiệp đang tìm đối tác triển khai giải pháp Databricks migration.",
        "https://www.facebook.com/business/posts/123",
    )
    assert any("Vietnamese buyer" in signal for signal in buyer_signals)
    assert "query match: databricks" in buyer_signals
    assert "query match: migration" in buyer_signals
    assert buyer_score > 0

    seeker_score, seeker_signals = score_result(
        "leads",
        "Data Engineer",
        "Đang tìm việc Data Engineer",
        "Tôi đang xin việc và tìm công việc Data Engineer.",
        "https://www.facebook.com/person/posts/456",
    )
    assert any(signal == "negative: Vietnamese job seeker" for signal in seeker_signals)
    assert seeker_score < buyer_score



def test_linkedin_adapter_exposes_empty_company_target_diagnostics():
    from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter

    adapter = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=lambda *args, **kwargs: pytest.fail("No company URL should be scraped"),
    )
    result = adapter.expand(
        [{"url": "https://www.linkedin.com/in/member-profile/"}],
        None,
        "Databricks migration",
        5,
    )

    assert result["status"] == "no_targets"
    assert result["error"] is None
    assert "optional company-feed enrichment" in result["message"]
    assert result["target_count"] == 0
    assert result["targets"]["company_urls"] == []
    assert result["targets"]["discovered_company_urls"] == 0
    assert result["targets"]["bridge_requests"] == 0


def test_linkedin_company_discovery_failure_does_not_discard_public_post_results(tmp_path):
    class Planner:
        def plan(self, kind, query, location):
            return {
                "mode": "AI",
                "normalized_service": "Databricks migration",
                "related_terms": [],
                "search_queries": {
                    "linkedin": "site:linkedin.com/posts Databricks migration request",
                },
            }

        def classify_results(self, kind, query, evidence):
            return {
                index: {
                    "relevant": True,
                    "buyer_intent": True,
                    "confidence": "high",
                    "reason": "Public post explicitly requests a migration provider.",
                }
                for index, _item in enumerate(evidence)
            }

    class SearchAdapter:
        def search(self, search_query, limit=20):
            if "site:linkedin.com/company" in search_query and "site:linkedin.com/posts" not in search_query:
                raise RuntimeError("company discovery query failed")
            return [{
                "title": "Need a Databricks migration provider",
                "url": "https://www.linkedin.com/posts/acme_databricks-request-456",
                "snippet": "Our company is requesting proposals from Databricks migration providers.",
            }]

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    class EmptyBridge:
        def expand(self, candidates, query_plan, query, limit):
            return {
                "status": "empty",
                "error": None,
                "targets": {"company_urls": [], "discovered_company_urls": 0},
                "results": [],
            }

    service = OpportunityService(
        SearchAdapter(),
        OpportunityRepository(tmp_path / "linkedin-partial-failure.sqlite3"),
        query_planner=Planner(),
        social_adapters={"linkedin": EmptyBridge()},
    )

    result = service.search_detailed(
        "leads", "Databricks migration", sources=["linkedin"]
    )

    assert len(result["results"]) == 1
    assert result["results"][0]["url"] == "https://www.linkedin.com/posts/acme_databricks-request-456"
    assert result["source_coverage"]["linkedin"]["status"] == "partial"
    assert "company discovery query failed" in result["searches"][0]["error"]
    assert any("partial search failure" in warning for warning in result["warnings"])


def test_linkedin_company_discovery_queries_are_prioritized_and_have_site_operator_fallback():
    plans = build_search_queries(
        "leads",
        "Databricks migration",
        "Vietnam",
        sources=["linkedin"],
        query_plan={
            "normalized_service": "Databricks migration consulting",
            "related_terms": ["lakehouse modernization"],
            "search_queries": {
                "linkedin": "site:linkedin.com/company Databricks migration buyer request"
            },
        },
    )
    linkedin = plans[0]
    queries = [linkedin["query"], *linkedin["additional_queries"]]
    company_queries = [
        (index, value) for index, value in enumerate(queries)
        if "linkedin.com/company" in value
    ]

    assert len(queries) <= 10
    assert len(company_queries) >= 3
    assert [index for index, _value in company_queries[:3]] == [1, 2, 3]
    assert any('"Databricks migration consulting"' in value for _index, value in company_queries)
    assert any('"linkedin.com/company/"' in value for _index, value in company_queries)
    assert all('"Vietnam"' in value for _index, value in company_queries)


def test_linkedin_company_pages_are_discovered_without_manual_company_list(tmp_path, monkeypatch):
    from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter

    monkeypatch.setenv("LINKEDIN_COMPANY_URLS", "")
    bridge_calls = []

    class BridgeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "results": [{
                    "title": "Acme requests a Databricks migration proposal",
                    "url": "https://www.linkedin.com/feed/update/urn:li:activity:9001",
                    "snippet": (
                        "Our organization is requesting a proposal for Databricks "
                        "migration and looking for a service provider."
                    ),
                    "published_at": "2026-12-20",
                }]
            }

    def fake_bridge_post(url, json, timeout):
        bridge_calls.append((url, json, timeout))
        return BridgeResponse()

    class SearchAdapter:
        def __init__(self):
            self.queries = []

        def search(self, search_query, limit=20):
            self.queries.append(search_query)
            # Only the unrestricted URL-text query returns the company page.
            # This proves automatic discovery does not depend on site: support.
            if '"linkedin.com/company/"' in search_query:
                return [{
                    "title": "Acme Data company page",
                    "url": "https://vn.linkedin.com/company/acme-data/about/",
                    "snippet": "Acme Data provides Databricks migration services.",
                    "source": "searxng",
                }]
            return []

        def health_check(self):
            return {"ok": True, "provider": "fake", "message": "ready"}

    search_adapter = SearchAdapter()
    linkedin_bridge = LinkedInBridgeAdapter(
        "http://127.0.0.1:8765",
        http_post=fake_bridge_post,
    )
    service = OpportunityService(
        search_adapter,
        OpportunityRepository(tmp_path / "linkedin-auto-company-discovery.sqlite3"),
        social_adapters={"linkedin": linkedin_bridge},
    )

    result = service.search_detailed(
        "leads",
        "Databricks migration",
        location="Vietnam",
        limit=20,
        sources=["linkedin"],
    )

    assert bridge_calls
    assert len(bridge_calls) == 1
    assert bridge_calls[0][1]["company_url"] == "https://www.linkedin.com/company/acme-data/"
    assert result["searches"][0]["scraper_targets"]["configured_company_urls"] == 0
    assert result["searches"][0]["scraper_targets"]["discovered_company_urls"] == 1
    assert result["searches"][0]["scraper_targets"]["bridge_requests"] == 1
    assert any(
        item["url"] == "https://www.linkedin.com/feed/update/urn:li:activity:9001"
        for item in result["results"]
    )


def test_searxng_adapter_preserves_unresponsive_engine_diagnostics():
    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": "databricks migration",
                "number_of_results": 0,
                "results": [],
                "unresponsive_engines": [
                    ["google", "too many requests"],
                    ["brave", "HTTP connection error"],
                ],
            }

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    results = SearXNGAdapter(session=Session()).search("databricks migration")

    assert results == []
    assert results.diagnostics["result_count"] == 0
    assert results.diagnostics["number_of_results"] == 0
    assert results.diagnostics["unresponsive_engines"] == [
        {"engine": "google", "error": "too many requests"},
        {"engine": "brave", "error": "HTTP connection error"},
    ]


def test_searxng_health_check_fails_when_json_api_has_no_working_engines():
    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": "wikipedia",
                "number_of_results": 0,
                "results": [],
                "unresponsive_engines": [
                    ["google", "too many requests"],
                    ["brave", "HTTP connection error"],
                ],
            }

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    health = SearXNGAdapter(session=Session()).health_check()

    assert health["ok"] is False
    assert health["status"] == "no_results"
    assert health["result_count"] == 0
    assert "google: too many requests" in health["message"]
    assert "brave: HTTP connection error" in health["message"]


def test_searxng_health_check_reports_degraded_but_usable_engines():
    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": "wikipedia",
                "number_of_results": 1,
                "results": [{
                    "title": "Wikipedia",
                    "url": "https://www.wikipedia.org/",
                    "content": "The free encyclopedia.",
                    "engine": "wikipedia",
                }],
                "unresponsive_engines": [
                    ["google", "too many requests"],
                ],
            }

    class Session:
        def get(self, *args, **kwargs):
            return Response()

    health = SearXNGAdapter(session=Session()).health_check()

    assert health["ok"] is True
    assert health["status"] == "degraded"
    assert health["result_count"] == 1
    assert "google: too many requests" in health["message"]


def test_opportunity_search_exposes_searxng_engine_failures(tmp_path):
    class DiagnosticResults(list):
        def __init__(self, values, diagnostics):
            super().__init__(values)
            self.diagnostics = diagnostics

    class DiagnosticAdapter(FakeAdapter):
        def search(self, query, limit=20):
            self.queries.append((query, limit))
            return DiagnosticResults([], {
                "query": query,
                "result_count": 0,
                "upstream_result_count": 0,
                "number_of_results": 0,
                "unresponsive_engines": [
                    {"engine": "google", "error": "too many requests"}
                ],
                "suggestions": [],
                "corrections": [],
                "answers_count": 0,
            })

    service = OpportunityService(
        DiagnosticAdapter(),
        OpportunityRepository(tmp_path / "searxng-engine-diagnostics.sqlite3"),
    )
    result = service.search_detailed("jobs", "Data Engineer")

    assert result["results"] == []
    assert result["searches"][0]["engine_diagnostics"][0]["result_count"] == 0
    assert result["searches"][0]["engine_diagnostics"][0]["unresponsive_engines"] == [
        {"engine": "google", "error": "too many requests"}
    ]
    assert any("SearXNG upstream engines reported failures" in value for value in result["warnings"])
    assert "google: too many requests" in result["searches"][0]["error"]


def test_opportunity_search_keeps_engine_diagnostics_with_their_source(tmp_path):
    class DiagnosticResults(list):
        def __init__(self, diagnostics):
            super().__init__([])
            self.diagnostics = diagnostics

    class DiagnosticAdapter(FakeAdapter):
        def search(self, query, limit=20):
            self.queries.append((query, limit))
            source = "linkedin" if "site:linkedin.com" in query else "web"
            return DiagnosticResults({
                "query": query,
                "result_count": 0,
                "upstream_result_count": 0,
                "number_of_results": 0,
                "unresponsive_engines": [
                    {"engine": source + "-engine", "error": "provider unavailable"}
                ],
                "suggestions": [],
                "corrections": [],
                "answers_count": 0,
            })

    service = OpportunityService(
        DiagnosticAdapter(),
        OpportunityRepository(tmp_path / "searxng-source-diagnostics.sqlite3"),
    )
    result = service.search_detailed(
        "leads", "Databricks migration", sources=["web", "linkedin"]
    )

    by_source = {item["source"]: item for item in result["searches"]}
    assert by_source["web"]["engine_diagnostics"]
    assert by_source["linkedin"]["engine_diagnostics"]
    assert by_source["web"]["engine_diagnostics"][0]["unresponsive_engines"][0]["engine"] == "web-engine"
    assert by_source["linkedin"]["engine_diagnostics"][0]["unresponsive_engines"][0]["engine"] == "linkedin-engine"
