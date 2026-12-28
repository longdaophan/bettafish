# Optional LinkedIn Company-Post Bridge

This is a **separate local process** that uses the public package API from
[joeyism/linkedin_scraper](https://github.com/joeyism/linkedin_scraper):
`BrowserManager` and `CompanyPostsScraper`.

It retrieves a small number of posts from known LinkedIn **company pages**. It
does not provide global LinkedIn keyword search, member-profile search, private
group access, messaging, or automated outreach. BettaFish uses SearXNG to
discover company-page URLs first, then calls this bridge for a limited feed
expansion.

## Why this is isolated

The current upstream repository has inconsistent license declarations:
`pyproject.toml` advertises Apache 2.0, while the checked-in `LICENSE` file
and GitHub repository metadata identify GPL-3.0. BettaFish's root project is
GPL-2.0-only. This bridge therefore has its own GPL-3.0 license declaration,
is installed in its own virtual environment, runs as a separate process, and
is not imported or linked by BettaFish core. Confirm the upstream license with
the maintainer before redistributing a combined package.

## Windows setup

Use the dedicated Python 3.11 interpreter explicitly. This avoids accidentally
running the bridge with a global Python installation or user-site packages,
even when the terminal prompt displays an environment name.

Run these commands from the repository root in **Command Prompt**:

```cmd
py -3.11 -m venv .venv-linkedin-bridge
.venv-linkedin-bridge\Scripts\python.exe -m pip install --upgrade pip
.venv-linkedin-bridge\Scripts\python.exe -m pip install -r LinkedInBridge\requirements.txt
.venv-linkedin-bridge\Scripts\python.exe -m playwright install chromium

REM Verify the interpreter and package locations before starting the bridge.
.venv-linkedin-bridge\Scripts\python.exe -c "import sys,uvicorn,websockets; print('Python:',sys.executable); print('Uvicorn:',uvicorn.__file__); print('websockets:',websockets.__file__)"

REM Opens a browser for a manual sign-in; does not collect your password.
.venv-linkedin-bridge\Scripts\python.exe LinkedInBridge\create_session.py

REM Start the loopback-only service.
.venv-linkedin-bridge\Scripts\python.exe LinkedInBridge\app.py
```

If the virtual environment already exists, do not recreate it; run the
commands using its interpreter as shown above. The bridge is an HTTP-only
service, so Uvicorn is configured with `ws="none"` and doesn't need to load a
WebSocket protocol implementation during startup.

The session is stored by default outside the repository at
`%USERPROFILE%\.bettafish\linkedin_session.json`. Set
`LINKEDIN_SESSION_FILE` to override it. Never commit or share this session.

Add this to the root `.env`:

```dotenv
BETTAFISH_LINKEDIN_BRIDGE_URL=http://127.0.0.1:8765

# Optional: one or more company pages whose feeds you are authorized to read.
# The bridge sends one POST per valid target (up to three per search).
LINKEDIN_COMPANY_URLS=https://www.linkedin.com/company/example-company/
```

Restart BettaFish after the bridge is running. The bridge's `/health` endpoint
is polled independently when the workspace loads. A
`POST /scrape/company-posts` is sent only when a valid
`/company/<slug>` target is found through SearXNG discovery or configured in
`LINKEDIN_COMPANY_URLS`. If SearXNG returns no company URLs and the environment
variable is empty, the expected bridge log is health checks only; diagnostics
now report `no_targets` and `bridge_requests: 0` instead of implying that a
scrape request was made.

The bridge reads posts from those company feeds. It does **not** search all
LinkedIn members' posts for buyer-intent phrases. A company-page URL should
therefore be treated as an explicitly selected feed to inspect, not as a
replacement for global LinkedIn search.

## Limits and safe operation

- An operator-created LinkedIn session is required. Only use an account and
  company feeds that the operator is authorized to access.
- Use small limits and conservative request frequency. Stop if LinkedIn shows
  a checkpoint, warning, or access restriction.
- The bridge deliberately disables the upstream package's stealth option.
- It does not collect member profiles, personal contact information, or
  private messages.
- A company-page feed is not the same as global search across LinkedIn members'
  posts. The latter is not supplied by this scraper.
