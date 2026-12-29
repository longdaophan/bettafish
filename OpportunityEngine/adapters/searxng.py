"""SearXNG JSON search adapter.

The SearXNG instance must enable the JSON output format in search.formats.
This adapter consumes result snippets and URLs only; it does not crawl
arbitrary result pages. Provider diagnostics are retained alongside each
list-compatible result batch so callers can distinguish no matches from
upstream engines that are failing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from OpportunityEngine.engine_config import load_engine_shortcuts, load_social_engine_shortcuts
from OpportunityEngine.models import canonicalize_url
from OpportunityEngine.query_safety import sanitize_searxng_query


def _normalize_engine_shortcuts(value: str | tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Validate explicitly supplied shortcuts for tests and embedders."""
    entries = value.split(",") if isinstance(value, str) else list(value)
    shortcuts = []
    for entry in entries:
        shortcut = str(entry or "").strip().lower().lstrip("!")
        if not shortcut or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", shortcut):
            raise ValueError("Engine shortcuts must be valid SearXNG shortcut names.")
        if shortcut not in shortcuts:
            shortcuts.append(shortcut)
    if not shortcuts:
        raise ValueError("At least one SearXNG engine shortcut must be supplied.")
    return tuple(shortcuts)


def _targeted_social_shortcuts(query: str, configured: tuple[str, ...]) -> tuple[str, ...]:
    """Select only the social custom engine relevant to a site-restricted query."""
    lowered = query.casefold()
    output = []
    if re.search(r"\bsite\s*:\s*(?:www\.)?facebook\.com(?=/|\s|$|\?)", lowered):
        if "fbsocial" in configured:
            output.append("fbsocial")
    if re.search(r"\bsite\s*:\s*(?:www\.)?linkedin\.com(?=/|\s|$|\?)", lowered):
        if "lisocial" in configured:
            output.append("lisocial")
    return tuple(output)


class SearXNGError(RuntimeError):
    """Raised when the configured SearXNG endpoint cannot return JSON results."""


class SearXNGResults(list):
    """List-compatible results with metadata from the same SearXNG response."""

    def __init__(self, items: list[dict[str, Any]], diagnostics: dict[str, Any]):
        super().__init__(items)
        self.diagnostics = diagnostics


class SearXNGAdapter:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8888",
        timeout: int = 30,
        session: requests.Session | None = None,
        engine_shortcuts: str | tuple[str, ...] | list[str] | None = None,
        engine_config_path: str | Path | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = max(1, int(timeout))
        self.session = session
        # Explicit override for tests and embedders. Normal BettaFish operation
        # reads the launcher-generated file on every request, making the .bat
        # the single editable source of provider selection.
        self._engine_shortcuts_override = (
            _normalize_engine_shortcuts(engine_shortcuts)
            if engine_shortcuts is not None else None
        )
        self.engine_config_path = engine_config_path

    def search(
        self,
        query: str,
        limit: int = 20,
        *,
        include_social: bool | None = None,
    ) -> SearXNGResults:
        query = sanitize_searxng_query(query)
        if not query:
            raise ValueError("Search query cannot be empty after removing SearXNG bang directives.")
        # The general engine list remains controlled by the existing launcher.
        # Explicit overrides are used by nested plugin adapters and suppress
        # social shortcuts to prevent a custom JSON engine from calling itself.
        engine_shortcuts = (
            self._engine_shortcuts_override
            if self._engine_shortcuts_override is not None
            else load_engine_shortcuts(self.engine_config_path)
        )
        social_shortcuts: tuple[str, ...] = ()
        if self._engine_shortcuts_override is None and include_social is not False:
            configured_social = load_social_engine_shortcuts(self.engine_config_path)
            social_shortcuts = _targeted_social_shortcuts(query, configured_social)
        selected_shortcuts = tuple(dict.fromkeys(
            tuple(engine_shortcuts or ()) + social_shortcuts
        ))
        if selected_shortcuts:
            query = " ".join([*(f"!{shortcut}" for shortcut in selected_shortcuts), query])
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
                        # Opportunity discovery is B2B/job research; do not
                        # silently suppress results with a safe-search filter.
                        "safesearch": 0,
                    },
                    timeout=self.timeout,
                )
            except requests.Timeout as exc:
                raise SearXNGError(
                    "SearXNG search timed out. Check the local service and timeout setting."
                ) from exc
            except requests.RequestException as exc:
                raise SearXNGError(
                    "Could not connect to SearXNG. Check SEARXNG_BASE_URL and the local service."
                ) from exc
        finally:
            if self.session is None:
                session.close()

        if response.status_code == 403:
            raise SearXNGError(
                "SearXNG rejected format=json. Enable json under search.formats in settings.yml."
            )
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise SearXNGError(
                f"SearXNG returned HTTP {response.status_code}."
            ) from exc

        try:
            payload = response.json()
        except (ValueError, requests.JSONDecodeError) as exc:
            content_type = str(getattr(response, "headers", {}).get("Content-Type", "unknown"))
            raise SearXNGError(
                "SearXNG did not return JSON "
                f"(HTTP {response.status_code}, Content-Type: {content_type}). "
                "Confirm that JSON output is enabled and the configured URL is the SearXNG API."
            ) from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
            raise SearXNGError("SearXNG returned an unexpected JSON structure.")

        raw_results = payload.get("results", [])
        unresponsive = self._normalize_unresponsive_engines(
            payload.get("unresponsive_engines", [])
        )
        normalized: list[dict[str, Any]] = []
        for raw in raw_results:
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

        diagnostics = {
            "query": str(payload.get("query") or query)[:300],
            "selected_engine_shortcuts": list(selected_shortcuts),
            "selected_social_engine_shortcuts": list(social_shortcuts),
            "result_count": len(normalized),
            "upstream_result_count": len(raw_results),
            "number_of_results": payload.get("number_of_results"),
            "unresponsive_engines": unresponsive,
            "suggestions": [
                " ".join(str(value).split())[:160]
                for value in payload.get("suggestions", [])
                if isinstance(value, str)
            ][:5] if isinstance(payload.get("suggestions"), list) else [],
            "corrections": [
                " ".join(str(value).split())[:160]
                for value in payload.get("corrections", [])
                if isinstance(value, str)
            ][:5] if isinstance(payload.get("corrections"), list) else [],
            "answers_count": len(payload.get("answers", []))
                if isinstance(payload.get("answers"), list) else 0,
        }
        return SearXNGResults(normalized, diagnostics)

    @staticmethod
    def _normalize_unresponsive_engines(value: Any) -> list[dict[str, str]]:
        """Normalize SearXNG's JSON tuples/dicts into readable diagnostics."""
        if not isinstance(value, list):
            return []
        normalized = []
        for item in value:
            if isinstance(item, dict):
                name = item.get("engine") or item.get("name") or "unknown"
                error = item.get("error") or item.get("message") or "unspecified engine error"
            elif isinstance(item, (list, tuple)):
                name = item[0] if item else "unknown"
                error = item[1] if len(item) > 1 else "unspecified engine error"
            else:
                name, error = "unknown", item
            normalized.append({
                "engine": " ".join(str(name or "unknown").split())[:100],
                "error": " ".join(str(error or "unspecified engine error").split())[:180],
            })
        return normalized[:30]

    def health_check(self) -> dict[str, Any]:
        """Verify both the JSON API and at least one working upstream search."""
        try:
            results = self.search("wikipedia", limit=5)
            diagnostics = results.diagnostics
            failures = diagnostics.get("unresponsive_engines", [])
            if not results:
                if failures:
                    failure_text = "; ".join(
                        f"{item['engine']}: {item['error']}" for item in failures[:5]
                    )
                    message = (
                        "SearXNG JSON API responded, but the health query returned no results. "
                        "Upstream engine failures: " + failure_text
                    )
                else:
                    message = (
                        "SearXNG JSON API responded, but the health query returned no results. "
                        "Check that general search engines are enabled and can reach their providers."
                    )
                return {
                    "ok": False,
                    "provider": "searxng",
                    "status": "no_results",
                    "message": message[:700],
                    "result_count": 0,
                    "unresponsive_engines": failures,
                }

            message = "SearXNG JSON API and upstream search are responding."
            if failures:
                failure_text = "; ".join(
                    f"{item['engine']}: {item['error']}" for item in failures[:5]
                )
                message += " Some engines are degraded: " + failure_text
            return {
                "ok": True,
                "provider": "searxng",
                "status": "degraded" if failures else "ready",
                "message": message[:700],
                "result_count": len(results),
                "unresponsive_engines": failures,
            }
        except (SearXNGError, ValueError) as exc:
            return {
                "ok": False,
                "provider": "searxng",
                "status": "unavailable",
                "message": str(exc),
                "result_count": 0,
                "unresponsive_engines": [],
            }
