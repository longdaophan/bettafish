# Opportunity Intelligence: Design and Implementation Plan

## 1. Purpose

Extend the existing customized BettaFish fork with a separate Opportunity Intelligence workspace for two related but distinct tasks:

1. **Job discovery** — discover public job postings from web search, normalize them, retain their source evidence, and rank them against a user-entered role/skill/location query.
2. **Customer/lead discovery** — discover public evidence that an organization may need a specified product or service, retain the evidence URL and excerpt, and rank the signal. The first release records organization-level leads only; it must not collect private profile data or infer personal contact details.

This feature supplements the existing public-opinion workflow. It must not change the existing Insight, Media, Query, Forum, or Report Engine behavior.

## 2. Design principles

- Preserve the `fix/report-engine-workflow-regressions` branch's Windows/Python 3.11, MySQL 8.4, local SearXNG, English UI, and prior Report Engine repairs.
- Keep the first release low-cost: reuse the already configured local SearXNG instance and Python standard-library SQLite; add no paid search provider or additional runtime service.
- Separate source retrieval from classification, persistence, API, and UI.
- Every displayed result must retain a clickable source URL, publisher/engine, snippet, and any publication date returned by the source.
- Scores are explainable keyword heuristics, not predictions. Show detected signals and never present a score as a probability.
- Search results are untrusted input. Validate schemes and escape output in the browser.
- No automated applications, outreach, messaging, account actions, or scraping behind login walls.

## 3. User experience

Add an `Opportunities` entry point to the existing dashboard. It opens a separate page with:
- Mode selector: Jobs or Potential Customers.
- Query / skills / service need input.
- Optional location input.
- Result limit (1–50).
- Search action and backend health indicator.
- Results sorted by transparent relevance score, showing title, organization/domain, location when present, publication date when present, source, snippet, detected signals, score, and source link.
- Recent results loaded from local storage when the page opens.

The existing public-opinion search and Report Engine continue to work unchanged.

## 4. Architecture

```text
Existing Flask application
  ├── existing Insight / Media / Query / Forum / Report workflows (unchanged)
  └── /opportunities page
        └── /api/opportunities/*
              └── OpportunityService
                    ├── shared QueryEngine LLM query planner (JSON validated)
                    ├── AI evidence classifier with deterministic fallback
                    ├── explainable relevance scorer
                    ├── source-aware query planner
                    │     ├── general web / company sites
                    │     ├── Facebook public-index query + free-text post search
                    │     ├── LinkedIn public-post query + separate company-page discovery query
                    │     ├── Reddit public discussions
                    │     └── procurement / RFP notices
                    ├── SearXNG adapter (parallel queries + per-source diagnostics)
                    ├── Facebook public-post adapter (optional MIT dependency)
                    ├── LinkedIn company-feed HTTP bridge (separate process)
                    └── SQLite repository (deduplicated persisted results)
```

### Adapter contract

An adapter accepts a planned search query and result limit and returns normalized records:
- title
- URL
- snippet
- source/engine
- publication date (optional)

The service does not know SearXNG-specific response fields. Future adapters can implement the same contract.

### Persistence

Use SQLite at `data/opportunities.sqlite3` by default. Allow an override through `BETTAFISH_OPPORTUNITY_DB_PATH`. Keep job and lead records separate by kind and deduplicate using normalized URL + kind. Store source evidence, score, and detected signals. MySQL is not required for this feature.

## 5. Initial search strategy

### Jobs
Combine the user query and optional location with job-intent terms such as jobs, careers, vacancies, hiring, and remote. Search the general SearXNG category to retain broad coverage across public job boards and company career pages.

### Potential customers
Run independent SearXNG searches for each selected source instead of sending one broad query:

- General web: service terms plus buyer requests, recommendations, RFPs, RFQs, and tenders.
- Facebook: AI-expanded `site:facebook.com` queries plus the optional scraper's free-text keyword search; AI hashtags, discovered public post URLs, and explicitly configured public Pages are supplementary retrieval paths.
- LinkedIn: run a bounded deep-search batch across public post URLs, buyer-intent phrase variants, related service terms, and a separate `site:linkedin.com/company` query. Discovered company URLs are sent automatically to the optional local bridge for company-feed expansion; `LINKEDIN_COMPANY_URLS` is only a manual supplement. This searches publicly indexed results, not all LinkedIn content or private/member-only posts.
- Reddit: public discussion queries for recommendations and service needs.
- Procurement: RFP, RFQ, tender, and procurement queries.

Before searching, BettaFish reuses the existing QueryEngine OpenAI-compatible LLM client to interpret the request, expand related terms, create source-specific queries, and suggest Facebook hashtags. Model output is decoded as a complete JSON value; malformed or truncated output falls back without accepting a partially repaired object. After retrieval, a bounded batch of titles/snippets is sent through an AI evidence-classification pass, sampled round-robin across sources; URL-domain validation and job-seeker exclusions still apply. When AI credentials are missing or an AI response is invalid, deterministic query planning and explainable scoring remain available. Deterministic lead matching folds Vietnamese diacritics for token matching and includes Vietnamese buyer-intent and job-seeker phrases without modifying stored source text.

The source-specific SearXNG queries run concurrently and are reassembled deterministically. Facebook's optional adapter calls the upstream `get_posts_by_search()` free-text method using the normalized service, original query, and a bounded related-term phrase. It also supports optional AI-suggested hashtags, SearXNG-discovered public post URLs, and explicitly configured public Pages; no Facebook Page slug or hashtag configuration is required for keyword retrieval. LinkedIn uses multiple independent SearXNG queries for public posts plus automatic company-page discovery. Its optional bridge uses `linkedin_scraper.CompanyPostsScraper` on discovered company-page URLs; manually configured `LINKEDIN_COMPANY_URLS` is optional and not required for normal searches. The service preserves scraper targets, query-level errors, indexed counts, expanded-post counts and matched-opportunity counts in API/UI diagnostics. AI evidence sampling is balanced across selected sources so a high-volume web result set cannot consume the entire classification budget before social results are considered.

Buyer intent must be supported by source text showing a buyer-side need (for example, asking for recommendations, a provider, a proposal, a tender, or help with a project) that is semantically relevant to the requested product/service. AI classification can recognize paraphrases beyond exact keyword matches; deterministic fallback still uses explainable term and intent signals. Job-seeker and resume language is excluded. Scores are evidence rankings, not purchase probabilities; human review remains necessary.

## 6. API contract

- `GET /api/opportunities/health` — report configured search endpoint and JSON API readiness (without exposing secrets).
- `POST /api/opportunities/search` — body: `{ "kind": "jobs" | "leads", "query": "...", "location": "...", "limit": 20 }`; returns normalized, scored results.
- `GET /api/opportunities?kind=jobs|leads&limit=20` — return persisted recent results.

Invalid input returns HTTP 400. Search-provider errors return HTTP 502 with an actionable message. No secrets or raw credentials are returned.

## 7. Source rollout and platform restrictions

### First release

- Local SearXNG general-web and source-targeted searches.
- AI-assisted query expansion and result evidence classification via the existing QueryEngine model configuration, with deterministic fallback.
- Facebook: optional free-text keyword search via `get_posts_by_search()`, plus hashtag, public post-URL and operator-configured public Page expansion using the MIT-licensed `facebook-scraper` package. No cookies or login credentials are loaded. Install with `pip install -r requirements-opportunity-social.txt`. `FACEBOOK_PUBLIC_PAGES` is an optional comma-separated list of public Page slugs, not a prerequisite for keyword search.
- LinkedIn: SearXNG performs public-post discovery and a separate company-page discovery query. The optional company-feed expansion uses a separately installed local bridge and the supplied `linkedin_scraper` package. It requires an operator-created manual browser session and only scrapes company feeds visible to that session. `LINKEDIN_COMPANY_URLS` is optional when SearXNG discovers company pages.
- Search-index results and scraper output are evidence, not verified customer relationships; coverage and availability are not guaranteed.

### Direct platform APIs (not enabled by default)

These scraper adapters are not direct platform API integrations. Direct APIs are constrained and do not provide unrestricted global post search:

- **Facebook Graph API:** Page data and posts require the relevant Page permissions/features and an eligible access token. Public Page data can require Page Public Content Access or Page Public Metadata Access. The Posts/Page endpoints are not a general global keyword search for every public user post.
- **LinkedIn Posts API:** the API retrieves posts by a known member or organization author URN. Reading organization/member posts requires the appropriate approved scopes and member authorization; it is not an unrestricted global text-search API.

References:
- SearXNG Search API and upstream search syntax: https://docs.searxng.org/dev/search_api.html
- Meta Graph API Post: https://developers.facebook.com/docs/graph-api/reference/v27.0/post/
- Meta Graph API Page: https://developers.facebook.com/docs/graph-api/reference/v27.0/page/
- LinkedIn Posts API: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api?view=li-lms-2026-08
- LinkedIn API access: https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access

The LinkedIn bridge is kept separate from BettaFish core because the upstream repository currently has a license inconsistency: its `pyproject.toml` declares Apache 2.0, while its checked-in `LICENSE` and GitHub metadata identify GPL-3.0. BettaFish is GPL-2.0-only. The bridge is a standalone loopback process in its own environment and has its own GPL-3.0 notice; it is not imported or linked by core. Resolve the upstream license with its maintainer before redistributing a combined package. Setup is documented in `LinkedInBridge/README.md`.

## 8. Security, privacy, and reliability

- Accept only HTTP and HTTPS result URLs; reject javascript:, data:, file:, and malformed URLs.
- Do not crawl or render arbitrary result HTML in the dashboard.
- Escape all provider titles/snippets in the UI; use DOM text nodes rather than interpolated HTML for source text.
- Bound query length, result count, HTTP timeouts, and response parsing.
- Never log access tokens or secrets.
- Do not extract personal emails, phone numbers, or social profile information in this initial release.
- SQLite connections are short-lived per operation; enable WAL and create parent directories safely.
- Keep source URL and snippet alongside every score for traceability.

## 9. Acceptance criteria

1. The original dashboard loads and existing routes are unchanged.
2. The Opportunities entry point opens the new workspace.
3. Jobs and lead searches use the configured SearXNG endpoint and produce different intent query plans.
4. Customer discovery issues separate general-web, Facebook, LinkedIn, Reddit, and procurement queries when selected; social results must match the corresponding URL domain.
5. Buyer-intent regexes match real phrases (RFP, recommendations, provider/partner requests, and requests for help) and exclude job-seeker/resume posts.
6. Source query diagnostics and per-source result counts/errors are visible in the UI.
4. The adapter parses valid JSON, rejects unsafe URLs, and handles timeouts, HTTP errors, disabled JSON format, and malformed JSON.
5. Results are deduplicated and persisted across page reloads.
6. Scores and detected signals are deterministic and visible.
7. API validation and provider error handling have tests.
8. A dedicated GitHub Actions workflow runs the new test suite on pushes to the feature branch and pull requests into the customized target branch.
9. AI query expansion and AI evidence classification run when configured and fall back deterministically when unavailable.
10. Facebook public-post expansion and LinkedIn company-feed expansion are independently optional and expose provider status/errors.

## 10. Delivery phases

- **Design:** this document, reviewed against the current branch architecture.
- **Implementation:** adapter, query planner/scorer, repository, Flask API, and separate UI page.
- **Verification:** focused unit/API tests plus existing Report Engine regression suite where CI dependencies permit; inspect GitHub Actions before reporting success.
- **Future scope:** additional approved source adapters, saved search profiles, scheduled monitoring/alerts, lead pipeline/CRM stages, authorized Facebook Graph API access, and broader LinkedIn access through an approved API or compatible licensed provider.
