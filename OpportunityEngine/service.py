"""Opportunity query planning, explainable scoring, and orchestration."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from OpportunityEngine.adapters.searxng import SearXNGAdapter
from OpportunityEngine.models import Opportunity, canonicalize_url
from OpportunityEngine.repository import OpportunityRepository


JOB_SIGNALS = (
    "job", "jobs", "career", "careers", "vacancy", "vacancies", "hiring",
    "apply now", "full-time", "part-time", "remote", "salary", "responsibilities",
)
LEAD_SIGNALS = (
    "looking for a provider", "looking for a vendor", "seeking a provider",
    "seeking a vendor", "need help", "need a partner", "implementation partner",
    "request for proposal", "request for quotation", "rfp", "rfq", "consultancy",
    "consultant", "vendor", "agency", "project requirement", "contract opportunity",
    "software development company",
)
LEAD_NEGATIVE_SIGNALS = (
    "looking for a job", "seeking employment", "job seeker", "open to work",
    "submit your resume", "send your cv", "we are hiring",
)
STOP_WORDS = {"and", "or", "the", "for", "with", "from", "that", "this", "need", "looking", "find", "search"}


def build_search_query(kind: str, query: str, location: str | None = None) -> str:
    """Add intent terms without tying the search to one job board or network."""
    base = " ".join(str(query).split())
    if kind == "jobs":
        planned = f"{base} jobs careers vacancies hiring remote"
    elif kind == "leads":
        planned = (
            f'{base} ("looking for a provider" OR "seeking a vendor" OR "need help" '
            'OR "implementation partner" OR "request for proposal" OR RFP OR consultancy)'
        )
    else:
        raise ValueError("kind must be 'jobs' or 'leads'.")
    if location and location.strip():
        planned += f' "{ " ".join(location.split()) }"'
    return planned


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-zA-Z0-9+#.]{2,}", value.lower()) if token not in STOP_WORDS}


def score_result(kind: str, query: str, title: str, snippet: str, url: str) -> tuple[int, list[str]]:
    text = f"{title} {snippet}".lower()
    host = (urlsplit(url).hostname or "").lower()
    terms = _tokens(query)
    matched_terms = sorted(term for term in terms if term in text)

    if kind == "jobs":
        signals = [signal for signal in JOB_SIGNALS if signal in text]
        score = 30 + min(len(signals), 5) * 12 + min(len(matched_terms), 5) * 6
        if any(domain in host for domain in ("lever.co", "greenhouse.io", "workday.com", "smartrecruiters.com")):
            signals.append("recognized applicant-tracking domain")
            score += 8
        if not signals:
            score -= 12
    else:
        signals = [signal for signal in LEAD_SIGNALS if signal in text]
        negative = [signal for signal in LEAD_NEGATIVE_SIGNALS if signal in text]
        score = 20 + min(len(signals), 3) * 17 + min(len(matched_terms), 5) * 5
        if negative:
            score -= 35
            signals.extend(f"negative: {signal}" for signal in negative)
        if not any(signal for signal in signals if not signal.startswith("negative:")):
            score -= 12

    return max(0, min(100, score)), signals + ([f"query match: {term}" for term in matched_terms] if matched_terms else [])


class OpportunityService:
    def __init__(self, adapter: Any, repository: OpportunityRepository) -> None:
        self.adapter = adapter
        self.repository = repository

    def search(
        self,
        kind: str,
        query: str,
        location: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        kind = str(kind or "").strip().lower()
        query = " ".join(str(query or "").split())
        location = " ".join(str(location or "").split()) or None
        if kind not in {"jobs", "leads"}:
            raise ValueError("kind must be 'jobs' or 'leads'.")
        if not query:
            raise ValueError("Enter a search query.")
        if len(query) > 300:
            raise ValueError("Search query must be 300 characters or fewer.")
        if location and len(location) > 120:
            raise ValueError("Location must be 120 characters or fewer.")
        try:
            limit = int(limit)
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be an integer.") from exc
        limit = max(1, min(limit, 50))

        planned_query = build_search_query(kind, query, location)
        raw_results = self.adapter.search(planned_query, limit=limit)
        records: list[Opportunity] = []
        seen: set[str] = set()
        for raw in raw_results:
            if not isinstance(raw, dict):
                continue
            url = canonicalize_url(raw.get("url", ""))
            if not url or url in seen:
                continue
            seen.add(url)
            title = str(raw.get("title") or url).strip()[:400]
            snippet = str(raw.get("snippet") or "").strip()[:3000]
            score, signals = score_result(kind, query, title, snippet, url)
            records.append(
                Opportunity(
                    kind=kind,
                    title=title,
                    url=url,
                    snippet=snippet,
                    source=str(raw.get("source") or urlsplit(url).hostname or "")[:120],
                    company=str(raw.get("company") or "").strip()[:200] or None,
                    location=location,
                    published_at=str(raw.get("published_at") or "")[:80] or None,
                    score=score,
                    signals=signals,
                    query=query,
                )
            )
        records.sort(key=lambda item: item.score, reverse=True)
        self.repository.save_many(records)
        return [item.to_dict() for item in records]

    def list_recent(self, kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if kind not in (None, "", "jobs", "leads"):
            raise ValueError("kind must be 'jobs' or 'leads'.")
        try:
            limit = max(1, min(int(limit), 100))
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be an integer.") from exc
        return self.repository.list_recent(kind=kind or None, limit=limit)

    def health_check(self) -> dict[str, Any]:
        return self.adapter.health_check()


def create_default_service() -> OpportunityService:
    base_url = os.getenv("SEARXNG_BASE_URL", "http://127.0.0.1:8888").strip()
    timeout = int(os.getenv("SEARXNG_TIMEOUT", "30"))
    db_value = os.getenv("BETTAFISH_OPPORTUNITY_DB_PATH", "").strip()
    db_path = Path(db_value) if db_value else Path(__file__).resolve().parents[1] / "data" / "opportunities.sqlite3"
    return OpportunityService(SearXNGAdapter(base_url=base_url, timeout=timeout), OpportunityRepository(db_path))
