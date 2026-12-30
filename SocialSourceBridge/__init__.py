"""Optional, local plugin bridge for public social-source discovery.

Keep package imports lightweight: plugin modules and their tests must remain
usable without importing the Flask HTTP server. Public package exports are
loaded lazily so the historical package-level imports remain compatible while
importing a plugin does not require Flask.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

__all__ = ["PluginRegistry", "SocialSourceService", "create_app", "discover_plugins"]


def __getattr__(name: str) -> Any:
    if name == "create_app":
        return import_module(".app", __name__).create_app
    if name in {"PluginRegistry", "discover_plugins"}:
        return getattr(import_module(".registry", __name__), name)
    if name == "SocialSourceService":
        return import_module(".service", __name__).SocialSourceService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
