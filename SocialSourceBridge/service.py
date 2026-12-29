"""Provider aggregation, URL validation, and failure-isolated plugin execution."""

from __future__ import annotations

import re
from threading import Lock
from typing import Any
from urllib.parse import urlsplit

from OpportunityEngine.models import canonicalize_url
from SocialSourceBridge.registry import PluginRegistry


_DEFAULT_DOMAINS = {
    "facebook": ("facebook.com",),
    "linkedin": ("linkedin.com",),
}
_MAX_LIMIT = 50


class SocialSourceService:
    def __init__(self, registry: PluginRegistry):
        self.registry = registry
        self._metrics_lock = Lock()
        self._search_request_counts = {"facebook": 0, "linkedin": 0}
        self._search_probe_ids = {"facebook": [], "linkedin": []}
        self._probe_pattern = re.compile(
            r"\bbettafish-social-bridge-health-check-([a-f0-9]{32})\b",
            re.IGNORECASE,
        )

    def health_check(self) -> dict[str, Any]:
        plugins = self.registry.diagnostics(include_health=False)
        ready = sum(
            item.get("status") in {"available", "ready", "degraded"}
            for item in plugins
        )
        return {
            "ok": True,
            "provider": "social-source-bridge",
            "api_version": 2,
            "status": "ready" if ready else "no_plugins_ready",
            "plugin_count": len(self.registry.all()),
            "ready_plugin_count": ready,
            "load_error_count": len(self.registry.load_errors),
            "search_request_counts": self.search_request_counts(),
            "search_probe_ids": self.search_probe_ids(),
        }

    def search_request_counts(self) -> dict[str, int]:
        """Return aggregate, non-query-bearing counters for live route diagnostics."""
        with self._metrics_lock:
            return dict(self._search_request_counts)

    def search_probe_ids(self) -> dict[str, list[str]]:
        """Expose only random health-check tokens, never user search text."""
        with self._metrics_lock:
            return {
                provider: list(tokens)
                for provider, tokens in self._search_probe_ids.items()
            }

    def plugin_statuses(self) -> list[dict[str, Any]]:
        return self.registry.diagnostics(include_health=True)

    def search(self, provider: str, query: str, limit: Any = 20) -> dict[str, Any]:
        platform = self._validate_provider(provider)
        text = " ".join(str(query or "").split())
        if not text:
            raise ValueError("query must not be empty.")
        probe_match = self._probe_pattern.search(text)
        with self._metrics_lock:
            self._search_request_counts[platform] += 1
            if probe_match:
                tokens = self._search_probe_ids[platform]
                tokens.append(probe_match.group(1).lower())
                del tokens[:-20]
        if len(text) > 700:
            raise ValueError("query must be 700 characters or fewer.")
        if isinstance(limit, bool):
            raise ValueError("limit must be an integer.")
        try:
            max_results = int(limit)
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be an integer.") from exc
        max_results = max(1, min(max_results, _MAX_LIMIT))

        # Startup integration checks use a random probe token to verify that
        # SearXNG dispatches the custom engine to this bridge. That check must
        # not fan back out into SearXNG's general engines: doing so creates a
        # nested search while SearXNG is waiting for this HTTP response, and
        # can exceed the parent engine's request timeout (especially for
        # LinkedIn, which normally searches more than one URL pattern).
        if probe_match:
            return {
                "provider": platform,
                "query": text,
                "status": "ok",
                "count": 0,
                "results": [],
                "plugins": [],
                "probe": True,
                "message": "Bridge health probe recorded; upstream search skipped.",
            }

        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        diagnostics: list[dict[str, Any]] = []
        plugins = tuple(sorted(
            self.registry.for_platform(platform),
            key=lambda plugin: (
                getattr(plugin, "search_priority", 100)
                if isinstance(getattr(plugin, "search_priority", 100), (int, float))
                and not isinstance(getattr(plugin, "search_priority", 100), bool)
                else 100
            ),
        ))
        for plugin in plugins:
            if "search" not in set(getattr(plugin, "capabilities", ())):
                continue
            state = self.registry.status(plugin, include_health=False)
            if state["status"] in {"not_installed", "not_configured"}:
                diagnostics.append({**state, "result_count": 0})
                continue
            try:
                outcome = plugin.search(text, max_results)
                if isinstance(outcome, list):
                    payload = {
                        "results": outcome,
                        "status": "ok" if outcome else "empty",
                    }
                elif isinstance(outcome, dict):
                    payload = outcome
                else:
                    raise ValueError("Plugin search returned an unsupported response.")
                raw_items = payload.get("results", [])
                if not isinstance(raw_items, list):
                    raise ValueError("Plugin results must be an array.")
                added = 0
                for item in raw_items:
                    normalized = self._normalize_result(platform, item)
                    if normalized is None or normalized["url"] in seen:
                        continue
                    seen.add(normalized["url"])
                    results.append(normalized)
                    added += 1
                    if len(results) >= max_results:
                        break
                diagnostics.append({
                    "plugin_id": plugin.plugin_id,
                    "platform": platform,
                    "status": str(payload.get("status") or ("ok" if added else "empty")),
                    "result_count": added,
                    "error": str(payload.get("error") or "")[:400] or None,
                    "message": str(payload.get("message") or "")[:400] or None,
                })
            except Exception as exc:
                diagnostics.append({
                    "plugin_id": plugin.plugin_id,
                    "platform": platform,
                    "status": "error",
                    "result_count": 0,
                    "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                })
            if len(results) >= max_results:
                break

        statuses = [item["status"] for item in diagnostics]
        if results:
            status = "partial" if any(
                value in {"error", "blocked", "rate_limited"} for value in statuses
            ) else "ok"
        elif not plugins or not any(
            "search" in set(getattr(plugin, "capabilities", ()))
            for plugin in plugins
        ):
            status = "not_configured"
        elif statuses and all(value == "not_installed" for value in statuses):
            status = "not_installed"
        elif statuses and all(value == "not_configured" for value in statuses):
            status = "not_configured"
        elif "blocked" in statuses:
            status = "blocked"
        elif "rate_limited" in statuses:
            status = "rate_limited"
        elif "error" in statuses:
            status = "error"
        else:
            status = "empty"
        return {
            "provider": platform,
            "query": text,
            "status": status,
            "count": len(results),
            "results": results,
            "plugins": diagnostics,
        }

    def extract(self, provider: str, url: str) -> dict[str, Any]:
        platform = self._validate_provider(provider)
        canonical = canonicalize_url(url)
        if not canonical or not self._url_matches_platform(canonical, platform):
            raise ValueError(f"url must be a valid public {platform} URL.")
        diagnostics = []
        for plugin in self.registry.for_platform(platform):
            if "extract" not in set(getattr(plugin, "capabilities", ())):
                continue
            state = self.registry.status(plugin, include_health=False)
            if state["status"] != "available":
                diagnostics.append(state)
                continue
            try:
                result = plugin.extract(canonical)
                if not isinstance(result, dict):
                    raise ValueError("Plugin extract returned an unsupported response.")
                if result.get("status") == "ok":
                    content = " ".join(str(result.get("content") or "").split())[:12000]
                    return {
                        "provider": platform,
                        "status": "ok",
                        "url": canonical,
                        "title": " ".join(str(result.get("title") or "").split())[:400],
                        "content": content,
                        "plugin_id": plugin.plugin_id,
                        "published_at": str(result.get("published_at") or "")[:80] or None,
                    }
                diagnostics.append({
                    "plugin_id": plugin.plugin_id,
                    "status": str(result.get("status") or "empty"),
                    "message": str(result.get("message") or "")[:400],
                })
            except Exception as exc:
                diagnostics.append({
                    "plugin_id": plugin.plugin_id,
                    "status": "error",
                    "message": f"{type(exc).__name__}: {str(exc)[:240]}",
                })
        blocked = any(
            item.get("status") in {"blocked", "rate_limited"}
            for item in diagnostics
        )
        return {
            "provider": platform,
            "status": "blocked" if blocked else ("not_configured" if not diagnostics else "empty"),
            "url": canonical,
            "message": "No configured plugin could extract this public URL.",
            "plugins": diagnostics,
        }

    @staticmethod
    def _validate_provider(value: str) -> str:
        provider = str(value or "").strip().lower()
        if provider not in _DEFAULT_DOMAINS:
            raise ValueError("provider must be 'facebook' or 'linkedin'.")
        return provider

    @staticmethod
    def _url_matches_platform(url: str, platform: str) -> bool:
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        return any(
            host == domain or host.endswith("." + domain)
            for domain in _DEFAULT_DOMAINS[platform]
        )

    @classmethod
    def _normalize_result(cls, platform: str, item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        url = canonicalize_url(item.get("url"))
        if not url or not cls._url_matches_platform(url, platform):
            return None
        title = " ".join(str(item.get("title") or "").split())[:400] or url
        snippet = " ".join(
            str(item.get("snippet") or item.get("content") or "").split()
        )[:3000]
        if not snippet:
            return None
        return {
            "title": title,
            "url": url,
            "snippet": snippet,
            "source": str(item.get("source") or "social-source-bridge")[:120],
            "published_at": str(item.get("published_at") or "")[:80] or None,
            "platform": platform,
        }
