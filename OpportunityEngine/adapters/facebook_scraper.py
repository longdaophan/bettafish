"""Optional public Facebook post expansion using kevinzg/facebook-scraper.

Only public hashtag searches, explicitly configured public Pages and public post
URLs are used. This adapter never loads browser cookies or login credentials.
"""
from __future__ import annotations

import importlib.util
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from OpportunityEngine.models import canonicalize_url


class FacebookPublicScraperAdapter:
    """Conservative wrapper around facebook-scraper's public post iterators."""

    _lock = threading.Lock()

    def __init__(self, timeout: int = 20, max_hashtags: int = 3, max_pages: int = 2):
        self.timeout = max(5, int(timeout))
        self.max_hashtags = max(1, min(int(max_hashtags), 5))
        self.max_pages = max(1, min(int(max_pages), 3))

    @property
    def enabled(self) -> bool:
        try:
            return importlib.util.find_spec("facebook_scraper") is not None
        except (ImportError, ValueError):
            return False

    def health_check(self) -> dict[str, Any]:
        ready = self.enabled
        return {
            "enabled": ready,
            "status": "ready" if ready else "not installed",
            "message": "Public Facebook scraper is installed." if ready
            else "Install requirements-opportunity-social.txt to enable public Facebook extraction.",
        }

    def expand(
        self,
        candidates: list[dict[str, Any]],
        query_plan: dict[str, Any] | None,
        query: str,
        limit: int = 20,
    ) -> dict[str, Any]:
        try:
            import facebook_scraper as fs
        except ImportError:
            return {
                "results": [],
                "status": "unavailable",
                "error": "Optional dependency missing; install requirements-opportunity-social.txt.",
            }

        cap = max(1, min(int(limit), 20))
        plan = query_plan if isinstance(query_plan, dict) else {}
        hashtags = self._hashtags(plan.get("facebook_hashtags"), query)
        post_urls = self._post_urls(candidates)
        pages = self._candidate_pages(candidates)
        for page in self._configured_pages():
            if page not in pages:
                pages.append(page)

        found: dict[str, dict[str, Any]] = {}
        errors: list[str] = []

        # facebook-scraper owns a module-global requests-html session. Serialize
        # access and explicitly clear any cookies a prior caller may have set.
        with self._lock:
            try:
                fs.unset_cookies()
            except Exception:
                pass

            for hashtag in hashtags[:self.max_hashtags]:
                try:
                    self._consume(
                        fs.get_posts(
                            hashtag=hashtag,
                            page_limit=1,
                            timeout=self.timeout,
                            options={"allow_extra_requests": False},
                        ),
                        found,
                        cap,
                    )
                except Exception as exc:
                    errors.append("hashtag " + hashtag + ": " + type(exc).__name__)

            for url in post_urls[:5]:
                try:
                    self._consume(
                        fs.get_posts(
                            post_urls=[url],
                            timeout=self.timeout,
                            options={"allow_extra_requests": False},
                        ),
                        found,
                        cap,
                    )
                except Exception as exc:
                    errors.append("public post URL: " + type(exc).__name__)

            for page in pages[:self.max_pages]:
                try:
                    self._consume(
                        fs.get_posts(
                            account=page,
                            page_limit=1,
                            timeout=self.timeout,
                            options={"allow_extra_requests": False},
                        ),
                        found,
                        cap,
                    )
                except Exception as exc:
                    errors.append("public Page: " + type(exc).__name__)

        results = list(found.values())[:cap]
        return {
            "results": results,
            "status": "ok" if results else ("error" if errors else "empty"),
            "error": "; ".join(errors[:4])[:400] or None,
            "targets": {
                "hashtags": hashtags[:self.max_hashtags],
                "public_post_urls": len(post_urls[:5]),
                "public_pages": len(pages[:self.max_pages]),
            },
        }

    @staticmethod
    def _hashtags(values: Any, query: str) -> list[str]:
        supplied = values if isinstance(values, list) else []
        tags = []
        for item in supplied:
            tag = re.sub(r"[^A-Za-z0-9_]", "", str(item or "").lstrip("#").replace(" ", ""))
            if tag and tag.lower() not in {value.lower() for value in tags}:
                tags.append(tag)
        if not tags:
            words = re.findall(r"[A-Za-z0-9]{3,}", query or "")
            if words:
                tags.append("".join(word.title() for word in words[:3])[:48])
        return tags

    @staticmethod
    def _post_urls(candidates: list[dict[str, Any]]) -> list[str]:
        output = []
        for item in candidates or []:
            if not isinstance(item, dict):
                continue
            url = canonicalize_url(item.get("url", ""))
            if not url:
                continue
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower().removeprefix("www.")
            path = parsed.path.lower()
            if host not in {"facebook.com", "m.facebook.com"}:
                continue
            if any(marker in path for marker in ("/posts/", "/permalink.php", "/story.php")):
                if url not in output:
                    output.append(url)
        return output

    @staticmethod
    def _candidate_pages(candidates: list[dict[str, Any]]) -> list[str]:
        pages = []
        for item in candidates or []:
            if not isinstance(item, dict):
                continue
            url = canonicalize_url(item.get("url", ""))
            if not url:
                continue
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower().removeprefix("www.")
            parts = [part for part in parsed.path.split("/") if part]
            if host not in {"facebook.com", "m.facebook.com"} or len(parts) != 1:
                continue
            slug = parts[0]
            if slug.lower() in {"groups", "profile.php", "people", "watch", "marketplace", "events"}:
                continue
            if not re.fullmatch(r"[A-Za-z0-9.]+", slug):
                continue
            if slug not in pages:
                pages.append(slug)
        return pages

    @staticmethod
    def _configured_pages() -> list[str]:
        output = []
        for value in os.getenv("FACEBOOK_PUBLIC_PAGES", "").split(","):
            slug = value.strip().strip("/")
            if slug and re.fullmatch(r"[A-Za-z0-9.]+", slug):
                if slug.lower() not in {"groups", "profile.php", "people"} and slug not in output:
                    output.append(slug)
        return output

    @staticmethod
    def _consume(posts: Any, found: dict[str, dict[str, Any]], limit: int) -> None:
        for post in posts:
            if len(found) >= limit:
                break
            if not isinstance(post, dict):
                continue
            snippet = " ".join(str(post.get("text") or "").split()).strip()
            url = canonicalize_url(post.get("post_url") or post.get("url") or "")
            if not snippet or not url or url in found:
                continue
            published = post.get("time") or post.get("published_at")
            if hasattr(published, "isoformat"):
                published = published.isoformat()
            elif post.get("timestamp") and not published:
                try:
                    published = datetime.fromtimestamp(
                        float(post["timestamp"]), tz=timezone.utc
                    ).isoformat()
                except (TypeError, ValueError, OSError):
                    published = None
            found[url] = {
                "title": snippet[:180],
                "url": url,
                "snippet": snippet[:3000],
                "source": "facebook-scraper",
                "search_engine": "facebook-scraper",
                "author": None,
                "published_at": str(published)[:80] if published else None,
            }
