from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from scripts.configure_searxng_container import configure

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "searxng" / "opportunity-engine-profile.yml"
DEFAULTS = (
    "bing:bi,brave:br,duckduckgo:ddg,google cse:goc,yahoo:yh,seznam:szn,"
    "naver:nvr,360search:360so,baidu:bd,quark:qk,sogou:sogou"
)
ENGINE_NAMES = [
    "bing", "brave", "duckduckgo", "google cse", "yahoo", "seznam",
    "naver", "360search", "baidu", "quark", "sogou", "google", "qwant",
]


def make_inputs(tmp_path: Path):
    settings = tmp_path / "settings.yml"
    defaults = tmp_path / "default-settings.yml"
    engine_config = tmp_path / "searxng-engine-config.json"
    settings.write_text(yaml.safe_dump({
        "use_default_settings": True,
        "server": {"secret_key": "placeholder", "bind_address": "127.0.0.1", "port": 8888},
        "search": {"formats": ["html"], "safe_search": 1},
        "outgoing": {"verify": True},
        "redis": {"url": "redis://localhost:6379/0"},
        "engines": [],
    }), encoding="utf-8")
    defaults.write_text(yaml.safe_dump({
        "engines": [{"name": name, "disabled": True} for name in ENGINE_NAMES],
    }), encoding="utf-8")
    return settings, defaults, engine_config


def env(**overrides: str) -> dict[str, str]:
    values = {
        "SEARXNG_SECRET": "test-only-searxng-secret-longer-than-thirty-two-characters",
        "OPPORTUNITY_ENABLED_ENGINES": DEFAULTS,
        "OPPORTUNITY_INACTIVE_ENGINES": "",
        "OPPORTUNITY_ENGINE_TIMEOUT": "8",
        "SEARXNG_OUTGOING_TIMEOUT": "8",
        "SEARXNG_MAX_REQUEST_TIMEOUT": "12",
        "SEARXNG_CONTACT_URL": "https://github.com/longdaophan/bettafish/issues",
        "OPPORTUNITY_SEARCH_CONCURRENCY": "1",
    }
    values.update(overrides)
    return values


def run_config(tmp_path: Path, **kwargs):
    settings, defaults, engine_config = make_inputs(tmp_path)
    result = configure(
        settings_path=settings,
        defaults_path=defaults,
        profile_path=PROFILE,
        engine_config_path=engine_config,
        environ=env(**kwargs),
    )
    return settings, engine_config, result


def test_default_configuration_matches_windows_launcher_and_keeps_social_engines(tmp_path):
    settings_file, config_file, result = run_config(tmp_path)
    settings = yaml.safe_load(settings_file.read_text(encoding="utf-8"))
    engine_config = json.loads(config_file.read_text(encoding="utf-8"))
    engines = {item["name"]: item for item in settings["engines"]}

    assert settings["server"]["bind_address"] == "0.0.0.0"
    assert settings["server"]["port"] == 8080
    assert settings["server"]["secret_key"] == env()["SEARXNG_SECRET"]
    assert settings["general"]["contact_url"] == env()["SEARXNG_CONTACT_URL"]
    assert settings["search"]["formats"] == ["html", "json"]
    assert settings["search"]["safe_search"] == 0
    assert settings["outgoing"]["verify"] is True
    assert settings["outgoing"]["request_timeout"] == 8
    assert settings["outgoing"]["max_request_timeout"] == 12
    assert settings["valkey"]["url"] == "valkey://valkey:6379/0"

    for entry in DEFAULTS.split(","):
        name, shortcut = entry.split(":", 1)
        assert engines[name]["disabled"] is False
        assert engines[name]["shortcut"] == shortcut
        assert engines[name]["timeout"] == 8

    assert "google" not in engines and "qwant" not in engines
    assert engines["bettafish-facebook-social"]["search_url"] == (
        "http://127.0.0.1:8766/search?provider=facebook&query={query}"
    )
    assert engines["bettafish-linkedin-social"]["search_url"] == (
        "http://127.0.0.1:8766/search?provider=linkedin&query={query}"
    )
    assert engines["bettafish-facebook-social"]["enable_http"] is True
    assert engines["bettafish-linkedin-social"]["enable_http"] is True
    assert engines["bettafish-facebook-social"]["disabled"] is False
    assert engines["bettafish-linkedin-social"]["disabled"] is False
    assert engine_config["social_engine_shortcuts"] == ["fbsocial", "lisocial"]
    assert engine_config["max_concurrent_searches"] == 1
    assert result["enabled_engines"] == 11


def test_bridge_port_is_configurable(tmp_path):
    settings_file, defaults_file, engine_config_file = make_inputs(tmp_path)
    configure(
        settings_path=settings_file,
        defaults_path=defaults_file,
        profile_path=PROFILE,
        engine_config_path=engine_config_file,
        bridge_port=9876,
        environ=env(),
    )
    settings = yaml.safe_load(settings_file.read_text(encoding="utf-8"))
    engines = {item["name"]: item for item in settings["engines"]}
    assert ":9876/" in engines["bettafish-facebook-social"]["search_url"]
    assert ":9876/" in engines["bettafish-linkedin-social"]["search_url"]


def test_unknown_provider_is_rejected_without_writing_settings(tmp_path):
    settings, defaults, engine_config = make_inputs(tmp_path)
    before = settings.read_bytes()
    with pytest.raises(ValueError, match="not present in this SearXNG version"):
        configure(
            settings_path=settings,
            defaults_path=defaults,
            profile_path=PROFILE,
            engine_config_path=engine_config,
            environ=env(OPPORTUNITY_ENABLED_ENGINES="not-a-real-engine:bad"),
        )
    assert settings.read_bytes() == before
    assert not engine_config.exists()


@pytest.mark.parametrize("secret", ["", "too-short"])
def test_secret_must_be_at_least_32_characters(tmp_path, secret):
    settings, defaults, engine_config = make_inputs(tmp_path)
    with pytest.raises(ValueError, match="SEARXNG_SECRET"):
        configure(
            settings_path=settings,
            defaults_path=defaults,
            profile_path=PROFILE,
            engine_config_path=engine_config,
            environ=env(SEARXNG_SECRET=secret),
        )


def test_duplicate_shortcuts_and_enabled_inactive_overlap_are_rejected(tmp_path):
    settings, defaults, engine_config = make_inputs(tmp_path)
    with pytest.raises(ValueError, match="Duplicate enabled engine shortcut"):
        configure(
            settings_path=settings,
            defaults_path=defaults,
            profile_path=PROFILE,
            engine_config_path=engine_config,
            environ=env(OPPORTUNITY_ENABLED_ENGINES="bing:x,brave:x"),
        )

    with pytest.raises(ValueError, match="both enabled and inactive"):
        configure(
            settings_path=settings,
            defaults_path=defaults,
            profile_path=PROFILE,
            engine_config_path=engine_config,
            environ=env(OPPORTUNITY_INACTIVE_ENGINES="bing"),
        )


def test_compose_preserves_loopback_bridge_and_persistent_data():
    compose = yaml.safe_load((ROOT / "docker-compose.codespaces.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert services["searxng"]["network_mode"] == "service:bettafish"
    assert services["searxng-config"]["environment"]["SEARXNG_CONTACT_URL"] == "${SEARXNG_CONTACT_URL:-https://github.com/longdaophan/bettafish/issues}"
    assert services["bettafish"]["environment"]["SEARXNG_BASE_URL"] == "http://127.0.0.1:8080"
    assert services["bettafish"]["environment"]["BETTAFISH_SOCIAL_BRIDGE_PORT"] == "${BETTAFISH_SOCIAL_BRIDGE_PORT:-8766}"
    assert any(str(port).endswith(":8080") for port in services["bettafish"]["ports"])
    assert "8766" not in [str(port).split(":", 1)[0] for port in services["bettafish"]["ports"]]
    assert services["mysql"]["image"].startswith("mysql:8.4")
    assert services["valkey"]["image"].startswith("valkey/valkey:8")
    assert "mysql-data" in compose["volumes"]
    assert "searxng-config" in compose["volumes"]
    assert services["bettafish"]["environment"]["FACEBOOK_PUBLIC_SCRAPER_ENABLED"] == "${FACEBOOK_PUBLIC_SCRAPER_ENABLED:-true}"
    assert services["bettafish"]["environment"]["OPPORTUNITY_LLM_TIMEOUT"] == "${OPPORTUNITY_LLM_TIMEOUT:-15}"
    healthcheck = " ".join(services["searxng"]["healthcheck"]["test"])
    assert "http://127.0.0.1:8080/" in healthcheck
    assert "/search?q=ping" not in healthcheck
    assert services["searxng"]["build"]["dockerfile"] == "deploy/codespaces/Dockerfile.searxng"
    assert services["searxng"]["build"]["args"]["SEARXNG_BASE_IMAGE"].startswith("${SEARXNG_IMAGE:-")


def test_container_build_includes_social_dependencies_and_playwright():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "requirements-opportunity-social.txt" in dockerfile
    assert "playwright install chromium" in dockerfile
    assert "--with-deps" not in dockerfile
    assert "FROM python:3.11-slim-bookworm" in dockerfile
    assert "libcups2" in dockerfile
    assert 'CMD ["python", "app.py"]' in dockerfile
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in ignore and ".env.*" in ignore


def test_smoke_runner_bootstraps_repository_import_path_and_mysql_auth_dependency():
    smoke = (ROOT / "scripts" / "smoke_test_codespaces.py").read_text(encoding="utf-8")
    requirements = (ROOT / "requirements-opportunity-social.txt").read_text(encoding="utf-8")
    assert "PROJECT_ROOT = Path(__file__).resolve().parents[1]" in smoke
    assert "sys.path.insert(0, str(PROJECT_ROOT))" in smoke
    assert "cryptography>=42.0.0" in requirements


def test_devcontainer_removes_stale_yarn_apt_source_before_installing_features():
    config = json.loads((ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    dockerfile = (ROOT / ".devcontainer" / "Dockerfile").read_text(encoding="utf-8")

    assert config["build"]["dockerfile"] == "Dockerfile"
    assert "image" not in config
    assert any("docker-in-docker" in feature for feature in config["features"])
    assert "dl.yarnpkg.com/debian" in dockerfile
    assert "rm -f" in dockerfile
    assert "USER vscode" in dockerfile


def test_launcher_and_smoke_runner_avoid_generic_search_health_probes():
    smoke = (ROOT / "scripts" / "smoke_test_codespaces.py").read_text(encoding="utf-8")
    launcher = (ROOT / "scripts" / "searxng.sh").read_text(encoding="utf-8")
    assert '"q": f"!fbsocial {probe}"' in smoke
    assert '"q": "ping"' not in smoke
    assert "http://127.0.0.1:8888/" in launcher
    assert "/search?q=ping" not in launcher
    assert 'compose exec -T searxng /usr/local/searxng/.venv/bin/python -c' in launcher
    assert '"next_request" in sogou_names' in launcher
    assert '"SearxEngineAccessDeniedException" not in sogou_names' in launcher
    assert '"JSONDecodeError", "SearxEngineCaptchaException"' in launcher
    generator = (ROOT / "scripts" / "configure_searxng_container.py").read_text(encoding="utf-8")
    assert 'general["contact_url"] = contact_url' in generator
    assert 'brand["contact_url"] = contact_url' not in generator


def test_social_scraper_is_enabled_by_default_and_searxng_engine_patch_is_built():
    plugin = (ROOT / "SocialSourceBridge" / "plugins" / "facebook_public_scraper.py").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.codespaces.yml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "deploy" / "codespaces" / "Dockerfile.searxng").read_text(encoding="utf-8")
    assert 'FACEBOOK_PUBLIC_SCRAPER_ENABLED", "true"' in plugin
    assert "FACEBOOK_PUBLIC_SCRAPER_ENABLED" in compose
    assert "patch_searxng_engines.py" in dockerfile


def test_launcher_refreshes_one_shot_searxng_config_before_compose_up():
    launcher = (ROOT / "scripts" / "searxng.sh").read_text(encoding="utf-8")
    refresh = "compose rm --stop --force searxng-config"
    compose_up = "compose up -d --build --force-recreate bettafish searxng"
    assert refresh in launcher
    assert launcher.index(refresh) < launcher.index(compose_up)
