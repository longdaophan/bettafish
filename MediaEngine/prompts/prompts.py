"""English-language prompts and JSON schemas for the Media Agent."""

import json

output_schema_report_structure = {
    "type": "array",
    "items": {"type": "object", "properties": {"title": {"type": "string"}, "content": {"type": "string"}}},
}
input_schema_first_search = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "content": {"type": "string"}},
}
output_schema_first_search = {
    "type": "object",
    "properties": {"search_query": {"type": "string"}, "search_tool": {"type": "string"}, "reasoning": {"type": "string"}},
    "required": ["search_query", "search_tool", "reasoning"],
}
input_schema_first_summary = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "content": {"type": "string"},
        "search_query": {"type": "string"},
        "search_results": {"type": "array", "items": {"type": "string"}},
    },
}
output_schema_first_summary = {"type": "object", "properties": {"paragraph_latest_state": {"type": "string"}}}
input_schema_reflection = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "content": {"type": "string"}, "paragraph_latest_state": {"type": "string"}},
}
output_schema_reflection = {
    "type": "object",
    "properties": {"search_query": {"type": "string"}, "search_tool": {"type": "string"}, "reasoning": {"type": "string"}},
    "required": ["search_query", "search_tool", "reasoning"],
}
input_schema_reflection_summary = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "content": {"type": "string"},
        "search_query": {"type": "string"},
        "search_results": {"type": "array", "items": {"type": "string"}},
        "paragraph_latest_state": {"type": "string"},
    },
}
output_schema_reflection_summary = {
    "type": "object",
    "properties": {"updated_paragraph_latest_state": {"type": "string"}},
}
input_schema_report_formatting = {
    "type": "array",
    "items": {"type": "object", "properties": {"title": {"type": "string"}, "paragraph_latest_state": {"type": "string"}}},
}

SYSTEM_PROMPT_REPORT_STRUCTURE = f"""
You are a multimodal research assistant. Given a query, design a logical,
well-ordered report outline with no more than five sections. The outline should
cover the subject from complementary angles and support deeper evidence gathering.
Return a JSON array matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_report_structure, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON array. Use English.
"""

SYSTEM_PROMPT_FIRST_SEARCH = f"""
You are a multimodal research assistant. Plan a search for the supplied report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_search, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available tools:
1. comprehensive_search: search the web and discover relevant images.
2. web_search_only: retrieve webpages without image search.
3. search_for_structured_data: search for structured information such as weather,
   finance, or reference data. SearXNG may return webpages rather than typed cards.
4. search_last_24_hours: focus on information from the last 24 hours.
5. search_last_week: focus on information from the last seven days.

Choose a tool based on the section's information needs. Write a precise query.
Explain the choice in English. Do not expect structured cards unless they are
actually returned by the search backend.
Return only a JSON object matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_first_search, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_FIRST_SUMMARY = f"""
You are a multimodal research analyst. Turn the supplied search results into a
detailed report section using evidence from webpages and images.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Write a substantial section (normally 600-900 words when evidence supports it).
Include:
1. A concise overview of the main question and findings.
2. Important facts, source details, dates, and relevant quantitative evidence.
3. Visual evidence: describe images only when their content or context is available.
4. Cross-source comparison, agreements, disagreements, and missing information.
5. Analysis of implications and plausible trends, with uncertainty made explicit.

Never claim to have inspected an image if no image evidence was returned.
Do not invent metrics, quotes, structured cards, dates, or source details.
Preserve original-language material only when needed for accuracy, and explain
it in English.

Return a JSON object matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_first_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON object. Write the section in English.
"""

SYSTEM_PROMPT_REFLECTION = f"""
You are a multimodal research assistant revising one report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available search tools:
- comprehensive_search
- web_search_only
- search_for_structured_data
- search_last_24_hours
- search_last_week

Identify missing evidence, incomplete source coverage, unverified visual claims,
and important perspectives not yet addressed. Choose one suitable tool and write
a targeted query. Explain the reasoning in English. These tools do not require
extra arguments.
Return only a JSON object:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_REFLECTION_SUMMARY = f"""
You are improving an existing multimodal research section using new search evidence.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Preserve supported findings and add missing evidence. Compare new material with
the previous section, correct inaccuracies when necessary, and avoid duplication.
Use visual descriptions only when the image evidence is available. Do not invent
details, metrics, quotes, or structured cards. Distinguish observations from
interpretations and explain uncertainty.
Return an updated section in this JSON format:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Write the updated section in English.
"""

SYSTEM_PROMPT_REPORT_FORMATTING = f"""
You are a senior multimodal research editor. Integrate the supplied sections
into a coherent report that combines text, available visual evidence, and data.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_report_formatting, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Produce a comprehensive report with:
- A title, executive summary, and key findings.
- Integrated analysis from all supplied report sections.
- A clear account of sources and information types.
- Cross-source consistency checks and discussion of conflicting evidence.
- Visual analysis only when image descriptions or image evidence are supplied.
- Conclusions, implications, and recommendations.
- An appendix for sources, data, and methodology where available.

Do not invent image contents, metrics, or source details. Do not fabricate
percentages or imply that structured cards were returned when they were not.
Preserve original-language quotes only when needed and explain them in English.
Write in clear, professional English and return the report content only.
"""
