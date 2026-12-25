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

def test_full_app_py_orchestrated_startup_and_shutdown(tmp_path):
    """Run the same app.py orchestration used by Windows users."""
    import signal
    import subprocess
    import sys
    import time

    import requests

    env = os.environ.copy()
    env.update(
        {
            "LITELLM_API_KEY": "ci-placeholder-key",
            "LITELLM_BASE_URL": "https://litellm.example/v1",
            "BETTAFISH_MODEL": "ci-test-model",
            "DB_HOST": "127.0.0.1",
            "DB_PORT": "3306",
            "DB_USER": "root",
            "DB_PASSWORD": "ci-mysql-password",
            "DB_NAME": "bettafish_ci",
            "DB_CHARSET": "utf8mb4",
            "SEARXNG_BASE_URL": "http://127.0.0.1:8888",
        }
    )
    log_path = tmp_path / "app-startup.log"
    process = None

    with log_path.open("w", encoding="utf-8") as log_stream:
        process = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py")],
            cwd=str(ROOT),
            env=env,
            stdout=log_stream,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )

        try:
            deadline = time.monotonic() + 150
            flask_response = None
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AssertionError(
                        "app.py exited before Flask became healthy:\n"
                        + log_path.read_text(encoding="utf-8", errors="replace")
                    )
                try:
                    flask_response = requests.get(
                        "http://127.0.0.1:5000/", timeout=2
                    )
                    if flask_response.status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(1)

            assert flask_response is not None and flask_response.status_code == 200

            # app.py must bring up all three Streamlit applications before
            # exposing Flask as ready.
            for port in (8501, 8502, 8503):
                response = requests.get(
                    f"http://127.0.0.1:{port}/", timeout=10
                )
                assert response.status_code == 200, f"Streamlit port {port} failed"

            status = requests.get(
                "http://127.0.0.1:5000/api/status", timeout=10
            ).json()
            for name in ("insight", "media", "query"):
                assert status[name]["status"] == "running", (name, status[name])

            report_status = requests.get(
                "http://127.0.0.1:5000/api/report/status", timeout=10
            ).json()
            assert report_status["success"] is True
            assert report_status["initialized"] is True

            forum_status = requests.get(
                "http://127.0.0.1:5000/api/forum/log", timeout=10
            )
            assert forum_status.status_code == 200
            assert forum_status.json()["success"] is True

        finally:
            if process.poll() is None:
                # Ask the orchestrator to stop its child servers cleanly first.
                for name in ("insight", "media", "query"):
                    try:
                        requests.get(
                            f"http://127.0.0.1:5000/api/stop/{name}", timeout=5
                        )
                    except requests.RequestException:
                        pass
                try:
                    requests.get("http://127.0.0.1:5000/api/forum/stop", timeout=5)
                except requests.RequestException:
                    pass

                try:
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                    process.wait(timeout=15)
                except (OSError, subprocess.TimeoutExpired):
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
