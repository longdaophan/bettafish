from __future__ import annotations

import json

import pytest

from OpportunityEngine.engine_config import load_enabled_engines, load_engine_shortcuts


def write_config(path, engines):
    path.write_text(
        json.dumps({"schema_version": 1, "enabled_engines": engines}),
        encoding="utf-8",
    )


def test_missing_launcher_config_delegates_to_searxng_preferences(tmp_path):
    assert load_engine_shortcuts(tmp_path / "not-created.json") == ()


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
    config.write_text(json.dumps({"schema_version": 2, "enabled_engines": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 1"):
        load_engine_shortcuts(config)
