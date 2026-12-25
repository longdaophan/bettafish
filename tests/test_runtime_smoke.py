"""Runtime integration smoke tests for the BettaFish application."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_public_engine_imports_and_report_blueprint(monkeypatch):
    """Import all engine packages and verify Flask routes can be registered."""
    monkeypatch.setenv("LITELLM_API_KEY", "ci-placeholder-key")
    monkeypatch.setenv("LITELLM_BASE_URL", "https://litellm.example/v1")
    monkeypatch.setenv("BETTAFISH_MODEL", "ci-test-model")
    monkeypatch.setenv("DB_HOST", "127.0.0.1")
    monkeypatch.setenv("DB_PORT", "3306")
    monkeypatch.setenv("DB_USER", "root")
    monkeypatch.setenv("DB_PASSWORD", "ci-mysql-password")
    monkeypatch.setenv("DB_NAME", "bettafish_ci")

    import InsightEngine  # noqa: F401
    import MediaEngine  # noqa: F401
    import QueryEngine  # noqa: F401
    import ReportEngine  # noqa: F401
    import ForumEngine.monitor  # noqa: F401

    from ReportEngine.prompts import (
        input_schema_html_generation,
        output_schema_template_selection,
    )

    assert output_schema_template_selection["type"] == "object"
    assert "query" in input_schema_html_generation["properties"]

    import app as flask_app

    assert flask_app.REPORT_ENGINE_AVAILABLE is True
    assert "report_engine" in flask_app.app.blueprints

    client = flask_app.app.test_client()
    assert client.get("/").status_code == 200

    status_response = client.get("/api/status")
    assert status_response.status_code == 200
    assert "insight" in status_response.get_json()

    report_status = client.get("/api/report/status")
    assert report_status.status_code == 200
    assert report_status.get_json()["success"] is True


def test_report_engine_initialization_without_network(monkeypatch):
    """The real Report Engine can initialize its client without making API calls."""
    monkeypatch.setenv("LITELLM_API_KEY", "ci-placeholder-key")
    monkeypatch.setenv("LITELLM_BASE_URL", "https://litellm.example/v1")
    monkeypatch.setenv("BETTAFISH_MODEL", "ci-test-model")

    from ReportEngine.flask_interface import initialize_report_engine, report_agent

    assert initialize_report_engine() is True

    import ReportEngine.flask_interface as report_interface

    assert report_interface.report_agent is not None
    assert report_interface.report_agent.llm_client.model_name == "ci-test-model"


def test_report_generation_pipeline_with_stubbed_llm(monkeypatch, tmp_path):
    """Exercise template selection and HTML generation without a live LLM."""
    from ReportEngine import agent as report_agent_module
    from ReportEngine.utils.config import Config

    class StubLLM:
        def __init__(self, **kwargs):
            self.model_name = kwargs["model_name"]
            self.calls = 0

        def get_model_info(self):
            return {"model": self.model_name}

        def invoke(self, system_prompt, user_prompt, **kwargs):
            self.calls += 1
            if "template selection assistant" in system_prompt:
                return json.dumps(
                    {
                        "template_name": "public_hot_topic_event_analysis",
                        "selection_reason": "Selected by the integration test.",
                    }
                )
            return (
                "<!doctype html><html lang='en'><body>"
                "<h1>Integration report generated</h1>"
                "</body></html>"
            )

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(report_agent_module, "LLMClient", StubLLM)
    template_dir = ROOT / "ReportEngine" / "report_template"
    config = Config(
        llm_api_key="ci-placeholder-key",
        llm_base_url="https://litellm.example/v1",
        llm_model_name="ci-test-model",
        output_dir=str(tmp_path / "reports"),
        template_dir=str(template_dir),
        log_file=str(tmp_path / "logs" / "report.log"),
    )

    agent = report_agent_module.ReportAgent(config)
    result = agent.generate_report(
        query="Integration smoke test",
        reports=["query findings", "media findings", "insight findings"],
        forum_logs="[10:00:00] [QUERY] test message",
        save_report=False,
    )

    assert "Integration report generated" in result
    assert agent.state.metadata.template_used == "public_hot_topic_event_analysis"
    assert agent.llm_client.calls == 2


def test_searxng_adapters_map_web_and_image_results(monkeypatch):
    """Exercise both adapters with deterministic SearXNG-compatible responses."""
    import requests
    from QueryEngine.tools.search import TavilyNewsAgency
    from MediaEngine.tools.search import BochaMultimodalSearch

    def fake_get(self, url, params=None, timeout=None):
        category = (params or {}).get("categories")
        if category == "images":
            payload = {
                "query": (params or {}).get("q"),
                "results": [
                    {
                        "title": "CI image result",
                        "img_src": "https://images.example.test/ci.png",
                        "url": "https://source.example.test/page",
                    }
                ],
            }
        else:
            payload = {
                "query": (params or {}).get("q"),
                "results": [
                    {
                        "title": "CI web result",
                        "url": "https://news.example.test/story",
                        "content": "Deterministic integration-test content.",
                        "score": 1.0,
                        "publishedDate": "2026-12-25T00:00:00",
                    }
                ],
            }
        response = Mock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        return response

    monkeypatch.setattr(requests.Session, "get", fake_get)

    query = TavilyNewsAgency(base_url="http://searxng.example.test")
    news = query.basic_search_news("integration smoke test", max_results=3)
    images = query.search_images_for_news("integration smoke test")
    assert len(news.results) == 1
    assert news.results[0].title == "CI web result"
    assert len(images.images) == 1
    assert images.images[0].url.endswith("ci.png")

    media = BochaMultimodalSearch(base_url="http://searxng.example.test")
    combined = media.comprehensive_search("integration smoke test", max_results=3)
    assert len(combined.webpages) == 1
    assert len(combined.images) == 1
    assert combined.modal_cards == []


def test_all_streamlit_processes_start_and_stop():
    """Launch each real Streamlit entry point and verify its HTTP health endpoint."""
    import requests
    import app as flask_app

    applications = (
        ("insight", "SingleEngineApp/insight_engine_streamlit_app.py", 8501),
        ("media", "SingleEngineApp/media_engine_streamlit_app.py", 8502),
        ("query", "SingleEngineApp/query_engine_streamlit_app.py", 8503),
    )
    started = []
    try:
        for name, script_path, port in applications:
            success, message = flask_app.start_streamlit_app(name, script_path, port)
            assert success, message
            started.append(name)

            ready, startup_message = flask_app.wait_for_app_startup(
                name, max_wait_time=45
            )
            assert ready, f"{name}: {startup_message}"

            response = requests.get(f"http://127.0.0.1:{port}/", timeout=10)
            assert response.status_code == 200
    finally:
        for name in reversed(started):
            stopped, message = flask_app.stop_streamlit_app(name)
            assert stopped, f"{name}: {message}"
