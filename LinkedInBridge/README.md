# Optional LinkedIn Company-Post Bridge

This is a **separate local process** that uses the public package API from
[joeyism/linkedin_scraper](https://github.com/joeyism/linkedin_scraper):
`BrowserManager` and `CompanyPostsScraper`.

BettaFish performs broad, multi-query discovery of publicly indexed LinkedIn
posts through SearXNG. It searches the requested service, related terms and
several buyer-intent variants, and separately discovers public company-page
URLs. No company URL needs to be configured manually.

This bridge is a second-stage **company-feed expander**: when SearXNG discovers
a valid `/company/<slug>` URL, BettaFish sends it to this local service to
retrieve a limited number of posts from that company's feed. It does not itself
perform global keyword search across all LinkedIn members' posts, private
group access, messaging, or automated outreach.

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

# LINKEDIN_COMPANY_URLS is optional. Automatic SearXNG discovery is the default.
# Set it only to supplement discovery with specific company feeds you are
# authorized to read.
```

Restart BettaFish after the bridge is running. The workspace polls the
bridge's `/health` endpoint independently. During a customer search, SearXNG
runs a bounded deep-search batch across LinkedIn public-post URLs and company
pages. A `POST /scrape/company-posts` is sent automatically for each discovered
company page (up to three per search); no manual URL is needed. The optional
`LINKEDIN_COMPANY_URLS` setting only supplements automatic discovery.

If SearXNG finds public posts but no company pages, those public post results
still enter the opportunity classification pipeline; the bridge will have no
company-feed POST to make. Diagnostics distinguish discovered posts, company
targets and actual bridge requests.

The public-post discovery scope is limited to pages indexed by the configured
SearXNG search engines. It is not an exhaustive search of all LinkedIn content.
The company-feed bridge does **not** search all LinkedIn members' posts by
itself; it expands company feeds discovered in the first stage.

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
