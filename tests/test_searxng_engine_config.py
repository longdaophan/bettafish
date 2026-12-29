from __future__ import annotations

import json

import pytest

from OpportunityEngine.engine_config import (
    load_enabled_engines,
    load_engine_shortcuts,
    load_search_concurrency,
    load_social_engine_shortcuts,
)


def write_config(path, engines, social=None):
    payload = {"schema_version": 1, "enabled_engines": engines}
    if social is not None:
        payload["social_engine_shortcuts"] = social
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_missing_launcher_config_delegates_to_searxng_preferences(tmp_path):
    missing = tmp_path / "not-created.json"
    assert load_engine_shortcuts(missing) == ()
    assert load_social_engine_shortcuts(missing) == ()


def test_launcher_config_is_read_again_after_batch_file_changes(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [
        {"name": "bing", "shortcut": "bi"},
        {"name": "brave", "shortcut": "br"},
    ])
    assert load_engine_shortcuts(config) == ("bi", "br")
    assert load_enabled_engines(config) == (("bing", "bi"), ("brave", "br"))

    write_config(config, [{"name": "yahoo", "shortcut": "yh"}])
    assert load_engine_shortcuts(config) == ("yh",)
    assert load_enabled_engines(config) == (("yahoo", "yh"),)


def test_launcher_config_rejects_invalid_shortcuts_and_duplicate_names(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [{"name": "bing", "shortcut": "not a shortcut"}])
    with pytest.raises(ValueError, match="valid SearXNG shortcut"):
        load_engine_shortcuts(config)

    write_config(config, [
        {"name": "bing", "shortcut": "bi"},
        {"name": "BING", "shortcut": "b2"},
    ])
    with pytest.raises(ValueError, match="Duplicate enabled SearXNG engine name"):
        load_engine_shortcuts(config)


def test_launcher_config_requires_supported_schema(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    config.write_text(
        json.dumps({"schema_version": 2, "enabled_engines": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="schema_version 1"):
        load_engine_shortcuts(config)


def test_social_shortcuts_are_optional_and_loaded_from_config(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [{"name": "bing", "shortcut": "bi"}], ["fbsocial", "lisocial"])
    assert load_social_engine_shortcuts(config) == ("fbsocial", "lisocial")


def test_environment_social_shortcuts_override_file(monkeypatch, tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [], ["fbsocial", "lisocial"])
    monkeypatch.setenv("BETTAFISH_SOCIAL_ENGINE_SHORTCUTS", "lisocial")
    assert load_social_engine_shortcuts(config) == ("lisocial",)

    monkeypatch.setenv("BETTAFISH_SOCIAL_ENGINE_SHORTCUTS", "")
    assert load_social_engine_shortcuts(config) == ()


@pytest.mark.parametrize(
    "social",
    [["bad shortcut"], ["fbsocial", "fbsocial"], "fbsocial", [None]],
)
def test_social_shortcuts_reject_invalid_or_duplicate_values(tmp_path, social):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [], social)
    with pytest.raises(ValueError):
        load_social_engine_shortcuts(config)


def test_search_concurrency_defaults_to_one_without_launcher_config(tmp_path):
    assert load_search_concurrency(tmp_path / "not-created.json") == 1


def test_search_concurrency_is_reloaded_from_launcher_config(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [{"name": "bing", "shortcut": "bi"}])
    payload = json.loads(config.read_text(encoding="utf-8"))
    payload["max_concurrent_searches"] = 1
    config.write_text(json.dumps(payload), encoding="utf-8")
    assert load_search_concurrency(config) == 1

    payload["max_concurrent_searches"] = 4
    config.write_text(json.dumps(payload), encoding="utf-8")
    assert load_search_concurrency(config) == 4


@pytest.mark.parametrize("value", [0, 6, True, "2", 2.0])
def test_search_concurrency_rejects_invalid_values(tmp_path, value):
    config = tmp_path / "searxng-engine-config.json"
    write_config(config, [{"name": "bing", "shortcut": "bi"}])
    payload = json.loads(config.read_text(encoding="utf-8"))
    payload["max_concurrent_searches"] = value
    config.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="integer from 1 to 5"):
        load_search_concurrency(config)
