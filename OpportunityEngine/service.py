"""Opportunity query planning, evidence scoring, and source-aware discovery."""

from __future__ import annotations

import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from OpportunityEngine.adapters.searxng import SearXNGAdapter, SearXNGError
from OpportunityEngine.adapters.facebook_scraper import FacebookPublicScraperAdapter
from OpportunityEngine.adapters.linkedin_bridge import LinkedInBridgeAdapter
from OpportunityEngine.engine_config import load_search_concurrency
from OpportunityEngine.models import Opportunity, canonicalize_url
from OpportunityEngine.query_planner import create_default_query_planner
from OpportunityEngine.query_safety import sanitize_searxng_query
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
    ("Vietnamese buyer: looking for a provider", re.compile(
        r"\b(?:can tim|dang tim|tim kiem|can tim kiem) (?:mot )?(?:nha cung cap|don vi cung cap|don vi|cong ty|doi tac|nha thau)\b", re.I
    )),
    ("Vietnamese buyer: requesting a quote or tender", re.compile(
        r"\b(?:xin|can|gui|nhan|moi) (?:duoc )?(?:bao gia|chao gia)\b|\b(?:moi thau|dau thau|ho so moi thau)\b", re.I
    )),
    ("Vietnamese buyer: needs implementation or consulting", re.compile(
        r"\b(?:can|dang can|muon tim|dang tim) (?:mot )?(?:(?:don vi|doi tac|nha cung cap|cong ty) )?(?:trien khai|tu van|ho tro|phat trien|chuyen doi|di doi)\b", re.I
    )),
    ("Vietnamese buyer: asking for a recommendation", re.compile(
        r"\b(?:ai biet|cho hoi|xin hoi|co ai biet) (?:giup )?(?:don vi|doi tac|nha cung cap|cong ty)?\b|\bben nao (?:nhan|co the nhan)\b", re.I
    )),
)
LEAD_NEGATIVE_PATTERNS = (
    ("job seeker", re.compile(r"\blooking for (?:a )?job\b|\bseeking employment\b|\bjob seeker\b|\bopen to work\b", re.I)),
    ("resume submission", re.compile(r"\bsubmit (?:my|your) resume\b|\bsend (?:my|your) cv\b|\battached (?:my )?resume\b", re.I)),
    ("Vietnamese job seeker", re.compile(
        r"\b(?:dang )?(?:tim viec|tim viec lam|tim cong viec|ung tuyen|xin viec)\b", re.I
    )),
)

STOP_WORDS = {
    "and", "or", "the", "for", "with", "from", "that", "this", "need",
    "looking", "find", "search", "services", "service", "company", "companies",
    # Common Vietnamese function words and generic service descriptors after
    # diacritic folding. Product/technology terms remain searchable.
    "va", "cho", "cua", "can", "dang", "tim", "kiem", "mot", "cac",
    "nha", "cung", "cap", "don", "vi", "dich", "vu", "doi", "tac",
    "trien", "khai", "tu", "van", "ho", "tro", "cong", "ty",
}

LEAD_SOURCE_LABELS = {
    "web": "General web",
    "facebook": "Facebook public posts, hashtags and Pages",
    "linkedin": "LinkedIn public posts and discovered company feeds",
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


def _linkedin_deep_search_queries(
    base: str,
    ai_query: str,
    normalized_service: str,
    related_terms: list[str],
    location: str | None,
) -> tuple[str, list[str]]:
    """Build a bounded batch that prioritizes automatic company-page discovery.

    Public post discovery and company-page discovery are separate search paths.
    Company queries are deliberately near the front of the batch and include
    both site-restricted and unrestricted URL-text variants because SearXNG
    engines do not all interpret the site: operator consistently. The optional
    LINKEDIN_COMPANY_URLS setting only supplements these discoveries.
    """
    service_term = _clean(normalized_service or base).replace('"', "").strip()
    base_term = _clean(base).replace('"', "").strip()
    ai_terms = re.sub(
        r"site:linkedin\.com(?:/(?:company|posts|feed/update))?",
        "",
        _clean(ai_query),
        flags=re.I,
    ).strip(" ()")
    # Avoid making one LLM-generated OR-heavy query the only route to results.
    primary_terms = ai_terms or service_term

    post_candidates = [
        f"site:linkedin.com/posts {primary_terms}",
        f"site:linkedin.com/posts {service_term}",
        f'site:linkedin.com/posts "{service_term}" "looking for"',
        f'site:linkedin.com/posts "{service_term}" "request for proposal"',
        f'site:linkedin.com/posts "{service_term}" "need a partner"',
        f"site:linkedin.com/feed/update {service_term}",
    ]

    company_tokens = [
        token for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.-]*", service_term)
        if token.casefold() not in STOP_WORDS and token.casefold() not in {
            "solution", "solutions", "business", "expertise", "provider", "providers",
        }
    ]
    company_term = " ".join(company_tokens[:4]) or service_term
    related_term = (
        _clean(related_terms[0]).replace('"', "")
        if related_terms and isinstance(related_terms[0], str) else ""
    )
    fallback_company_term = related_term or base_term or service_term

    # Run these three company discovery routes immediately after the primary
    # post query: exact phrase, extracted service keywords, then URL-text search.
    company_candidates = [
        f'site:linkedin.com/company "{service_term}"',
        f"site:linkedin.com/company {company_term}",
        f'"linkedin.com/company/" "{fallback_company_term}"',
    ]

    candidates = [post_candidates[0], *company_candidates, *post_candidates[1:]]
    if related_term:
        candidates.append(f'site:linkedin.com/posts "{related_term}"')

    queries: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        candidate = _clean(candidate)
        if location and _clean(location).lower() not in candidate.lower():
            candidate = _with_location(candidate, location)
        key = candidate.casefold()
        if candidate and key not in seen:
            seen.add(key)
            queries.append(candidate)

    primary = queries[0] if queries else _with_location(
        "site:linkedin.com/posts " + service_term, location
    )
    # At most ten requests total; company discovery is never pushed out by
    # optional post variants or related-term expansion.
    return primary, queries[1:10]


def build_search_queries(
    kind: str,
    query: str,
    location: str | None = None,
    sources: list[str] | tuple[str, ...] | None = None,
    query_plan: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Create separate source-targeted queries rather than one generic lead query."""
    kind = _clean(kind).lower()
    base = sanitize_searxng_query(query)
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
        additional_queries: list[str] = []
        if source == "linkedin":
            normalized_service = _clean(
                query_plan.get("normalized_service", "")
            ) if isinstance(query_plan, dict) else ""
            related_terms = (
                query_plan.get("related_terms", [])
                if isinstance(query_plan, dict) else []
            )
            related_terms = [
                _clean(value).replace('"', "")[:80]
                for value in related_terms
                if isinstance(value, str) and _clean(value)
            ][:3] if isinstance(related_terms, list) else []

            planned_query, additional_queries = _linkedin_deep_search_queries(
                base=base,
                ai_query=ai_query,
                normalized_service=normalized_service,
                related_terms=related_terms,
                location=location,
            )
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
            "additional_queries": additional_queries,
        })
    return plans


def build_search_query(kind: str, query: str, location: str | None = None) -> str:
    """Backward-compatible single-query helper used by existing integrations."""
    return build_search_queries(kind, query, location)[0]["query"]


def _fold_text(value: str) -> str:
    """Case-fold and remove Vietnamese diacritics for language-tolerant matching."""
    folded = unicodedata.normalize("NFKD", str(value or "").casefold().replace("đ", "d"))
    return "".join(character for character in folded if not unicodedata.combining(character))


def _tokens(value: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z0-9+#.]{2,}", _fold_text(value))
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
    text = _fold_text(f"{title} {snippet}")
    host = (urlsplit(url).hostname or "").lower()
    matched_terms = sorted(
        term for term in _tokens(query)
        if re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text)
    )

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


_SOCIAL_SOURCE_SHORTCUTS = {
    "facebook": "fbsocial",
    "linkedin": "lisocial",
}


def _social_engine_route_is_active(source: str, diagnostics: dict[str, Any]) -> bool:
    """Return true when the matching SearXNG JSON engine was selected and did not fail."""
    shortcut = _SOCIAL_SOURCE_SHORTCUTS.get(source)
    if not shortcut or not isinstance(diagnostics, dict):
        return False
    selected = diagnostics.get("selected_social_engine_shortcuts", [])
    if not isinstance(selected, list) or shortcut not in selected:
        return False
    expected_name = f"bettafish-{source}-social"
    failures = diagnostics.get("unresponsive_engines", [])
    if not isinstance(failures, list):
        return True
    for failure in failures:
        if isinstance(failure, dict):
            engine = _clean(failure.get("engine") or "").casefold()
        elif isinstance(failure, (list, tuple)):
            engine = _clean(failure[0] if failure else "").casefold()
        else:
            engine = _clean(failure).casefold()
        if shortcut in engine or expected_name in engine:
            return False
    return True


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

    def _search_query(
        self,
        source: str,
        index: int,
        query: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Run one SearXNG query, invoking a social JSON engine only once per source."""
        if isinstance(self.adapter, SearXNGAdapter):
            include_social = index == 0 and source in _SOCIAL_SOURCE_SHORTCUTS
            return self.adapter.search(
                query,
                limit,
                include_social=include_social,
            )
        return self.adapter.search(query, limit)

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
        queries_by_source = {}
        for plan in plans:
            generated_queries = [plan["query"]] + list(plan.get("additional_queries") or [])
            safe_queries = list(dict.fromkeys(
                cleaned for cleaned in (
                    sanitize_searxng_query(value) for value in generated_queries
                ) if cleaned
            ))
            if not safe_queries:
                raise ValueError(
                    f"{LEAD_SOURCE_LABELS[plan['source']]} produced no searchable text "
                    "after SearXNG directive filtering."
                )
            # Keep the displayed plan and the actual outbound queries identical.
            plan["query"] = safe_queries[0]
            plan["additional_queries"] = safe_queries[1:]
            queries_by_source[plan["source"]] = safe_queries
        query_batches: dict[str, dict[int, list[dict[str, Any]]]] = {
            source: {} for source in queries_by_source
        }
        query_engine_diagnostics: dict[str, dict[int, dict[str, Any]]] = {
            source: {} for source in queries_by_source
        }
        query_failures: dict[str, list[str]] = {
            source: [] for source in queries_by_source
        }

        tasks = [
            (source, index, search_query)
            for source, search_queries in queries_by_source.items()
            for index, search_query in enumerate(search_queries)
        ]
        # Bound upstream fan-out. Each SearXNG request may itself query every
        # configured engine, so high concurrency can trigger provider throttling
        # or temporary suspension during multi-query LinkedIn discovery.
        # The launcher writes this setting to shared JSON; it is re-read per
        # search, so changing the .bat does not require restarting Flask.
        max_workers = min(len(tasks), load_search_concurrency())
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(
                    self._search_query,
                    source,
                    index,
                    search_query,
                    per_query_limit,
                ): (source, index, search_query)
                for source, index, search_query in tasks
            }
            for future in as_completed(futures):
                source, index, search_query = futures[future]
                try:
                    result = future.result()
                    query_batches[source][index] = result if isinstance(result, list) else []
                    diagnostics = getattr(result, "diagnostics", None)
                    if isinstance(diagnostics, dict):
                        query_engine_diagnostics[source][index] = diagnostics
                except Exception as exc:
                    query_failures[source].append(
                        f"{search_query[:120]}: {type(exc).__name__}: {str(exc)[:160]}"
                    )

        social_engine_sources = {
            source
            for source, entries in query_engine_diagnostics.items()
            if any(
                _social_engine_route_is_active(source, entry)
                for entry in entries.values()
            )
        }

        query_results: dict[str, list[dict[str, Any]]] = {}
        query_errors: dict[str, str] = {}
        query_warnings: dict[str, str] = {}
        for source, search_queries in queries_by_source.items():
            merged: list[dict[str, Any]] = []
            seen_urls: set[str] = set()
            for index in range(len(search_queries)):
                for raw in query_batches[source].get(index, []):
                    if not isinstance(raw, dict):
                        continue
                    result_url = canonicalize_url(raw.get("url", ""))
                    if result_url and result_url not in seen_urls:
                        seen_urls.add(result_url)
                        merged.append(raw)
            query_results[source] = merged

            # Keep diagnostics from each SearXNG response attached to its
            # original query. An HTTP 200 with results=[] can still contain
            # upstream failures in unresponsive_engines.
            engine_diagnostics = []
            engine_failures = []
            for index, search_query in enumerate(search_queries):
                diagnostics = query_engine_diagnostics[source].get(index)
                if not isinstance(diagnostics, dict):
                    continue
                entry = {"query": search_query, **diagnostics}
                engine_diagnostics.append(entry)
                for failure in diagnostics.get("unresponsive_engines", []):
                    if not isinstance(failure, dict):
                        continue
                    engine_name = _clean(failure.get("engine") or "unknown")[:100]
                    engine_error = _clean(failure.get("error") or "unspecified engine error")[:180]
                    detail = f"{engine_name}: {engine_error}"
                    if detail not in engine_failures:
                        engine_failures.append(detail)

            query_engine_diagnostics[source][-1] = {
                "summary": engine_diagnostics,
                "failures": engine_failures[:12],
            }

            failures = query_failures[source]
            messages = []
            if failures:
                messages.extend(failures[:3])
            if engine_failures:
                messages.append(
                    "SearXNG upstream engines reported failures: "
                    + "; ".join(engine_failures[:8])
                )
            if messages:
                message = "; ".join(messages)[:700]
                if failures and not query_batches[source]:
                    query_errors[source] = message
                else:
                    query_warnings[source] = message

        # A source may have one failed query and another successful query.
        # Report partial failures without discarding the successful evidence.
        if query_errors and all(plan["source"] in query_errors for plan in plans):
            first_error = next(iter(query_errors.values()))
            raise SearXNGError(f"All selected customer-discovery searches failed. {first_error}")

        indexed_counts = {source: len(items) for source, items in query_results.items()}
        scraper_details: dict[str, dict[str, Any]] = {}
        if kind == "leads":
            for source_key in ("facebook", "linkedin"):
                if source_key not in query_results:
                    continue
                if source_key in social_engine_sources:
                    scraper_details[source_key] = {
                        "status": "handled_by_social_source_plugins",
                        "result_count": 0,
                        "error": None,
                        "message": (
                            "The SearXNG social JSON engine handled this source; "
                            "legacy expansion was skipped to avoid duplicate requests."
                        ),
                        "targets": {
                            "engine_shortcut": _SOCIAL_SOURCE_SHORTCUTS[source_key],
                        },
                    }
                    continue
                social_adapter = self.social_adapters.get(source_key)
                if social_adapter is None:
                    scraper_details[source_key] = {
                        "status": "not configured", "result_count": 0,
                        "error": None, "message": None, "targets": None,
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
                        "message": str(expanded.get("message") or "")[:400] or None,
                        "targets": expanded.get("targets"),
                    }
                except Exception as exc:
                    scraper_details[source_key] = {
                        "status": "error",
                        "result_count": 0,
                        "error": f"{type(exc).__name__}: {str(exc)[:240]}",
                        "message": None,
                        "targets": None,
                    }

        # Classify a bounded set of normalized search evidence with the same
        # QueryEngine LLM. If planning already timed out, do not make a second
        # doomed call; deterministic scoring remains authoritative.
        ai_assessments: dict[str, dict[str, Any]] = {}
        if self.query_planner is not None and ai_plan_error is None:
            evidence = []
            evidence_urls = []
            seen_evidence = set()
            source_items = [
                (plan["source"], query_results.get(plan["source"], []))
                for plan in plans
            ]
            max_source_results = max((len(items) for _source, items in source_items), default=0)
            # Round-robin sampling gives every selected source a share of the
            # 40-item LLM budget, regardless of SearXNG response size/order.
            for result_index in range(max_source_results):
                for source_key, items in source_items:
                    if result_index >= len(items) or len(evidence) >= 40:
                        continue
                    raw = items[result_index]
                    if not isinstance(raw, dict):
                        continue
                    url = canonicalize_url(raw.get("url", ""))
                    if not url or url in seen_evidence:
                        continue
                    parsed = urlsplit(url)
                    if (
                        source_key == "linkedin"
                        and parsed.path.lower().startswith("/company/")
                    ):
                        # Company URLs are bridge targets, not buyer evidence.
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
            query_warning = query_warnings.get(source_key)
            scraper_info = scraper_details.get(source_key, {})
            coverage[source_key] = {
                "label": plan["label"],
                "status": (
                    "error" if error else
                    "partial" if query_warning else
                    "results found" if accepted else "no matching results"
                ),
                "result_count": accepted,
                "indexed_result_count": indexed_counts.get(source_key, len(raw_results)),
                "error": error or query_warning,
                "scraper_status": scraper_info.get("status"),
                "scraper_result_count": scraper_info.get("result_count", 0),
                "scraper_error": scraper_info.get("error"),
                "scraper_targets": scraper_info.get("targets"),
                "engine_diagnostics": query_engine_diagnostics[source_key].get(-1, {}).get("summary", []),
            }
            source_queries = queries_by_source[source_key]
            search_details.append({
                "source": source_key,
                "label": plan["label"],
                "query": plan["query"],
                "queries": source_queries,
                "raw_result_count": len(raw_results),
                "indexed_result_count": indexed_counts.get(source_key, len(raw_results)),
                "scraper_status": scraper_info.get("status"),
                "scraper_result_count": scraper_info.get("result_count", 0),
                "scraper_error": scraper_info.get("error"),
                "scraper_message": scraper_info.get("message"),
                "scraper_targets": scraper_info.get("targets"),
                "engine_diagnostics": query_engine_diagnostics[source_key].get(-1, {}).get("summary", []),
                "matched_result_count": accepted,
                "error": error or query_warning,
            })

        sorted_records = sorted(records.values(), key=lambda item: (item.score, item.published_at or ""), reverse=True)[:limit]
        self.repository.save_many(sorted_records)
        warnings = [
            f"{LEAD_SOURCE_LABELS[source]} search failed: {error}"
            for source, error in query_errors.items()
        ]
        warnings.extend(
            f"{LEAD_SOURCE_LABELS[source]} had a partial search failure: {error}"
            for source, error in query_warnings.items()
        )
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
                "hashtags, public post URLs and public Pages. LinkedIn public posts "
                "are searched independently through SearXNG; the separate local bridge "
                "only adds optional company-page feed enrichment. Neither path searches "
                "private content or guarantees unrestricted coverage of all LinkedIn posts. "
                "The health endpoint checks SearXNG HTTP availability without fan-out; "
                "provider failures are reported with each actual search."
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
