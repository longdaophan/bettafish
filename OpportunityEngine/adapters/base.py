"""Provider-neutral search adapter contract."""

from typing import Any, Protocol


class SearchAdapter(Protocol):
    """Return normalized public search results for a query."""

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search and return title/url/snippet/source/published_at records."""

    def health_check(self) -> dict[str, Any]:
        """Check whether the provider can serve JSON search results."""
