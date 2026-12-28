from __future__ import annotations

from pathlib import Path

import yaml

from scripts.searxng_engine_smoke_test import load_configured_targets


ROOT = Path(__file__).resolve().parents[1]
PROFILE_PATH = ROOT / "searxng" / "opportunity-engine-profile.yml"
EXPECTED_ENABLED = {"bing", "brave", "qwant", "yahoo"}
EXPECTED_INACTIVE = {"duckduckgo", "google cse"}
EXPECTED_SHORTCUTS = {
    "bing": "bi",
    "brave": "br",
    "qwant": "qw",
    "yahoo": "yh",
}


def _load_profile():
    profile = yaml.safe_load(PROFILE_PATH.read_text(encoding="utf-8"))
    assert isinstance(profile, dict)
    return profile


def _engines_by_name(profile):
    engines = profile.get("engines")
    assert isinstance(engines, list)
    assert all(isinstance(item, dict) and item.get("name") for item in engines)
    names = [item["name"] for item in engines]
    assert len(names) == len(set(names)), "duplicate engine names in profile"
    return {item["name"]: item for item in engines}


def test_profile_is_valid_yaml_and_uses_default_engine_merge():
    profile = _load_profile()
    assert profile["use_default_settings"] is True
    assert set(profile) == {"use_default_settings", "engines", "outgoing"}


def test_profile_enables_independent_general_search_engines():
    engines = _engines_by_name(_load_profile())
    assert EXPECTED_ENABLED <= engines.keys()
    for name in EXPECTED_ENABLED:
        assert engines[name].get("disabled") is False
        assert engines[name].get("timeout") == 8.0


def test_profile_removes_known_failing_engines_from_the_registry():
    engines = _engines_by_name(_load_profile())
    assert EXPECTED_INACTIVE <= engines.keys()
    for name in EXPECTED_INACTIVE:
        assert engines[name].get("inactive") is True
        assert engines[name].get("disabled") is not False


def test_engine_timeouts_are_bounded_and_positive():
    engines = _engines_by_name(_load_profile())
    for name in EXPECTED_ENABLED:
        timeout = engines[name]["timeout"]
        assert isinstance(timeout, (int, float))
        assert 1.0 <= timeout <= 10.0


def test_profile_contains_no_credentials_or_local_server_secrets():
    text = PROFILE_PATH.read_text(encoding="utf-8").lower()
    for forbidden in ("api_key:", "secret_key:", "password:", "token:"):
        assert forbidden not in text


def test_profile_template_keeps_initial_enabled_engine_examples():
    engines = _engines_by_name(_load_profile())
    assert EXPECTED_ENABLED <= engines.keys()
    for name, shortcut in EXPECTED_SHORTCUTS.items():
        assert engines[name].get("disabled") is False
        assert engines[name].get("timeout") == 8.0


def test_smoke_test_reads_provider_targets_from_launcher_config(tmp_path):
    import json

    config = tmp_path / "searxng-engine-config.json"
    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [
            {"name": name, "shortcut": shortcut}
            for name, shortcut in EXPECTED_SHORTCUTS.items()
        ],
    }), encoding="utf-8")
    targets = load_configured_targets(config)
    assert {target.name.casefold(): target.shortcut for target in targets} == EXPECTED_SHORTCUTS



def test_profile_sets_bounded_outgoing_timeouts():
    outgoing = _load_profile().get("outgoing", {})
    assert outgoing["request_timeout"] == 8.0
    assert outgoing["max_request_timeout"] == 12.0
