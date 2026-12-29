"""Remove untrusted SearXNG control syntax from user- and model-generated text."""
from __future__ import annotations

import re


# SearXNG interprets standalone !<shortcut/category> and !!<external-bang>
# tokens as control syntax. Never allow untrusted query text to choose engines.
_BANG_DIRECTIVE = re.compile(r"(?<!\S)!!?[A-Za-z0-9][A-Za-z0-9_-]*")


def sanitize_searxng_query(value: object) -> str:
    """Return plain search text with standalone SearXNG bang directives removed."""
    query = " ".join(str(value or "").split())
    query = _BANG_DIRECTIVE.sub(" ", query)
    query = re.sub(r"\s+", " ", query)
    query = re.sub(r"\s+([,.;:!?])", r"\1", query)
    return query.strip(" ,;")
