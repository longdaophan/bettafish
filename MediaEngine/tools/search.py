"""SearXNG-backed search tools compatible with BettaFish MediaEngine."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests


@dataclass
class WebpageResult:
    name: str
    url: str
    snippet: str
    display_url: Optional[str] = None
    date_last_crawled: Optional[str] = None


@dataclass
class ImageResult:
    name: str
    content_url: str
    host_page_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None


@dataclass
class ModalCardResult:
    card_type: str
    content: Dict[str, Any]


@dataclass
class BochaResponse:
    """Preserve MediaEngine's contract; unsupported Bocha-only fields remain empty."""
    query: str
    conversation_id: Optional[str] = None
    answer: Optional[str] = None
    follow_ups: List[str] = field(default_factory=list)
    webpages: List[WebpageResult] = field(default_factory=list)
    images: List[ImageResult] = field(default_factory=list)
    modal_cards: List[ModalCardResult] = field(default_factory=list)


class BochaMultimodalSearch:
    """Backward-compatible Bocha class name backed by the local SearXNG JSON API."""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None,
                 timeout: Optional[int] = None):
        # api_key remains accepted for compatibility; local SearXNG needs no API key.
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
        self.session = requests.Session()

    def _request(self, query: str, categories: str = "general", count: int = 10,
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
        payload["results"] = payload.get("results", [])[:max(1, min(count, 100))]
        return payload

    @staticmethod
    def _as_date(item: Dict[str, Any]) -> Optional[str]:
        value = item.get("publishedDate") or item.get("published_date") or item.get("pubdate")
        if value is None:
            return None
        if isinstance(value, (int, float)):
            try:
                return datetime.fromtimestamp(value).isoformat(sep=" ", timespec="seconds")
            except (ValueError, OSError, OverflowError):
                return str(value)
        return str(value)

    def _search_internal(self, **kwargs) -> BochaResponse:
        query = str(kwargs.get("query") or "").strip()
        if not query:
            raise ValueError("Search query must not be empty")
        count = int(kwargs.get("count") or 10)
        time_range = {"oneDay": "day", "oneWeek": "week"}.get(kwargs.get("freshness"))
        started = time.monotonic()

        web_payload = self._request(query, "general", count, time_range)
        webpages: List[WebpageResult] = []
        for item in web_payload.get("results", []):
            url = item.get("url")
            if not url:
                continue
            webpages.append(WebpageResult(
                name=str(item.get("title") or url),
                url=str(url),
                snippet=str(item.get("content") or item.get("description") or ""),
                display_url=str(item.get("pretty_url") or url),
                date_last_crawled=self._as_date(item),
            ))

        images: List[ImageResult] = []
        if kwargs.get("include_images", True):
            image_payload = self._request(query, "images", min(count, 20))
            for item in image_payload.get("results", []):
                image_url = item.get("img_src") or item.get("content_url") or item.get("url")
                if not image_url:
                    continue
                images.append(ImageResult(
                    name=str(item.get("title") or ""),
                    content_url=str(image_url),
                    host_page_url=item.get("url"),
                    thumbnail_url=item.get("thumbnail_src") or item.get("thumbnail"),
                    width=item.get("width") if isinstance(item.get("width"), int) else None,
                    height=item.get("height") if isinstance(item.get("height"), int) else None,
                ))

        elapsed = time.monotonic() - started
        print(f"SearXNG search completed in {elapsed:.2f}s: {len(webpages)} webpages, {len(images)} images")
        return BochaResponse(
            query=str(web_payload.get("query") or query),
            answer=None,
            follow_ups=[],
            webpages=webpages,
            images=images,
            modal_cards=[],
        )

    def comprehensive_search(self, query: str, max_results: int = 10) -> BochaResponse:
        print(f"--- SearXNG: comprehensive search ({query}) ---")
        return self._search_internal(query=query, count=max_results, include_images=True)

    def web_search_only(self, query: str, max_results: int = 15) -> BochaResponse:
        print(f"--- SearXNG: web search ({query}) ---")
        return self._search_internal(query=query, count=max_results, include_images=False)

    def search_for_structured_data(self, query: str) -> BochaResponse:
        print(f"--- SearXNG: structured-data web search ({query}) ---")
        return self._search_internal(query=query, count=5, include_images=True)

    def search_last_24_hours(self, query: str) -> BochaResponse:
        print(f"--- SearXNG: last-24-hours search ({query}) ---")
        return self._search_internal(query=query, count=10, freshness="oneDay", include_images=False)

    def search_last_week(self, query: str) -> BochaResponse:
        print(f"--- SearXNG: last-week search ({query}) ---")
        return self._search_internal(query=query, count=10, freshness="oneWeek", include_images=False)


def print_response_summary(response: BochaResponse) -> None:
    if not response or not response.query:
        print("No valid search response.")
        return
    print(f"Query: {response.query}")
    print(f"Found {len(response.webpages)} webpages, {len(response.images)} images, 0 structured cards.")
    for item in response.webpages[:3]:
        print(f"- {item.name}: {item.url}")


if __name__ == "__main__":
    client = BochaMultimodalSearch()
    print_response_summary(client.comprehensive_search("BettaFish open source", max_results=5))
