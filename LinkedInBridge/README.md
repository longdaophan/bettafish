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

From the repository root:

```powershell
py -3.11 -m venv .venv-linkedin-bridge
.\.venv-linkedin-bridge\Scripts\Activate.ps1
python -m pip install -r LinkedInBridge/requirements.txt
python -m playwright install chromium

# Opens a browser for a manual sign-in; does not collect your password.
python LinkedInBridge/create_session.py

# Start the loopback-only service.
python LinkedInBridge/app.py
```

The session is stored by default outside the repository at
`%USERPROFILE%\.bettafish\linkedin_session.json`. Set
`LINKEDIN_SESSION_FILE` to override it. Never commit or share this session.

Add this to the root `.env`:

```dotenv
BETTAFISH_LINKEDIN_BRIDGE_URL=http://127.0.0.1:8765
```

Restart BettaFish after the bridge is running. Configure known company pages in
`LINKEDIN_COMPANY_URLS` as a comma-separated list if they do not appear in
SearXNG discovery.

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
