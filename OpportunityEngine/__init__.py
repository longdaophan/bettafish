"""Opportunity discovery extension for BettaFish.

Import the application service lazily so light-weight model and adapter modules
can be imported without loading every optional HTTP/search dependency.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["OpportunityService"]


def __getattr__(name: str) -> Any:
    if name == "OpportunityService":
        return import_module(".service", __name__).OpportunityService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
