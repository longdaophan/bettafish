"""Shared normalization helpers and opportunity data model."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonicalize_url(value: Any) -> str | None:
    """Return a safe, stable HTTP(S) URL or None for unsafe/malformed input."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme.lower() not in {"http", "https"}:
            return None
        if not parsed.hostname or parsed.username or parsed.password:
            return None
        port = parsed.port
        host = parsed.hostname.lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = host
        if port and not ((parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443)):
            netloc = f"{host}:{port}"
        path = parsed.path or "/"
        return urlunsplit((parsed.scheme.lower(), netloc, path, parsed.query, ""))
    except (TypeError, ValueError):
        return None


@dataclass
class Opportunity:
    kind: str
    title: str
    url: str
    snippet: str = ""
    source: str = ""
    company: str | None = None
    location: str | None = None
    published_at: str | None = None
    score: int = 0
    signals: list[str] = field(default_factory=list)
    query: str = ""
    discovered_at: str = field(default_factory=utc_now_iso)
    platform: str = "Website"
    author: str | None = None
    discovery_source: str = "web"
    search_query: str = ""
    intent_level: str = "weak"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
