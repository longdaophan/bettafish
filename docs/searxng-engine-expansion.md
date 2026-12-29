# SearXNG engines for BettaFish Opportunity Engine

The Windows launcher is the single source of truth for provider selection.
Edit only the provider variables near the top of the `.bat`; rerunning it
updates both SearXNG `settings.yml` and the shared BettaFish engine config.
BettaFish reads that JSON file on every search, so changing the `.bat` does
not require editing Python code or restarting the Flask application.

## Change providers in the .bat

The default profile selects all nine engines in SearXNG's current
`!general` / `!web` subgroup:

```bat
set "OPPORTUNITY_ENABLED_ENGINES=bing:bi,brave:br,duckduckgo:ddg,google:go,google cse:goc,qwant:qw,yahoo:yh,seznam:szn,naver:nvr"
set "OPPORTUNITY_INACTIVE_ENGINES="
set "OPPORTUNITY_ENGINE_TIMEOUT=8"
set "SEARXNG_OUTGOING_TIMEOUT=8"
set "SEARXNG_MAX_REQUEST_TIMEOUT=12"
set "OPPORTUNITY_SEARCH_CONCURRENCY=1"
```

SearXNG has many additional engines, but its catalogue includes specialist
sources for images, videos, music, dictionaries, software packages, academic
papers, maps, and social platforms. Those are not interchangeable with general
web-search providers. This profile intentionally selects the complete built-in
web-search subgroup rather than firing every unrelated engine at every query.
The upstream subgroup membership can change with SearXNG versions; the launcher
validates every configured engine name against the locally installed settings.

`OPPORTUNITY_ENABLED_ENGINES` is a comma-separated list of
`engine-name:shortcut` pairs. Use engine names and shortcuts available in
the installed SearXNG version. For example, to use Bing and Yahoo only:

```bat
set "OPPORTUNITY_ENABLED_ENGINES=bing:bi,yahoo:yh"
```

Keep `OPPORTUNITY_INACTIVE_ENGINES` empty unless you deliberately want to
remove a provider from SearXNG's engine registry. A temporarily suspended
provider can remain in the selected list; SearXNG can report that provider's
failure while returning results from the others. Use the inactive list only
for engines you intentionally want to remove.

The launcher updates each matching SearXNG engine entry, including its
shortcut, enabled/inactive state, and timeout. It also writes:

`%USERPROFILE%\.bettafish\searxng-engine-config.json`

BettaFish reads enabled shortcuts from this file for each search. The path is
the per-user default `Path.home() / ".bettafish" / "searxng-engine-config.json"`.
For a non-default path, set `BETTAFISH_SEARXNG_CONFIG_PATH` in the BettaFish
process environment as well as in the launcher environment.

The application strips user- or AI-supplied standalone SearXNG bang directives
before adding trusted shortcuts from the launcher file. If the file does not
exist, BettaFish delegates engine selection to SearXNG's normal preferences;
there is no hard-coded provider fallback in Python.

## What the launcher applies

- Enabled engines are set to `disabled: false`, any `inactive` flag is removed,
  their configured shortcut is set, and the requested timeout is applied.
- Inactive engines are set to `inactive: true` and `disabled` is removed.
- The launcher's server secret, bind address, port, and JSON output settings
  are preserved or configured as before.
- No paid APIs, CAPTCHA solving, proxy rotation, or TLS-verification bypass.

`inactive: true` removes an engine from SearXNG's active registry. This is
stronger than `disabled: true`, which only disables it by default.

## Apply changes

1. Edit only the provider variables near the top of your .bat.
2. Run the launcher. It validates configured engine names against the installed
   SearXNG settings, updates YAML and the shared JSON file, then restarts an
   instance previously started and recorded by this launcher.
3. BettaFish uses the new engine list on its next search.

If SearXNG is already running but was not started by this launcher (or its PID
file is missing), the launcher will not kill an unrelated process. Stop that
instance manually and run the launcher again.

Run the repository smoke test to probe configured providers individually:

```powershell
python scripts/searxng_engine_smoke_test.py --base-url http://127.0.0.1:8888
```

The smoke test reads the same launcher-generated JSON file, so it automatically
probes the same nine-provider list that BettaFish uses.

## TLS trust and upstream load control

The Windows launcher builds a PEM CA bundle from the installed `certifi`
roots plus certificates in the Windows `ROOT` and `CA` stores trusted for
TLS server authentication. SearXNG's `outgoing.verify` points to this bundle,
so certificate verification remains enabled. The path is also exported as
`SSL_CERT_FILE` to the SearXNG process. This makes Windows-installed trusted
roots available to SearXNG; it cannot repair an invalid or incomplete chain
presented by a remote provider.

The default per-engine and outgoing request timeouts are eight seconds, with
a twelve-second maximum outgoing timeout. BettaFish defaults to one concurrent
SearXNG query. Each query now fans out to nine selected web engines;
LinkedIn discovery can submit up to ten query variants. Do not increase
`OPPORTUNITY_SEARCH_CONCURRENCY` until the per-engine smoke test and a full
opportunity search show stable provider behavior. A higher value increases
upstream request load and the risk of provider throttling.

If a provider reports `Suspended: too many requests` or `Suspended: access
denied`, that is an upstream restriction, not a reason to disable TLS
verification or attempt to bypass a CAPTCHA. SearXNG can still return partial
results from the other selected providers. Inspect the per-engine smoke-test
output and SearXNG error log before deciding whether to exclude a persistently
failing engine.

## Optional Facebook and LinkedIn engines

The social-source plugin system adds two local SearXNG JSON engines,
`!fbsocial` and `!lisocial`. They are separate from the nine general web
engines above and are invoked only for Opportunity Engine queries that contain
a matching `site:facebook.com` or `site:linkedin.com` restriction. General
queries continue to use only the general engine list.

Merge the corresponding entries from
`searxng/opportunity-engine-profile.yml` into the active SearXNG
`settings.yml`, start the local `SocialSourceBridge`, and then run:

```powershell
py -3.11 scripts/configure_social_source_shortcuts.py
```

The configurator writes a separate optional `social_engine_shortcuts` field
to the shared launcher JSON. It does not add either social engine to
`enabled_engines` and does not change the general providers or concurrency.
Run it again after the existing launcher regenerates the shared JSON file.
The complete setup, plugin inventory, status meanings, and troubleshooting
steps are documented in [social-source-plugins.md](social-source-plugins.md).

The bridge's nested SearXNG adapters intentionally use only general-engine
shortcuts, not the social bangs, so a social JSON engine cannot recursively
invoke itself. Public content is best-effort and limited to material indexed
by search engines or returned to unauthenticated guest requests; it is not a
complete global archive of every Facebook or LinkedIn post.
