"""Client for the optional, isolated LinkedIn CompanyPostsScraper bridge.

The bridge is a separate process because the referenced upstream repository's
checked-in GPL-3.0 license conflicts with BettaFish's GPL-2.0-only root license.
The core project does not import, vendor, or link the linkedin_scraper package.
"""
from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlsplit

import requests

from OpportunityEngine.models import canonicalize_url


class LinkedInBridgeAdapter:
    def __init__(self, base_url: str | None = None, timeout: int = 90, http_post=None):
        configured = base_url if base_url is not None else os.getenv(
            "BETTAFISH_LINKEDIN_BRIDGE_URL", ""
        )
        self.base_url = str(configured or "").strip().rstrip("/")
        self.timeout = max(5, int(timeout))
        self.http_post = http_post or requests.post

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    def health_check(self) -> dict[str, Any]:
        if not self.base_url:
            return {
                "enabled": False,
                "status": "not configured",
                "message": "Bridge URL is not configured.",
            }
        try:
            response = requests.get(self.base_url + "/health", timeout=min(self.timeout, 5))
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid bridge health response.")
            session_ready = payload.get("session_configured") is True
            configured_urls = self._configured_company_urls()
            return {
                "enabled": True,
                "status": "ready" if session_ready else "session missing",
                "message": str(payload.get("message") or "LinkedIn bridge responded.")[:240],
                "configured_company_url_count": len(configured_urls),
            }
        except Exception as exc:
            return {
                "enabled": True,
                "status": "unreachable",
                "message": type(exc).__name__ + ": LinkedIn bridge did not respond.",
            }

    def expand(
        self,
        candidates: list[dict[str, Any]],
        query_plan: dict[str, Any] | None,
        query: str,
        limit: int = 20,
    ) -> dict[str, Any]:
        del query_plan, query  # queries are applied by SearXNG target discovery
        if not self.base_url:
            return {
                "results": [],
                "status": "disabled",
                "error": "LinkedIn company-post bridge is not configured.",
                "targets": {
                    "company_urls": [],
                    "discovered_company_urls": 0,
                    "configured_company_urls": 0,
                    "bridge_requests": 0,
                },
            }

        discovered_targets = self._company_targets(candidates)
        configured_targets = self._configured_company_urls()
        targets = list(dict.fromkeys(discovered_targets + configured_targets))
        selected_targets = targets[:3]
        if not selected_targets:
            return {
                "results": [],
                "status": "optional_enrichment_skipped",
                "error": None,
                "message": (
                    "No company page was found for optional company-feed enrichment. "
                    "This is not a configuration error: public LinkedIn posts are searched "
                    "separately through SearXNG, and LINKEDIN_COMPANY_URLS is not required."
                ),
                "target_count": 0,
                "targets": {
                    "company_urls": [],
                    "discovered_company_urls": 0,
                    "configured_company_urls": len(configured_targets),
                    "bridge_requests": 0,
                },
            }

        records: dict[str, dict[str, Any]] = {}
        errors = []
        bridge_requests = 0
        for company_url in selected_targets:
            try:
                bridge_requests += 1
                response = self.http_post(
                    self.base_url + "/scrape/company-posts",
                    json={"company_url": company_url, "limit": min(max(int(limit), 1), 10)},
                    timeout=self.timeout,
                )
                response.raise_for_status()
                payload = response.json()
                raw_items = payload.get("results", []) if isinstance(payload, dict) else []
                if not isinstance(raw_items, list):
                    raise ValueError("Bridge returned an invalid results array.")
                for raw in raw_items:
                    if not isinstance(raw, dict):
                        continue
                    url = canonicalize_url(raw.get("url", ""))
                    if not url or not self._is_linkedin_url(url):
                        continue
                    snippet = " ".join(str(raw.get("snippet") or "").split()).strip()
                    if not snippet:
                        continue
                    records[url] = {
                        "title": " ".join(str(raw.get("title") or snippet[:180]).split())[:180],
                        "url": url,
                        "snippet": snippet[:3000],
                        "source": "linkedin-scraper-company-feed",
                        "search_engine": "linkedin-scraper-bridge",
                        "author": None,
                        "published_at": str(raw.get("published_at") or "")[:80] or None,
                        "company": str(raw.get("company") or company_url)[:200],
                    }
            except (requests.RequestException, ValueError, TypeError) as exc:
                errors.append(company_url + ": " + type(exc).__name__)
            except Exception as exc:
                errors.append(company_url + ": " + type(exc).__name__)

        results = list(records.values())[:max(1, min(int(limit), 20))]
        return {
            "results": results,
            "status": "ok" if results else ("error" if errors else "empty"),
            "error": "; ".join(errors[:3])[:400] or None,
            "target_count": len(selected_targets),
            "targets": {
                "company_urls": selected_targets,
                "discovered_company_urls": len(discovered_targets),
                "configured_company_urls": len(configured_targets),
                "bridge_requests": bridge_requests,
            },
        }

    @classmethod
    def _configured_company_urls(cls) -> list[str]:
        output = []
        for value in os.getenv("LINKEDIN_COMPANY_URLS", "").split(","):
            url = cls._company_url(value.strip())
            if url and url not in output:
                output.append(url)
        return output

    @classmethod
    def _company_targets(cls, candidates: list[dict[str, Any]]) -> list[str]:
        targets = []
        for item in candidates or []:
            if not isinstance(item, dict):
                continue
            url = cls._company_url(str(item.get("url") or ""))
            if url and url not in targets:
                targets.append(url)
        return targets

    @staticmethod
    def _is_linkedin_url(url: str) -> bool:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        return host == "linkedin.com" or host.endswith(".linkedin.com")

    @classmethod
    def _company_url(cls, value: str) -> str | None:
        url = canonicalize_url(value)
        if not url or not cls._is_linkedin_url(url):
            return None
        parsed = urlsplit(url)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) < 2 or parts[0].lower() != "company":
            return None
        slug = parts[1].strip()
        if not slug or len(slug) > 120 or not all(
            character.isalnum() or character in "-_." for character in slug
        ):
            return None
        return "https://www.linkedin.com/company/" + slug + "/"
