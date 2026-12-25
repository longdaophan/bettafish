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
    def _render_report_section(title: str, body: str, section_id: str) -> str:
        """Render one escaped source section for the fallback report."""
        return (
            f'<section id="{html.escape(section_id, quote=True)}">'
            f"<h2>{html.escape(title)}</h2>"
            f"<pre>{html.escape(body or '')}</pre></section>"
        )

    def _generate_fallback_html(self, input_data: Dict[str, Any]) -> str:
        """Create a complete, navigable report when HTML generation is unavailable.

        This fallback preserves all supplied agent/forum content, provides a
        table of contents, print-to-PDF and theme controls, and avoids inventing
        charts or metrics from unstructured Markdown source reports.
        """
        self.log_info("Using the fallback HTML report generator.")
        query = str(input_data.get("query") or "Public-opinion analysis")
        query_html = html.escape(query)
        query_report = str(input_data.get("query_engine_report") or "")
        media_report = str(input_data.get("media_engine_report") or "")
        insight_report = str(input_data.get("insight_engine_report") or "")
        forum_logs = str(input_data.get("forum_logs") or "")
        generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        source_sections = (
            ("Query Agent findings", "query-agent-findings", query_report),
            ("Media Agent findings", "media-agent-findings", media_report),
            ("Insight Agent findings", "insight-agent-findings", insight_report),
            ("Forum discussion", "forum-discussion", forum_logs),
        )
        available_sections = [
            (title, section_id, body)
            for title, section_id, body in source_sections
            if body.strip()
        ]
        details = "\n".join(
            self._render_report_section(title, body, section_id)
            for title, section_id, body in available_sections
        )
        if not details:
            details = (
                '<p class="empty-state">No agent report content was supplied. '
                "Run the research agents and generate the report again.</p>"
            )

        toc_items = [
            '<li><a href="#executive-summary">Executive Summary</a></li>'
        ]
        toc_items.extend(
            f'<li><a href="#{section_id}">{html.escape(title)}</a></li>'
            for title, section_id, _body in available_sections
        )
        toc_items.append('<li><a href="#conclusions">Conclusions and Next Steps</a></li>')
        toc_html = "\n".join(toc_items)

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{query_html} - Research Report</title>
  <style>
    :root {{
      color-scheme: light;
      --page: #f3f5f8;
      --surface: #ffffff;
      --section: #fcfdff;
      --text: #202b3c;
      --muted: #69778a;
      --border: #e4eaf1;
      --accent: #315f91;
    }}
    :root[data-theme="dark"] {{
      color-scheme: dark;
      --page: #111827;
      --surface: #1b2636;
      --section: #202e40;
      --text: #e5edf7;
      --muted: #aab8ca;
      --border: #35465c;
      --accent: #9bc7fa;
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.65;
      color: var(--text);
      max-width: 1160px;
      margin: 0 auto;
      padding: 28px 20px;
      background: var(--page);
    }}
    main {{
      background: var(--surface);
      padding: clamp(22px, 4vw, 48px);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: 0 8px 32px rgba(20, 35, 55, .08);
    }}
    h1 {{ color: var(--text); line-height: 1.2; overflow-wrap: anywhere; }}
    h2 {{ margin: 0 0 14px; color: var(--text); }}
    a {{ color: var(--accent); }}
    .toolbar {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 22px; }}
    .toolbar button {{
      border: 1px solid var(--border); border-radius: 7px; padding: 9px 14px;
      color: var(--text); background: var(--section); cursor: pointer;
    }}
    .metadata, .executive-summary {{
      padding: 16px 18px; background: var(--section);
      border: 1px solid var(--border); border-left: 4px solid var(--accent);
      border-radius: 7px; margin: 24px 0;
    }}
    nav {{ padding: 18px 22px; border: 1px solid var(--border); border-radius: 8px; }}
    nav ol {{ margin: 10px 0 0; padding-left: 22px; }}
    nav li {{ margin: 5px 0; }}
    section {{
      margin: 26px 0; padding: 20px 22px;
      border: 1px solid var(--border); border-radius: 8px;
      background: var(--section); scroll-margin-top: 16px;
    }}
    pre {{
      white-space: pre-wrap; overflow-wrap: anywhere; font: inherit;
      margin: 0; color: var(--text);
    }}
    .notice, .empty-state {{ color: var(--muted); }}
    footer {{ margin-top: 42px; color: var(--muted); font-size: .9rem; }}
    @media print {{
      body {{ max-width: none; background: #fff; padding: 0; color: #111; }}
      main {{ box-shadow: none; border: 0; padding: 0; }}
      .toolbar {{ display: none; }}
      section, nav {{ break-inside: avoid; }}
    }}
  </style>
</head>
<body>
<main>
  <div class="toolbar" aria-label="Report actions">
    <button type="button" onclick="window.print()">Print / Save as PDF</button>
    <button type="button" id="themeToggle" onclick="toggleTheme()">Toggle dark mode</button>
  </div>
  <h1>{query_html}</h1>
  <div class="metadata">
    <strong>Generated:</strong> {generated_at}<br>
    <strong>Sources:</strong> Query Agent, Media Agent, Insight Agent, Forum Engine<br>
    <strong>Report type:</strong> Consolidated research report
  </div>
  <nav aria-label="Table of contents">
    <h2>Contents</h2>
    <ol>{toc_html}</ol>
  </nav>
  <section id="executive-summary" class="executive-summary">
    <h2>Executive Summary</h2>
    <p>This report preserves the available research findings and discussion from
    the analysis agents. Review each source section for evidence, context,
    limitations, and implications. This fallback does not add conclusions
    beyond the supplied agent outputs.</p>
    <p class="notice">Charts are omitted in fallback mode because the supplied
    agent reports are unstructured text; no numerical values are inferred.</p>
  </section>
  {details}
  <section id="conclusions">
    <h2>Conclusions and Next Steps</h2>
    <p>Validate key claims against the source material above. Where evidence is
    incomplete or conflicting, record the uncertainty and investigate further
    instead of assuming a single conclusion.</p>
  </section>
  <footer>Generated automatically by BettaFish Report Engine · {generated_at}</footer>
</main>
<script>
  function toggleTheme() {{
    const root = document.documentElement;
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = next;
  }}
</script>
</body>
</html>"""

