from __future__ import annotations

import json

from OpportunityEngine.adapters.searxng import SearXNGAdapter


class FakeResponse:
    status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return {"results": []}


class FakeSession:
    def __init__(self):
        self.queries = []

    def get(self, url, params, timeout):
        self.queries.append(params["q"])
        return FakeResponse()


def _write_config(path):
    path.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [{"name": "Bing", "shortcut": "bi"}],
        "social_engine_shortcuts": ["fbsocial", "lisocial"],
    }), encoding="utf-8")


def test_facebook_targeted_queries_append_only_facebook_social_engine(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()

    result = SearXNGAdapter(
        session=session,
        engine_config_path=config,
    ).search("site:facebook.com/posts SAP consulting")

    assert session.queries == [
        "!bi !fbsocial site:facebook.com/posts SAP consulting"
    ]
    assert result.diagnostics["selected_social_engine_shortcuts"] == ["fbsocial"]


def test_linkedin_targeted_queries_append_only_linkedin_social_engine(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()

    result = SearXNGAdapter(
        session=session,
        engine_config_path=config,
    ).search("site:linkedin.com/posts SAP consulting")

    assert session.queries == [
        "!bi !lisocial site:linkedin.com/posts SAP consulting"
    ]
    assert result.diagnostics["selected_social_engine_shortcuts"] == ["lisocial"]


def test_general_queries_do_not_fan_out_to_social_engines(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()

    result = SearXNGAdapter(
        session=session,
        engine_config_path=config,
    ).search("SAP consulting companies")

    assert session.queries == ["!bi SAP consulting companies"]
    assert result.diagnostics["selected_social_engine_shortcuts"] == []


def test_explicit_nested_engine_override_prevents_recursive_social_calls(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()

    result = SearXNGAdapter(
        session=session,
        engine_config_path=config,
        engine_shortcuts=("bi", "br"),
    ).search("site:facebook.com/posts SAP consulting")

    assert session.queries == [
        "!bi !br site:facebook.com/posts SAP consulting"
    ]
    assert result.diagnostics["selected_social_engine_shortcuts"] == []


def test_social_engine_routing_is_case_insensitive_and_requires_exact_domain(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()
    adapter = SearXNGAdapter(session=session, engine_config_path=config)

    adapter.search("SITE:LINKEDIN.COM/posts SAP")
    adapter.search("site:linkedin.com.evil.example/posts SAP")

    assert session.queries == [
        "!bi !lisocial SITE:LINKEDIN.COM/posts SAP",
        "!bi site:linkedin.com.evil.example/posts SAP",
    ]


def test_targeted_social_routing_can_be_disabled_for_a_single_query(tmp_path):
    config = tmp_path / "engines.json"
    _write_config(config)
    session = FakeSession()

    result = SearXNGAdapter(
        session=session,
        engine_config_path=config,
    ).search(
        "site:facebook.com/posts SAP consulting",
        include_social=False,
    )

    assert session.queries == [
        "!bi site:facebook.com/posts SAP consulting"
    ]
    assert result.diagnostics["selected_social_engine_shortcuts"] == []
