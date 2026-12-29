"""Enable or disable the optional Facebook/LinkedIn SearXNG shortcuts."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from OpportunityEngine.engine_config import resolve_engine_config_path


SOCIAL_SHORTCUTS = ("fbsocial", "lisocial")
_SHORTCUT_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def configure_shortcuts(
    path: str | Path | None = None,
    *,
    enabled: bool = True,
) -> Path:
    """Update only social_engine_shortcuts; preserve every existing setting."""
    config_path = resolve_engine_config_path(path)
    if config_path.is_file():
        try:
            payload: Any = json.loads(config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON config: {exc.msg}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            raise ValueError("Expected a SearXNG config object with schema_version 1.")
        if not isinstance(payload.get("enabled_engines"), list):
            raise ValueError("enabled_engines must be a list.")
        original = config_path.read_bytes()
    else:
        payload = {
            "schema_version": 1,
            "enabled_engines": [],
            "max_concurrent_searches": 1,
        }
        original = None

    current = payload.get("social_engine_shortcuts", [])
    if not isinstance(current, list):
        raise ValueError("social_engine_shortcuts must be a list.")
    normalized = []
    for value in current:
        shortcut = str(value or "").strip().lower().lstrip("!")
        if not _SHORTCUT_PATTERN.fullmatch(shortcut):
            raise ValueError("social_engine_shortcuts contains an invalid shortcut.")
        if shortcut not in normalized:
            normalized.append(shortcut)

    if enabled:
        for shortcut in SOCIAL_SHORTCUTS:
            if shortcut not in normalized:
                normalized.append(shortcut)
    else:
        normalized = [
            shortcut for shortcut in normalized
            if shortcut not in SOCIAL_SHORTCUTS
        ]

    if normalized:
        payload["social_engine_shortcuts"] = normalized
    else:
        payload.pop("social_engine_shortcuts", None)

    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if original == rendered.encode("utf-8"):
        return config_path

    config_path.parent.mkdir(parents=True, exist_ok=True)
    if original is not None:
        backup = config_path.with_suffix(config_path.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(config_path, backup)

    temporary = config_path.with_name(config_path.name + ".tmp")
    temporary.write_text(rendered, encoding="utf-8")
    os.replace(temporary, config_path)
    return config_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        help="Path to .bettafish/searxng-engine-config.json (defaults to the user config).",
    )
    parser.add_argument(
        "--disable",
        action="store_true",
        help="Remove the two social shortcut selections without changing other engines.",
    )
    args = parser.parse_args(argv)
    try:
        path = configure_shortcuts(args.config, enabled=not args.disable)
    except (OSError, ValueError) as exc:
        print(f"Social shortcut configuration failed: {exc}", file=sys.stderr)
        return 1
    action = "disabled" if args.disable else "enabled"
    print(f"Facebook and LinkedIn SearXNG shortcuts {action}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
