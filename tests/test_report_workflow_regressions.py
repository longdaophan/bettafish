from __future__ import annotations

import logging

from flask import Flask

from ReportEngine.agent import FileCountBaseline, ReportAgent
from ReportEngine import flask_interface as report_interface
from ReportEngine.flask_interface import ReportTask
from SingleEngineApp.auto_search import should_start_auto_search


def test_report_prompt_schema_compatibility_exports_are_available():
    from ReportEngine.prompts import input_schema_html_generation
    from ReportEngine.prompts import output_schema_template_selection
    from ReportEngine.prompts.prompts import (
        input_schema_html_generation as module_input_schema,
        output_schema_template_selection as module_output_schema,
    )

    assert output_schema_template_selection is module_output_schema
    assert input_schema_html_generation is module_input_schema
    assert output_schema_template_selection["type"] == "object"
    assert output_schema_template_selection["properties"]["template_name"]["type"] == "string"
    assert "query" in input_schema_html_generation["properties"]


def test_auto_search_runs_once_per_request_and_allows_the_same_query_again():
    state = {}

    assert should_start_auto_search(state, "same query", True, "request-1") is True
    assert should_start_auto_search(state, "same query", True, "request-1") is False
    assert should_start_auto_search(state, "same query", True, "request-2") is True
    assert should_start_auto_search(state, "different query", True, "request-3") is True
    assert should_start_auto_search(state, "different query", False, "request-4") is False
    assert should_start_auto_search(state, "   ", True, "request-5") is False


def test_report_baseline_can_be_rearmed_before_each_search(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    directories = {
        "insight": "insight_engine_streamlit_reports",
        "media": "media_engine_streamlit_reports",
        "query": "query_engine_streamlit_reports",
    }
    for directory in directories.values():
        path = tmp_path / directory
        path.mkdir(parents=True)
        (path / "previous.md").write_text("previous report", encoding="utf-8")

    agent = ReportAgent.__new__(ReportAgent)
    agent.file_baseline = FileCountBaseline()
    agent.logger = logging.getLogger("report-baseline-regression-test")

    first_baseline = agent.reset_file_baseline()
    assert first_baseline == {"insight": 1, "media": 1, "query": 1}

    # Before a new run, the old reports must not count as fresh inputs.
    (tmp_path / "logs").mkdir(exist_ok=True)
    (tmp_path / "logs" / "forum.log").write_text("forum ready", encoding="utf-8")
    stale = agent.check_input_files(
        directories["insight"],
        directories["media"],
        directories["query"],
        "logs/forum.log",
    )
    assert stale["ready"] is False

    # The next search writes one new Markdown file per engine.
    for name, directory in directories.items():
        (tmp_path / directory / "current.md").write_text(name, encoding="utf-8")

    fresh = agent.check_input_files(
        directories["insight"],
        directories["media"],
        directories["query"],
        "logs/forum.log",
    )
    assert fresh["ready"] is True
    assert set(fresh["latest_files"]) == {"insight", "media", "query", "forum"}

    # A second search must reset the baseline again, so old outputs cannot
    # unlock Report Engine before the second set of agents has completed.
    second_baseline = agent.reset_file_baseline()
    assert second_baseline == {"insight": 2, "media": 2, "query": 2}
    not_yet_ready = agent.check_input_files(
        directories["insight"],
        directories["media"],
        directories["query"],
        "logs/forum.log",
    )
    assert not_yet_ready["ready"] is False


def _make_client():
    app = Flask(__name__)
    app.register_blueprint(report_interface.report_bp, url_prefix="/api/report")
    return app.test_client()


def test_prepare_endpoint_resets_report_input_baseline_and_clears_previous_task(monkeypatch):
    class DummyReportAgent:
        def reset_file_baseline(self):
            return {"insight": 2, "media": 3, "query": 4}

    previous_task = ReportTask("previous query", "previous-task")
    previous_task.update_status("completed", 100)
    monkeypatch.setattr(report_interface, "report_agent", DummyReportAgent())
    monkeypatch.setattr(report_interface, "current_task", previous_task)

    response = _make_client().post("/api/report/prepare")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["baseline_counts"] == {"insight": 2, "media": 3, "query": 4}
    assert report_interface.current_task is None


def test_prepare_endpoint_refuses_to_reset_while_report_is_running(monkeypatch):
    class DummyReportAgent:
        def reset_file_baseline(self):
            raise AssertionError("baseline must not reset during an active report")

    active_task = ReportTask("active query", "active-task")
    active_task.update_status("running", 50)
    monkeypatch.setattr(report_interface, "report_agent", DummyReportAgent())
    monkeypatch.setattr(report_interface, "current_task", active_task)

    response = _make_client().post("/api/report/prepare")

    assert response.status_code == 409
    assert report_interface.current_task is active_task


def test_failed_report_task_remains_visible_in_progress_api(monkeypatch):
    class FailingReportAgent:
        def check_input_files(self, *args):
            return {
                "ready": True,
                "latest_files": {
                    "query": "query.md",
                    "media": "media.md",
                    "insight": "insight.md",
                    "forum": "forum.log",
                },
            }

        def load_input_files(self, file_paths):
            return {"reports": ["query", "media", "insight"], "forum_logs": "forum"}

        def generate_report(self, **kwargs):
            raise RuntimeError("simulated HTML generation failure")

    task = ReportTask("test query", "report-regression-test")
    monkeypatch.setattr(report_interface, "report_agent", FailingReportAgent())
    monkeypatch.setattr(report_interface, "current_task", task)

    report_interface.run_report_generation(task, task.query)

    assert task.status == "error"
    assert "simulated HTML generation failure" in task.error_message
    assert report_interface.current_task is task

    client = _make_client()
    progress = client.get("/api/report/progress/report-regression-test")
    assert progress.status_code == 200
    assert progress.get_json()["task"]["status"] == "error"

    result = client.get("/api/report/result/report-regression-test")
    assert result.status_code == 400
    assert result.get_json()["task"]["status"] == "error"


def test_missing_report_task_is_not_reported_as_completed(monkeypatch):
    monkeypatch.setattr(report_interface, "current_task", None)
    response = _make_client().get("/api/report/progress/missing-task")

    assert response.status_code == 404
    assert response.get_json()["success"] is False
    assert "不存在" in response.get_json()["error"]

def test_template_selection_falls_back_to_real_available_template(tmp_path):
    from ReportEngine.nodes.template_selection_node import TemplateSelectionNode

    class EmptyLLMClient:
        def invoke(self, system_prompt, user_prompt, **kwargs):
            return ""

    template_dir = tmp_path / "templates"
    template_dir.mkdir()
    (template_dir / "public_hot_topic_event_analysis.md").write_text(
        "# Public Hot-Topic Analysis\\n\\n## Executive Summary\\nUse the supplied evidence.",
        encoding="utf-8",
    )
    (template_dir / "periodic_public_opinion_monitoring.md").write_text(
        "# Periodic Monitoring\\n\\n## Metrics\\nTrack changes over time.",
        encoding="utf-8",
    )

    node = TemplateSelectionNode(EmptyLLMClient(), str(template_dir))
    selected = node.run({
        "query": "a public event",
        "reports": ["query findings", "media findings", "insight findings"],
        "forum_logs": "",
    })

    assert selected["template_name"] == "public_hot_topic_event_analysis"
    assert "## Executive Summary" in selected["template_content"]
    assert selected["selection_reason"]


def test_html_fallback_keeps_report_navigation_and_source_content():
    from ReportEngine.nodes.html_generation_node import HTMLGenerationNode

    class DummyLLMClient:
        pass

    node = HTMLGenerationNode(DummyLLMClient())
    report = node._generate_fallback_html({
        "query": "Test <topic>",
        "query_engine_report": "Query finding <script>alert(1)</script>",
        "media_engine_report": "Media finding",
        "insight_engine_report": "Insight finding",
        "forum_logs": "Forum discussion",
    })

    assert "<!DOCTYPE html>" in report
    assert 'id="executive-summary"' in report
    assert 'href="#query-agent-findings"' in report
    assert 'id="query-agent-findings"' in report
    assert "Print / Save as PDF" in report
    assert "Toggle dark mode" in report
    assert "Query finding &lt;script&gt;" in report
    assert "Test &lt;topic&gt;" in report
    assert "Charts are omitted in fallback mode" in report


def test_latest_saved_report_is_retrievable_without_in_memory_task(tmp_path, monkeypatch):
    from types import SimpleNamespace

    output_dir = tmp_path / "final_reports"
    output_dir.mkdir()
    (output_dir / "final_report_old_20261224.html").write_text(
        "<html><body>Old report</body></html>", encoding="utf-8"
    )
    latest_path = output_dir / "final_report_latest_20261225.html"
    latest_path.write_text(
        "<!DOCTYPE html><html><body>Latest saved report</body></html>",
        encoding="utf-8",
    )

    dummy_agent = SimpleNamespace(config=SimpleNamespace(output_dir=str(output_dir)))
    monkeypatch.setattr(report_interface, "report_agent", dummy_agent)
    monkeypatch.setattr(report_interface, "current_task", None)

    response = _make_client().get("/api/report/result/latest")

    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert response.headers["X-Report-Filename"] == latest_path.name
    assert "Latest saved report" in response.get_data(as_text=True)

