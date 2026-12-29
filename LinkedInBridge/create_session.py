"""Create a LinkedIn browser session through manual user login.

SPDX-License-Identifier: GPL-3.0-only

No username or password is collected by this helper.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from linkedin_scraper import BrowserManager, wait_for_manual_login


def session_path() -> Path:
    configured = os.getenv("LINKEDIN_SESSION_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".bettafish" / "linkedin_session.json"


async def main() -> None:
    destination = session_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    async with BrowserManager(headless=False, stealth=False) as browser:
        await browser.page.goto("https://www.linkedin.com/login")
        print("Sign in manually in the opened browser window.")
        await wait_for_manual_login(browser.page, timeout=300)
        await browser.save_session(str(destination))
    print("Session stored outside the repository at: " + str(destination))


if __name__ == "__main__":
    asyncio.run(main())
