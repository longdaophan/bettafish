"""Opportunity query planning, evidence scoring, and source-aware discovery."""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from OpportunityEngine.adapters.searxng import SearXNGAdapter, SearXNGError
from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter
from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter
from OpportunityEngine.models import Opportunity, canonicalize_url
from OpportunityEngine.query_planner import create_default_query_planner
from OpportunityEngine.repository import OpportunityRepository


JOB_SIGNALS = (
    "job", "jobs", "career", "careers", "vacancy", "vacancies", "hiring",
    "apply now", "full-time", "part-time", "remote", "salary", "responsibilities",
)

# These are buyer-side expressions, not generic words such as "consultant" or
# "agency". Requiring an explicit request phrase reduces job-seeker noise.
LEAD_SIGNAL_PATTERNS = (
    ("request for proposal", re.compile(r"\brequest for proposals?\b|\brfp\b", re.I)),
    ("request for quotation", re.compile(r"\brequest for (?:a )?quotations?\b|\brfq\b", re.I)),
    ("tender / procurement", re.compile(r"\btenders?\b|\bprocurement\b|\binviting bids\b", re.I)),
    ("seeking a service provider", re.compile(
        r"\b(?:looking|searching|seeking) for (?:a |an )?(?:service )?(?:provider|vendor|agency|consultant|consultancy|partner|contractor)\b", re.I
    )),
    ("requesting recommendations", re.compile(
        r"\b(?:can|could|would) anyone recommend\b|\bany recommendations for\b|\blooking for recommendations\b|\banyone know a good\b", re.I
    )),
    ("needs an implementation partner", re.compile(
        r"\bneed(?:s|ing)? (?:an? )?(?:implementation|technology|data|cloud|software) partner\b", re.I
    )),
    ("asking who can help", re.compile(
        r"\b(?:need|needs|seeking) help (?:with|for)\b|\bwho can help (?:with|me)\b", re.I
    )),
    ("seeking a project team", re.compile(
        r"\b(?:looking|seeking) for (?:a |an )?(?:development team|software team|data team|technology team)\b", re.I
    )),
)
LEAD_NEGATIVE_PATTERNS = (
    ("job seeker", re.compile(r"\blooking for (?:a )?job\b|\bseeking employment\b|\bjob seeker\b|\bopen to work\b", re.I)),
    ("resume submission", re.compile(r"\bsubmit (?:my|your) resume\b|\bsend (?:my|your) cv\b|\battached (?:my )?resume\b", re.I)),
)

STOP_WORDS = {
    "and", "or", "the", "for", "with", "from", "that", "this", "need",
    "looking", "find", "search", "services", "service", "company", "companies",
}

LEAD_SOURCE_LABELS = {
    "web": "General web",
    "facebook": "Facebook public posts, hashtags and Pages",
    "linkedin": "LinkedIn company-page posts",
    "reddit": "Reddit public discussions",
    "procurement": "Public tenders and RFPs",
}
DEFAULT_LEAD_SOURCES = tuple(LEAD_SOURCE_LABELS)

LEGAL_ENTITY_PATTERN = re.compile(
    r"\b([A-Z][A-Za-z0-9&'.-]*(?:\s+[A-Z][A-Za-z0-9&'.-]*){0,4}\s+"
    r"(?:Inc\.?|LLC|Ltd\.?|Limited|Corporation|Corp\.?|Company|Group|JSC|PLC|GmbH))\b"
)


def _clean(value: str) -> str:
    return " ".join(str(value or "").split())


def _with_location(query: str, location: str | None) -> str:
    return f'{query} "{_clean(location)}"' if location else query


def build_search_queries(
    kind: str,
    query: str,
    location: str | None = None,
    sources: list[str] | tuple[str, ...] | None = None,
    query_plan: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Create separate source-targeted queries rather than one generic lead query."""
    kind = _clean(kind).lower()
    base = _clean(query)
    if not base:
        raise ValueError("Enter a search query.")

    if kind == "jobs":
        ai_queries = query_plan.get("search_queries", {}) if isinstance(query_plan, dict) else {}
        ai_query = _clean(ai_queries.get("web", "")) if isinstance(ai_queries, dict) else ""
        planned = ai_query or f"{base} jobs careers vacancies hiring remote"
        return [{"source": "web", "label": "General web and job boards", "query": _with_location(planned, location)}]

    if kind != "leads":
        raise ValueError("kind must be 'jobs' or 'leads'.")

    selected = list(DEFAULT_LEAD_SOURCES if sources is None else sources)
    selected = list(dict.fromkeys(_clean(item).lower() for item in selected))
    if not selected:
        raise ValueError("Select at least one customer-discovery source.")
    unknown = sorted(set(selected) - set(LEAD_SOURCE_LABELS))
    if unknown:
        raise ValueError(f"Unsupported customer-discovery source(s): {', '.join(unknown)}.")

    # Site restrictions are passed through to upstream search engines. Only
    # engines that support the site: operator will honor a restriction; source
    # coverage in the API makes empty results visible rather than hiding them.
    templates = {
        "web": f'{base} ("looking for" OR "can anyone recommend" OR "need a provider" OR "need a partner" OR "request for proposal" OR RFP OR tender)',
        "facebook": f'site:facebook.com {base} ("looking for" OR recommend OR "need help" OR "anyone know")',
        "linkedin": f'{base} ("looking for" OR seeking OR "implementation partner" OR recommendation)',
        "reddit": f'site:reddit.com {base} ("can anyone recommend" OR "looking for" OR "need a provider")',
        "procurement": f'{base} (RFP OR RFQ OR tender OR procurement OR "request for proposal")',
    }
    ai_queries = query_plan.get("search_queries", {}) if isinstance(query_plan, dict) else {}
    plans = []
    for source in selected:
        ai_query = _clean(ai_queries.get(source, "")) if isinstance(ai_queries, dict) else ""
        planned_query = ai_query or templates[source]
        if source == "linkedin":
            # Company URLs are needed by the LinkedIn CompanyPostsScraper bridge;
            # post URLs remain useful as indexed evidence. Search both kinds.
            linkedin_terms = re.sub(
                r"site:linkedin\.com(?:/company|/posts)?",
                "",
                planned_query,
                flags=re.I,
            ).strip()
            planned_query = "(site:linkedin.com/company OR site:linkedin.com/posts) " + linkedin_terms
        else:
            required_domain = {
                "facebook": "site:facebook.com",
                "reddit": "site:reddit.com",
            }.get(source)
            if required_domain and required_domain not in planned_query.lower():
                planned_query = required_domain + " " + planned_query
        if location and _clean(location).lower() not in planned_query.lower():
            planned_query = _with_location(planned_query, location)
        plans.append({
            "source": source,
            "label": LEAD_SOURCE_LABELS[source],
            "query": planned_query,
        })
    return plans


def build_search_query(kind: str, query: str, location: str | None = None) -> str:
    """Backward-compatible single-query helper used by existing integrations."""
    return build_search_queries(kind, query, location)[0]["query"]


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-zA-Z0-9+#.]{2,}", value.lower())
        if token not in STOP_WORDS
    }


def detect_platform(url: str) -> str:
    """Identify the actual result domain, independently of the search engine."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if host == "facebook.com" or host.endswith(".facebook.com"):
        return "Facebook"
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        return "LinkedIn"
    if host == "reddit.com" or host.endswith(".reddit.com"):
        return "Reddit"
    if host == "youtube.com" or host.endswith(".youtube.com") or host == "youtu.be":
        return "YouTube"
    if host.endswith((".gov", ".gov.uk", ".gov.vn")) or any(word in host for word in ("tender", "procurement")):
        return "Public procurement"
    return "Website"


def extract_company_name(value: str) -> str | None:
    """Extract only explicit legal-entity names; do not guess from social handles."""
    match = LEGAL_ENTITY_PATTERN.search(value or "")
    return _clean(match.group(1))[:120] if match else None


def score_result(
    kind: str,
    query: str,
    title: str,
    snippet: str,
    url: str,
) -> tuple[int, list[str]]:
    text = f"{title} {snippet}".lower()
    host = (urlsplit(url).hostname or "").lower()
    matched_terms = sorted(term for term in _tokens(query) if term in text)

    if kind == "jobs":
        signals = [signal for signal in JOB_SIGNALS if signal in text]
        score = 30 + min(len(signals), 5) * 12 + min(len(matched_terms), 5) * 6
        if any(domain in host for domain in ("lever.co", "greenhouse.io", "workday.com", "smartrecruiters.com")):
            signals.append("recognized applicant-tracking domain")
            score += 8
        if not signals:
            score -= 12
        return max(0, min(100, score)), signals + [f"query match: {term}" for term in matched_terms]

    if kind != "leads":
        raise ValueError("kind must be 'jobs' or 'leads'.")

    positive = [label for label, pattern in LEAD_SIGNAL_PATTERNS if pattern.search(text)]
    negative = [label for label, pattern in LEAD_NEGATIVE_PATTERNS if pattern.search(text)]
    score = 12 + min(len(matched_terms), 5) * 7 + min(len(positive), 4) * 20
    if not positive:
        score -= 18
    if not matched_terms:
        score -= 12
    if negative:
        score -= 60
    signals = [f"buyer intent: {label}" for label in positive]
    signals.extend(f"negative: {label}" for label in negative)
    signals.extend(f"query match: {term}" for term in matched_terms)
    return max(0, min(100, score)), signals


def intent_level(score: int, signals: list[str]) -> str:
    if any(signal.startswith("negative:") for signal in signals):
        return "not a buyer signal"
    if not any(signal.startswith("buyer intent:") for signal in signals):
        return "weak"
    if score >= 70:
        return "high"
    if score >= 45:
        return "medium"
    return "early signal"


class OpportunityService:
    def __init__(
        self,
        adapter: Any,
        repository: OpportunityRepository,
        query_planner: Any | None = None,
        social_adapters: dict[str, Any] | None = None,
    ) -> None:
        self.adapter = adapter
        self.repository = repository
        self.query_planner = query_planner
        self.social_adapters = social_adapters or {}

    def search(
        self,
        kind: str,
        query: str,
        location: str | None = None,
        limit: int = 20,
        sources: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Backward-compatible list-returning search method."""
        return self.search_detailed(kind, query, location, limit, sources)["results"]

    def search_detailed(
        self,
        kind: str,
        query: str,
        location: str | None = None,
        limit: int = 20,
        sources: list[str] | None = None,
    ) -> dict[str, Any]:
        kind = _clean(kind).lower()
        query = _clean(query)
        location = _clean(location) or None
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

        ai_plan = None
        ai_plan_error = None
        if self.query_planner is not None:
            try:
                ai_plan = self.query_planner.plan(kind, query, location)
                if not isinstance(ai_plan, dict):
                    raise ValueError("AI query planner returned an invalid plan.")
            except Exception as exc:
                ai_plan_error = f"{type(exc).__name__}: {str(exc)[:240]}"
        plans = build_search_queries(kind, query, location, sources, ai_plan)
        per_query_limit = min(max(limit, 10), 50)
        query_results: dict[str, list[dict[str, Any]]] = {}
        query_errors: dict[str, str] = {}

        # Run independent source searches concurrently to keep multi-source
        # discovery responsive. The default adapter uses a fresh HTTP request
        # session per call; injected test adapters may be shared.
        with ThreadPoolExecutor(max_workers=min(len(plans), 5)) as pool:
            futures = {
                pool.submit(self.adapter.search, plan["query"], per_query_limit): plan
                for plan in plans
            }
            for future in as_completed(futures):
                plan = futures[future]
                try:
                    result = future.result()
                    query_results[plan["source"]] = result if isinstance(result, list) else []
                except Exception as exc:
                    query_errors[plan["source"]] = str(exc)
                    query_results[plan["source"]] = []

        if query_errors and all(source in query_errors for source in (plan["source"] for plan in plans)):
            first_error = next(iter(query_errors.values()))
            raise SearXNGError(f"All selected customer-discovery searches failed. {first_error}")

        indexed_counts = {source: len(items) for source, items in query_results.items()}
        scraper_details: dict[str, dict[str, Any]] = {}
        if kind == "leads":
            for source_key in ("facebook", "linkedin"):
                if source_key not in query_results:
                    continue
                social_adapter = self.social_adapters.get(source_key)
                if social_adapter is None:
                    scraper_details[source_key] = {
                        "status": "not configured", "result_count": 0, "error": None
                    }
                    continue
                try:
                    expanded = social_adapter.expand(
                        query_results.get(source_key, []), ai_plan, query, per_query_limit
                    )
                    if not isinstance(expanded, dict):
                        raise ValueError("Social adapter returned an invalid response.")
                    new_items = expanded.get("results", [])
                    new_items = new_items if isinstance(new_items, list) else []
                    query_results[source_key].extend(new_items)
                    scraper_details[source_key] = {
                        "status": str(expanded.get("status") or "unknown"),
                        "result_count": len(new_items),
                        "error": str(expanded.get("error") or "")[:400] or None,
                    }
                except Exception as exc:
                    scraper_details[source_key] = {
                        "status": "error",
                        "result_count": 0,
                        "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                    }

        # Classify a bounded set of normalized search evidence with the same
        # QueryEngine LLM. If it is unavailable/malformed, existing deterministic
        # scoring remains authoritative for that result.
        ai_assessments: dict[str, dict[str, Any]] = {}
        if self.query_planner is not None:
            evidence = []
            evidence_urls = []
            seen_evidence = set()
            for source_items in query_results.values():
                for raw in source_items:
                    if not isinstance(raw, dict):
                        continue
                    url = canonicalize_url(raw.get("url", ""))
                    if not url or url in seen_evidence:
                        continue
                    seen_evidence.add(url)
                    evidence_urls.append(url)
                    evidence.append({
                        "title": _clean(raw.get("title") or url)[:300],
                        "snippet": _clean(raw.get("snippet") or "")[:1200],
                        "url": url,
                    })
                    if len(evidence) >= 40:
                        break
                if len(evidence) >= 40:
                    break
            try:
                classified = self.query_planner.classify_results(kind, query, evidence)
                if isinstance(classified, dict):
                    for index, assessment in classified.items():
                        if isinstance(index, int) and 0 <= index < len(evidence_urls):
                            ai_assessments[evidence_urls[index]] = assessment
            except Exception:
                ai_assessments = {}

        records: dict[str, Opportunity] = {}
        coverage: dict[str, dict[str, Any]] = {}
        search_details: list[dict[str, Any]] = []

        for plan in plans:
            source_key = plan["source"]
            raw_results = query_results.get(source_key, [])
            accepted = 0
            for raw in raw_results:
                if not isinstance(raw, dict):
                    continue
                url = canonicalize_url(raw.get("url", ""))
                if not url:
                    continue
                title = _clean(raw.get("title") or url)[:400]
                snippet = _clean(raw.get("snippet") or "")[:3000]
                score, signals = score_result(kind, query, title, snippet, url)
                ai_review = ai_assessments.get(url)

                # Enforce platform attribution regardless of whether AI is enabled.
                if kind == "leads":
                    expected_domains = {
                        "facebook": ("facebook.com",),
                        "linkedin": ("linkedin.com",),
                        "reddit": ("reddit.com",),
                    }.get(source_key)
                    parsed_url = urlsplit(url)
                    host = (parsed_url.hostname or "").lower().removeprefix("www.")
                    path = parsed_url.path.lower()
                    if expected_domains and not any(
                        host == domain or host.endswith("." + domain)
                        for domain in expected_domains
                    ):
                        continue
                    if source_key == "facebook" and not any(
                        marker in path for marker in ("/posts/", "/permalink.php", "/story.php")
                    ):
                        # Do not turn a bare person/Page profile URL into a lead.
                        continue
                    if source_key == "linkedin" and not (
                        path.startswith("/company/")
                        or path.startswith("/posts/")
                        or path.startswith("/feed/update/")
                    ):
                        # Company pages and public post URLs only; never member profiles.
                        continue

                # AI can recognize semantic matches beyond exact keyword overlap,
                # but it must explicitly identify buyer intent for customer mode.
                if ai_review is not None:
                    if not ai_review.get("relevant"):
                        continue
                    if kind == "leads" and not ai_review.get("buyer_intent"):
                        continue
                    if any(signal.startswith("negative:") for signal in signals):
                        continue
                    reason = str(ai_review.get("reason") or "").strip()
                    confidence = ai_review.get("confidence", "low")
                    score_floor = {"high": 88, "medium": 70, "low": 52}.get(confidence, 52)
                    score = max(score, score_floor)
                    if kind == "leads" and not any(signal.startswith("buyer intent:") for signal in signals):
                        signals.append("buyer intent: AI evidence classification")
                    if not any(signal.startswith("query match:") for signal in signals):
                        signals.append("query match: AI semantic relevance")
                    if reason:
                        signals.append("AI evidence: " + reason)
                # Customer mode is meant to find buyer evidence, not ordinary
                # mentions of the service. If AI did not assess this result,
                # retain the deterministic buyer-intent and exact-match gate.
                if kind == "leads" and ai_review is None:
                    has_buyer_intent = any(signal.startswith("buyer intent:") for signal in signals)
                    has_negative = any(signal.startswith("negative:") for signal in signals)
                    has_query_match = any(signal.startswith("query match:") for signal in signals)
                    if has_negative or not has_buyer_intent or not has_query_match:
                        continue

                platform = detect_platform(url)
                discovery_source = source_key if kind == "leads" else "web"
                source = str(raw.get("source") or raw.get("search_engine") or "")[:120]
                # Social discovery is organization-level; do not persist a
                # personal display name supplied by a search result.
                author = None if source_key in {"facebook", "linkedin"} else (
                    _clean(raw.get("author") or "")[:160] or None
                )
                company = _clean(raw.get("company") or "")[:120] or extract_company_name(f"{title} {snippet}")
                unique_key = url
                previous = records.get(unique_key)
                item = Opportunity(
                    kind=kind,
                    title=title,
                    url=url,
                    snippet=snippet,
                    source=source or platform,
                    company=company,
                    location=location,
                    published_at=_clean(raw.get("published_at") or "")[:80] or None,
                    score=score,
                    signals=signals,
                    query=query,
                    platform=platform,
                    author=author,
                    discovery_source=discovery_source,
                    search_query=plan["query"],
                    intent_level=intent_level(score, signals),
                )
                if previous is None or item.score > previous.score:
                    records[unique_key] = item
                accepted += 1

            error = query_errors.get(source_key)
            scraper_info = scraper_details.get(source_key, {})
            coverage[source_key] = {
                "label": plan["label"],
                "status": "error" if error else ("results found" if accepted else "no matching results"),
                "result_count": accepted,
                "error": error,
                "scraper_status": scraper_info.get("status"),
                "scraper_result_count": scraper_info.get("result_count", 0),
                "scraper_error": scraper_info.get("error"),
            }
            search_details.append({
                "source": source_key,
                "label": plan["label"],
                "query": plan["query"],
                "raw_result_count": len(raw_results),
                "indexed_result_count": indexed_counts.get(source_key, len(raw_results)),
                "scraper_status": scraper_info.get("status"),
                "scraper_result_count": scraper_info.get("result_count", 0),
                "scraper_error": scraper_info.get("error"),
                "matched_result_count": accepted,
                "error": error,
            })

        sorted_records = sorted(records.values(), key=lambda item: (item.score, item.published_at or ""), reverse=True)[:limit]
        self.repository.save_many(sorted_records)
        warnings = [
            f"{LEAD_SOURCE_LABELS[source]} search failed: {error}"
            for source, error in query_errors.items()
        ]
        for source, detail in scraper_details.items():
            if detail.get("error") and detail.get("status") not in {"disabled", "not configured"}:
                warnings.append(f"{LEAD_SOURCE_LABELS[source]} scraper: {detail['error']}")
        return {
            "results": [item.to_dict() for item in sorted_records],
            "source_coverage": coverage,
            "searches": search_details,
            "query_plan": {
                "mode": "AI" if ai_plan else "rules",
                "ai_enabled": self.query_planner is not None,
                "normalized_service": (ai_plan or {}).get("normalized_service"),
                "related_terms": (ai_plan or {}).get("related_terms", []),
                "buyer_intent_phrases": (ai_plan or {}).get("buyer_intent_phrases", []),
                "facebook_hashtags": (ai_plan or {}).get("facebook_hashtags", []),
                "error": ai_plan_error,
            },
            "warnings": warnings,
        }

    def list_recent(self, kind: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if kind not in (None, "", "jobs", "leads"):
            raise ValueError("kind must be 'jobs' or 'leads'.")
        try:
            limit = max(1, min(int(limit), 100))
        except (TypeError, ValueError) as exc:
            raise ValueError("limit must be an integer.") from exc
        return self.repository.list_recent(kind=kind or None, limit=limit)

    def health_check(self) -> dict[str, Any]:
        result = self.adapter.health_check()
        social_health = {}
        for source in ("facebook", "linkedin"):
            adapter = self.social_adapters.get(source)
            if adapter is None:
                social_health[source] = {
                    "enabled": False,
                    "status": "not configured",
                    "message": "Adapter is not configured.",
                }
                continue
            checker = getattr(adapter, "health_check", None)
            if callable(checker):
                try:
                    social_health[source] = checker()
                except Exception as exc:
                    social_health[source] = {
                        "enabled": False,
                        "status": "error",
                        "message": type(exc).__name__,
                    }
            else:
                social_health[source] = {
                    "enabled": bool(getattr(adapter, "enabled", False)),
                    "status": "configured",
                    "message": "Adapter is configured.",
                }
        return {
            **result,
            "configured_sources": list(LEAD_SOURCE_LABELS),
            "ai_query_planning": {"enabled": self.query_planner is not None},
            "social_scrapers": social_health,
            "source_note": (
                "AI query expansion and evidence classification reuse the configured "
                "QueryEngine LLM when available. Facebook expansion uses public "
                "hashtags, public post URLs and public Pages. LinkedIn expansion "
                "uses the separate local bridge for known company-page feeds. "
                "Neither provider performs unrestricted global member-post search."
            ),
        }


def create_default_service() -> OpportunityService:
    # Importing the root config loads the repository .env file, so this module
    # uses the same SearXNG endpoint as QueryEngine instead of silently falling
    # back to 127.0.0.1 when the operator configured a different URL.
    try:
        from config import SEARXNG_BASE_URL, SEARXNG_TIMEOUT
    except Exception:
        SEARXNG_BASE_URL = os.getenv("SEARXNG_BASE_URL", "http://127.0.0.1:8888")
        SEARXNG_TIMEOUT = int(os.getenv("SEARXNG_TIMEOUT", "30"))

    db_value = os.getenv("BETTAFISH_OPPORTUNITY_DB_PATH", "").strip()
    db_path = Path(db_value) if db_value else Path(__file__).resolve().parents[1] / "data" / "opportunities.sqlite3"
    return OpportunityService(
        SearXNGAdapter(base_url=SEARXNG_BASE_URL, timeout=SEARXNG_TIMEOUT),
        OpportunityRepository(db_path),
        query_planner=create_default_query_planner(),
        social_adapters={
            "facebook": FacebookPublicScraperAdapter(),
            "linkedin": LinkedInBridgeAdapter(),
        },
    )
