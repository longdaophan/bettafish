"""Search source adapters, loaded lazily.

This lets individual adapters be imported without forcing the SearXNG HTTP
client (and its Requests dependency) into unrelated adapter/plugin contexts.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["SearXNGAdapter", "SearXNGError"]


def __getattr__(name: str) -> Any:
    if name in __all__:
        return getattr(import_module(".searxng", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
