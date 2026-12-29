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

The local HTTP service binds only to `127.0.0.1` by default:

- `GET /health` — service status.
- `GET /plugins` — plugin readiness and per-plugin diagnostics.
- `GET or POST /search` — search one platform. Parameters: `provider`
  (`facebook` or `linkedin`), `query`, and optional `limit`.
- `GET or POST /extract` — extract a URL from the matching public platform.

Run it from the repository root:

```powershell
py -3.11 -m SocialSourceBridge
```

Or run `scripts\start_social_source_bridge.bat` on Windows. The default port
is 8766; set `BETTAFISH_SOCIAL_BRIDGE_PORT` before starting to change it.
Do not expose this local bridge to the public internet.

## SearXNG integration

The file `searxng/opportunity-engine-profile.yml` now includes two
`json_engine` definitions:

| Shortcut | Purpose | Local route |
|---|---|---|
| `!fbsocial` | Facebook posts, Page discovery, optional public scraper | `/search?provider=facebook` |
| `!lisocial` | LinkedIn public posts, company Page discovery, optional company-feed expander | `/search?provider=linkedin` |

SearXNG's JSON engine maps `results`, `url`, `title`, and `snippet` using
its documented JSON query settings. The engine profile uses the generic
`json_engine` shipped by SearXNG; no custom SearXNG Python code is required.
See the [SearXNG JSON engine documentation](https://docs.searxng.org/dev/engines/json_engine).

Merge the profile entries into the active SearXNG `settings.yml` and restart
SearXNG. Keep your own `server.secret_key`, bind address, and other local
settings. If SearXNG runs inside a container or a separate WSL instance,
replace `127.0.0.1` in the two `search_url` values with an address that
actually reaches the Windows host running this bridge.

After running the existing Windows SearXNG launcher, enable the two targeted
shortcuts in BettaFish's launcher-generated engine config:

```powershell
py -3.11 scripts/configure_social_source_shortcuts.py
```

The script only updates `social_engine_shortcuts` in
`%USERPROFILE%\.bettafish\searxng-engine-config.json`; it preserves the
existing general engine list and concurrency setting and creates a one-time
`.bak` backup. Run it again after the existing launcher regenerates that
JSON file. To turn social routing off without changing general providers:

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
- `facebook_public_scraper` — optional wrapper around the existing
  anonymous `facebook-scraper` adapter.
- `facebook_guest_reader` — reads Page/post HTML only when Facebook serves
  readable public content without a session.

To install the optional scraper dependency:

```powershell
py -3.11 -m pip install -r requirements-opportunity-social.txt
```

If Facebook returns HTTP 401/403/429, the adapter reports the block or rate
limit and stops its further requests. Indexed search results remain available
when the index engines find them.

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

Check the bridge before opening BettaFish:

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
