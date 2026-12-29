"""Optional LinkedIn RSS connector for user-configured, externally generated feeds."""

from __future__ import annotations

import html
import ipaddress
import os
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlsplit

import requests

from SocialSourceBridge.base import SocialSourcePlugin


_ATOM_NAMESPACE = "{http://www.w3.org/2005/Atom}"
_HTML_TAG = re.compile(r"<[^>]+>")
_WORD = re.compile(r"[a-z0-9+#.-]{2,}", re.I)


def _clean_text(value: Any, limit: int = 3000) -> str:
    text = html.unescape(str(value or ""))
    text = _HTML_TAG.sub(" ", text)
    return " ".join(text.split())[:limit]


def _feed_urls() -> tuple[str, ...]:
    raw = os.getenv("BETTAFISH_LINKEDIN_RSS_FEEDS", "")
    urls = []
    for candidate in raw.split(";"):
        value = candidate.strip()
        if not value or value in urls:
            continue
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"http", "https"} or not host:
            continue
        if parsed.username or parsed.password:
            continue
        if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal")):
            continue
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            continue
        urls.append(value)
    return tuple(urls[:20])


def _entry_values(root: ET.Element):
    """Yield title, link, summary and published-date fields from RSS or Atom."""
    for item in root.findall(".//item"):
        yield (
            item.findtext("title", default=""),
            item.findtext("link", default=""),
            item.findtext("description", default=""),
            item.findtext("pubDate", default=""),
        )

    for entry in root.findall(f".//{_ATOM_NAMESPACE}entry"):
        link = ""
        for link_node in entry.findall(f"{_ATOM_NAMESPACE}link"):
            rel = link_node.attrib.get("rel", "alternate")
            if rel in {"alternate", ""} and link_node.attrib.get("href"):
                link = link_node.attrib["href"]
                break
        yield (
            entry.findtext(f"{_ATOM_NAMESPACE}title", default=""),
            link,
            entry.findtext(f"{_ATOM_NAMESPACE}summary", default="")
            or entry.findtext(f"{_ATOM_NAMESPACE}content", default=""),
            entry.findtext(f"{_ATOM_NAMESPACE}published", default="")
            or entry.findtext(f"{_ATOM_NAMESPACE}updated", default=""),
        )


def _is_linkedin_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        return (
            parsed.scheme in {"http", "https"}
            and not parsed.username
            and not parsed.password
            and (host == "linkedin.com" or host.endswith(".linkedin.com"))
        )
    except ValueError:
        return False


class LinkedInRSSPlugin(SocialSourcePlugin):
    plugin_id = "linkedin_rss"
    platform = "linkedin"
    description = "Search user-configured external RSS feeds containing public LinkedIn post links."
    capabilities = frozenset({"search"})
    allowed_domains = ("linkedin.com",)
    search_priority = 20
    timeout = 10
    max_feed_bytes = 1_000_000

    def is_configured(self) -> bool:
        return bool(_feed_urls())

    def health_check(self) -> dict[str, Any]:
        feeds = _feed_urls()
        if not feeds:
            return {
                "ok": False,
                "status": "not_configured",
                "message": "Set BETTAFISH_LINKEDIN_RSS_FEEDS to one or more semicolon-separated RSS/Atom feed URLs.",
            }
        return {
            "ok": True,
            "status": "ready",
            "message": f"{len(feeds)} LinkedIn RSS feed(s) configured.",
            "feed_count": len(feeds),
        }

    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        feeds = _feed_urls()
        if not feeds:
            return {
                "results": [],
                "status": "not_configured",
                "message": "No LinkedIn RSS feed URLs are configured.",
            }

        cap = max(1, min(int(limit), 50))
        tokens = [value.casefold() for value in _WORD.findall(query) if value]
        results = []
        seen = set()
        feed_states = []
        for feed_url in feeds:
            try:
                response = requests.get(
                    feed_url,
                    timeout=self.timeout,
                    allow_redirects=False,
                    headers={"Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml"},
                )
            except requests.Timeout:
                feed_states.append("timeout")
                continue
            except requests.RequestException:
                feed_states.append("error")
                continue

            status_code = int(getattr(response, "status_code", 0) or 0)
            if status_code in {401, 403}:
                feed_states.append("blocked")
                continue
            if status_code == 429:
                feed_states.append("rate_limited")
                continue
            if 300 <= status_code < 400:
                feed_states.append("blocked")
                continue
            if status_code >= 400:
                feed_states.append("error")
                continue

            body = str(getattr(response, "text", "") or "")
            if len(body.encode("utf-8", errors="ignore")) > self.max_feed_bytes:
                feed_states.append("too_large")
                continue
            try:
                root = ET.fromstring(body)
            except ET.ParseError:
                feed_states.append("invalid_feed")
                continue

            feed_states.append("ok")
            for title_raw, link_raw, summary_raw, published_raw in _entry_values(root):
                link = str(link_raw or "").strip()
                if not _is_linkedin_url(link) or link in seen:
                    continue
                title = _clean_text(title_raw, 400)
                snippet = _clean_text(summary_raw, 3000)
                searchable = f"{title} {snippet}".casefold()
                if tokens and not all(token in searchable for token in tokens):
                    continue
                if not title and not snippet:
                    continue
                seen.add(link)
                results.append({
                    "title": title or link,
                    "url": link,
                    "snippet": snippet or title,
                    "source": "linkedin-rss",
                    "published_at": _clean_text(published_raw, 80) or None,
                })
                if len(results) >= cap:
                    break
            if len(results) >= cap:
                break

        if results:
            status = "partial" if any(
                state in {"timeout", "error", "blocked", "rate_limited", "invalid_feed", "too_large"}
                for state in feed_states
            ) else "ok"
        elif "blocked" in feed_states:
            status = "blocked"
        elif "rate_limited" in feed_states:
            status = "rate_limited"
        elif any(state in {"timeout", "error", "invalid_feed", "too_large"} for state in feed_states):
            status = "error"
        else:
            status = "empty"
        return {
            "results": results,
            "status": status,
            "message": None if results else "No matching LinkedIn items were found in configured RSS feeds.",
            "targets": {
                "feed_count": len(feeds),
                "feed_statuses": feed_states,
            },
        }


PLUGIN = LinkedInRSSPlugin()
