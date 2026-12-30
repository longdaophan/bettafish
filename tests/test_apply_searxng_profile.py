from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from scripts.apply_searxng_profile import apply_profile


ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "searxng" / "opportunity-engine-profile.yml"


def _write_settings(path: Path, payload: dict) -> bytes:
    rendered = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
    path.write_text(rendered, encoding="utf-8")
    return rendered.encode("utf-8")


def _read_settings(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _base_settings() -> dict:
    return {
        "use_default_settings": True,
        "server": {
            "secret_key": "local-only-secret",
            "bind_address": "127.0.0.1",
            "port": 8888,
        },
        "search": {"formats": ["html", "json"], "safe_search": 0},
        "outgoing": {
            "verify": r"C:\Users\tester\searxng\windows-ca-bundle.pem",
            "request_timeout": 9.0,
            "max_request_timeout": 14.0,
        },
        "engines": [
            {
                "name": "bing",
                "shortcut": "bi",
                "disabled": True,
                "timeout": 7.0,
                "local_provider_flag": "keep-me",
            }
        ],
    }


def test_profile_merge_adds_social_engines_and_preserves_local_settings(tmp_path):
    settings_path = tmp_path / "settings.yml"
    original_bytes = _write_settings(settings_path, _base_settings())

    changed = apply_profile(settings_path, PROFILE)

    assert set(changed) == {
        "bettafish-facebook-social",
        "bettafish-linkedin-social",
    }
    actual = _read_settings(settings_path)
    assert actual["server"] == _base_settings()["server"]
    assert actual["outgoing"] == _base_settings()["outgoing"]
    assert actual["engines"][0] == _base_settings()["engines"][0]

    social = {
        entry["name"]: entry
        for entry in actual["engines"]
        if entry["name"].startswith("bettafish-")
    }
    assert set(social) == {
        "bettafish-facebook-social",
        "bettafish-linkedin-social",
    }
    assert social["bettafish-facebook-social"]["shortcut"] == "fbsocial"
    assert social["bettafish-linkedin-social"]["shortcut"] == "lisocial"
    assert social["bettafish-facebook-social"]["enable_http"] is True
    assert social["bettafish-linkedin-social"]["enable_http"] is True
    assert social["bettafish-facebook-social"]["disabled"] is True
    assert social["bettafish-linkedin-social"]["disabled"] is True
    assert social["bettafish-facebook-social"]["search_url"] == (
        "http://127.0.0.1:8766/search?provider=facebook&query={query}"
    )
    assert social["bettafish-linkedin-social"]["search_url"] == (
        "http://127.0.0.1:8766/search?provider=linkedin&query={query}"
    )
    assert actual["search"]["formats"] == ["html", "json"]

    backup = settings_path.with_suffix(".yml.pre-bettafish-social.bak")
    assert backup.read_bytes() == original_bytes


def test_profile_merge_is_idempotent_and_does_not_overwrite_original_backup(tmp_path):
    settings_path = tmp_path / "settings.yml"
    _write_settings(settings_path, _base_settings())

    first = apply_profile(settings_path, PROFILE)
    after_first = settings_path.read_bytes()
    backup = settings_path.with_suffix(".yml.pre-bettafish-social.bak")
    original_backup = backup.read_bytes()

    second = apply_profile(settings_path, PROFILE)

    assert first
    assert second == ()
    assert settings_path.read_bytes() == after_first
    assert backup.read_bytes() == original_backup


def test_profile_merge_retargets_bridge_port_and_keeps_query_template(tmp_path):
    settings_path = tmp_path / "settings.yml"
    _write_settings(settings_path, _base_settings())

    apply_profile(settings_path, PROFILE, bridge_port=9876)

    engines = {
        entry["name"]: entry
        for entry in _read_settings(settings_path)["engines"]
    }
    assert engines["bettafish-facebook-social"]["search_url"] == (
        "http://127.0.0.1:9876/search?provider=facebook&query={query}"
    )
    assert engines["bettafish-linkedin-social"]["search_url"] == (
        "http://127.0.0.1:9876/search?provider=linkedin&query={query}"
    )


def test_profile_merge_updates_existing_social_engine_and_preserves_extra_keys(tmp_path):
    settings_path = tmp_path / "settings.yml"
    payload = _base_settings()
    payload["engines"].append({
        "name": "bettafish-facebook-social",
        "engine": "old_engine",
        "shortcut": "old",
        "local_extra_setting": "preserve",
    })
    _write_settings(settings_path, payload)

    apply_profile(settings_path, PROFILE)

    actual = _read_settings(settings_path)
    facebook = [
        item for item in actual["engines"]
        if item["name"] == "bettafish-facebook-social"
    ]
    assert len(facebook) == 1
    assert facebook[0]["engine"] == "json_engine"
    assert facebook[0]["shortcut"] == "fbsocial"
    assert facebook[0]["local_extra_setting"] == "preserve"


def test_profile_merge_migrates_legacy_underscore_engine_names(tmp_path):
    settings_path = tmp_path / "settings.yml"
    payload = _base_settings()
    payload["engines"].extend([
        {
            "name": "bettafish_facebook_social",
            "engine": "json_engine",
            "shortcut": "fbsocial",
            "disabled": False,
        },
        {
            "name": "bettafish_linkedin_social",
            "engine": "json_engine",
            "shortcut": "lisocial",
            "disabled": False,
        },
    ])
    _write_settings(settings_path, payload)

    changed = apply_profile(settings_path, PROFILE)

    actual = _read_settings(settings_path)
    names = [item["name"] for item in actual["engines"]]
    assert "bettafish_facebook_social" not in names
    assert "bettafish_linkedin_social" not in names
    assert "bettafish-facebook-social" in names
    assert "bettafish-linkedin-social" in names
    assert any("removed legacy engine bettafish_facebook_social" == item for item in changed)
    assert any("removed legacy engine bettafish_linkedin_social" == item for item in changed)


def test_profile_merge_adds_json_format_and_default_merge_flag_when_missing(tmp_path):
    settings_path = tmp_path / "settings.yml"
    payload = _base_settings()
    payload.pop("use_default_settings")
    payload["search"]["formats"] = ["html"]
    _write_settings(settings_path, payload)

    apply_profile(settings_path, PROFILE)

    actual = _read_settings(settings_path)
    assert actual["use_default_settings"] is True
    assert actual["search"]["formats"] == ["html", "json"]


def test_profile_merge_rejects_duplicate_engine_names_without_writing(tmp_path):
    settings_path = tmp_path / "settings.yml"
    payload = _base_settings()
    payload["engines"].append(dict(payload["engines"][0]))
    original = _write_settings(settings_path, payload)

    with pytest.raises(ValueError, match="Duplicate engine name"):
        apply_profile(settings_path, PROFILE)

    assert settings_path.read_bytes() == original
    assert not settings_path.with_suffix(".yml.pre-bettafish-social.bak").exists()


@pytest.mark.parametrize("port", [0, 65536, -1, True])
def test_profile_merge_rejects_invalid_bridge_ports(tmp_path, port):
    settings_path = tmp_path / "settings.yml"
    _write_settings(settings_path, _base_settings())

    with pytest.raises(ValueError, match="bridge_port"):
        apply_profile(settings_path, PROFILE, bridge_port=port)




def test_profile_merge_rejects_social_engines_without_http_enabled(tmp_path):
    settings_path = tmp_path / "settings.yml"
    original = _write_settings(settings_path, _base_settings())
    profile_path = tmp_path / "profile-with-http-disabled.yml"
    profile = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    facebook = next(
        item for item in profile["engines"]
        if item["name"] == "bettafish-facebook-social"
    )
    facebook.pop("enable_http", None)
    profile_path.write_text(
        yaml.safe_dump(profile, sort_keys=False),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="enable_http: true"):
        apply_profile(settings_path, profile_path)

    assert settings_path.read_bytes() == original
    assert not settings_path.with_suffix(".yml.pre-bettafish-social.bak").exists()


def test_profile_merge_rejects_profile_missing_social_engine(tmp_path):
    settings_path = tmp_path / "settings.yml"
    original = _write_settings(settings_path, _base_settings())
    profile_path = tmp_path / "bad-profile.yml"
    profile_path.write_text(
        "use_default_settings: true\nengines: []\noutgoing: {}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required social engines"):
        apply_profile(settings_path, profile_path)

    assert settings_path.read_bytes() == original
    assert not settings_path.with_suffix(".yml.pre-bettafish-social.bak").exists()


def test_profile_rejects_social_engines_enabled_for_all_general_searches(tmp_path):
    settings_path = tmp_path / "settings.yml"
    original = _write_settings(settings_path, _base_settings())
    profile_path = tmp_path / "profile-enabled-by-default.yml"
    profile = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
    facebook = next(
        item for item in profile["engines"]
        if item["name"] == "bettafish-facebook-social"
    )
    facebook["disabled"] = False
    profile_path.write_text(
        yaml.safe_dump(profile, sort_keys=False),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="disabled: true"):
        apply_profile(settings_path, profile_path)

    assert settings_path.read_bytes() == original
    assert not settings_path.with_suffix(".yml.pre-bettafish-social.bak").exists()
