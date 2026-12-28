"""Load the provider selection written by the local SearXNG launcher."""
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


def load_engine_shortcuts(path: str | Path | None = None) -> tuple[str, ...]:
    """Read enabled engine shortcuts from the launcher's shared JSON file.

    The file is read for every search. Re-running the .bat therefore changes
    provider selection without modifying Python code or restarting Flask.
    A missing file delegates ordinary engine selection to SearXNG preferences.
    """
    config_path = resolve_engine_config_path(path)
    try:
        payload: Any = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid SearXNG engine config JSON at {config_path}: {exc.msg}"
        ) from exc

    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError(
            f"Unsupported SearXNG engine config at {config_path}; expected schema_version 1."
        )
    engines = payload.get("enabled_engines")
    if not isinstance(engines, list):
        raise ValueError(
            f"Invalid SearXNG engine config at {config_path}; enabled_engines must be a list."
        )

    shortcuts: list[str] = []
    seen_names: set[str] = set()
    for engine in engines:
        if not isinstance(engine, dict):
            raise ValueError("Each enabled_engines entry must be an object.")
        name = " ".join(str(engine.get("name") or "").split()).casefold()
        shortcut = str(engine.get("shortcut") or "").strip().lower().lstrip("!")
        if not name or not _SHORTCUT_PATTERN.fullmatch(shortcut):
            raise ValueError("Each enabled engine must have a name and valid SearXNG shortcut.")
        if name in seen_names:
            raise ValueError(f"Duplicate enabled SearXNG engine name: {name}.")
        if shortcut in shortcuts:
            raise ValueError(f"Duplicate enabled SearXNG shortcut: {shortcut}.")
        seen_names.add(name)
        shortcuts.append(shortcut)
    return tuple(shortcuts)
