"""Load general and optional social provider selections for local SearXNG."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


DEFAULT_CONFIG_PATH = Path.home() / ".bettafish" / "searxng-engine-config.json"
_SHORTCUT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def resolve_engine_config_path(path: str | Path | None = None) -> Path:
    """Resolve an explicit path, environment override, or per-user launcher file."""
    if path is not None:
        return Path(path).expanduser()
    configured = os.getenv("BETTAFISH_SEARXNG_CONFIG_PATH", "").strip()
    return Path(configured).expanduser() if configured else DEFAULT_CONFIG_PATH


def _read_config(path: str | Path | None = None) -> dict[str, Any] | None:
    config_path = resolve_engine_config_path(path)
    try:
        payload: Any = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid SearXNG engine config JSON at {config_path}: {exc.msg}"
        ) from exc

    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError(
            f"Unsupported SearXNG engine config at {config_path}; expected schema_version 1."
        )
    return payload


def _validate_shortcut_list(values: Any, label: str) -> tuple[str, ...]:
    if not isinstance(values, list):
        raise ValueError(f"{label} must be a list of shortcut strings.")
    output = []
    seen = set()
    for raw in values:
        shortcut = str(raw or "").strip().lower().lstrip("!")
        if not _SHORTCUT_PATTERN.fullmatch(shortcut):
            raise ValueError(f"{label} contains an invalid SearXNG shortcut.")
        if shortcut in seen:
            raise ValueError(f"{label} contains a duplicate shortcut: {shortcut}.")
        seen.add(shortcut)
        output.append(shortcut)
    return tuple(output)


def load_enabled_engines(path: str | Path | None = None) -> tuple[tuple[str, str], ...]:
    """Return validated (engine name, shortcut) pairs from the launcher file."""
    payload = _read_config(path)
    if payload is None:
        return ()
    engines = payload.get("enabled_engines")
    if not isinstance(engines, list):
        raise ValueError(
            "Invalid SearXNG engine config; enabled_engines must be a list."
        )

    output: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    seen_shortcuts: set[str] = set()
    for engine in engines:
        if not isinstance(engine, dict):
            raise ValueError("Each enabled_engines entry must be an object.")
        name = " ".join(str(engine.get("name") or "").split())
        shortcut = str(engine.get("shortcut") or "").strip().lower().lstrip("!")
        if not name or not _SHORTCUT_PATTERN.fullmatch(shortcut):
            raise ValueError("Each enabled engine must have a name and valid SearXNG shortcut.")
        name_key = name.casefold()
        if name_key in seen_names:
            raise ValueError(f"Duplicate enabled SearXNG engine name: {name}.")
        if shortcut in seen_shortcuts:
            raise ValueError(f"Duplicate enabled SearXNG shortcut: {shortcut}.")
        seen_names.add(name_key)
        seen_shortcuts.add(shortcut)
        output.append((name, shortcut))
    return tuple(output)


def load_engine_shortcuts(path: str | Path | None = None) -> tuple[str, ...]:
    """Return only shortcut tokens from the current launcher configuration."""
    return tuple(shortcut for _name, shortcut in load_enabled_engines(path))


def load_social_engine_shortcuts(path: str | Path | None = None) -> tuple[str, ...]:
    """Return configured social shortcuts, optionally overridden by environment.

    Social engines are not included in the general engine fan-out. They are
    added only when a query explicitly targets the corresponding platform.
    """
    override = os.getenv("BETTAFISH_SOCIAL_ENGINE_SHORTCUTS")
    if override is not None:
        values: Any = [
            entry.strip() for entry in override.split(",") if entry.strip()
        ]
    else:
        payload = _read_config(path)
        if payload is None:
            return ()
        values = payload.get("social_engine_shortcuts", [])
    return _validate_shortcut_list(values, "social_engine_shortcuts")


def load_search_concurrency(path: str | Path | None = None) -> int:
    """Read the launcher-controlled maximum concurrent SearXNG search calls."""
    payload = _read_config(path)
    if payload is None:
        return 1
    value = payload.get("max_concurrent_searches", 1)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
        raise ValueError("max_concurrent_searches must be an integer from 1 to 5.")
    return value
