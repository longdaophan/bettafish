"""Optional public Facebook post expansion using kevinzg/facebook-scraper.

Only public hashtag searches, explicitly configured public Pages and public post
URLs are used. This adapter never loads browser cookies or login credentials.
"""
from __future__ import annotations

import importlib.util
import os
import re
import threading

import requests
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
                "targets": {"keyword_queries": [], "hashtags": [], "public_post_urls": 0, "public_pages": 0},
            }

        cap = max(1, min(int(limit), 20))
        plan = query_plan if isinstance(query_plan, dict) else {}
        keywords = self._keyword_queries(plan, query)
        hashtags = self._hashtags(plan.get("facebook_hashtags"))
        post_urls = self._post_urls(candidates)
        # Page slugs are optional operator-supplied supplements. Keyword search
        # and discovered public-post extraction work without any Page config.
        pages = self._configured_pages()

        found: dict[str, dict[str, Any]] = {}
        errors: list[str] = []
        blocked_http_status: int | None = None
        stop_requests = False
        tls_verification_failed = False

        def record_error(label: str, exc: Exception) -> None:
            nonlocal blocked_http_status, stop_requests, tls_verification_failed
            response = getattr(exc, "response", None)
            status_code = getattr(response, "status_code", None)
            if status_code in {401, 403, 429}:
                blocked_http_status = int(status_code)
                reason = {
                    401: "authentication required",
                    403: "access forbidden",
                    429: "rate limited",
                }[blocked_http_status]
                stop_requests = True
                errors.append(
                    f"{label}: HTTP {blocked_http_status} ({reason}); stopped further Facebook requests"
                )
            elif isinstance(exc, requests.exceptions.SSLError):
                # A trust failure is environmental, not target-specific. Retrying
                # other hashtags, posts, or Pages only repeats the same failure.
                tls_verification_failed = True
                stop_requests = True
                errors.append(
                    f"{label}: TLS certificate verification failed; configure a trusted CA certificate "
                    "(for example with REQUESTS_CA_BUNDLE or SSL_CERT_FILE). "
                    "SSL verification remains enabled; stopped further Facebook requests."
                )
            else:
                errors.append(f"{label}: {type(exc).__name__}")

        # facebook-scraper owns a module-global requests session. Serialize
        # access and clear cookies so this adapter remains anonymous.
        with self._lock:
            try:
                fs.unset_cookies()
            except Exception:
                pass

            keyword_search = getattr(fs, "get_posts_by_search", None)
            if not callable(keyword_search) and keywords:
                errors.append("keyword search is unavailable in the installed facebook-scraper package")
            for keyword in keywords:
                if len(found) >= cap or stop_requests or not callable(keyword_search):
                    break
                try:
                    self._consume(
                        keyword_search(
                            word=keyword,
                            page_limit=3,
                            timeout=self.timeout,
                            options={"allow_extra_requests": False},
                        ),
                        found,
                        cap,
                    )
                except Exception as exc:
                    record_error("keyword search '" + keyword[:60] + "'", exc)

            for hashtag in hashtags[:self.max_hashtags]:
                if len(found) >= cap or stop_requests:
                    break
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
                    record_error("hashtag " + hashtag, exc)

            for url in post_urls[:5]:
                if len(found) >= cap or blocked_http_status is not None:
                    break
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
                    record_error("public post URL", exc)

            for page in pages[:self.max_pages]:
                if len(found) >= cap or blocked_http_status is not None:
                    break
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
                    record_error("public Page", exc)

        results = list(found.values())[:cap]
        if blocked_http_status in {401, 403}:
            status = "partial" if results else "blocked"
        elif blocked_http_status == 429:
            status = "partial" if results else "rate_limited"
        elif tls_verification_failed:
            status = "partial" if results else "error"
        elif results and errors:
            status = "partial"
        else:
            status = "ok" if results else ("error" if errors else "empty")
        return {
            "results": results,
            "status": status,
            "error": "; ".join(errors[:5])[:400] or None,
            "targets": {
                "keyword_queries": keywords,
                "hashtags": hashtags[:self.max_hashtags],
                "public_post_urls": len(post_urls[:5]),
                "public_pages": len(pages[:self.max_pages]),
                "blocked_http_status": blocked_http_status,
                "tls_verification_failed": tls_verification_failed,
                "requests_stopped": stop_requests,
            },
        }

    @staticmethod
    def _keyword_queries(query_plan: dict[str, Any], query: str) -> list[str]:
        """Build a small, deterministic set of real free-text Facebook searches."""
        candidates = []
        normalized = str(query_plan.get("normalized_service") or "").strip()
        original = str(query or "").strip()
        related = query_plan.get("related_terms")
        related = related if isinstance(related, list) else []
        expanded = " ".join(
            [normalized or original] +
            [str(item).strip() for item in related[:2] if str(item).strip()]
        )
        for value in (normalized, original, expanded):
            cleaned = " ".join(str(value or "").split())[:180]
            if cleaned and cleaned.casefold() not in {item.casefold() for item in candidates}:
                candidates.append(cleaned)
            if len(candidates) >= 3:
                break
        return candidates

    @staticmethod
    def _hashtags(values: Any) -> list[str]:
        supplied = values if isinstance(values, list) else []
        tags = []
        for item in supplied:
            tag = re.sub(r"[^A-Za-z0-9_]", "", str(item or "").lstrip("#").replace(" ", ""))
            if tag and tag.lower() not in {value.lower() for value in tags}:
                tags.append(tag)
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
            if path.startswith("/groups/"):
                continue
            if any(marker in path for marker in ("/posts/", "/permalink.php", "/story.php")):
                if url not in output:
                    output.append(url)
        return output

    @staticmethod
    def _configured_pages() -> list[str]:
        output = []
        for value in os.getenv("FACEBOOK_PUBLIC_PAGES", "").split(","):
            slug = value.strip().strip("/")
            if slug and re.fullmatch(r"[A-Za-z0-9._-]+", slug):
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
