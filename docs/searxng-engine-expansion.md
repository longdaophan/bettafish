# SearXNG engines for BettaFish Opportunity Engine

BettaFish uses the existing local SearXNG JSON endpoint. It does not make direct requests to Bing, Brave, Qwant, or Yahoo.

## Engine policy

| Engine | Profile action | Reason |
|---|---|---|
| Bing | Enable; 5-second timeout | General web search |
| Brave | Enable; 5-second timeout | General web search |
| Qwant | Enable; 5-second timeout | General web search |
| Yahoo | Enable; 5-second timeout | General web search |
| DuckDuckGo | Remove with \`inactive: true\` | The current instance returned CAPTCHA/timeouts |
| Google CSE | Remove with \`inactive: true\` | The current instance returned timeouts |

Opportunity Engine defaults to the four trusted shortcuts \`!bi !br !qw !yh\`. Set
\`SEARXNG_ENGINE_SHORTCUTS=bi,br,qw,yh\` in BettaFish's \`.env\` to make the
selection explicit, or replace the list with shortcuts that exist in your own
SearXNG instance.

The application removes standalone SearXNG \`!\` engine/category directives and
\`!!\` external-bang directives from both user and AI-generated search text before
it reaches SearXNG. It then adds only the trusted configured engine shortcuts.
This is intentional: SearXNG bang syntax can directly select engines, and a
category bang can run engines regardless of their default active state.
SearXNG's current public Search API documents category selection but not an
\`engines=\` parameter, so BettaFish does not send an unsupported parameter.

The profile uses \`inactive: true\` for DuckDuckGo and Google CSE rather than
\`disabled: true\`. A disabled engine is merely off by default and can still be
selected explicitly; an inactive engine is removed from SearXNG's engine
registry. References: [SearXNG search syntax](https://docs.searxng.org/user/search-syntax.html),
[engine settings](https://docs.searxng.org/admin/settings/settings_engines.html),
[Search API](https://docs.searxng.org/dev/search_api).

No paid API credentials, CAPTCHA solving, proxy rotation, or TLS-verification
bypass is configured. A blocked upstream remains visible in the diagnostics.

## Apply the profile on Windows

1. Stop SearXNG using the launcher you normally use.
2. Back up your current file:

       Copy-Item "$env:USERPROFILE\searxng-local\settings.yml" "$env:USERPROFILE\searxng-local\settings.yml.bak-$(Get-Date -Format yyyyMMdd-HHmmss)"

3. Open the existing \`settings.yml\`. Keep its \`server.secret_key\`, bind address,
   JSON output format, and unrelated settings. Merge the six engine entries from
   \`searxng/opportunity-engine-profile.yml\` into the existing top-level
   \`engines\` list, matching by engine name. Do not replace the full
   \`settings.yml\` with the small overlay profile.
4. For DuckDuckGo and Google CSE, make sure the final entries contain
   \`inactive: true\` (not just \`disabled: true\`). The four selected engines
   must have \`disabled: false\` and a bounded timeout.
5. Validate the YAML and restart SearXNG. The engine list printed by the smoke
   test below must match the four enabled targets.

From the BettaFish repository root, run:

    python scripts/searxng_engine_smoke_test.py --base-url http://127.0.0.1:8888

The smoke test makes four sequential requests, one per selected engine using
\`!bi\`, \`!br\`, \`!qw\`, and \`!yh\`. It does not fan one request out to all
engines and does not retry failed providers. Exit code 0 means all four
providers returned at least one result; exit code 1 means at least one provider
timed out, failed, or returned no results.

## Interpreting the test

- \`passed\`: the targeted engine returned one or more results.
- \`no_results\`: SearXNG responded, but the probe query returned no results.
- \`upstream_error\`: SearXNG reported a provider-level error such as a timeout or CAPTCHA.
- \`timeout\`, \`http_error\`, \`connection_error\`, \`invalid_response\`: local endpoint or transport/API failure.

A valid YAML file is not proof that an upstream provider is reachable. Use the
per-engine smoke test and the Opportunity Finder's subsequent diagnostics to
establish runtime health. If a provider is blocked, leave it inactive; do not
repeatedly retry it or attempt CAPTCHA evasion.
