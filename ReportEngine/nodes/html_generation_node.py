"""Generate an English HTML report from the agent findings."""

import html
import json
from datetime import datetime
from typing import Any, Dict

from ..prompts import (
    SYSTEM_PROMPT_HTML_GENERATION,
)
from ..state import ReportState
from .base_node import BaseNode


class HTMLGenerationNode(BaseNode):
    """Generate, clean, and store the final HTML report."""

    def __init__(self, llm_client):
        super().__init__(llm_client, "HTMLGenerationNode")

    def run(self, input_data: Dict[str, Any], **kwargs) -> str:
        """Generate an HTML report using the selected template and agent inputs."""
        self.log_info("Starting HTML report generation.")
        llm_input = {
            "query": input_data.get("query", ""),
            "query_engine_report": input_data.get("query_engine_report", ""),
            "media_engine_report": input_data.get("media_engine_report", ""),
            "insight_engine_report": input_data.get("insight_engine_report", ""),
            "forum_logs": input_data.get("forum_logs", ""),
            "selected_template": input_data.get("selected_template", ""),
        }

        try:
            message = json.dumps(llm_input, ensure_ascii=False, indent=2)
            response = self.llm_client.invoke(SYSTEM_PROMPT_HTML_GENERATION, message)
            result = self.process_output(response or "")
            if result.strip():
                self.log_info("HTML report generation completed.")
                return result
            self.log_error("The HTML response was empty; using the fallback report.")
        except Exception as exc:
            self.log_error(f"HTML report generation failed: {exc}")
        return self._generate_fallback_html(input_data)

    def mutate_state(self, input_data: Dict[str, Any], state: ReportState, **kwargs) -> ReportState:
        """Add generated HTML to the report state and mark it complete."""
        state.html_content = self.run(input_data, **kwargs)
        state.mark_completed()
        return state

    def process_output(self, output: str) -> str:
        """Extract the HTML document from the model response."""
        self.log_info(f"Processing HTML response ({len(output)} characters).")
        value = (output or "").strip()
        if value.startswith("```html"):
            value = value[len("```html"):]
            if value.endswith("```"):
                value = value[:-3]
        elif value.startswith("```") and value.endswith("```"):
            value = value[3:-3]
        return value.strip()

    @staticmethod
    def _render_report_section(title: str, body: str) -> str:
        """Render an escaped text section for the fallback report."""
        return (
            f"<section><h2>{html.escape(title)}</h2>"
            f"<pre>{html.escape(body or '')}</pre></section>"
        )

    def _generate_fallback_html(self, input_data: Dict[str, Any]) -> str:
        """Create a readable English HTML report when the LLM is unavailable."""
        self.log_info("Using the fallback HTML report generator.")
        query = str(input_data.get("query") or "Public-opinion analysis")
        query_html = html.escape(query)
        query_report = str(input_data.get("query_engine_report") or "")
        media_report = str(input_data.get("media_engine_report") or "")
        insight_report = str(input_data.get("insight_engine_report") or "")
        forum_logs = str(input_data.get("forum_logs") or "")
        generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        sections = []
        for title, body in (
            ("Query Agent findings", query_report),
            ("Media Agent findings", media_report),
            ("Insight Agent findings", insight_report),
            ("Forum discussion", forum_logs),
        ):
            if body.strip():
                sections.append(self._render_report_section(title, body))

        details = "\n".join(sections) or (
            "<p>No agent report content was supplied. Run the research agents "
            "and generate the report again.</p>"
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{query_html} - Research Report</title>
  <style>
    :root {{ color-scheme: light; }}
    body {{
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.65;
      color: #202b3c;
      max-width: 1100px;
      margin: 0 auto;
      padding: 28px 20px;
      background: #f3f5f8;
    }}
    main {{
      background: #fff;
      padding: clamp(22px, 4vw, 48px);
      border-radius: 12px;
      box-shadow: 0 8px 32px rgba(20, 35, 55, .08);
    }}
    h1 {{ color: #15243a; line-height: 1.2; }}
    h2 {{ margin-top: 34px; color: #243d5a; }}
    .metadata {{
      padding: 16px 18px;
      background: #f3f7fb;
      border-left: 4px solid #4378ad;
      border-radius: 6px;
      margin: 24px 0;
    }}
    section {{
      margin: 26px 0;
      padding: 18px 20px;
      border: 1px solid #e4eaf1;
      border-radius: 8px;
      background: #fcfdff;
    }}
    pre {{ white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }}
    footer {{ margin-top: 42px; color: #69778a; font-size: .9rem; }}
    @media print {{
      body {{ background: #fff; padding: 0; }}
      main {{ box-shadow: none; }}
    }}
  </style>
</head>
<body>
<main>
  <h1>{query_html}</h1>
  <div class="metadata">
    <strong>Generated:</strong> {generated_at}<br>
    <strong>Sources:</strong> Query Agent, Media Agent, Insight Agent, Forum Engine<br>
    <strong>Report type:</strong> Consolidated research report
  </div>
  <h2>Executive Summary</h2>
  <p>This report consolidates the available research findings and discussion
  from the analysis agents. Review each section for its evidence, source context,
  limitations, and implications. This fallback report does not add findings
  beyond the supplied agent outputs.</p>
  {details}
  <h2>Conclusions and Next Steps</h2>
  <p>Use the source material above to validate key claims and decide which
  findings require further investigation. Where evidence is incomplete or
  conflicting, record the uncertainty rather than assuming a single conclusion.</p>
  <footer>Generated automatically by BettaFish Report Engine · {generated_at}</footer>
</main>
</body>
</html>"""
