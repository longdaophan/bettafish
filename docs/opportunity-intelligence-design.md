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
                    ├── query planner (jobs / leads)
                    ├── explainable relevance scorer
                    ├── source-aware query planner
                    │     ├── general web / company sites
                    │     ├── Facebook public-index query (site:facebook.com)
                    │     ├── LinkedIn public-index query (site:linkedin.com/posts)
                    │     ├── Reddit public discussions
                    │     └── procurement / RFP notices
                    ├── SearXNG adapter (parallel queries + per-source diagnostics)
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
- Facebook: `site:facebook.com` plus the service terms and buyer-request phrases.
- LinkedIn: `site:linkedin.com/posts` plus the service terms and buyer-request phrases.
- Reddit: public discussion queries for recommendations and service needs.
- Procurement: RFP, RFQ, tender, and procurement queries.

The source-specific searches run concurrently. BettaFish checks the returned URL domain before accepting a Facebook, LinkedIn, or Reddit result, because some upstream SearXNG engines may ignore the `site:` operator. The API and UI report per-source query, raw result count, matched buyer-signal count, and errors.

Buyer intent must be evidenced by a buyer-side phrase (for example, a recommendation request, request for proposal, tender, or explicit need for help) and at least one match against the requested product/service terms. Job-seeker and resume language is excluded. The initial implementation ranks and stores evidence; it does not claim every lead is a qualified buyer. Human review remains necessary.

## 6. API contract

- `GET /api/opportunities/health` — report configured search endpoint and JSON API readiness (without exposing secrets).
- `POST /api/opportunities/search` — body: `{ "kind": "jobs" | "leads", "query": "...", "location": "...", "limit": 20 }`; returns normalized, scored results.
- `GET /api/opportunities?kind=jobs|leads&limit=20` — return persisted recent results.

Invalid input returns HTTP 400. Search-provider errors return HTTP 502 with an actionable message. No secrets or raw credentials are returned.

## 7. Source rollout and platform restrictions

### First release

- Local SearXNG general-web search.
- Separate, source-targeted public-index searches for Facebook pages/groups and LinkedIn posts/pages.
- Separate Reddit and public procurement/RFP searches.
- URL-domain enforcement prevents unrelated general-web results from being misrepresented as Facebook or LinkedIn results.
- Source coverage and the exact search queries are shown in the UI so a zero-result or unsupported-engine case is diagnosable.
- Results are public search-index evidence only. No login, session cookies, private groups, private profiles, or authenticated social feeds are crawled.

### Direct platform APIs (not enabled by default)

The public-index searches above are not the same as direct platform API integrations. Direct APIs are constrained and do not provide unrestricted global post search:

- **Facebook Graph API:** Page data and posts require the relevant Page permissions/features and an eligible access token. Public Page data can require Page Public Content Access or Page Public Metadata Access. The Posts/Page endpoints are not a general global keyword search for every public user post.
- **LinkedIn Posts API:** the API retrieves posts by a known member or organization author URN. Reading organization/member posts requires the appropriate approved scopes and member authorization; it is not an unrestricted global text-search API.

References:
- SearXNG Search API and upstream search syntax: https://docs.searxng.org/dev/search_api.html
- Meta Graph API Post: https://developers.facebook.com/docs/graph-api/reference/v27.0/post/
- Meta Graph API Page: https://developers.facebook.com/docs/graph-api/reference/v27.0/page/
- LinkedIn Posts API: https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api?view=li-lms-2026-08
- LinkedIn API access: https://learn.microsoft.com/en-us/linkedin/shared/authentication/getting-access

Future direct adapters may be added for Pages/organizations the operator owns or is authorized to access, after configuring credentials, object IDs/URNs, scopes, and approvals. They must remain separate from public-index discovery and show their own access/coverage status.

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
9. Facebook and LinkedIn public-index searches are explicitly implemented; no private-profile scraper or fake direct API integration is introduced.

## 10. Delivery phases

- **Design:** this document, reviewed against the current branch architecture.
- **Implementation:** adapter, query planner/scorer, repository, Flask API, and separate UI page.
- **Verification:** focused unit/API tests plus existing Report Engine regression suite where CI dependencies permit; inspect GitHub Actions before reporting success.
- **Future scope:** additional source adapters, saved search profiles, scheduled monitoring/alerts, CV matching, lead pipeline/CRM stages, and optional LLM-assisted enrichment with evidence-grounded outputs.
