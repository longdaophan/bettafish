# Facebook and LinkedIn social-source plugins

BettaFish runs a small local plugin bridge for public Facebook and LinkedIn
content. It is free to run locally and has no required Meta Graph API account,
paid search API, or platform login. It uses general SearXNG engines for
publicly indexed discovery and optional adapters for content that is already
publicly readable.

## Architecture

The local `SocialSourceBridge` discovers bundled plugins, installed Python
entry points in the `bettafish.social_sources` group, and Python files in
`BETTAFISH_SOCIAL_PLUGIN_PATH`. A plugin can be installed but unconfigured;
the bridge reports that state and skips it without affecting other plugins.

The local HTTP service binds only to `127.0.0.1` by default. When the main
BettaFish application starts (`python app.py`), it starts the bridge inside
the main process on a managed background thread. On shutdown, BettaFish stops
only the bridge instance it owns. If a separately started bridge is already
healthy on the configured port, BettaFish reuses it and does not create a
duplicate or stop that external process. A manually launched bridge from an
older repository revision is rejected as incompatible; stop that old process
once with Ctrl+C before starting BettaFish so the main application can own the
current bridge runtime.

- `GET /health` — service status and per-platform HTTP search request counters.
- `GET /plugins` — plugin readiness and per-plugin diagnostics.
- `GET or POST /search` — search one platform. Parameters: `provider`
  (`facebook` or `linkedin`), `query`, and optional `limit`.
- `GET or POST /extract` — extract a URL from the matching public platform.

The default port is 8766. Set `BETTAFISH_SOCIAL_BRIDGE_PORT` before starting
BettaFish to change it. `BETTAFISH_SOCIAL_BRIDGE_AUTOSTART=false` disables
automatic startup. Do not expose this local bridge to the public internet.

The standalone `py -3.11 -m SocialSourceBridge` command and
`scripts\start_social_source_bridge.bat` remain available when you need to run
the bridge independently of the main BettaFish application. They are not
required during normal BettaFish use.

## SearXNG integration

The file `searxng/opportunity-engine-profile.yml` defines two custom
`json_engine` entries:

| Shortcut | Purpose | Local route |
|---|---|---|
| `!fbsocial` | Facebook posts, Page discovery, optional public scraper | `/search?provider=facebook` |
| `!lisocial` | LinkedIn public posts, company Page discovery, optional company-feed expander | `/search?provider=linkedin` |

The registered SearXNG engine names are `bettafish-facebook-social` and
`bettafish-linkedin-social`. They deliberately use hyphens: SearXNG's engine
loader rejects engine names containing underscores. The profile installer
also removes the old underscore-named entries during migration.

In the Codespaces deployment profile, both engines use `disabled: false` and
belong to the `general` category. SearXNG therefore invokes Facebook and
LinkedIn alongside the normal web providers on every ordinary general search;
the `!fbsocial` and `!lisocial` bangs remain available for direct, provider-only
searches. This is an intentional global default, not a bang-only setup.

SearXNG's JSON engine maps `results`, `url`, `title`, and `snippet` using
its documented JSON query settings. The profile uses the generic
`json_engine` shipped by SearXNG; no custom SearXNG Python code is required.
See the [SearXNG JSON engine documentation](https://docs.searxng.org/dev/engines/json_engine).

### Make the Windows SearXNG launcher install the profile

The supplied standalone Local Prospect Radar launcher can install the profile
as part of its normal startup. It should do this **after** its existing Python
configuration block has written `settings.yml` and **before** it restarts
SearXNG. The new helper, `scripts/apply_searxng_profile.py`, merges only the
two BettaFish social engines into the existing YAML. It does not replace the
file. It preserves the local `server.secret_key`, bind address, port, general
provider selections, and `outgoing.verify` CA-bundle path. It creates a
one-time `settings.yml.pre-bettafish-social.bak` backup and is safe to run
repeatedly.

Add these variables after the launcher has set `SEARXNG_DIR` and `CFG`:

```bat
if not defined BETTAFISH_SOCIAL_BRIDGE_PORT set "BETTAFISH_SOCIAL_BRIDGE_PORT=8766"
set "SOCIAL_PROFILE=%SEARXNG_DIR%\opportunity-engine-profile.yml"
set "SOCIAL_PROFILE_HELPER=%SEARXNG_DIR%\apply_searxng_profile.py"
set "SOCIAL_PROFILE_URL=https://raw.githubusercontent.com/longdaophan/bettafish/feature/social-source-plugins/searxng/opportunity-engine-profile.yml"
set "SOCIAL_PROFILE_HELPER_URL=https://raw.githubusercontent.com/longdaophan/bettafish/feature/social-source-plugins/scripts/apply_searxng_profile.py"
```

Then insert this block immediately after the launcher's existing embedded
Python command that updates `settings.yml` and the BettaFish JSON config:

```bat
echo.
echo Installing the BettaFish SearXNG social-engine profile...

curl.exe -fL --retry 3 --retry-delay 2 --connect-timeout 30 -o "%SOCIAL_PROFILE%.tmp" "%SOCIAL_PROFILE_URL%"
if errorlevel 1 (
    if not exist "%SOCIAL_PROFILE%" (
        echo [ERROR] Could not download the SearXNG profile.
        goto :fail
    )
    echo [WARN] Could not refresh the profile; using the cached copy.
) else (
    move /Y "%SOCIAL_PROFILE%.tmp" "%SOCIAL_PROFILE%" >nul
    if errorlevel 1 goto :fail
)

curl.exe -fL --retry 3 --retry-delay 2 --connect-timeout 30 -o "%SOCIAL_PROFILE_HELPER%.tmp" "%SOCIAL_PROFILE_HELPER_URL%"
if errorlevel 1 (
    if not exist "%SOCIAL_PROFILE_HELPER%" (
        echo [ERROR] Could not download the SearXNG profile helper.
        goto :fail
    )
    echo [WARN] Could not refresh the profile helper; using the cached copy.
) else (
    move /Y "%SOCIAL_PROFILE_HELPER%.tmp" "%SOCIAL_PROFILE_HELPER%" >nul
    if errorlevel 1 goto :fail
)

"%VENV_PY%" "%SOCIAL_PROFILE_HELPER%" --settings "%CFG%" --profile "%SOCIAL_PROFILE%" --bridge-port "%BETTAFISH_SOCIAL_BRIDGE_PORT%"
if errorlevel 1 goto :fail

echo BettaFish SearXNG social engines are configured.
```

This is a profile merge, not a replacement of `settings.yml`. It leaves the
nine ordinary web-provider choices under the launcher's existing
`OPPORTUNITY_ENABLED_ENGINES` and `OPPORTUNITY_INACTIVE_ENGINES` settings.
The profile and helper are cached under `SEARXNG_DIR`; the launcher refreshes
them on later starts and uses the previous cached copy if GitHub is temporarily
unreachable.

The profile's two engine URLs target `127.0.0.1` and the bridge port. If you
change `BETTAFISH_SOCIAL_BRIDGE_PORT`, use the same environment value when
starting the bridge. The default is `8766`.

### Start BettaFish and enable targeted shortcuts

After the SearXNG launcher succeeds, start the main BettaFish application.
It starts and supervises SocialSourceBridge automatically, reuses a healthy
already-running bridge, and stops only the instance it created when BettaFish
shuts down. You no longer need a separate bridge terminal for normal use.

In another terminal, enable the two targeted shortcuts once:

```powershell
py -3.11 scripts/configure_social_source_shortcuts.py
```

The shortcut script only updates `social_engine_shortcuts` in
`%USERPROFILE%\.bettafish\searxng-engine-config.json`; it preserves the
existing general engine list and concurrency setting and creates a one-time
`.bak` backup. Run it again after the SearXNG launcher regenerates that JSON
file. To turn social routing off without changing general providers:

```powershell
py -3.11 scripts/configure_social_source_shortcuts.py --disable
```

You can instead set `BETTAFISH_SOCIAL_ENGINE_SHORTCUTS=fbsocial,lisocial`
in the BettaFish process environment. The config-file value is used when that
environment variable is absent. Social shortcuts are added only to queries
containing `site:facebook.com` or `site:linkedin.com`; unrelated searches
continue using the normal general-engine list.

The plugin adapters themselves explicitly select the configured general web
engine shortcuts and do not add `fbsocial` or `lisocial`. This prevents
recursive SearXNG calls.

## Included Facebook plugins

- `facebook_search_index` — indexed public post discovery via SearXNG.
- `facebook_page_discovery` — finds indexed public Pages and business pages.
- `facebook_public_scraper` — wrapper around the existing anonymous
  `facebook-scraper` adapter; enabled by default in the Codespaces deployment.
  Set `FACEBOOK_PUBLIC_SCRAPER_ENABLED=false` to disable it.
- `facebook_guest_reader` — reads Page/post HTML only when Facebook serves
  readable public content without a session.

To install the optional scraper dependency:

```powershell
py -3.11 -m pip install -r requirements-opportunity-social.txt
```

If Facebook returns HTTP 401/403/404/429, the adapter reports the access
failure or rate limit and stops its further requests. Because the scraper is
enabled by default in Codespaces, these upstream failures can appear during
ordinary searches; set `FACEBOOK_PUBLIC_SCRAPER_ENABLED=false` to opt out of
that one adapter. Indexed search results remain available when the index
engines find them.

## Included LinkedIn plugins

- `linkedin_search_index` — searches indexed public post URLs and feed updates.
- `linkedin_company_discovery` — discovers public company Page URLs.
- `linkedin_guest_reader` — reads guest-accessible public Page/post HTML.
- `linkedin_company_bridge` — optional expansion through the existing separate
  LinkedIn company-post bridge. This plugin is skipped unless
  `BETTAFISH_LINKEDIN_BRIDGE_URL` is configured and the sidecar is available.
- `linkedin_rss` — optional search over externally generated RSS/Atom feeds
  that contain public LinkedIn post URLs. It is dormant unless feeds are
  configured. Set `BETTAFISH_LINKEDIN_RSS_FEEDS` to semicolon-separated
  feed URLs; no feed-parser dependency or hosted service is required.

The default public-index path needs no LinkedIn login. The optional company
bridge retains its existing manual-session requirement; it is not mandatory.
RSS feeds must be supplied by the operator (for example, from an RSS service
the operator already uses); this connector does not generate a global LinkedIn
feed or bypass LinkedIn access controls. Only RSS items linking to LinkedIn
URLs are accepted. Login walls and access blocks are reported rather than
automatically logging in or attempting to bypass them.

## Plugin status and troubleshooting

After starting BettaFish, inspect the full integration diagnostic endpoint:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/integrations/social-sources
```

The endpoint sends real `!fbsocial` and `!lisocial` searches to SearXNG and
verifies that each request increments the corresponding bridge HTTP counter.
It distinguishes a running bridge from a social engine that SearXNG has not
registered or is not invoking.

You can also inspect the bridge directly:

```powershell
Invoke-RestMethod http://127.0.0.1:8766/health
Invoke-RestMethod http://127.0.0.1:8766/plugins
Invoke-RestMethod "http://127.0.0.1:8766/search?provider=facebook&query=SAP%20consulting&limit=10"
Invoke-RestMethod "http://127.0.0.1:8766/search?provider=linkedin&query=SAP%20consulting&limit=10"
```

Common statuses include `not_installed`, `not_configured`, `ready`,
`blocked`, `rate_limited`, `empty`, and `error`. These are distinct:
an unconfigured optional plugin is not treated as a platform access block,
and a block in one plugin does not prevent other plugins from returning data.

A public Page may still expose only a login wall or no readable text. In that
case the guest-reader returns `blocked` or `empty`. That is an expected
platform/content boundary, not a reason to enable account rotation, proxy
evasion, CAPTCHA services, or other bypass techniques.

## Adding a plugin

Create a Python module in the configured plugin folder or package an entry
point under `bettafish.social_sources`. Export either `PLUGIN` or a
`create_plugins()` factory. Each plugin implements `is_installed()`,
`is_configured()`, `health_check()`, and the supported `search()` and/or
`extract()` methods. Use a unique lowercase `plugin_id`, set
`platform = "facebook"` or `"linkedin"`, and declare capabilities with
`frozenset({"search"})` and/or `frozenset({"extract"})`.

 
Custom plugin Python files and entry points execute with the same operating
system permissions as BettaFish. Load plugins only from directories and
packages you trust.
