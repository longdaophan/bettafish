#!/usr/bin/env python3
"""Extract trending-topic keywords and summaries for MindSpider."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

from openai import OpenAI

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(REPOSITORY_ROOT / ".env")
except ImportError:
    pass

try:
    import config
except ImportError as exc:
    raise ImportError("Could not import the repository-root config.py file.") from exc


class TopicExtractor:
    """Extract English topic keywords and a neutral news summary."""

    def __init__(self):
        """Initialize the extractor through the shared LiteLLM gateway."""
        api_key = (
            os.getenv("MINDSPIDER_API_KEY")
            or os.getenv("QUERY_ENGINE_API_KEY")
            or os.getenv("LITELLM_API_KEY")
            or getattr(config, "QUERY_ENGINE_API_KEY", "")
            or getattr(config, "DEEPSEEK_API_KEY", "")
        )
        base_url = (
            os.getenv("MINDSPIDER_BASE_URL")
            or os.getenv("QUERY_ENGINE_BASE_URL")
            or os.getenv("LITELLM_BASE_URL")
            or getattr(config, "QUERY_ENGINE_BASE_URL", "")
            or "https://litellm.toiraovat.com:404/"
        )
        self.model = (
            os.getenv("MINDSPIDER_MODEL_NAME")
            or os.getenv("QUERY_ENGINE_MODEL_NAME")
            or os.getenv("BETTAFISH_MODEL")
            or getattr(config, "QUERY_ENGINE_MODEL_NAME", "")
            or "glm-4.5-flash"
        )
        if not api_key:
            raise ValueError(
                "Set LITELLM_API_KEY or QUERY_ENGINE_API_KEY in the repository .env file."
            )
        self.client = OpenAI(api_key=api_key, base_url=base_url)

    def extract_keywords_and_summary(
        self, news_list: List[Dict], max_keywords: int = 100
    ) -> Tuple[List[str], str]:
        """Extract keywords and an English summary from the supplied news items."""
        if not news_list:
            return [], "No trending news was collected today."

        news_text = self._build_news_summary(news_list)
        prompt = self._build_analysis_prompt(news_text, max_keywords)
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a professional news analyst. Extract representative "
                            "keywords and write an objective, concise analysis summary "
                            "in English only. Return valid JSON."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                max_tokens=2048,
                temperature=0.3,
            )
            result_text = response.choices[0].message.content or ""
            keywords, summary = self._parse_analysis_result(result_text)
            print(f"Extracted {len(keywords)} keywords and generated the news summary.")
            return keywords[:max_keywords], summary
        except Exception as exc:
            print(f"Topic extraction failed: {exc}")
            fallback_keywords = self._extract_simple_keywords(news_list)
            fallback_summary = (
                f"Collected {len(news_list)} trending news items across multiple platforms today."
            )
            return fallback_keywords[:max_keywords], fallback_summary

    @staticmethod
    def _build_news_summary(news_list: List[Dict]) -> str:
        """Build a compact, numbered list of news titles."""
        news_items = []
        for index, news in enumerate(news_list, start=1):
            title = str(news.get("title") or "Untitled")
            source = str(news.get("source_platform") or news.get("source") or "Unknown")
            title = re.sub(r"[#@]", "", title).strip()
            news_items.append(f"{index}. [{source}] {title}")
        return "\n".join(news_items)

    @staticmethod
    def _build_analysis_prompt(news_text: str, max_keywords: int) -> str:
        """Build the English-language topic extraction prompt."""
        news_count = len(news_text.splitlines())
        return f"""Analyze the following {news_count} trending news items.

News items:
{news_text}

Task 1: Extract up to {max_keywords} representative keywords. Prefer topics with
substantial public interest and avoid terms that are too broad or too narrow.

Task 2: Write an objective 150-300 word summary of the main themes, public
concerns, and social trends reflected by the stories.

Return valid JSON only:
{{
  "keywords": ["keyword 1", "keyword 2", "keyword 3"],
  "summary": "English-language analysis summary..."
}}
Do not include any text outside the JSON object.
"""

    @staticmethod
    def _clean_keywords(values) -> List[str]:
        """Normalize a model-provided keyword list."""
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            return []
        cleaned = []
        for value in values:
            keyword = str(value).strip().strip(",;")
            if keyword and len(keyword) > 1 and keyword not in cleaned:
                cleaned.append(keyword)
        return cleaned

    def _parse_analysis_result(self, result_text: str) -> Tuple[List[str], str]:
        """Parse JSON returned by the model, with a conservative fallback."""
        try:
            fence = chr(96) * 3
            pattern = re.escape(fence) + r"(?:json)?\s*(.*?)\s*" + re.escape(fence)
            match = re.search(pattern, result_text, re.DOTALL | re.IGNORECASE)
            candidate = match.group(1) if match else result_text.strip()
            if not candidate.startswith("{"):
                start, end = candidate.find("{"), candidate.rfind("}")
                if start >= 0 and end > start:
                    candidate = candidate[start : end + 1]
            data = json.loads(candidate)
            keywords = self._clean_keywords(data.get("keywords", []))
            summary = str(data.get("summary") or "").strip()
            if len(summary) < 10:
                summary = "Today's trending news covers a range of public-interest topics."
            return keywords, summary
        except Exception as exc:
            print(f"Could not parse the model response as JSON: {exc}")
            return self._manual_parse_result(result_text)

    def _manual_parse_result(self, text: str) -> Tuple[List[str], str]:
        """Recover JSON-like keyword and summary fields from malformed output."""
        keyword_match = re.search(
            r'"keywords"\s*:\s*\[(.*?)\]', text, re.DOTALL | re.IGNORECASE
        )
        keywords = (
            re.findall(r'"([^"]+)"', keyword_match.group(1))
            if keyword_match
            else []
        )
        summary_match = re.search(
            r'"summary"\s*:\s*"(.+?)"\s*[,}]', text, re.DOTALL | re.IGNORECASE
        )
        summary = summary_match.group(1).strip() if summary_match else ""
        if len(summary) < 10:
            summary = "Today's trending news covers a range of public-interest topics."
        return self._clean_keywords(keywords), summary

    def _extract_simple_keywords(self, news_list: List[Dict]) -> List[str]:
        """Extract a small set of English keywords from titles as a fallback."""
        keywords = []
        for news in news_list:
            title = str(news.get("title") or "")
            for word in re.findall(r"[A-Za-z][A-Za-z0-9'-]{2,}", title):
                candidate = word.lower()
                if candidate not in keywords:
                    keywords.append(candidate)
        return keywords[:10]

    def get_search_keywords(self, keywords: List[str], limit: int = 10) -> List[str]:
        """Normalize and limit keywords for downstream search."""
        normalized = []
        for keyword in keywords:
            item = str(keyword).strip()
            if len(item) > 1 and len(item) < 80 and item not in normalized and not item.isdigit():
                normalized.append(item)
        return normalized[:limit]


if __name__ == "__main__":
    extractor = TopicExtractor()
    sample_news = [
        {"title": "AI technology development accelerates", "source_platform": "Technology"},
        {"title": "Market and equity analysis", "source_platform": "Finance"},
        {"title": "Latest entertainment updates", "source_platform": "Entertainment"},
    ]
    extracted, summary = extractor.extract_keywords_and_summary(sample_news)
    print(f"Extracted keywords: {extracted}")
    print(f"News summary: {summary}")
    print(f"Search keywords: {extractor.get_search_keywords(extracted)}")
