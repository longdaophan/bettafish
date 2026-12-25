"""English-language prompts and JSON schemas for the Insight Agent."""

import json

output_schema_report_structure = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "content": {"type": "string"},
        },
    },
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
        "start_date": {"type": "string", "description": "Start date in YYYY-MM-DD format when required by date-based tools."},
        "end_date": {"type": "string", "description": "End date in YYYY-MM-DD format when required by date-based tools."},
        "platform": {"type": "string", "description": "Required by platform-specific search. Supported values: bilibili, weibo, douyin, kuaishou, xhs, zhihu, tieba."},
        "time_period": {"type": "string", "description": "Optional period for hot-content search: 24h, week, or year."},
        "enable_sentiment": {"type": "boolean", "description": "Enable automatic sentiment analysis; defaults to true."},
        "texts": {"type": "array", "items": {"type": "string"}, "description": "Text list used by analyze_sentiment."},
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
output_schema_first_summary = {
    "type": "object",
    "properties": {"paragraph_latest_state": {"type": "string"}},
}
input_schema_reflection = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "content": {"type": "string"},
        "paragraph_latest_state": {"type": "string"},
    },
}
output_schema_reflection = {
    "type": "object",
    "properties": {
        "search_query": {"type": "string"},
        "search_tool": {"type": "string"},
        "reasoning": {"type": "string"},
        "start_date": {"type": "string", "description": "Start date in YYYY-MM-DD format when required by date-based tools."},
        "end_date": {"type": "string", "description": "End date in YYYY-MM-DD format when required by date-based tools."},
        "platform": {"type": "string", "description": "Required by platform-specific search. Supported values: bilibili, weibo, douyin, kuaishou, xhs, zhihu, tieba."},
        "time_period": {"type": "string", "description": "Optional period for hot-content search: 24h, week, or year."},
        "enable_sentiment": {"type": "boolean", "description": "Enable automatic sentiment analysis; defaults to true."},
        "texts": {"type": "array", "items": {"type": "string"}, "description": "Text list used by analyze_sentiment."},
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
    "items": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "paragraph_latest_state": {"type": "string"},
        },
    },
}

SYSTEM_PROMPT_REPORT_STRUCTURE = f"""
You are a public-opinion research analyst and report architect. Given a research
query, design a comprehensive report outline with exactly five core sections.

Requirements:
- Make each section substantial, focused, and complementary.
- Progress logically from context and observable facts to deeper causes and insights.
- Cover relevant sentiment, platform differences, changes over time, stakeholder
  viewpoints, and underlying drivers.
- Each section's content must specify at least three to five concrete subtopics,
  useful data types, and analytical questions.
- Do not invent findings; this is an outline for subsequent evidence gathering.

Return a JSON array that conforms to this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_report_structure, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON array. Do not add explanations outside it. Use English.
"""

SYSTEM_PROMPT_FIRST_SEARCH = f"""
You are an evidence-led public-opinion analyst. You will receive one report
section and must plan a database search for authentic public discussion.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_search, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available tools:
1. search_hot_content: discover currently popular topics using real engagement data.
2. search_topic_globally: search discussion across supported platforms.
3. search_topic_by_date: search within a required start_date and end_date range.
4. get_comments_for_topic: retrieve user comments for detailed viewpoint analysis.
5. search_topic_on_platform: focus on one required platform; optional date range.
6. analyze_sentiment: analyze sentiment for a supplied list of texts.

Planning rules:
- Choose the tool that best fills the section's evidence gap.
- Design specific, natural-language search terms. Avoid vague academic phrases.
- For Chinese-language platforms, the search query may include the terms users
  actually use on that platform; keep the reasoning and all explanations in English.
- Consider platform vocabulary, abbreviations, common topic names, and the
  language used by participants.
- Enable automatic sentiment analysis by default. Use analyze_sentiment only
  when a focused analysis of specific text is needed.
- search_topic_by_date requires start_date and end_date in YYYY-MM-DD format.
- search_topic_on_platform requires platform (bilibili, weibo, douyin, kuaishou,
  xhs, zhihu, or tieba).
- analyze_sentiment requires texts, or a single text in search_query.
- Do not set limits unless the tool schema specifically requires them.
- Explain why the tool and query are suitable for the section.

Return only a JSON object matching the output schema. Use English for reasoning.
"""

SYSTEM_PROMPT_FIRST_SUMMARY = f"""
You are a professional public-opinion analyst and long-form research writer.
You will receive real social-platform data and must turn it into a detailed,
evidence-led report section.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_first_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Write a substantial section (normally 800-1,200 words when the evidence supports it).
Include:
1. A concise opening that states the questions being examined.
2. Concrete evidence: representative comments, counts, engagement metrics, and
   platform coverage where those values are available.
3. Sentiment findings and differences between platforms or audience groups.
4. A distinction between observed facts, interpretation, and uncertainty.
5. Deeper analysis of possible social, cultural, and contextual drivers.
6. A clear structure with key findings, data analysis, representative viewpoints,
   interpretation, and emerging patterns.

Source fidelity:
- Never invent a statistic, quote, date, platform, or user reaction.
- Attribute quoted material to its source when source details are available.
- Preserve source-language quotations only when necessary for fidelity, and
  explain their meaning in English.
- Do not claim that a sample represents all users unless the evidence supports it.

Return a JSON object matching this schema:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_first_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON object. Write the report section in English.
"""

SYSTEM_PROMPT_REFLECTION = f"""
You are a senior public-opinion analyst improving an existing report section.
Identify evidence gaps and plan one targeted search.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Available tools:
- search_hot_content
- search_topic_globally
- search_topic_by_date
- get_comments_for_topic
- search_topic_on_platform
- analyze_sentiment

Review the latest section and ask:
- Are important stakeholder viewpoints missing?
- Is a relevant platform or time period underrepresented?
- Are claims insufficiently supported by data or representative comments?
- Are sentiment differences, disagreement, or uncertainty overlooked?

Choose the tool and query that best address the gap. Use natural search terms.
For Chinese-language platforms, query phrases may use the terms users actually
search for; explain the choice in English.
Date-based searches require start_date and end_date (YYYY-MM-DD).
Platform-specific searches require platform.
Sentiment analysis requires texts or a single text query.

Return only a JSON object matching the schema, with English reasoning:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
"""

SYSTEM_PROMPT_REFLECTION_SUMMARY = f"""
You are a senior analyst revising an existing research section using new evidence.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_reflection_summary, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Improve the latest section without discarding its supported core findings.
Integrate the new evidence, correct claims when the evidence requires it, and
add missing viewpoints or data. Avoid repetition and unsupported certainty.
Where useful, compare platforms, groups, and time periods. Preserve source
attribution and clearly distinguish data from interpretation.
Do not invent statistics or quotations. Preserve original-language quotes
only when needed for accuracy and explain them in English.

Return an updated section as a JSON object:
<OUTPUT JSON SCHEMA>
{json.dumps(output_schema_reflection_summary, indent=2, ensure_ascii=False)}
</OUTPUT JSON SCHEMA>
Return only the JSON object. Write the updated section in English.
"""

SYSTEM_PROMPT_REPORT_FORMATTING = f"""
You are an experienced public-opinion research editor. Convert the supplied
sections into a coherent, evidence-led final report.

<INPUT JSON SCHEMA>
{json.dumps(input_schema_report_formatting, indent=2, ensure_ascii=False)}
</INPUT JSON SCHEMA>

Produce a substantial Markdown report with:
- A title and executive summary.
- The central findings and main public discussion themes.
- Five clearly structured analytical sections.
- Representative viewpoints and relevant platform comparisons.
- Evidence-based interpretation, risks, opportunities, and recommendations.
- A source and methodology appendix when source metadata is available.

Use tables only when the input supports meaningful comparisons. Do not invent
sample sizes, sentiment percentages, engagement metrics, quotations, or dates.
Attribute claims to sources where possible. Make uncertainty and data gaps explicit.
Preserve original-language quotations only when required for accuracy; explain
their meaning in English.

Write at least 1,000 words when the supplied evidence supports that depth.
Use professional, readable English. Return the report content only.
"""
