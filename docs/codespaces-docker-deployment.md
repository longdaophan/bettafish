# BettaFish Docker deployment in GitHub Codespaces

This branch is based on `feature/social-source-plugins`. It adds an isolated Docker deployment for Codespaces; the original branch and its Windows `searxng.bat` workflow are unchanged.

## Stack

- BettaFish Flask + Socket.IO on port 5000.
- The Insight, Media and Query Streamlit applications on ports 8501–8503.
- SearXNG on Codespaces port 8888, using the official container image.
- The existing SocialSourceBridge on loopback port 8766.
- MySQL 8.4, initialized from the repository's MediaCrawler and MindSpider SQL files.
- Valkey for SearXNG's cache/limiter backend.
- Named volumes for database, SearXNG configuration/cache, logs and reports.

SearXNG shares BettaFish's network namespace. This is deliberate: the custom SearXNG engines continue to call the existing loopback-only bridge at `127.0.0.1:8766`; BettaFish calls SearXNG at `127.0.0.1:8080`. The bridge and MySQL ports are not published to the host.

The Facebook and LinkedIn JSON engines are registered with `disabled: false` in the `general` category, so they run alongside the web providers on ordinary general searches. The `!fbsocial` and `!lisocial` bangs remain available for direct provider-specific searches. The legacy anonymous `facebook-scraper` plugin is also enabled by default; it can return HTTP 404 when Facebook changes or blocks its anonymous endpoint, while indexed Facebook discovery remains a separate path. Set `FACEBOOK_PUBLIC_SCRAPER_ENABLED=false` to turn off only that legacy adapter.

The SearXNG runtime is built as a small local image on top of the selected official image. It applies compatibility guards for Sogou's HTTP redirect handling and Baidu's non-JSON CAPTCHA/interstitial responses. The one-shot settings generator continues to use the same upstream base image.

The default provider list mirrors the Local Prospect Radar launcher:
```
bing:bi,brave:br,duckduckgo:ddg,google cse:goc,yahoo:yh,seznam:szn,naver:nvr,360search:360so,baidu:bd,quark:qk,sogou:sogou
```
Plain Google and Qwant are intentionally not in this list. Provider selection and timeout settings can be changed using environment variables without editing Python code.

## 1. Configure Codespaces secrets

In GitHub, open **Settings → Secrets and variables → Codespaces** and create these secrets. Grant the repository access to `longdaophan/bettafish`.

| Secret | Required | Purpose |
|---|---|---|
| `DB_ROOT_PASSWORD` | Yes | MySQL administrator password |
| `DB_PASSWORD` | Yes | MySQL application-user password |
| `SEARXNG_SECRET` | Yes | SearXNG secret; at least 32 characters |
| `LITELLM_API_KEY` | No | Shared LLM provider key for model-backed tasks |

Use different, strong random values for both database passwords. Generate them from a terminal:
```bash
python -c 'import secrets; print(secrets.token_urlsafe(32))'
```
Run the command separately for each password. Generate the SearXNG secret with:
```bash
python -c 'import secrets; print(secrets.token_hex(32))'
```

You can add role-specific model keys and endpoints (for example `INSIGHT_ENGINE_API_KEY`, `MEDIA_ENGINE_API_KEY`, `QUERY_ENGINE_API_KEY`, `REPORT_ENGINE_API_KEY`, and `FORUM_HOST_API_KEY`) as additional Codespaces secrets.

The anonymous Facebook scraper is enabled by default. Set `FACEBOOK_PUBLIC_SCRAPER_ENABLED=false` in Codespaces secrets or your local `.env` to disable that adapter while keeping indexed Facebook discovery and the Facebook/LinkedIn SearXNG engines active.

Codespaces secrets are exposed to the running Codespace as environment variables, not during the Dev Container image build. The launcher passes them to Docker Compose at runtime. GitHub Actions secrets are separate; the CI workflow uses disposable test values and does not need your personal credentials. Restart the Codespace after creating or changing secrets so its environment receives the updated values.

## 2. Create a Codespace on this branch

1. Open the repository and select `deploy/codespaces-docker`.
2. Click **Code → Codespaces → Create codespace on deploy/codespaces-docker**.
3. Wait for `.devcontainer/devcontainer.json` to finish setting up Docker-in-Docker.
4. In the terminal, verify:
```bash
docker --version
docker compose version
```

### Dev Container build note

The custom `.devcontainer/Dockerfile` removes the unused Yarn APT repository from the upstream Bookworm development image before Dev Container Features are installed. The base image in some Codespaces builds contains a stale Yarn signing-key configuration; without this cleanup, the Docker-in-Docker feature fails during `apt-get update` with `NO_PUBKEY 62D54FD4003F6525`.

The CI workflow now builds the Dev Container (including the Docker-in-Docker feature) before running the application stack. The application-stack build also builds the patched SearXNG runtime image and tests its engine-patch script. If a previous Codespaces creation attempt fell back to a recovery container, delete that failed Codespace after this fix is available and create a fresh Codespace from the updated branch. Do not treat the recovery container's success message as confirmation that the configured Dev Container was built.

## 3. Start everything

From the repository root, run:
```bash
./scripts/searxng.sh up
```

The launcher validates the Compose file and required secrets, builds the BettaFish image, starts MySQL and Valkey, creates SearXNG settings from the official image template, merges the tracked Facebook/LinkedIn social-engine profile, starts the app stack, waits for both HTTP APIs, and runs the deployment smoke tests.

To use a local `.env` instead of Codespaces secrets:
```bash
cp .env.codespaces.example .env
nano .env
./scripts/searxng.sh up
```
The `.env` file is ignored by Git and excluded from the Docker build context. Never commit real credentials. Codespaces environment variables take precedence over values in a local `.env`.

## 4. Open the applications

In the Codespaces **Ports** tab:

| Port | Service |
|---:|---|
| 5000 | BettaFish main application |
| 8888 | SearXNG web UI and JSON API |
| 8501 | Insight Engine |
| 8502 | Media Engine |
| 8503 | Query Engine |

Keep the ports Private. Publishing the SearXNG or BettaFish endpoint makes it reachable by anyone with its forwarded URL. The bridge port 8766 and MySQL port 3306 are intentionally not forwarded.

## 5. Test and manage

```bash
./scripts/searxng.sh test
./scripts/searxng.sh status
./scripts/searxng.sh logs
./scripts/searxng.sh down
```

The smoke test checks:
- Flask and SearXNG JSON HTTP endpoints.
- SocialSourceBridge health and Facebook/LinkedIn plugin registration.
- Real SearXNG `!fbsocial` and `!lisocial` requests, verifying they reach the loopback bridge.
- The BettaFish social integration status endpoint.
- All three Streamlit processes.
- MySQL schema objects and writable report/log volumes.

To remove containers and permanently delete all named volumes (including MySQL data, SearXNG settings/cache and generated reports):
```bash
./scripts/searxng.sh destroy
```
The command requires typing `DELETE`.

## Scope and limitations

- Codespaces is a development VM with usage quotas and automatic stop behaviour, not an always-on production VPS.
- The MindSpider crawler remains manually invoked; this Compose stack does not schedule crawls.
- The standalone `LinkedInBridge` session scraper is not started by default. The Facebook and LinkedIn SearXNG-backed plugins and the optional LinkedIn RSS plugin are included.
- MySQL initialization SQL runs only when its named data volume is first created. Schema edits do not automatically re-run on an existing volume.
- The deployment uses the official SearXNG container's settings template, Python environment, Linux CA store and Valkey configuration; Windows-only CA generation and patches are not used.

## CI verification

The `.github/workflows/codespaces-docker.yml` workflow runs deployment unit tests, builds the actual Codespaces Dev Container including Docker-in-Docker, validates the Compose model, builds and starts the full stack with disposable CI-only secrets, executes the same end-to-end smoke test, prints service logs on failure, and removes CI volumes afterward.
