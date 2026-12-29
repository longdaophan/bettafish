"""Unauthenticated HTML reader for explicitly public Facebook and LinkedIn URLs."""

from __future__ import annotations

from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

import requests

from SocialSourceBridge.base import SocialSourcePlugin


class _PublicPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.text: list[str] = []
        self._capture: list[str] = []
        self._ignored = 0

    def handle_starttag(self, tag, attrs):
        values = {str(key).lower(): str(value or "") for key, value in attrs}
        if tag.lower() == "meta":
            key = (values.get("property") or values.get("name") or "").lower()
            content = values.get("content", "").strip()
            if key and content:
                self.meta[key] = content
        if tag.lower() in {"script", "style", "noscript"}:
            self._ignored += 1
        elif tag.lower() in {"title", "p", "article", "h1", "h2"}:
            self._capture.append(tag.lower())

    def handle_endtag(self, tag):
        lowered = tag.lower()
        if lowered in {"script", "style", "noscript"} and self._ignored:
            self._ignored -= 1
        elif lowered in {"title", "p", "article", "h1", "h2"} and self._capture:
            if self._capture[-1] == lowered:
                self._capture.pop()

    def handle_data(self, data):
        if not self._ignored and self._capture:
            cleaned = " ".join(str(data or "").split())
            if cleaned:
                self.text.append(cleaned)


class PublicHtmlReaderPlugin(SocialSourcePlugin):
    """Base class for public pages that are readable without a session."""

    capabilities = frozenset({"extract"})
    timeout = 12

    def is_configured(self) -> bool:
        return True

    def health_check(self) -> dict[str, Any]:
        return {
            "ok": True,
            "status": "ready",
            "message": "Unauthenticated public-page reader is enabled.",
        }

    def extract(self, url: str) -> dict[str, Any]:
        try:
            response = requests.get(url, timeout=self.timeout, allow_redirects=False)
        except requests.Timeout:
            return {"status": "error", "message": "Public page request timed out."}
        except requests.RequestException as exc:
            return {
                "status": "error",
                "message": f"Public page request failed ({type(exc).__name__}).",
            }

        status_code = int(getattr(response, "status_code", 0) or 0)
        if status_code in {401, 403}:
            return {
                "status": "blocked",
                "message": f"Platform returned HTTP {status_code}.",
            }
        if status_code == 429:
            return {"status": "rate_limited", "message": "Platform returned HTTP 429."}
        if 300 <= status_code < 400:
            return {
                "status": "blocked",
                "message": "Platform redirected the public request; no login flow was followed.",
            }
        if status_code >= 400:
            return {"status": "error", "message": f"Platform returned HTTP {status_code}."}

        final_url = str(getattr(response, "url", "") or url)
        original_host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        final_host = (urlsplit(final_url).hostname or "").lower().removeprefix("www.")
        if final_host and final_host != original_host and not final_host.endswith("." + original_host):
            return {
                "status": "blocked",
                "message": "Platform redirected to a different host; extraction stopped.",
            }

        content_type = str(getattr(response, "headers", {}).get("Content-Type", "text/html")).lower()
        if "html" not in content_type:
            return {"status": "unsupported", "message": "Public URL did not return HTML."}

        body = str(getattr(response, "text", "") or "")[:2_000_000]
        lowered = body.lower()
        path = urlsplit(final_url).path.lower()
        if any(token in path for token in ("/login", "/authwall", "/checkpoint")) or (
            "authwall" in lowered or "log in to view" in lowered
        ):
            return {
                "status": "blocked",
                "message": "Platform exposed a login wall instead of public content.",
            }

        parser = _PublicPageParser()
        try:
            parser.feed(body)
        except Exception:
            return {
                "status": "error",
                "message": "Could not parse the public HTML response.",
            }

        title = (
            parser.meta.get("og:title")
            or parser.meta.get("twitter:title")
            or (parser.text[0] if parser.text else "")
        )
        description = (
            parser.meta.get("og:description")
            or parser.meta.get("description")
            or parser.meta.get("twitter:description")
            or ""
        )
        content = " ".join([description] + parser.text)
        content = " ".join(content.split())[:12000]
        if not content:
            return {
                "status": "empty",
                "message": "The response did not expose readable public text.",
            }
        return {
            "status": "ok",
            "title": " ".join(str(title).split())[:400],
            "content": content,
            "published_at": (
                parser.meta.get("article:published_time")
                or parser.meta.get("og:updated_time")
                or None
            ),
        }
