"""Shared guard for one automatic research run per main-page search request."""

from __future__ import annotations

from typing import Any, MutableMapping

_LAST_REQUEST_KEY = "_last_auto_search_request_id"


def should_start_auto_search(
    session_state: MutableMapping[str, Any],
    query: str,
    auto_search: bool,
    request_id: str = "",
) -> bool:
    """Return True once for each unique main-page search request.

    Streamlit keeps session_state across query-parameter updates. A permanent
    boolean guard therefore blocks every later search in the same iframe.
    The main page supplies a unique request_id; query is a legacy fallback.
    """
    normalized_query = str(query or "").strip()
    normalized_request_id = str(request_id or "").strip() or normalized_query

    if not auto_search or not normalized_query or not normalized_request_id:
        return False

    if session_state.get(_LAST_REQUEST_KEY) == normalized_request_id:
        return False

    session_state[_LAST_REQUEST_KEY] = normalized_request_id
    return True
