# SearXNG engines for BettaFish Opportunity Engine

The Windows launcher is the single source of truth for provider selection.
Edit only the provider variables near the top of the `.bat`; rerunning it
updates both SearXNG `settings.yml` and the shared BettaFish engine config.
BettaFish reads that JSON file on every search, so changing the `.bat` does
not require editing Python code or restarting the Flask application.

## Change providers in the .bat

Edit these variables:

```bat
set "OPPORTUNITY_ENABLED_ENGINES=bing:bi,brave:br,qwant:qw,yahoo:yh"
set "OPPORTUNITY_INACTIVE_ENGINES=duckduckgo,google cse"
set "OPPORTUNITY_ENGINE_TIMEOUT=5"
```

`OPPORTUNITY_ENABLED_ENGINES` is a comma-separated list of
`engine-name:shortcut` pairs. Use engine names and shortcuts available in
the installed SearXNG version. For example, to use Bing and Yahoo only:

```bat
set "OPPORTUNITY_ENABLED_ENGINES=bing:bi,yahoo:yh"
```

Move an engine from the inactive list into the enabled list when you want to
re-enable it. The launcher updates each matching SearXNG engine entry, including
its shortcut, enabled/inactive state, and timeout. It also writes:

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
probes the same provider list that BettaFish uses.
