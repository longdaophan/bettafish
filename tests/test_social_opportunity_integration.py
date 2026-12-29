"""End-to-end Opportunity Engine tests for social SearXNG routing."""

from __future__ import annotations

import json

from OpportunityEngine.adapters.searxng import SearXNGAdapter
from OpportunityEngine.repository import OpportunityRepository
from OpportunityEngine.service import OpportunityService


class JsonResponse:
    status_code = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, first_payload):
        self.first_payload = first_payload
        self.calls = []
        self.closed = False

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        if len(self.calls) == 1:
            return JsonResponse(self.first_payload)
        return JsonResponse({"results": []})

    def close(self):
        self.closed = True


class LegacyExpansion:
    enabled = True

    def __init__(self):
        self.calls = []

    def expand(self, candidates, query_plan, query, limit):
        self.calls.append((candidates, query_plan, query, limit))
        return {
            "status": "ok",
            "results": [{
                "title": "Request for proposals: Databricks migration services",
                "url": "https://www.linkedin.com/feed/update/urn:li:activity:legacy",
                "snippet": "Our procurement team invites qualified service providers to submit a proposal for Databricks migration.",
                "source": "legacy-bridge",
            }],
            "targets": {"bridge_requests": 1},
        }


def make_service(tmp_path, *, payload, legacy, source="linkedin"):
    config = tmp_path / "searxng-engine-config.json"
    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [{"name": "Bing", "shortcut": "bi"}],
        "social_engine_shortcuts": ["fbsocial", "lisocial"],
        "max_concurrent_searches": 1,
    }), encoding="utf-8")
    session = FakeSession(payload)
    adapter = SearXNGAdapter(
        base_url="http://127.0.0.1:8888",
        session=session,
        engine_config_path=config,
    )
    service = OpportunityService(
        adapter,
        OpportunityRepository(tmp_path / "opportunities.sqlite3"),
        social_adapters={source: legacy},
    )
    return service, session


def _post_payload(*, social_engine_error=False):
    payload = {
        "results": [{
            "title": "Request for proposals: Databricks migration services",
            "url": "https://www.linkedin.com/posts/acme_databricks-rfp-123",
            "content": (
                "We are requesting proposals from Databricks migration "
                "service providers. Please contact our procurement team."
            ),
            "engine": "bing",
            "publishedDate": "2026-12-20",
        }],
        "unresponsive_engines": [],
    }
    if social_engine_error:
        payload["unresponsive_engines"] = [[
            "bettafish_linkedin_social",
            "HTTP 502 from local social bridge",
        ]]
    return payload


def test_linkedin_social_engine_runs_once_and_skips_legacy_duplicate_expansion(tmp_path):
    legacy = LegacyExpansion()
    service, session = make_service(
        tmp_path,
        payload=_post_payload(),
        legacy=legacy,
    )

    result = service.search_detailed(
        "leads",
        "Databricks migration consulting",
        location="Vietnam",
        limit=20,
        sources=["linkedin"],
    )

    outbound_queries = [call[1]["q"] for call in session.calls]
    assert len(outbound_queries) >= 6
    social_queries = [query for query in outbound_queries if "!lisocial" in query]
    assert len(social_queries) == 1
    assert social_queries[0].startswith("!bi !lisocial ")
    assert all("!lisocial" not in query for query in outbound_queries[1:])
    assert "!fbsocial" not in " ".join(outbound_queries)

    assert legacy.calls == []
    assert result["searches"][0]["scraper_status"] == "handled_by_social_source_plugins"
    assert result["searches"][0]["scraper_targets"] == {
        "engine_shortcut": "lisocial",
    }
    assert any(
        item["url"] == "https://www.linkedin.com/posts/acme_databricks-rfp-123"
        for item in result["results"]
    )


def test_failed_linkedin_social_engine_falls_back_to_existing_company_bridge(tmp_path):
    legacy = LegacyExpansion()
    service, session = make_service(
        tmp_path,
        payload=_post_payload(social_engine_error=True),
        legacy=legacy,
    )

    result = service.search_detailed(
        "leads",
        "Databricks migration consulting",
        location="Vietnam",
        limit=20,
        sources=["linkedin"],
    )

    outbound_queries = [call[1]["q"] for call in session.calls]
    assert len(outbound_queries) >= 6
    assert sum("!lisocial" in query for query in outbound_queries) == 1
    assert len(legacy.calls) == 1
    assert result["searches"][0]["scraper_status"] == "ok"
    assert result["searches"][0]["scraper_result_count"] == 1
    assert any(
        item["url"].endswith("activity:legacy")
        for item in result["results"]
    )



def test_facebook_social_engine_runs_once_and_skips_duplicate_public_scraper(tmp_path):
    legacy = LegacyExpansion()
    service, session = make_service(
        tmp_path,
        payload={
            "results": [{
                "title": "Request for proposals: Databricks migration services",
                "url": "https://www.facebook.com/acme/posts/123",
                "content": (
                    "Our company is requesting proposals from Databricks "
                    "migration service providers."
                ),
                "engine": "bing",
            }],
            "unresponsive_engines": [],
        },
        legacy=legacy,
        source="facebook",
    )

    result = service.search_detailed(
        "leads",
        "Databricks migration",
        location="Vietnam",
        limit=20,
        sources=["facebook"],
    )

    outbound_queries = [call[1]["q"] for call in session.calls]
    assert len(outbound_queries) == 1
    assert outbound_queries[0].startswith("!bi !fbsocial ")
    assert "!lisocial" not in outbound_queries[0]
    assert legacy.calls == []
    assert result["searches"][0]["scraper_status"] == "handled_by_social_source_plugins"
    assert result["searches"][0]["scraper_targets"] == {
        "engine_shortcut": "fbsocial",
    }
    assert any(
        item["url"] == "https://www.facebook.com/acme/posts/123"
        for item in result["results"]
    )
