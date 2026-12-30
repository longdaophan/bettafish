#!/usr/bin/env python3
"""Generate SearXNG container settings from the Local Prospect Radar defaults.

The environment-variable names intentionally match the Windows launcher. This
keeps the provider selection portable without making the Windows .bat depend on
Linux paths or changing its behaviour.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Mapping

import yaml

_ENGINE_SHORTCUT = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_DEFAULT_ENABLED = (
    "bing:bi,brave:br,duckduckgo:ddg,google cse:goc,yahoo:yh,seznam:szn,"
    "naver:nvr,360search:360so,baidu:bd,quark:qk,sogou:sogou"
)


def _parse_enabled(raw: str) -> list[tuple[str, str]]:
    output: list[tuple[str, str]] = []
    names: set[str] = set()
    shortcuts: set[str] = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        name, separator, shortcut = item.partition(":")
        name = " ".join(name.split())
        shortcut = shortcut.strip().lower().lstrip("!")
        if not separator or not name or not _ENGINE_SHORTCUT.fullmatch(shortcut):
            raise ValueError(
                "OPPORTUNITY_ENABLED_ENGINES entries must use engine-name:shortcut."
            )
        name_key = name.casefold()
        if name_key in names:
            raise ValueError(f"Duplicate enabled engine name: {name}.")
        if shortcut in shortcuts:
            raise ValueError(f"Duplicate enabled engine shortcut: {shortcut}.")
        names.add(name_key)
        shortcuts.add(shortcut)
        output.append((name, shortcut))
    if not output:
        raise ValueError("OPPORTUNITY_ENABLED_ENGINES must contain at least one engine.")
    return output


def _parse_inactive(raw: str) -> list[str]:
    output: list[str] = []
    seen: set[str] = set()
    for value in raw.split(","):
        name = " ".join(value.split())
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            raise ValueError(f"Duplicate inactive engine name: {name}.")
        seen.add(key)
        output.append(name)
    return output


def _load_yaml(path: Path, label: str) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must contain a YAML mapping.")
    return payload


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_path = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(raw_path)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # SearXNG runs as its unprivileged service account and must be able to
        # read settings.yml. The shared engine JSON is non-secret as well.
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def configure(
    *,
    settings_path: str | Path,
    defaults_path: str | Path,
    profile_path: str | Path,
    engine_config_path: str | Path,
    bridge_port: int = 8766,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write SearXNG overrides and BettaFish's engine selection JSON atomically."""
    from scripts.apply_searxng_profile import apply_profile

    env = dict(os.environ if environ is None else environ)
    settings_file = Path(settings_path)
    defaults_file = Path(defaults_path)
    profile_file = Path(profile_path)
    config_file = Path(engine_config_path)

    secret = str(env.get("SEARXNG_SECRET", "")).strip()
    if len(secret) < 32:
        raise ValueError("SEARXNG_SECRET must contain at least 32 characters.")
    if isinstance(bridge_port, bool) or not 1 <= int(bridge_port) <= 65535:
        raise ValueError("BETTAFISH_SOCIAL_BRIDGE_PORT must be from 1 to 65535.")
    bridge_port = int(bridge_port)

    engine_timeout = float(env.get("OPPORTUNITY_ENGINE_TIMEOUT", "8"))
    outgoing_timeout = float(env.get("SEARXNG_OUTGOING_TIMEOUT", "8"))
    max_request_timeout = float(env.get("SEARXNG_MAX_REQUEST_TIMEOUT", "12"))
    concurrency = int(env.get("OPPORTUNITY_SEARCH_CONCURRENCY", "1"))
    if not 1 <= engine_timeout <= 60:
        raise ValueError("OPPORTUNITY_ENGINE_TIMEOUT must be between 1 and 60 seconds.")
    if not 1 <= outgoing_timeout <= max_request_timeout <= 60:
        raise ValueError(
            "SEARXNG_OUTGOING_TIMEOUT must be at least 1 and no greater than "
            "SEARXNG_MAX_REQUEST_TIMEOUT (maximum 60 seconds)."
        )
    if not 1 <= concurrency <= 5:
        raise ValueError("OPPORTUNITY_SEARCH_CONCURRENCY must be from 1 to 5.")

    enabled = _parse_enabled(env.get("OPPORTUNITY_ENABLED_ENGINES", _DEFAULT_ENABLED))
    inactive = _parse_inactive(env.get("OPPORTUNITY_INACTIVE_ENGINES", ""))
    enabled_names = {name.casefold() for name, _ in enabled}
    inactive_names = {name.casefold() for name in inactive}
    if enabled_names & inactive_names:
        raise ValueError("An engine cannot be both enabled and inactive.")

    defaults = _load_yaml(defaults_file, "Installed SearXNG defaults")
    default_engines = defaults.get("engines")
    if not isinstance(default_engines, list):
        raise ValueError("Installed SearXNG defaults do not contain an engines list.")
    by_name = {
        str(item.get("name", "")).casefold(): item
        for item in default_engines
        if isinstance(item, dict) and item.get("name")
    }
    missing = [name for name, _ in enabled if name.casefold() not in by_name]
    missing += [name for name in inactive if name.casefold() not in by_name]
    if missing:
        raise ValueError(
            "Engine names are not present in this SearXNG version: " + ", ".join(missing)
        )

    settings = _load_yaml(settings_file, "SearXNG settings template")
    server = settings.setdefault("server", {})
    search = settings.setdefault("search", {})
    outgoing = settings.setdefault("outgoing", {})
    valkey = settings.setdefault("valkey", {})
    if not all(isinstance(part, dict) for part in (server, search, outgoing, valkey)):
        raise ValueError("SearXNG server, search and outgoing settings must be mappings.")

    # Bind SearXNG to the shared BettaFish network namespace. The bridge itself
    # remains loopback-only at 127.0.0.1:8766.
    server["bind_address"] = "0.0.0.0"
    server["port"] = 8080
    server["secret_key"] = secret
    settings["use_default_settings"] = True

    formats = search.setdefault("formats", [])
    if not isinstance(formats, list):
        raise ValueError("SearXNG search.formats must be a list.")
    for output_format in ("html", "json"):
        if output_format not in formats:
            formats.append(output_format)
    search["safe_search"] = 0

    valkey["url"] = str(env.get("SEARXNG_VALKEY_URL", "valkey://valkey:6379/0")).strip()
    outgoing["request_timeout"] = outgoing_timeout
    outgoing["max_request_timeout"] = max_request_timeout
    # Do not set outgoing.verify to a Windows bundle. The Linux image uses its
    # system CA store, and TLS certificate verification stays enabled.
    outgoing.setdefault("verify", True)

    contact_url = str(env.get("SEARXNG_CONTACT_URL", "")).strip()
    if contact_url and "REPLACE_WITH_YOUR_EMAIL" not in contact_url:
        brand = settings.setdefault("brand", {})
        if isinstance(brand, dict):
            brand["contact_url"] = contact_url

    engine_overrides: list[dict[str, Any]] = []
    for name, shortcut in enabled:
        engine_overrides.append({
            "name": name,
            "disabled": False,
            "shortcut": shortcut,
            "timeout": engine_timeout,
        })
    for name in inactive:
        engine_overrides.append({"name": name, "inactive": True})

    current = settings.get("engines", [])
    if not isinstance(current, list):
        raise ValueError("SearXNG settings.engines must be a list.")
    existing_by_name = {
        str(item.get("name", "")).casefold(): item
        for item in current
        if isinstance(item, dict) and item.get("name")
    }
    for override in engine_overrides:
        key = override["name"].casefold()
        existing = existing_by_name.get(key)
        if existing is None:
            current.append(override)
            existing_by_name[key] = override
        else:
            existing.update(override)
            if "inactive" in override:
                existing.pop("disabled", None)
    settings["engines"] = current

    _atomic_write(
        settings_file,
        yaml.safe_dump(settings, sort_keys=False, allow_unicode=True),
    )
    # The inherited profile also contains general-provider overrides (including
    # providers not selected by the Local Prospect Radar launcher). Filter it
    # to the two social engines so the launcher's provider list remains the
    # single source of truth and old profile entries cannot re-enable providers.
    profile_payload = _load_yaml(profile_file, "BettaFish SearXNG profile")
    profile_engines = profile_payload.get("engines")
    if not isinstance(profile_engines, list):
        raise ValueError("BettaFish SearXNG profile must contain an engines list.")
    social_names = {
        "bettafish-facebook-social",
        "bettafish-linkedin-social",
    }
    social_engines = [
        entry for entry in profile_engines
        if isinstance(entry, dict)
        and str(entry.get("name", "")).casefold() in social_names
    ]
    found_social = {str(entry.get("name", "")).casefold() for entry in social_engines}
    if found_social != social_names:
        missing = sorted(social_names - found_social)
        raise ValueError(
            "BettaFish profile is missing required social engines: " + ", ".join(missing)
        )
    filtered_profile = {
        "use_default_settings": profile_payload.get("use_default_settings"),
        "engines": social_engines,
        "outgoing": profile_payload.get("outgoing", {}),
    }
    with tempfile.TemporaryDirectory(prefix="bettafish-social-profile-") as temporary_dir:
        filtered_profile_path = Path(temporary_dir) / "social-only-profile.yml"
        filtered_profile_path.write_text(
            yaml.safe_dump(filtered_profile, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        apply_profile(settings_file, filtered_profile_path, bridge_port=bridge_port)

    engine_payload = {
        "schema_version": 1,
        "enabled_engines": [
            {"name": name, "shortcut": shortcut}
            for name, shortcut in enabled
        ],
        "social_engine_shortcuts": ["fbsocial", "lisocial"],
        "max_concurrent_searches": concurrency,
    }
    _atomic_write(config_file, json.dumps(engine_payload, indent=2) + "\n")
    return {
        "settings_path": str(settings_file),
        "engine_config_path": str(config_file),
        "enabled_engines": len(enabled),
        "inactive_engines": len(inactive),
        "bridge_port": bridge_port,
        "search_concurrency": concurrency,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True)
    parser.add_argument("--defaults", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--engine-config", required=True)
    parser.add_argument("--bridge-port", type=int, default=8766)
    args = parser.parse_args()
    try:
        result = configure(
            settings_path=args.settings,
            defaults_path=args.defaults,
            profile_path=args.profile,
            engine_config_path=args.engine_config,
            bridge_port=args.bridge_port,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"SearXNG configuration failed: {exc}", flush=True)
        return 1
    print(json.dumps(result, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
