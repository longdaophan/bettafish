"""Merge the BettaFish SearXNG profile into an existing local settings.yml.

This intentionally updates only the two BettaFish social engines and adds the
JSON output format if it is missing. Existing server secrets, bind settings,
provider selections, and TLS verification configuration are preserved.
"""

from __future__ import annotations

import argparse
import copy
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from typing import Any

import yaml


EXPECTED_SOCIAL_ENGINES = {
    "bettafish-facebook-social": ("fbsocial", "facebook"),
    "bettafish-linkedin-social": ("lisocial", "linkedin"),
}


def _load_yaml(path: Path, label: str) -> dict[str, Any]:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"{label} is not valid YAML: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must contain a YAML mapping.")
    return payload


def _validate_and_retarget_engine(
    raw: Any,
    *,
    expected_name: str,
    expected_shortcut: str,
    expected_provider: str,
    bridge_port: int,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{expected_name} must be a YAML mapping.")
    engine = copy.deepcopy(raw)
    if engine.get("name") != expected_name:
        raise ValueError(f"Unexpected social engine name for {expected_name}.")
    if engine.get("engine") != "json_engine":
        raise ValueError(f"{expected_name} must use SearXNG's json_engine.")
    # The local bridge endpoint is HTTP on loopback. SearXNG disables HTTP
    # for engines by default, so this must be explicitly enabled per engine.
    if engine.get("enable_http") is not True:
        raise ValueError(
            f"{expected_name} must set enable_http: true for the local HTTP bridge."
        )
    if engine.get("shortcut") != expected_shortcut:
        raise ValueError(f"{expected_name} has an unexpected shortcut.")
    if engine.get("disabled") is not True:
        raise ValueError(
            f"{expected_name} must set disabled: true so it runs only when "
            "explicitly selected with its !bang shortcut."
        )
    if engine.get("results_query") != "results":
        raise ValueError(f"{expected_name} must map the results field.")
    if engine.get("url_query") != "url":
        raise ValueError(f"{expected_name} must map the URL field.")
    if engine.get("title_query") != "title":
        raise ValueError(f"{expected_name} must map the title field.")
    if engine.get("content_query") != "snippet":
        raise ValueError(f"{expected_name} must map the snippet field.")

    search_url = engine.get("search_url")
    if not isinstance(search_url, str):
        raise ValueError(f"{expected_name} is missing search_url.")
    parsed = urlsplit(search_url)
    query = parse_qs(parsed.query)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.path != "/search"
        or query.get("provider") != [expected_provider]
        or query.get("query") != ["{query}"]
    ):
        raise ValueError(
            f"{expected_name} must target the local SocialSourceBridge "
            f"provider={expected_provider} endpoint."
        )

    # Keep SearXNG's {query} template token literal; URL-encoding braces
    # here would prevent the engine from substituting the search term.
    engine["search_url"] = (
        f"http://127.0.0.1:{bridge_port}/search"
        f"?provider={expected_provider}&query={{query}}"
    )
    return engine


def apply_profile(
    settings_path: str | Path,
    profile_path: str | Path,
    *,
    bridge_port: int = 8766,
) -> tuple[str, ...]:
    """Apply both social engine definitions without replacing local settings."""
    settings_file = Path(settings_path).expanduser()
    profile_file = Path(profile_path).expanduser()
    if not settings_file.is_file():
        raise ValueError(f"SearXNG settings file does not exist: {settings_file}")
    if not profile_file.is_file():
        raise ValueError(f"BettaFish profile file does not exist: {profile_file}")
    if isinstance(bridge_port, bool) or not 1 <= int(bridge_port) <= 65535:
        raise ValueError("bridge_port must be an integer from 1 to 65535.")
    bridge_port = int(bridge_port)

    settings = _load_yaml(settings_file, "SearXNG settings")
    profile = _load_yaml(profile_file, "BettaFish SearXNG profile")
    if profile.get("use_default_settings") is not True:
        raise ValueError("The BettaFish profile must set use_default_settings: true.")

    profile_engines = profile.get("engines")
    if not isinstance(profile_engines, list):
        raise ValueError("The BettaFish profile must contain an engines list.")

    profile_by_name: dict[str, dict[str, Any]] = {}
    for raw in profile_engines:
        if not isinstance(raw, dict):
            raise ValueError("Every profile engine must be a YAML mapping.")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Every profile engine must have a non-empty name.")
        key = name.casefold()
        if key in profile_by_name:
            raise ValueError(f"Duplicate profile engine name: {name}.")
        profile_by_name[key] = raw

    expected_names = {name.casefold() for name in EXPECTED_SOCIAL_ENGINES}
    if not expected_names.issubset(profile_by_name):
        missing = sorted(expected_names - set(profile_by_name))
        raise ValueError(
            "The profile is missing required social engines: " + ", ".join(missing)
        )

    current_engines = settings.get("engines", [])
    if not isinstance(current_engines, list):
        raise ValueError("SearXNG settings engines must be a list.")

    # Migrate from the first profile version, whose underscore-containing
    # names are rejected by SearXNG's engine loader.
    legacy_names = {
        "bettafish_facebook_social",
        "bettafish_linkedin_social",
    }
    changed_names: list[str] = []
    retained_engines = []
    for raw in current_engines:
        name = raw.get("name") if isinstance(raw, dict) else None
        if isinstance(name, str) and name.casefold() in legacy_names:
            changed_names.append(f"removed legacy engine {name}")
        else:
            retained_engines.append(raw)
    current_engines = retained_engines

    existing_by_name: dict[str, dict[str, Any]] = {}
    for raw in current_engines:
        if not isinstance(raw, dict):
            raise ValueError("Every existing SearXNG engine must be a mapping.")
        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Every existing SearXNG engine must have a name.")
        key = name.casefold()
        if key in existing_by_name:
            raise ValueError(f"Duplicate engine name in settings.yml: {name}.")
        existing_by_name[key] = raw

    for name, (shortcut, provider) in EXPECTED_SOCIAL_ENGINES.items():
        key = name.casefold()
        desired = _validate_and_retarget_engine(
            profile_by_name[key],
            expected_name=name,
            expected_shortcut=shortcut,
            expected_provider=provider,
            bridge_port=bridge_port,
        )
        existing = existing_by_name.get(key)
        if existing is None:
            current_engines.append(desired)
            existing_by_name[key] = desired
            changed_names.append(name)
        else:
            merged = {**existing, **desired}
            if merged != existing:
                existing.clear()
                existing.update(merged)
                changed_names.append(name)

    settings["engines"] = current_engines

    # The Windows launcher already sets these values from its environment.
    # Use the profile only as a fallback and never replace its CA verify path.
    profile_outgoing = profile.get("outgoing", {})
    if not isinstance(profile_outgoing, dict):
        raise ValueError("The profile outgoing section must be a mapping.")
    outgoing = settings.setdefault("outgoing", {})
    if not isinstance(outgoing, dict):
        raise ValueError("SearXNG settings outgoing section must be a mapping.")
    for key, value in profile_outgoing.items():
        if key not in outgoing:
            outgoing[key] = value
            changed_names.append(f"outgoing.{key}")

    if "use_default_settings" not in settings:
        settings["use_default_settings"] = True
        changed_names.append("use_default_settings")

    search = settings.setdefault("search", {})
    if not isinstance(search, dict):
        raise ValueError("SearXNG settings search section must be a mapping.")
    formats = search.setdefault("formats", [])
    if not isinstance(formats, list):
        raise ValueError("SearXNG settings search.formats must be a list.")
    if "json" not in formats:
        formats.append("json")
        changed_names.append("search.formats=json")

    if not changed_names:
        return ()

    backup_file = settings_file.with_suffix(settings_file.suffix + ".pre-bettafish-social.bak")
    if not backup_file.exists():
        shutil.copy2(settings_file, backup_file)

    temporary = settings_file.with_name(settings_file.name + ".bettafish.tmp")
    try:
        temporary.write_text(
            yaml.safe_dump(settings, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        os.replace(temporary, settings_file)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass

    return tuple(changed_names)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, help="Path to SearXNG settings.yml.")
    parser.add_argument("--profile", required=True, help="Path to opportunity-engine-profile.yml.")
    parser.add_argument(
        "--bridge-port",
        type=int,
        default=8766,
        help="Local SocialSourceBridge port (default: 8766).",
    )
    args = parser.parse_args(argv)

    try:
        changed = apply_profile(
            args.settings,
            args.profile,
            bridge_port=args.bridge_port,
        )
    except (OSError, ValueError) as exc:
        print(f"SearXNG profile configuration failed: {exc}", file=sys.stderr)
        return 1

    if changed:
        print("Applied BettaFish SearXNG profile changes: " + ", ".join(changed))
    else:
        print("BettaFish SearXNG profile is already applied; no changes needed.")
    print("Preserved existing server, provider selection, and TLS settings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
