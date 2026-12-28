# Expand the local SearXNG engines for Opportunity Engine

This profile keeps BettaFish pointed at the same SearXNG JSON endpoint. It changes the search engines configured by your separate SearXNG process; it does not add direct provider integrations to BettaFish.

## What the profile changes

| Engine | Profile action | Reason |
|---|---|---|
| Bing | Enable; 5-second engine timeout | Additional general web index |
| Brave | Enable; 5-second engine timeout | Additional general web index |
| Qwant | Enable; 5-second engine timeout | Additional general web index |
| Yahoo | Enable; 5-second engine timeout | Additional general web index |
| Startpage | Add and enable; 5-second timeout | SearXNG built-in Startpage adapter |
| DuckDuckGo | Temporarily disable | Current instance reported CAPTCHA/timeouts |
| Google CSE | Temporarily disable | Current instance reported timeouts |

The profile does not configure paid APIs, credentials, proxies, CAPTCHA solving, or TLS-verification bypasses. Google Web remains at its SearXNG default (disabled) rather than adding another Google endpoint while Google CSE is failing.

## Apply it on Windows

1. Stop the local SearXNG process using the same launcher you normally use.
2. Back up your current file:

       Copy-Item "$env:USERPROFILE\searxng-local\settings.yml" "$env:USERPROFILE\searxng-local\settings.yml.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"

3. Open the existing settings.yml. Keep its server.secret_key, bind address, JSON format, and all unrelated settings. Confirm it has use_default_settings: true.
4. Merge the engines list from searxng/opportunity-engine-profile.yml into the existing top-level engines list. Do not create a second top-level engines key. Keep one mapping per engine name.
5. Validate the YAML before restarting. If your SearXNG virtual environment has PyYAML installed, run:

       & "$env:USERPROFILE\searxng-local\venv\Scripts\python.exe" -c "import yaml, pathlib; yaml.safe_load(pathlib.Path(r'$env:USERPROFILE\searxng-local\settings.yml').read_text(encoding='utf-8')); print('YAML OK')"

   Adjust the virtual-environment path if your installation uses a different name.

6. Restart SearXNG using your existing startup script.
7. From the BettaFish repository root, probe each engine independently:

       python scripts/searxng_engine_smoke_test.py --base-url http://127.0.0.1:8888

   The smoke test issues five sequential requests using !bi, !br, !qw, !yh, and !sp. It does not fan one request out to every engine and does not retry failures. Exit code 0 means all five providers returned at least one result; exit code 1 means at least one provider timed out, failed, or returned no results.

## Interpreting the test

- passed: the targeted engine returned one or more results.
- no_results: SearXNG responded, but this probe query returned no results. This is not counted as healthy.
- upstream_error: SearXNG reported a provider-level error such as a timeout or CAPTCHA.
- timeout, http_error, connection_error, invalid_response: local endpoint or transport/API failure.

A clean configuration parse is not proof that an upstream provider is reachable. Use the per-engine smoke test and the Opportunity Finder's subsequent diagnostics to establish runtime health. If an engine is blocked, leave it paused; do not repeatedly retry it or attempt CAPTCHA evasion.

## Configuration notes

SearXNG merges engine overrides by engine name when use_default_settings is true. The profile deliberately overrides only disabled and timeout for existing engines; it defines the startpage engine because it is not present in every default configuration. Keep the profile aligned with the SearXNG version installed locally.
