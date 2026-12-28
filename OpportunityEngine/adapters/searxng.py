"""SearXNG JSON search adapter.

The SearXNG instance must enable the JSON output format in search.formats.
This adapter intentionally consumes search-result snippets and URLs only; it
does not crawl arbitrary result pages.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import requests

from OpportunityEngine.models import canonicalize_url


class SearXNGError(RuntimeError):
    """Raised when the configured SearXNG endpoint cannot return JSON results."""


class SearXNGAdapter:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8888",
        timeout: int = 30,
        session: requests.Session | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = max(1, int(timeout))
        self.session = session

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        query = str(query or "").strip()
        if not query:
            raise ValueError("Search query cannot be empty.")
        limit = max(1, min(int(limit), 50))
        # OpportunityService fans source-targeted queries out concurrently.
        # Use one Session per call unless a test explicitly injects one, so
        # worker threads never mutate/share the same requests.Session state.
        session = self.session or requests.Session()
        try:
            try:
                response = session.get(
                    f"{self.base_url}/search",
                    params={
                        "q": query,
                        "format": "json",
                        "language": "all",
                        "safesearch": 1,
                    },
                    timeout=self.timeout,
                )
            except requests.Timeout as exc:
                raise SearXNGError("SearXNG search timed out. Check the local service and timeout setting.") from exc
            except requests.RequestException as exc:
                raise SearXNGError("Could not connect to SearXNG. Check SEARXNG_BASE_URL and the local service.") from exc
        finally:
            if self.session is None:
                session.close()

        if response.status_code == 403:
            raise SearXNGError(
                "SearXNG rejected format=json. Enable json under search.formats in the SearXNG settings.yml."
            )
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise SearXNGError(f"SearXNG returned HTTP {response.status_code}.") from exc

        try:
            payload = response.json()
        except (ValueError, requests.JSONDecodeError) as exc:
            raise SearXNGError("SearXNG returned an invalid JSON response. Confirm that JSON output is enabled.") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
            raise SearXNGError("SearXNG returned an unexpected JSON structure.")

        normalized: list[dict[str, Any]] = []
        for raw in payload.get("results", []):
            if not isinstance(raw, dict):
                continue
            url = canonicalize_url(raw.get("url", ""))
            if not url:
                continue
            title = str(raw.get("title") or "").strip()[:400] or url
            snippet = str(raw.get("content") or raw.get("snippet") or "").strip()[:3000]
            host = (urlsplit(url).hostname or "").lower()
            source = str(raw.get("engine") or raw.get("source") or host).strip()[:120]
            published = raw.get("publishedDate") or raw.get("published_at")
            if hasattr(published, "isoformat"):
                published = published.isoformat()
            normalized.append(
                {
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "source": source or host,
                    "search_engine": source or host,
                    "author": str(raw.get("author") or "").strip()[:160] or None,
                    "published_at": str(published).strip()[:80] if published else None,
                    "company": str(raw.get("company") or "").strip()[:200] or None,
                }
            )
            if len(normalized) >= limit:
                break
        return normalized

    def health_check(self) -> dict[str, Any]:
        try:
            self.search("BettaFish SearXNG connectivity check", limit=1)
            return {"ok": True, "provider": "searxng", "message": "SearXNG JSON search is available."}
        except (SearXNGError, ValueError) as exc:
            return {"ok": False, "provider": "searxng", "message": str(exc)}
