from __future__ import annotations

import json

import pytest

from scripts.configure_social_source_shortcuts import (
    configure_shortcuts,
    main,
)


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_enable_shortcuts_preserves_existing_engines_and_creates_backup(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    original = {
        "schema_version": 1,
        "enabled_engines": [
            {"name": "Bing", "shortcut": "bi"},
            {"name": "Yahoo", "shortcut": "yh"},
        ],
        "max_concurrent_searches": 2,
        "custom_operator_setting": "keep-me",
    }
    config.write_text(json.dumps(original), encoding="utf-8")
    original_bytes = config.read_bytes()

    assert configure_shortcuts(config) == config
    payload = _read(config)
    assert payload["enabled_engines"] == original["enabled_engines"]
    assert payload["max_concurrent_searches"] == 2
    assert payload["custom_operator_setting"] == "keep-me"
    assert payload["social_engine_shortcuts"] == ["fbsocial", "lisocial"]
    assert config.with_suffix(".json.bak").read_bytes() == original_bytes

    updated_bytes = config.read_bytes()
    configure_shortcuts(config)
    assert config.read_bytes() == updated_bytes


def test_disable_removes_only_managed_social_shortcuts(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [{"name": "Bing", "shortcut": "bi"}],
        "social_engine_shortcuts": ["customsocial", "fbsocial", "lisocial"],
    }), encoding="utf-8")

    configure_shortcuts(config, enabled=False)
    payload = _read(config)
    assert payload["enabled_engines"] == [{"name": "Bing", "shortcut": "bi"}]
    assert payload["social_engine_shortcuts"] == ["customsocial"]


def test_missing_config_creates_valid_optional_social_selection(tmp_path):
    config = tmp_path / "new" / "config.json"
    configure_shortcuts(config)
    payload = _read(config)
    assert payload == {
        "schema_version": 1,
        "enabled_engines": [],
        "max_concurrent_searches": 1,
        "social_engine_shortcuts": ["fbsocial", "lisocial"],
    }
    assert not config.with_suffix(".json.bak").exists()


def test_invalid_schema_and_invalid_social_values_are_rejected(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"schema_version": 2, "enabled_engines": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 1"):
        configure_shortcuts(config)

    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [],
        "social_engine_shortcuts": "fbsocial",
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="must be a list"):
        configure_shortcuts(config)


def test_cli_enables_and_disables_without_touching_general_engines(tmp_path, capsys):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [{"name": "Brave", "shortcut": "br"}],
    }), encoding="utf-8")

    assert main(["--config", str(config)]) == 0
    assert "shortcuts enabled" in capsys.readouterr().out
    assert _read(config)["social_engine_shortcuts"] == ["fbsocial", "lisocial"]

    assert main(["--config", str(config), "--disable"]) == 0
    assert "shortcuts disabled" in capsys.readouterr().out
    assert _read(config)["enabled_engines"] == [{"name": "Brave", "shortcut": "br"}]
    assert "social_engine_shortcuts" not in _read(config)
