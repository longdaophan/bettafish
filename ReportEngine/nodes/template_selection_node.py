"""Select the best available English report template."""

import json
import os
from typing import Any, Dict, List, Optional

from .base_node import BaseNode
from ..prompts import SYSTEM_PROMPT_TEMPLATE_SELECTION


class TemplateSelectionNode(BaseNode):
    """Choose a report template from the files in the template directory."""

    def __init__(self, llm_client, template_dir: str = "ReportEngine/report_template"):
        super().__init__(llm_client, "TemplateSelectionNode")
        self.template_dir = template_dir

    def run(self, input_data: Dict[str, Any], **kwargs) -> Dict[str, Any]:
        """Select an appropriate template for the research query and evidence."""
        query = input_data.get("query", "")
        reports = input_data.get("reports", [])
        forum_logs = input_data.get("forum_logs", "")

        available_templates = self._get_available_templates()
        if not available_templates:
            self.log_info("No predefined templates found; using the built-in fallback.")
            return self._get_fallback_template()

        try:
            result = self._llm_template_selection(
                query, reports, forum_logs, available_templates
            )
            if result:
                return result
        except Exception as exc:
            self.log_error(f"LLM template selection failed: {exc}")

        return self._get_fallback_template(available_templates)

    def _llm_template_selection(
        self,
        query: str,
        reports: List[Any],
        forum_logs: str,
        available_templates: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Ask the LLM to choose one of the available templates."""
        self.log_info("Selecting a report template with the LLM.")
        template_list = "\n".join(
            f"- {item['name']}: {item['description']}"
            for item in available_templates
        )

        report_parts = []
        for index, report in enumerate(reports, start=1):
            if isinstance(report, dict):
                report_content = report.get("content", str(report))
            elif hasattr(report, "content"):
                report_content = report.content
            else:
                report_content = str(report)
            if len(report_content) > 1000:
                report_content = report_content[:1000] + "... (truncated)"
            report_parts.append(f"Report {index}:\n{report_content}")

        reports_summary = (
            "\n\n=== Agent report summaries ===\n" + "\n\n".join(report_parts)
            if report_parts else ""
        )

        if forum_logs and forum_logs.strip():
            forum_summary = forum_logs
            if len(forum_summary) > 800:
                forum_summary = forum_summary[:800] + "... (truncated)"
            forum_summary = "\n\n=== Forum discussion summary ===\n" + forum_summary
        else:
            forum_summary = ""

        user_message = f"""Research query:
{query}

Number of agent reports: {len(reports)}
Forum discussion available: {"yes" if forum_logs else "no"}
{reports_summary}{forum_summary}

Available templates:
{template_list}

Select the single best template for this query and evidence. Return the exact
template name from the list, without adding or changing its filename.
Explain the reason briefly in English."""

        response = self.llm_client.invoke(
            SYSTEM_PROMPT_TEMPLATE_SELECTION, user_message
        )
        if not response or not response.strip():
            self.log_error("The LLM returned an empty template-selection response.")
            return None

        self.log_info(f"Raw LLM response: {response}")
        try:
            parsed = json.loads(self._clean_llm_response(response))
            requested_name = str(parsed.get("template_name", "")).strip()
            for template in available_templates:
                if requested_name == template["name"] or requested_name == template["filename"]:
                    self.log_info(f"Selected template: {template['name']}")
                    return {
                        "template_name": template["name"],
                        "template_content": template["content"],
                        "selection_reason": parsed.get(
                            "selection_reason", "Selected by the LLM."
                        ),
                    }
            self.log_error(f"The selected template does not exist: {requested_name}")
            return None
        except json.JSONDecodeError as exc:
            self.log_error(f"Could not parse the template-selection JSON: {exc}")
            return self._extract_template_from_text(response, available_templates)

    @staticmethod
    def _clean_llm_response(response: str) -> str:
        """Remove optional Markdown fences from an LLM JSON response."""
        value = response.strip()
        if value.startswith("```json"):
            value = value[len("```json"):]
            if "```" in value:
                value = value.split("```", 1)[0]
        elif value.startswith("```"):
            value = value[3:]
            if "```" in value:
                value = value.split("```", 1)[0]
        return value.strip()

    def _extract_template_from_text(
        self, response: str, available_templates: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Recover a template selection from a non-JSON response."""
        self.log_info("Attempting to recover a template name from the response.")
        for template in available_templates:
            if template["name"] in response or template["filename"] in response:
                return {
                    "template_name": template["name"],
                    "template_content": template["content"],
                    "selection_reason": "Recovered from the LLM response.",
                }
        return None

    def _get_available_templates(self) -> List[Dict[str, Any]]:
        """Load all Markdown templates from the configured directory."""
        templates = []
        if not os.path.exists(self.template_dir):
            self.log_error(f"Template directory does not exist: {self.template_dir}")
            return templates

        for filename in sorted(os.listdir(self.template_dir)):
            if not filename.lower().endswith(".md"):
                continue
            template_path = os.path.join(self.template_dir, filename)
            try:
                with open(template_path, "r", encoding="utf-8") as stream:
                    template_content = stream.read()
                template_name = os.path.splitext(filename)[0]
                templates.append({
                    "name": template_name,
                    "filename": filename,
                    "path": template_path,
                    "content": template_content,
                    "description": self._extract_template_description(template_name),
                })
            except Exception as exc:
                self.log_error(f"Could not read template {filename}: {exc}")
        return templates

    @staticmethod
    def _extract_template_description(template_name: str) -> str:
        """Describe an English template based on its stable filename."""
        descriptions = {
            "enterprise_brand_reputation_analysis":
                "Comprehensive assessment of brand reputation, image, and health.",
            "market_competitive_landscape_analysis":
                "Comparison of competitors, market visibility, customer feedback, and positioning.",
            "periodic_public_opinion_monitoring":
                "Recurring weekly or monthly monitoring of topics, metrics, and risk signals.",
            "policy_or_industry_development_analysis":
                "Analysis of policy or industry developments and their potential impact.",
            "public_hot_topic_event_analysis":
                "Analysis of widely discussed public events, cultural trends, and relevance.",
            "crisis_and_incident_reputation_report":
                "Evidence-led assessment of urgent incidents and response options.",
        }
        return descriptions.get(template_name, "General-purpose research report template.")

    def _get_fallback_template(
        self,
        available_templates: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Select a real available template when LLM selection fails.

        The previous fallback returned an empty template even when all six
        predefined templates were present. That silently discarded the
        application's report structure whenever template selection failed.
        """
        templates = available_templates or []
        preferred_name = "public_hot_topic_event_analysis"
        selected = next(
            (item for item in templates if item.get("name") == preferred_name),
            None,
        )
        if selected is None and templates:
            selected = templates[0]

        if selected is not None:
            self.log_info(
                f"Using available fallback template: {selected['name']}"
            )
            return {
                "template_name": selected["name"],
                "template_content": selected["content"],
                "selection_reason": (
                    "Template selection did not produce a valid choice; "
                    "the available public hot-topic template was used as a "
                    "deterministic fallback."
                    if selected["name"] == preferred_name
                    else "Template selection did not produce a valid choice; "
                         "the first available template was used as a fallback."
                ),
            }

        self.log_info("No template files are available; using the built-in default.")
        return {
            "template_name": "default_report_template",
            "template_content": (
                "# Research Analysis Report\n\n"
                "## Executive Summary\n"
                "Summarize the evidence and key findings for the research query.\n\n"
                "## Analysis\n"
                "Integrate the available agent findings and forum discussion.\n\n"
                "## Conclusions and Recommendations\n"
                "State evidence-backed conclusions, limitations, and next steps.\n"
            ),
            "selection_reason": (
                "No predefined template files were available; a built-in "
                "general-purpose report structure was used."
            ),
        }
