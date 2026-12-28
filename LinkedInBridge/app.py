"""Standalone LinkedIn company-post bridge.

SPDX-License-Identifier: GPL-3.0-only

This is an independent local process using the separate linkedin_scraper
package. BettaFish core communicates with it over loopback HTTP.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from linkedin_scraper import BrowserManager, CompanyPostsScraper


app = FastAPI(title="BettaFish LinkedIn Company-Post Bridge", version="1.0.0")
_scrape_lock = asyncio.Lock()


class CompanyPostsRequest(BaseModel):
    company_url: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


def validate_company_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    host = (parsed.hostname or "").lower().removeprefix("www.")
    parts = [part for part in parsed.path.split("/") if part]
    if host != "linkedin.com" or len(parts) < 2 or parts[0].lower() != "company":
        raise ValueError("Only linkedin.com/company/<slug> URLs are supported.")
    slug = parts[1]
    if not slug or len(slug) > 120 or not all(
        character.isalnum() or character in "-_." for character in slug
    ):
        raise ValueError("LinkedIn company URL is malformed.")
    return "https://www.linkedin.com/company/" + slug + "/"


def session_path() -> Path:
    configured = os.getenv("LINKEDIN_SESSION_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".bettafish" / "linkedin_session.json"


@app.middleware("http")
async def restrict_to_loopback(request: Request, call_next):
    client_host = request.client.host if request.client else ""
    if client_host not in {"127.0.0.1", "::1", "testclient"}:
        return JSONResponse({"detail": "Loopback requests only."}, status_code=403)
    return await call_next(request)


@app.get("/health")
async def health():
    exists = session_path().is_file()
    return {
        "ok": exists,
        "provider": "linkedin-scraper-bridge",
        "session_configured": exists,
        "message": "Session available." if exists else "Create a manual browser session first.",
    }


@app.post("/scrape/company-posts")
async def scrape_company_posts(payload: CompanyPostsRequest):
    try:
        company_url = validate_company_url(payload.company_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    saved_session = session_path()
    if not saved_session.is_file():
        raise HTTPException(status_code=503, detail="LinkedIn session file is missing.")

    async with _scrape_lock:
        try:
            # Use the operator's manually created session. Do not use stealth
            # or fingerprint-evasion settings, and do not automate login.
            async with BrowserManager(headless=True, stealth=False) as browser:
                await browser.load_session(str(saved_session))
                scraper = CompanyPostsScraper(browser.page)
                posts = await scraper.scrape(company_url, limit=payload.limit)
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail="LinkedIn extraction failed: " + type(exc).__name__,
            ) from exc

    results = []
    for post in posts:
        snippet = " ".join(str(getattr(post, "text", "") or "").split()).strip()
        url = str(getattr(post, "linkedin_url", "") or "").strip()
        if not snippet or not url:
            continue
        results.append({
            "title": snippet[:180],
            "url": url,
            "snippet": snippet[:3000],
            "published_at": str(getattr(post, "posted_date", "") or "")[:80] or None,
            "company": company_url.rstrip("/").split("/")[-1],
        })
    return {"company_url": company_url, "count": len(results), "results": results}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=int(os.getenv("LINKEDIN_BRIDGE_PORT", "8765")),
        # This bridge exposes HTTP endpoints only; avoid loading an unused
        # WebSocket implementation and its optional websockets dependency.
        ws="none",
    )
