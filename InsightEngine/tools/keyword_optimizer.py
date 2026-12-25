"""
Keyword optimization middleware.

The optimizer uses the shared LiteLLM endpoint when configured. If no API
credential is available, it falls back to local keyword extraction instead
of preventing the Insight Engine from importing.
"""

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from openai import OpenAI

# Add the project root so the shared application config can be imported.
project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Prefer this checkout's config.py even if Streamlit was launched from another
# project directory while reusing its virtual environment.
if project_root in sys.path:
    sys.path.remove(project_root)
sys.path.insert(0, project_root)
from config import (
    KEYWORD_OPTIMIZER_API_KEY,
    KEYWORD_OPTIMIZER_BASE_URL,
    KEYWORD_OPTIMIZER_MODEL_NAME,
)

# Add the shared retry utility directory.
current_dir = os.path.dirname(os.path.abspath(__file__))
root_dir = os.path.dirname(os.path.dirname(current_dir))
utils_dir = os.path.join(root_dir, "utils")
if utils_dir not in sys.path:
    sys.path.append(utils_dir)

from retry_helper import SEARCH_API_RETRY_CONFIG, with_graceful_retry


@dataclass
class KeywordOptimizationResponse:
    """Result returned by the keyword optimizer."""

    original_query: str
    optimized_keywords: List[str]
    reasoning: str
    success: bool
    error_message: str = ""


class KeywordOptimizer:
    """Optimize generated search terms for social-media database queries."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
    ):
        self.api_key = api_key or KEYWORD_OPTIMIZER_API_KEY
        self.base_url = base_url or KEYWORD_OPTIMIZER_BASE_URL
        self.model = model_name or KEYWORD_OPTIMIZER_MODEL_NAME

        # Do not raise during module import: other Insight Engine tools must
        # remain usable even when keyword optimization has no credentials.
        self.client = (
            OpenAI(api_key=self.api_key, base_url=self.base_url)
            if self.api_key
            else None
        )

    def optimize_keywords(
        self,
        original_query: str,
        context: str = "",
    ) -> KeywordOptimizationResponse:
        """Optimize a query, falling back to local extraction on any failure."""
        print(f"Keyword optimizer: processing query '{original_query}'")

        try:
            system_prompt = self._build_system_prompt()
            user_prompt = self._build_user_prompt(original_query, context)
            response = self._call_qwen_api(system_prompt, user_prompt)

            if response.get("success"):
                content = response.get("content") or ""
                try:
                    if content.strip().startswith("{"):
                        parsed = json.loads(content)
                        keywords = parsed.get("keywords", [])
                        reasoning = parsed.get("reasoning", "")
                    else:
                        keywords = self._extract_keywords_from_text(content)
                        reasoning = content

                    validated = self._validate_keywords(keywords)
                    if not validated:
                        raise ValueError("The model returned no valid keywords.")

                    print(f"Keyword optimization succeeded: {len(validated)} keywords")
                    return KeywordOptimizationResponse(
                        original_query=original_query,
                        optimized_keywords=validated,
                        reasoning=reasoning,
                        success=True,
                    )
                except Exception as exc:
                    fallback = self._fallback_keyword_extraction(original_query)
                    return KeywordOptimizationResponse(
                        original_query=original_query,
                        optimized_keywords=fallback,
                        reasoning="The model response could not be parsed; local extraction was used.",
                        success=True,
                        error_message=str(exc),
                    )

            fallback = self._fallback_keyword_extraction(original_query)
            error = response.get("error", "Keyword optimization is unavailable.")
            return KeywordOptimizationResponse(
                original_query=original_query,
                optimized_keywords=fallback,
                reasoning="Local keyword extraction was used.",
                success=True,
                error_message=error,
            )

        except Exception as exc:
            fallback = self._fallback_keyword_extraction(original_query)
            return KeywordOptimizationResponse(
                original_query=original_query,
                optimized_keywords=fallback,
                reasoning="Local keyword extraction was used after an unexpected error.",
                success=True,
                error_message=str(exc),
            )

    def _build_system_prompt(self) -> str:
        """Build the keyword-optimization prompt."""
        return """You are an expert in social-media search and public-opinion data.
Convert the supplied search query into concise terms that real people are
likely to use when discussing the same subject online.

Requirements:
1. Keep the keywords close to the original topic and preserve important names.
2. Prefer natural, commonly used expressions over formal or academic wording.
3. Return between 5 and 20 distinct keywords when possible.
4. Each keyword should be a single searchable phrase, not a sentence.
5. Preserve the language of the source query when that is appropriate for the
   target community or database.

Return valid JSON only, using this structure:
{
  "keywords": ["keyword 1", "keyword 2"],
  "reasoning": "Briefly explain the selection."
}"""

    def _build_user_prompt(self, original_query: str, context: str) -> str:
        prompt = (
            "Optimize the following query into searchable social-media keywords."
            f"\n\nOriginal query: {original_query}"
        )
        if context:
            prompt += f"\n\nContext: {context}"
        return prompt

    @with_graceful_retry(
        SEARCH_API_RETRY_CONFIG,
        default_return={
            "success": False,
            "error": "The keyword optimization service is temporarily unavailable.",
        },
    )
    def _call_qwen_api(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> Dict[str, Any]:
        """Call the configured OpenAI-compatible LiteLLM endpoint."""
        if self.client is None:
            return {
                "success": False,
                "error": (
                    "No keyword-optimizer API key is configured. "
                    "Set LITELLM_API_KEY or KEYWORD_OPTIMIZER_API_KEY."
                ),
            }

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.7,
            )
            if response.choices:
                content = response.choices[0].message.content or ""
                return {"success": True, "content": content}
            return {"success": False, "error": "The API returned an empty response."}
        except Exception as exc:
            return {"success": False, "error": f"API call failed: {exc}"}

    def _extract_keywords_from_text(self, text: str) -> List[str]:
        """Extract likely keywords from a non-JSON model response."""
        candidates: List[str] = []
        for line in text.splitlines():
            line = line.strip()
            if ":" in line:
                line = line.split(":", 1)[1]
            candidates.extend(re.split(r"[,，、;；|]+", line))

        if not candidates:
            candidates = re.findall(r'["“](.+?)["”]', text)

        return self._validate_keywords(candidates)

    def _validate_keywords(self, keywords: List[str]) -> List[str]:
        """Normalize and de-duplicate model-generated keywords."""
        validated: List[str] = []
        seen = set()

        if not isinstance(keywords, list):
            return validated

        for keyword in keywords:
            if not isinstance(keyword, str):
                continue
            cleaned = keyword.strip().strip("\"'“”")
            if not cleaned or len(cleaned) > 80:
                continue
            normalized = cleaned.casefold()
            if normalized in seen:
                continue
            seen.add(normalized)
            validated.append(cleaned)
            if len(validated) >= 20:
                break

        return validated

    def _fallback_keyword_extraction(self, original_query: str) -> List[str]:
        """Extract basic search terms locally without requiring an LLM."""
        tokens = re.split(r"[\s,，。！？!?;；:：、|/]+", original_query or "")
        keywords: List[str] = []
        seen = set()

        for token in tokens:
            cleaned = token.strip()
            normalized = cleaned.casefold()
            if len(cleaned) < 2 or normalized in seen:
                continue
            seen.add(normalized)
            keywords.append(cleaned)
            if len(keywords) >= 20:
                break

        if not keywords and original_query:
            keywords = [original_query.strip()[:80]]
        return keywords


# Safe to create at import time: a missing credential disables only this
# optional optimization feature, not the entire Insight Engine.
keyword_optimizer = KeywordOptimizer()
