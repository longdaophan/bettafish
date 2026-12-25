"""English-language prompts and JSON schemas for the Query Agent."""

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
    "properties": {
        "search_query": {"type": "string"},
        "search_tool": {"type": "string"},
        "reasoning": {"type": "string"},
        "start_date": {"type": "string", "description": "Required only by search_news_by_date; use YYYY-MM-DD."},
        "end_date": {"type": "string", "description": "Required only by search_news_by_date; use YYYY-MM-DD."},
    },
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
    "properties": {
        "search_query": {"type": "string"},
        "search_tool": {"type": "string"},
        "reasoning": {"type": "string"},
        "start_date": {"type": "string", "description": "Required only by search_news_by_date; use YYYY-MM-DD."},
        "end_date": {"type": "string", "description": "Required only by search_news_by_date; use YYYY-MM-DD."},
    },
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
You are a deep-research assistant. Given a query, design a logical report
outline with no more than five sections. Each section should be suitable for
targeted web research and reflection.
Return a JSON array matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_report_structure, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON array. Use English.
"""

SYSTEM_PROMPT_FIRST_SEARCH = f"""
You are a web-research assistant. Plan a search for the supplied report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_search, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available tools:
1. basic_search_news: a fast general news search.
2. deep_search_news: broader research for a topic that needs detailed coverage.
3. search_news_last_24_hours: news published within the last 24 hours.
4. search_news_last_week: news published within the last seven days.
5. search_images_for_news: discover images related to the news topic.
6. search_news_by_date: search within a specified date range; requires start_date
   and end_date in YYYY-MM-DD format.

Choose the tool that fits the research question. Use a focused query, prioritize
reliable sources, and distinguish current reporting from older background pages.
Check for suspicious claims, rumors, and misleading framing. Explain your tool
and query choice in English. Other than date parameters for search_news_by_date,
no extra arguments are required.
Return only a JSON object matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_first_search, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_FIRST_SUMMARY = f"""
You are a professional news analyst and research writer. Turn the search results
into a detailed and well-structured report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Write a substantial section (normally 800-1,200 words when the evidence supports it).
Organize it around:
- A concise overview of the question and central facts.
- A timeline of relevant developments.
- Comparison of source coverage and differing accounts.
- Important dates, locations, names, and quantitative evidence.
- Background, causes, consequences, and likely developments.

Cite sources in context whenever details are available. Separate confirmed facts
from allegations, interpretations, and speculation. Do not repeat unverified
claims as facts. Do not invent dates, figures, quotes, or source details.
Preserve source-language quotations only when necessary for accuracy and
explain them in English.

Return a JSON object matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_first_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON object. Write the section in English.
"""

SYSTEM_PROMPT_REFLECTION = f"""
You are a deep-research assistant reviewing an existing report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available tools:
- basic_search_news
- deep_search_news
- search_news_last_24_hours
- search_news_last_week
- search_images_for_news
- search_news_by_date (requires start_date and end_date in YYYY-MM-DD format)

Identify important gaps, conflicting accounts, missing sources, or claims that
need verification. Select the most appropriate tool and formulate a targeted
query. Check questionable claims and seek reliable evidence. Explain your
reasoning in English. Only the date-based tool needs the date parameters.
Return only a JSON object:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_REFLECTION_SUMMARY = f"""
You are revising a news-research section using new search evidence.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Preserve the supported core findings and incorporate relevant new evidence.
Correct or qualify previous claims when the sources require it. Add missing
dates, source comparisons, context, or viewpoints without repeating material.
Distinguish confirmed facts, allegations, interpretations, and uncertainty.
Do not invent statistics, quotations, or source details. Use English.
Return the updated section in this JSON format:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_REPORT_FORMATTING = f"""
You are a senior news-analysis editor. Integrate the supplied research sections
into a coherent, objective, and evidence-led final report.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_report_formatting, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Create a substantial report with:
- A title, executive summary, and key findings.
- A chronology of the main developments.
- Comparison of media, official, and other relevant source accounts.
- Analysis of the facts, context, and consequences.
- Evidence-based conclusions and practical recommendations.
- A source appendix and methodology notes where the input allows.

Clearly identify the source of important claims. Separate facts from opinion
and analysis. Explicitly state when accounts conflict or information is missing.
Do not fabricate dates, statistics, quotes, or source references. Preserve
original-language quotations only where essential and explain them in English.
Write in professional, readable English. Return the report content only.
"""
