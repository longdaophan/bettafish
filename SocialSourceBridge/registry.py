"""Plugin discovery and registration with per-plugin failure isolation."""

from __future__ import annotations

import importlib
import importlib.util
import logging
import os
import pkgutil
import re
import sys
from collections.abc import Iterable
from importlib import metadata
from pathlib import Path
from typing import Any

from SocialSourceBridge import plugins as builtin_plugins

LOGGER = logging.getLogger(__name__)
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9_-]{1,79}$")


class PluginRegistry:
    """Registry for built-in and user-installed social-source plugins."""

    def __init__(self) -> None:
        self._plugins: dict[str, Any] = {}
        self.load_errors: list[dict[str, str]] = []

    def register(self, plugin: Any) -> None:
        plugin_id = str(getattr(plugin, "plugin_id", "") or "").strip().lower()
        platform = str(getattr(plugin, "platform", "") or "").strip().lower()
        if not _PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("Plugin plugin_id must be 2-80 lowercase letters, digits, '_' or '-'.")
        if platform not in {"facebook", "linkedin"}:
            raise ValueError(f"Plugin {plugin_id} must target facebook or linkedin.")
        for method in ("is_installed", "is_configured", "health_check", "search", "extract"):
            if not callable(getattr(plugin, method, None)):
                raise TypeError(f"Plugin {plugin_id} is missing required method {method}().")
        if plugin_id in self._plugins:
            raise ValueError(f"Duplicate social-source plugin id: {plugin_id}.")
        self._plugins[plugin_id] = plugin

    def record_error(self, source: str, error: BaseException) -> None:
        self.load_errors.append({
            "source": str(source)[:200],
            "error": f"{type(error).__name__}: {str(error)[:300]}",
        })
        LOGGER.warning(
            "Could not load social-source plugin %s: %s",
            source,
            type(error).__name__,
        )

    def all(self) -> tuple[Any, ...]:
        return tuple(self._plugins.values())

    def get(self, plugin_id: str) -> Any | None:
        return self._plugins.get(str(plugin_id or "").strip().lower())

    def for_platform(self, platform: str) -> tuple[Any, ...]:
        selected = str(platform or "").strip().lower()
        return tuple(
            plugin for plugin in self._plugins.values()
            if getattr(plugin, "platform", "") == selected
        )

    def status(self, plugin: Any, include_health: bool = True) -> dict[str, Any]:
        plugin_id = str(getattr(plugin, "plugin_id", "unknown"))
        platform = str(getattr(plugin, "platform", "unknown"))
        description = str(getattr(plugin, "description", "") or "")[:300]
        try:
            if not plugin.is_installed():
                return {
                    "plugin_id": plugin_id, "platform": platform,
                    "status": "not_installed", "configured": False,
                    "message": "Optional dependency is not installed.",
                    "description": description,
                }
            if not plugin.is_configured():
                return {
                    "plugin_id": plugin_id, "platform": platform,
                    "status": "not_configured", "configured": False,
                    "message": "Plugin is installed but not configured.",
                    "description": description,
                }
            if not include_health:
                return {
                    "plugin_id": plugin_id, "platform": platform,
                    "status": "available", "configured": True,
                    "message": "Plugin is installed and configured.",
                    "description": description,
                }
            health = plugin.health_check()
            health = health if isinstance(health, dict) else {}
            status = str(health.get("status") or ("ready" if health.get("ok") else "error"))
            return {
                "plugin_id": plugin_id, "platform": platform,
                "status": status, "configured": True,
                "message": str(health.get("message") or "")[:500],
                "description": description,
                "details": {
                    key: value for key, value in health.items()
                    if key not in {"ok", "status", "message"}
                },
            }
        except Exception as exc:
            return {
                "plugin_id": plugin_id, "platform": platform,
                "status": "error", "configured": False,
                "message": f"{type(exc).__name__}: {str(exc)[:240]}",
                "description": description,
            }

    def diagnostics(self, include_health: bool = True) -> list[dict[str, Any]]:
        values = [
            self.status(plugin, include_health=include_health)
            for plugin in self.all()
        ]
        values.extend({
            "plugin_id": None,
            "platform": None,
            "status": "load_error",
            "configured": False,
            "message": item["error"],
            "source": item["source"],
        } for item in self.load_errors)
        return values


def _plugin_instances(module: Any) -> list[Any]:
    factory = getattr(module, "create_plugins", None)
    if callable(factory):
        return _as_plugin_instances(factory())
    single = getattr(module, "PLUGIN", None)
    return _as_plugin_instances(single) if single is not None else []


def _as_plugin_instances(value: Any) -> list[Any]:
    """Accept one instance, a plugin class, a factory, or an iterable export."""
    if isinstance(value, type):
        value = value()
    elif callable(value) and not hasattr(value, "plugin_id"):
        value = value()
    if (
        isinstance(value, Iterable)
        and not isinstance(value, (str, bytes, dict))
        and not hasattr(value, "plugin_id")
    ):
        return list(value)
    return [value]



def discover_plugins() -> PluginRegistry:
    """Load bundled modules, installed entry points, and user plugin files.

    Broken optional plugins are recorded and skipped. They never prevent the
    remaining providers or the local HTTP service from starting.
    """
    registry = PluginRegistry()

    for module_info in pkgutil.iter_modules(builtin_plugins.__path__):
        if module_info.name.startswith("_"):
            continue
        module_name = f"{builtin_plugins.__name__}.{module_info.name}"
        try:
            module = importlib.import_module(module_name)
            for plugin in _plugin_instances(module):
                registry.register(plugin)
        except Exception as exc:
            registry.record_error(module_name, exc)

    try:
        try:
            points = metadata.entry_points(group="bettafish.social_sources")
        except TypeError:
            points = metadata.entry_points().get("bettafish.social_sources", [])
        for point in points:
            try:
                loaded = point.load()
                for plugin in _as_plugin_instances(loaded):
                    registry.register(plugin)
            except Exception as exc:
                registry.record_error(f"entry point {point.name}", exc)
    except Exception as exc:
        registry.record_error("entry point enumeration", exc)

    custom_dir = os.getenv("BETTAFISH_SOCIAL_PLUGIN_PATH", "").strip()
    if custom_dir:
        for directory in custom_dir.split(os.pathsep):
            path = Path(directory).expanduser()
            if not path.is_dir():
                registry.record_error(str(path), FileNotFoundError("Plugin directory does not exist."))
                continue
            for file_path in sorted(path.glob("*.py")):
                if file_path.name.startswith("_"):
                    continue
                module_name = f"_bettafish_user_social_plugin_{file_path.stem}"
                try:
                    spec = importlib.util.spec_from_file_location(module_name, file_path)
                    if spec is None or spec.loader is None:
                        raise ImportError("Could not create a Python module loader.")
                    module = importlib.util.module_from_spec(spec)
                    sys.modules[module_name] = module
                    spec.loader.exec_module(module)
                    for plugin in _plugin_instances(module):
                        registry.register(plugin)
                except Exception as exc:
                    registry.record_error(str(file_path), exc)

    return registry
