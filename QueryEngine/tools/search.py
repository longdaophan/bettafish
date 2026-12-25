"""SearXNG-backed search tools compatible with BettaFish QueryEngine."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests


@dataclass
class SearchResult:
    title: str
    url: str
    content: str
    score: Optional[float] = None
    raw_content: Optional[str] = None
    published_date: Optional[str] = None


@dataclass
class ImageResult:
    url: str
    description: Optional[str] = None


@dataclass
class TavilyResponse:
    """Preserve the QueryEngine response shape; SearXNG has no answer field."""
    query: str
    answer: Optional[str] = None
    results: List[SearchResult] = field(default_factory=list)
    images: List[ImageResult] = field(default_factory=list)
    response_time: Optional[float] = None


class TavilyNewsAgency:
    """Backward-compatible Tavily class name backed by local SearXNG."""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 timeout: Optional[int] = None):
        # api_key remains accepted for compatibility; SearXNG needs no API key.
        del api_key
        configured_url = base_url or os.getenv("SEARXNG_BASE_URL")
        if not configured_url:
            try:
                import config as root_config
                configured_url = getattr(root_config, "SEARXNG_BASE_URL", None)
            except Exception:
                configured_url = None
        self.base_url = (configured_url or "http://127.0.0.1:8888").rstrip("/")
        self.search_url = self.base_url if self.base_url.endswith("/search") else self.base_url + "/search"
        self.timeout = timeout or int(os.getenv("SEARXNG_TIMEOUT", "30"))
        self.max_results = int(os.getenv("SEARXNG_MAX_RESULTS", "20"))
        self.session = requests.Session()

    @staticmethod
    def _published_date(item: Dict[str, Any]) -> Optional[str]:
        value = item.get("publishedDate") or item.get("published_date") or item.get("pubdate")
        if value is None:
            return None
        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(value).isoformat(sep=" ", timespec="seconds")
            except (ValueError, OSError, OverflowError):
                return str(value)
        return str(value)

    def _request(self, query: str, categories: str = "news", max_results: int = 10,
                 time_range: Optional[str] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "q": query, "format": "json", "categories": categories, "pageno": 1
        }
        if time_range:
            params["time_range"] = time_range
        response = self.session.get(self.search_url, params=params, timeout=self.timeout)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
            raise ValueError("SearXNG returned an unexpected JSON response")
        payload["results"] = payload.get("results", [])[:max(1, min(max_results, 100))]
        return payload

    def _search_internal(self, **kwargs) -> TavilyResponse:
        query = str(kwargs.get("query") or "").strip()
        if not query:
            raise ValueError("Search query must not be empty")
        max_results = int(kwargs.get("max_results") or self.max_results)
        categories = "images" if kwargs.get("include_images") else "news"
        time_range = kwargs.get("time_range")
        started = time.monotonic()
        payload = self._request(query, categories, max_results, time_range)
        elapsed = time.monotonic() - started

        results: List[SearchResult] = []
        images: List[ImageResult] = []
        if categories == "images":
            for item in payload.get("results", []):
                image_url = (item.get("img_src") or item.get("content_url")
                             or item.get("url") or item.get("thumbnail_src"))
                if image_url:
                    images.append(ImageResult(
                        url=str(image_url),
                        description=item.get("title") or item.get("content") or item.get("source")
                    ))
        else:
            for item in payload.get("results", []):
                url = item.get("url")
                if not url:
                    continue
                content = item.get("content") or item.get("description") or ""
                score = item.get("score")
                results.append(SearchResult(
                    title=str(item.get("title") or url),
                    url=str(url),
                    content=str(content),
                    score=score if isinstance(score, (int, float)) else None,
                    raw_content=str(content) if content else None,
                    published_date=self._published_date(item),
                ))

        return TavilyResponse(
            query=str(payload.get("query") or query),
            answer=None,
            results=results,
            images=images,
            response_time=elapsed,
        )

    def basic_search_news(self, query: str, max_results: int = 7) -> TavilyResponse:
        print(f"--- SearXNG: basic news search ({query}) ---")
        return self._search_internal(query=query, max_results=max_results)

    def deep_search_news(self, query: str) -> TavilyResponse:
        print(f"--- SearXNG: deep news search ({query}) ---")
        return self._search_internal(query=query, max_results=20)

    def search_news_last_24_hours(self, query: str) -> TavilyResponse:
        print(f"--- SearXNG: news in last 24 hours ({query}) ---")
        return self._search_internal(query=query, max_results=10, time_range="day")

    def search_news_last_week(self, query: str) -> TavilyResponse:
        print(f"--- SearXNG: news in last week ({query}) ---")
        return self._search_internal(query=query, max_results=10, time_range="week")

    def search_images_for_news(self, query: str) -> TavilyResponse:
        print(f"--- SearXNG: image search ({query}) ---")
        return self._search_internal(query=query, include_images=True, max_results=10)

    def search_news_by_date(self, query: str, start_date: str, end_date: str) -> TavilyResponse:
        # SearXNG exposes broad time ranges; exact dates are best-effort search operators.
        ranged_query = f"{query} after:{start_date} before:{end_date}"
        print(f"--- SearXNG: best-effort date search ({start_date} to {end_date}) ---")
        return self._search_internal(query=ranged_query, max_results=15)


def print_response_summary(response: TavilyResponse) -> None:
    if not response or not response.query:
        print("No valid search response.")
        return
    if response.response_time is None:
        print(f"Query: {response.query}")
    else:
        print(f"Query: {response.query} | elapsed: {response.response_time:.2f}s")
    print(f"Found {len(response.results)} webpages and {len(response.images)} images.")
    for result in response.results[:3]:
        date = f" ({result.published_date})" if result.published_date else ""
        print(f"- {result.title}{date}: {result.url}")


if __name__ == "__main__":
    agency = TavilyNewsAgency()
    print_response_summary(agency.basic_search_news("BettaFish open source", max_results=5))
