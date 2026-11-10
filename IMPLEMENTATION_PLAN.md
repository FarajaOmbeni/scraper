# Jumia Seller Automation Platform — Implementation Plan

Status: active near-free baseline
Market: Kenya
Primary principle: begin accumulating compliant, append-only marketplace observations before building the user interface.

Current collector status:

- Production non-root container and health-gated scheduled runner are implemented.
- Retryable requests use bounded exponential backoff, and three consecutive terminal domain
  failures open a fail-closed circuit instead of continuing through the cohort.
- Autonomous sitemap discovery, durable monitoring targets and compressed response evidence support
  Supabase PostgreSQL and Cloudflare R2 without a manually maintained seed.
- GitHub Actions runs three disjoint 80-product batches daily, covering a 240-product monitoring
  cohort once per day, and writes one rolling PostgreSQL backup to R2.
- The bounded cohort is 60 percent long-lived core history, 20 percent rotating exploration and
  20 percent products prioritized from the last seven days of reviewed category observations.
  Empty category capacity is temporarily lent to core targets, and all replacement operations
  retire rows without deleting observation history.
- Versioned daily data-quality reports track planned/cohort coverage, categories, field null rates,
  duplicates, parser failures, freshness, historical gaps and artifact-storage growth.
- A separate fail-closed collector records append-only visible first-page positions for five
  reviewed category families once daily. The metric is explicitly not presented as sales rank.
- Versioned DATA-002 feature jobs produce traceable 1-, 7-, 14- and 30-day price, review,
  availability and per-category position windows. Two-day history unlocks only the day-over-day
  window; maturity remains explicitly insufficient under 14 days.
- Versioned SCORE-001 jobs turn mature-enough feature snapshots into category-relative demand,
  margin-headroom, competition and freshness components with confidence grades and source-backed
  explanations. Rankings remain withheld until 14 calendar days exist.
- The current Jumia OAuth contract is verified from Vendor Center documentation, and the
  secret-safe Self Authorization diagnostic has successfully authenticated the founder's Kenyan
  shop and confirmed its active `jumia-ke` business client.
- A bounded live capability audit has confirmed read access to shops, categories, products,
  stock and orders. No marketplace write capability has been exercised.
- The initial hosted database is Supabase Free PostgreSQL. The customer-facing free tier will use
  Cloudflare Pages/Workers and Supabase Auth.
- The first MVP-001 foundation now models seller workspaces, memberships, category preferences and
  saved-opportunity workflow state. Supabase JWT identity, an authenticated bootstrap RPC and
  PostgreSQL RLS isolate all seller-owned rows. A mobile-first static Next.js app implements
  passwordless sign-in, five-category onboarding, a publishable opportunity shortlist and an
  evidence-rich product-history view.
- AWS infrastructure for RDS, ECS Fargate, EventBridge Scheduler, SQS, CloudWatch and SNS remains
  implemented but is a later scale-up path. Its schedule defaults to disabled.
- Image-based product search is not part of the product. A product selected from a recommendation
  retains its identity through sourcing and listing; the uploaded image is used only for listing
  compliance.

## 1. Assumptions

This plan assumes:

- A team of two engineers plus a founder/product owner. With one engineer, expect the elapsed timeline to increase by roughly 50–100 percent.
- A mobile-first web application, not a native mobile app.
- Jumia Kenya is the first marketplace. Kilimall and Jiji are added only after separate robots/terms reviews.
- The crawler uses an identified bot, conservative rate limits, and only permitted public paths. A
  fixed egress identity is added only if a marketplace agreement or allowlist requires it. It does
  not use stealth browsers, fake user agents, or aggressive proxy rotation.
- The latest public Jumia integration flow is treated as OAuth until verified with a real Kenyan seller account. Credentials and scopes must be validated before the integration timeline is committed.
- Recommendations are estimates with ranges and confidence levels. The product never presents inferred sales as exact sales.

Timeline estimates begin when engineering starts. Data maturity begins when the first production observation is stored; it cannot be compressed by adding engineers later.

## 2. Product releases

### Release 0 — Data collector

An unattended, monitored Jumia crawler writing append-only observations every day. There is no customer-facing interface.

Target: first useful production observations within 3–5 days; reliable initial coverage within 2 weeks.

### Release 1 — Research MVP

A seller can:

- Register and choose categories.
- See ranked opportunities with supporting signals and confidence.
- See the market price range, fee breakdown, and maximum landed buying cost for a target margin.
- Enter an actual landed cost and calculate a recommended price and expected profit.
- Upload and process a product image.
- Generate and review Jumia-formatted listing content.
- Export a listing package for manual upload if direct API publishing is not yet approved.

Target: internal use around weeks 8–10 and a small closed cohort around weeks 12–14.

### Release 2 — Automation MVP

Adds:

- Jumia OAuth connection.
- Direct listing submission and QC-state tracking.
- Stock and price synchronization.
- Order retrieval and status tracking.
- Payout reconciliation and realised margin.
- M-Pesa checkout for SaaS subscriptions.

Target: weeks 14–18, conditional on Jumia API access and third-party SaaS approval.

### Release 3 — Data advantage

Adds cross-market entity resolution, better demand intervals, saturation signals, alerts, calibrated models, and regional support.

Target: month 5 onward, improving continuously with accumulated history.

## 3. Technical baseline

The first choice is the near-free column. The scale choice is activated only by the thresholds in
section 7, not merely because time has passed.

| Layer | Near-free launch | Scale-up path |
|---|---|---|
| Repository and CI | Private GitHub monorepo; included Actions minutes | Paid Actions or dedicated CI runners if measured usage requires it |
| Frontend | Next.js static/client application on Cloudflare Pages | Pages/Workers Paid or a managed Next.js host |
| API | Supabase generated API plus small Cloudflare Pages Functions/Workers | FastAPI, Pydantic and container workers |
| Crawling | Python, Scrapy and selectolax on scheduled GitHub Actions; Playwright only for a documented necessity | Containerized queue-backed crawlers on ECS Fargate or an equivalent job platform |
| Data processing | SQL and small Python jobs; Polars as data volume grows | Dedicated job workers and materialized aggregates |
| Database | Supabase Free PostgreSQL, compact append-only rows, no raw HTML | Supabase Pro or managed PostgreSQL with native monthly partitions and PITR |
| Object storage | Cloudflare R2 Free using the existing S3-compatible adapter | Paid R2 usage; no application storage rewrite |
| Authentication | Supabase Auth and database row-level security | Same identity boundary with paid limits/support as needed |
| Secrets | GitHub encrypted secrets and Cloudflare secrets; no seller tokens before recovery controls are upgraded | Managed secret storage and envelope encryption before marketplace OAuth is enabled |
| Listing content | Deterministic, editable templates with schema validators | Metered AI generation behind per-tenant limits after revenue validates demand |
| Image pipeline | Browser/local Pillow/OpenCV compliance tools; preserve the original | Paid or self-hosted background removal only after image volume justifies it |
| Monitoring | GitHub workflow status/email, persisted crawl health and run summaries | Sentry/OpenTelemetry and managed alarms |
| Infrastructure | GitHub workflow YAML and Docker; Terraform retained but inactive | Terraform/OpenTofu-managed AWS resources |

There is no cross-market visual lookup in either tier. The recommendation record is the product
identity carried through selection, sourcing, imaging and listing. If a user sources a different
product, it is researched as a new product rather than silently rematched from its photograph.

Suggested repository structure:

```text
apps/
  web/                    # Next.js dashboard
services/
  api/                    # FastAPI application
workers/
  crawler/                # Source adapters and extraction pipeline
  jobs/                   # Scores, fee imports, sync and notifications
packages/
  contracts/              # JSON Schema/OpenAPI-generated contracts
  scoring-fixtures/       # Versioned validation and calibration fixtures
infra/                    # Infrastructure as code
docs/                     # Policies, runbooks and architecture decisions
```

## 4. First 72 hours — get the first observations

The immediate goal is a narrow vertical slice, not broad marketplace coverage.

### Day 1 — foundation

- [ ] Create the monorepo and Python workspace.
- [ ] Add Docker Compose with PostgreSQL for local development.
- [ ] Add linting, type checking and tests: Ruff, Pyright, pytest and pre-commit.
- [ ] Create crawler configuration for contact identity, per-domain rate limit, concurrency, timeouts and allowed paths.
- [ ] Add a robots-policy check that prevents a request when a route is not allowed.
- [ ] Select one permitted Jumia category and a small group of product detail pages.
- [ ] Save representative HTML fixtures; never make parser tests depend on the live site.
- [ ] Record the public crawler contact email or URL before production scheduling.

### Day 2 — vertical slice

- [ ] Implement `JumiaSourceAdapter` with discovery, request, parse and normalization boundaries.
- [ ] Prefer ordinary HTTP responses and embedded structured data.
- [ ] Invoke Playwright only for an explicitly documented field that cannot be extracted otherwise.
- [ ] Parse stable listing identity, canonical URL, title, price, prior price, currency, rating, review count, availability, brand and category breadcrumb.
- [ ] Preserve missing values as `null`; never turn “few items left” into an invented quantity.
- [ ] Store the crawl run, product identity and an append-only observation in PostgreSQL.
- [ ] Store the compressed raw response with its content hash and parser version in object storage or a local-compatible bucket.
- [ ] Add parser fixture tests and an idempotency test.

### Day 3 — first scheduled run

- [ ] Run the same product set twice and confirm observations are appended without overwriting history.
- [ ] Prevent retry duplicates using an idempotency key based on source, listing ID, planned observation window and run type.
- [ ] Emit crawl metrics: requested, successful, blocked, parsed, inserted, unchanged, failed and duration.
- [ ] Add field-completeness metrics and an alert for a sharp drop.
- [x] Schedule three conservative, disjoint daily batches.
- [x] Produce a coverage report.
- [x] Inspect at least 20 stored observations manually. The first audit confirmed that the dominant
  rating/review null case was Jumia's explicit `No ratings available` product summary; parser v2
  records that observed state as zero while retaining genuinely absent values as `null`.

Definition of done for the first scrape:

- At least 100 valid listing observations exist.
- A second run adds a new observation rather than overwriting the first.
- The same queued task can be retried safely.
- Raw responses and parser fixtures make extraction reproducible.
- Failed parsing creates an alert and retains enough evidence to diagnose it.
- No disallowed route is requested.

## 5. Data contracts

### 5.1 Core marketplace tables

`crawl_runs`

- Source, run type, schedule time, start/end time and status.
- Parser version, robots-policy version and deployment version.
- Counts for discovery, requests, responses, parsed records and errors.
- Error summary and coverage comparison with the previous successful run.

`marketplace_listings`

- Internal ID, source, source listing ID and canonical URL.
- First-seen and last-seen timestamps.
- Current lifecycle state without deleting historical observations.
- Optional link to a later `canonical_product`.

`listing_observations`

- Listing ID, crawl run, observed timestamp and observation date.
- Price, previous price, discount and currency.
- Rating and review count.
- Stock status and nullable exposed stock quantity.
- Title, brand and category at observation time.
- Response content hash, parser version and extraction confidence.

`rank_observations`

- Listing ID, observed time, surface type and surface identifier.
- Page and absolute position.
- Sponsored/organic marker when reliably available.
- Rank observations remain separate because a listing can have several ranks in one run.

`raw_artifacts`

- Crawl run, URL hash, storage key, content type, HTTP metadata and content hash.
- Retention class and reason: normal sample, changed response, parse failure or compliance evidence.

`crawler_controls` and `monitoring_targets`

- Durable sitemap cursor, target capacity, exploration/category percentages and automatic rotation interval.
- Active or retired target state, core/exploration/category lane and last planned observation date.
- Category evidence metadata used to explain cohort admission and replacement priority.
- Target resets retire rows; they never delete marketplace observations.

### 5.2 Data rules

- Observations are append-only.
- All monetary values use integer minor units or fixed-precision decimals, never floating point.
- Timestamps are stored in UTC and displayed in Africa/Nairobi time.
- Source-specific values are retained alongside normalized values.
- Every derived score stores its algorithm version and source observation window.
- A missing signal reduces confidence; it is not silently imputed as zero.
- Public market observations and tenant-private seller data live in separate schemas or clearly separated tables.

### 5.3 Initial indexes and partitions

- Partition observations monthly by `observed_at`.
- Index `(listing_id, observed_at desc)` for product history.
- Index `(source, observation_date)` for coverage checks.
- Index category/rank queries separately from listing history.
- Defer TimescaleDB and ClickHouse until production measurements demonstrate a need.

## 6. Phase-by-phase delivery

### Phase A — reliable Jumia collection, days 1–14

Objectives:

- Move the first crawler from a local vertical slice into an unattended production job.
- Establish operational trust before adding more sources.

Work:

- [x] Add GitHub Actions schedules at 03:17, 11:17 and 19:17 Africa/Nairobi, offset from
  minute zero to reduce GitHub scheduler congestion.
- [x] Connect the scheduled runner to Supabase PostgreSQL and Cloudflare R2 using existing portable
  database and S3-compatible contracts.
- [x] Add autonomous bounded sitemap discovery and persist its shard cursor and target cohort.
- [x] Claim disjoint 80-target batches so each active product is observed at most once per day.
- [x] Preserve a bounded 144-core, 48-exploration and 48-category product allocation. Core targets
  temporarily use unfilled category slots so daily capacity is not wasted.
- [x] Add dry-run/apply reset commands for the exploration lane or complete active cohort.
- [x] Create a compressed daily database backup in R2 with a documented 30-day lifecycle rule.
- [x] Add the required GitHub secrets and complete one successful manual workflow dispatch.
- [ ] Optionally verify workflow-failure email latency; it is operational telemetry rather than a
  blocker while daily observations continue.
- [x] Start at roughly 10–20 requests per minute per domain; the hosted workflow currently uses 10.
- [x] Add exponential backoff, retry budgets and a domain-level circuit breaker.
- [x] Implement bounded sitemap discovery for the currently reviewed public sitemap route.
- [x] Add category-aware cohort balancing from a seven-day DATA-001 lookback, claim its products
  first, retain explainable admission evidence and replace invalid/stale candidates without
  deleting history.
- [x] Reconcile discovered listings with known listings and record first/last seen dates.
- [x] Add compressed raw-response retention: all product responses are retained, with extended
  retention metadata for parse failures.
- [ ] Add a free external heartbeat only if GitHub's workflow notifications prove too slow or noisy.
- [x] Write a parser-breakage and failed-run recovery runbook.
- [ ] Monitor Jumia's robots file and stop affected routes when its policy changes.

Exit gate:

- Seven consecutive UTC observation dates each retain at least one valid marketplace observation.
- The final observation on each date is no more than 26 hours from that date's end.
- Stored product IDs and positive prices are at least 99 percent complete.
- Scheduled-run health, cohort coverage, parser failures and alert latency remain visible as
  warnings but do not block progress while collection continuity is intact.

### Phase B — coverage and data quality, weeks 2–4

Objectives:

- Cover the initial five Jumia category families without sacrificing reliability.
- Accumulate usable price, review and rank history.

Work:

- [ ] Add electronics and phone accessories.
- [ ] Add beauty.
- [ ] Add home and kitchen.
- [ ] Add fashion with its category/variant-specific parser tests.
- [x] Add category-rank collection only on permitted pages. DATA-001 accepts only reviewed clean
  first-page category URLs, validates main-grid identity/position metadata, stores immutable daily
  snapshots and runs once daily behind a separate safety gate.
- [x] Create daily coverage, null-rate and duplicate-rate reports; distribution-change baselines
  follow after enough daily history exists.
- [ ] Detect price/review decreases and distinguish corrections, merged listings and parser errors.
- [ ] Add listing lifecycle states: active, unavailable, disappeared and rediscovered.
- [ ] Build a small internal data explorer or SQL notebook; do not build the customer dashboard yet.
- [ ] Estimate daily row volume and storage from real measurements.

In parallel, perform a robots/terms assessment for Kilimall and Jiji. Build their adapters only after the result is documented. A source that cannot be collected compliantly becomes a partnership/import source, not a stealth-scraping task.

Exit gate:

- Five target category families have at least 14 days of reliable history.
- Parser fixture coverage exists for every enabled page type.
- Category-level product-count changes are explainable.
- Storage and compute costs per 100,000 observations are measured.

### Phase C — seller validation and fee engine, weeks 2–6, parallel

Objectives:

- Validate the real seller workflow while data accumulates.
- Remove external API and fee assumptions early.

Founder/product work:

- [ ] Complete Kenyan seller onboarding and KYC.
- [x] Obtain developer/OAuth access and validate a read-only shop request.
- [x] Confirm read access for categories, product/QC/price, stock and orders with bounded,
  non-persisting API probes.
- [ ] Confirm catalog-creation and price/stock-update permissions through written Jumia approval or
  an approved sandbox before exercising any write endpoint.
- [ ] Ask Jumia for written confirmation covering third-party SaaS connections and any required crawler routes.
- [ ] Manually list 5–10 locally sourced products and log required attributes, QC rejections and approval times.
- [ ] Record landed cost, listing price, fees, returns, payout and review growth for each product.
- [ ] Interview 8–12 target sellers and validate the shortlist, price calculator and willingness to pay.

Engineering work:

- [x] Model immutable fee rules with country, category, charge type, price tier and effective-date
  versioning.
- [x] Build a validation-first, admin-only atomic import path for published fee tables with source
  provenance and idempotent document hashing.
- [x] Implement `price -> margin` and `target margin -> required price` calculations with exact
  minor-unit rounding and traceable applied rules; final payout reconciliation remains in Phase F.
- [x] Add the pre-sourcing calculation: market price -> maximum allowable landed buying cost.
- [x] Include return/cancellation allowance as an explicit scenario, not a hidden constant.
- [x] Create 20 golden fee examples and property-based tests around boundary values and inverse
  calculations.
- [x] Implement the `API-001` Self Authorization token exchange and read-only `/shops` diagnostic,
  and validate the founder's Kenyan shop, category, product/QC/price, stock and order reads.

Exit gate:

- A real Kenyan seller connection succeeds, or the API limitation and export fallback are documented.
- Fee calculations reproduce at least 20 manually checked examples.
- Every rate used by the engine has a source and effective date.
- The product flow requests or derives landed cost before claiming an achievable margin.

### Phase D — early opportunity engine, weeks 5–8

Objectives:

- Convert observations into explainable early signals.
- Avoid false precision while history is still shallow.

Work:

- [x] Build versioned 1-, 7-, 14- and 30-day features for price, reviews, availability and
  permitted category-position data. Exact endpoint and coverage rules prevent partial history from
  being presented as a complete window.
- [x] Detect explicit in-stock/out-of-stock transitions, distinguish restocks from stockouts and
  keep them as inventory signals rather than inferred negative sales.
- [x] Create demand, margin-headroom, competition, freshness and confidence components.
- [x] Normalize components by comparable category rather than across the whole marketplace.
- [x] Create a versioned weighted score; do not directly multiply raw values or divide by seller count.
- [x] Produce a human-readable explanation for every score.
- [x] Backtest each score version against earlier public movement windows without presenting the
  outcomes as sales.
- [ ] Add calibration inputs from owned listings and clearly mark uncalibrated categories.
- [ ] Return ranges and confidence grades rather than exact monthly unit estimates.

Data maturity rules:

- Under 14 days: show price/rank snapshot and “insufficient history.”
- 14–30 days: show early movement with low confidence.
- 30–90 days: show directional demand ranges with category-specific confidence.
- Beyond 90 days plus calibration sales: begin publishing better monthly unit ranges.

Exit gate:

- Every recommendation can be traced to source observations and a score version.
- Missing stock or seller data does not break or inflate the score.
- Manual review of the top 50 recommendations finds no systematic parser artifact.
- Owned-product winners and losers are used as a documented validation set.

### Phase E — Research MVP, weeks 7–12

Objectives:

- Put the research and pricing workflow in sellers' hands.
- Preserve an export fallback so Jumia API approval cannot block the release.

Work:

- [x] Implement Supabase Auth, row-level-security policies and tenant-aware PostgreSQL records.
  The passwordless PKCE browser flow uses only the publishable key; JWT-derived identity, a safe
  bootstrap RPC and RLS protect tenant-owned rows.
- [x] Build mobile-first category onboarding with all five reviewed markets as an editable,
  low-friction default and an honest collection state while scores mature.
- [x] Build opportunity shortlist and product-history views through tenant-scoped authenticated
  RPCs that return only the latest publishable score version for selected markets.
- [x] Show market price range, component scores, data freshness and confidence, with an explicit
  preparing state while no recommendation has crossed the publication boundary.
- [x] Build target-margin and maximum-buy-cost scenarios from the exact immutable recommendation,
  retaining its verified fee/risk deductions and refusing to estimate when they are unavailable.
- [x] Let users enter actual landed cost and compare the 14-day low, observed price and 14-day high.
  Profit, margin and target pass/fail are recalculated from the recommendation's immutable fee/risk
  evidence; a price that crosses an unverified fee tier is explicitly withheld.
- [x] Store saved opportunities, working landed cost, sourcing notes and a visible sourcing status
  trail under tenant RLS, while retaining the exact immutable recommendation ID.
- [x] Carry the selected recommendation ID through a tenant-scoped listing-project identity spine.
  A composite foreign key binds each project to the exact saved recommendation and score, and all
  forthcoming image and listing records must use that project instead of rediscovering a product.
- [x] Add image upload using signed R2 object-storage URLs. Original image records inherit the
  immutable tenant/project/recommendation identity, while a Cloudflare Pages Function issues a
  ten-minute content-type-bound PUT URL and verifies the private R2 object before completion.
- [x] Apply browser/local background processing, a pure-white canvas and a 1500×1500 output without
  a paid per-image API in the launch tier. A deterministic edge-connected backdrop cleanup runs on
  the seller's device, retains a review preview, and stores the approved derivative with its source
  image and processing recipe.
- [x] Validate dimensions, blur, mask coverage, cropping and likely watermark/text issues. A
  versioned local quality report now evaluates the finished canvas, explains every result, blocks
  unsuitable derivatives, and retains its metrics with the approved processing recipe.
- [x] Generate a first listing draft from deterministic category templates with strict JSON Schema
  output; keep metered AI behind a disabled feature flag. Five reviewed templates accept only
  seller-confirmed facts, while browser and PostgreSQL validators reject unknown or malformed
  fields and retain the immutable recommendation identity.
- [ ] Run deterministic category, attribute, length and prohibited-content validators.
- [ ] Require user approval and retain the generated/edited diff.
- [ ] Export a Jumia-ready listing package when direct publishing is unavailable.

MVP non-goals:

- Exact sales counts.
- Automatic purchasing or supplier marketplace integration.
- Fully autonomous listing publication.
- Dynamic repricing.
- Native mobile apps.
- Multi-country support.
- Image-based product discovery or visual matching.

Exit gate:

- A seller can go from category selection to an approved exportable listing without staff editing database records.
- The price result cannot be shown as profitable without a landed-cost input or explicit maximum-buy-cost framing.
- At least 90 percent of an internal listing test set passes deterministic schema validation.
- All generated output remains reviewable and editable before export/submission.
- Ten representative image uploads are processed successfully and retain their originals.

### Phase F — Automation MVP and internal store, weeks 10–16

Objectives:

- Operate the team's own Jumia store through the platform.
- Make marketplace writes safe and auditable.

Work:

- [ ] Implement OAuth callback, token refresh and connection-health checks.
- [ ] Upgrade to managed secret storage and encrypted marketplace-token storage before enabling OAuth;
  exclude tokens from logs and error payloads.
- [ ] Implement shop, category and attribute-schema synchronization.
- [ ] Add idempotent listing submission using an outbox and operation audit log.
- [ ] Track asynchronous feed/QC status and rejection reasons.
- [ ] Add price and stock sync with user-visible pending/failed states.
- [ ] Poll orders using overlapping `updatedAfter` windows and deduplicate by external IDs unless verified webhooks exist.
- [ ] Add low-stock notifications.
- [ ] Import payout/transaction information and reconcile it to order items.
- [ ] Run the internal store through the tool for four consecutive weeks.

Fallback:

If external publishing permission or OAuth client access is delayed, keep direct publishing behind a feature flag and ship the validated listing export. Do not collect seller passwords or automate the Vendor Center UI as a substitute.

Exit gate:

- No duplicate product is created when a submission job is retried.
- Token refresh failure is visible and recoverable.
- Listing/QC state in the dashboard reconciles with the seller account.
- Order polling survives overlapping windows without duplicates or gaps.
- Realised-margin calculations reconcile with sampled payouts.
- Four weeks of internal operation produce no unresolved severity-one workflow issue.

### Phase G — closed paid beta, weeks 14–20

Objectives:

- Validate repeated value and support load with a small Nairobi cohort.

Work:

- [ ] Invite 10–20 sellers from interviews.
- [ ] Add self-serve connection diagnostics and onboarding documentation.
- [ ] Add M-Pesa checkout using Daraja sandbox, then production credentials.
- [ ] Treat M-Pesa callbacks as retryable messages and reconcile unknown states using transaction queries.
- [ ] Add subscription entitlements and an append-only billing ledger.
- [ ] Add product analytics: activation, opportunity saves, cost entries, generated listings, exports, submissions and QC approval.
- [ ] Add in-product feedback tied to recommendation and score versions.
- [ ] Review support requests weekly and publish a prioritised reliability backlog.

Beta success indicators:

- At least 60 percent of activated sellers save or cost a recommended product.
- At least 30 percent create an export or listing within 30 days.
- More than 80 percent of direct submissions that pass local validation pass Jumia QC, excluding policy decisions outside the application's control.
- At least five beta sellers use the product in three separate weeks.
- Users understand that sales numbers are ranges; support does not reveal systematic false-precision confusion.

## 7. Incremental roadmap after MVP

### Scale-up gate — activate only after measured pressure or revenue

The free deployment is intentionally temporary but not time-limited. Move one layer at a time when
its threshold is crossed:

| Layer | Near-free warning threshold | Scale action |
|---|---:|---|
| GitHub Actions crawler | 1,500 minutes/month, regular 40-minute runs, or parallel jobs required | Activate the existing ECS/Fargate job, EventBridge schedule and SQS queue |
| Schedule reliability | Fewer than 98 percent healthy scheduled runs over 30 days | Add managed scheduling, dead-letter handling and external heartbeat alerts |
| Supabase database | 350 MB used or forecast to reach 500 MB within 60 days | Move to Supabase Pro or managed PostgreSQL and enable PITR |
| Credentials/recovery | Before storing the first external seller OAuth token | Add managed secrets, production backups and a tested restore procedure |
| Cloudflare R2 | 8 GB used | Pay only for R2 overage and add evidence-retention tiers |
| Crawl coverage | More than 1,000 permitted product URLs/day | Shard work through a queue while preserving domain-level rate limits |
| Application traffic | 75,000 Worker requests/day or Worker CPU limits affect requests | Upgrade Workers and deploy FastAPI containers where long-running work is needed |
| Paid convenience features | At least three months where recurring revenue covers total infrastructure by 3× | Evaluate metered AI or image services with per-tenant caps and measured retention impact |

Migration procedure:

1. Take and restore-test a fresh database backup.
2. Deploy the paid component with the same Alembic schema and object-storage contract.
3. Shadow one observation window without allowing duplicate writers for the same planned window.
4. Verify health, coverage and cost dashboards.
5. Disable the replaced free job; retain GitHub Actions for tests and controlled manual recovery.

### Months 5–6 — reliability and recommendation quality

- Increase history-dependent feature windows.
- Add confidence intervals calibrated by category.
- Add anomaly detection for parser changes and manipulated prices.
- Incorporate returns, cancellations and stockouts into expected profit.
- Add recommendation watchlists and price/demand alerts.
- Add role-based access for seller staff.
- Add score-version A/B evaluation without silently changing existing saved analyses.

### Months 6–8 — cross-market signals

- Enable Kilimall and/or Jiji adapters only where documented collection is permitted.
- Build canonical-product matching using identifiers first and normalized brand/model text second.
- Store match confidence and provide a human review queue.
- Add “present elsewhere, absent on Jumia” signals only above a strict match threshold.
- Add Google Trends through a provider interface; use the official API if access has been granted.
- Measure whether each added source improves recommendation outcomes before increasing crawl cost.

### Months 8–12 — scale and regionalisation

- Evaluate Jumia Uganda and Tanzania with separate source policies, currencies and fee tables.
- Add country-aware tax, fee and image/listing policies.
- Add read replicas, materialized aggregates or TimescaleDB only if measured PostgreSQL performance requires them.
- Evaluate ClickHouse only when analytical workloads materially interfere with transactional traffic.
- Add a category-intelligence product using aggregation thresholds and privacy review.
- Pursue formal data/integration partnerships using the accumulated product and seller traction.

### Later — advanced automation

- Demand-aware replenishment suggestions.
- Guardrailed dynamic repricing with floors based on landed cost and fees.
- Supplier quote/import integrations.
- Multi-market listing syndication.
- Category-specific Bayesian demand models.
- Brand/distributor market-intelligence reports.

## 8. Testing strategy

### Crawler tests

- Versioned HTML/JSON fixtures for every enabled page type.
- Parser contract tests for required and optional fields.
- Mutation fixtures: missing price, malformed JSON, captcha/block page and discontinued listing.
- Robots-policy tests ensuring disallowed paths cannot enter a queue.
- Retry and idempotency tests.
- Canary crawl against a tiny stable URL set before each full deployment.

### Data tests

- Uniqueness and referential-integrity checks.
- Field null-rate and distribution checks per source/page type.
- Impossible-value checks for price, rating, review count and rank.
- Append-only enforcement tests.
- Score reproducibility from fixed observations and model version.

### Product and integration tests

- Fee-engine golden examples and boundary/property tests.
- OpenAPI contract tests between FastAPI and the generated TypeScript client.
- Jumia sandbox/staging contract tests where available.
- Recorded, redacted marketplace API fixtures for deterministic CI.
- Generated-listing schema validation and a fixed listing-quality evaluation set.
- Image pipeline golden files and perceptual comparisons.
- M-Pesa callback idempotency and reconciliation tests.

## 9. Operations and alerting

Every production crawl must expose:

- Schedule delay and run duration.
- Requests by status code and page type.
- Block/captcha rate.
- Parse success and insert rate.
- Unique listing count and change from baseline.
- Field completeness by page type.
- Queue age and retry/dead-letter counts when queue-backed scale workers are enabled.
- Freshness of the newest observation by category.

Alert severities:

- Severity 1: no production observations, accidental write/destructive behavior, credential exposure, or widespread tenant-data access issue.
- Severity 2: missed run, major coverage drop, widespread parser failure, API token refresh failure or order-sync gap.
- Severity 3: isolated parser failure, slow queue, small field regression or one tenant integration failure.

Required runbooks:

- Marketplace structure changed.
- Robots policy changed.
- Requests are blocked or challenged.
- Crawl run partially completed.
- Duplicate/replayed work detected.
- Jumia OAuth refresh failed.
- Listing submission outcome is unknown.
- Order polling gap detected.
- M-Pesa callback was missed or is ambiguous.

## 10. Security and tenancy

- Assign `tenant_id` to every customer-owned row from the first schema migration.
- Enforce tenant access in the API and with PostgreSQL row-level security where practical.
- Do not store seller OAuth tokens on the free tier. Before enabling seller connections, move token
  handling to managed secret storage with tenant-specific encryption context.
- Use short-lived signed URLs for private images.
- Keep original product images private; image processing must not expose them to a product-search
  service.
- Redact tokens, customer addresses and phone numbers from logs and error reporting.
- Maintain an audit log for listing, price, stock and order-state mutations.
- Enable encrypted backups and point-in-time recovery before external beta.
- Define retention and deletion policies for seller data before onboarding external customers.

## 11. Decision and dependency register

| Decision/dependency | Deadline | Default if unresolved |
|---|---:|---|
| Public crawler contact identity | Before first production crawl | Do not schedule production |
| Exact permitted Jumia routes | Day 1 and continuously | Deny by default |
| Initial Jumia category | Day 1 | Electronics/phone accessories on a permitted surface |
| Jumia Kenya OAuth/client access | Week 3 | Listing export remains the MVP path |
| Third-party SaaS approval | Before external connection | Internal account only |
| Current fee schedule | Week 3 | Mark calculations unavailable; do not use stale silent defaults |
| Kilimall/Jiji collection permission | Week 4 | Do not enable those adapters |
| Google Trends official API access | Week 6 | Provider disabled or approved paid fallback |
| Background-removal approach | Week 7 | Browser/local processing; no paid vendor before revenue |
| M-Pesa production credentials | Before paid beta | Free/invoiced closed beta |

## 12. First backlog, in order

1. `SCR-001` — Repository, local PostgreSQL and crawler service scaffold.
2. `SCR-002` — Robots-aware request policy and crawler identity configuration.
3. `SCR-003` — Initial database migration for runs, listings, observations and artifacts.
4. `SCR-004` — One Jumia page fixture and HTTP parser.
5. `SCR-005` — Append-only persistence and idempotent retry behavior.
6. `SCR-006` — Raw artifact storage and content hashing. **Implemented with local and R2-compatible adapters.**
7. `SCR-007` — One permitted category/sitemap discovery adapter. **Implemented with bounded,
   structurally validated output and durable autonomous target selection.**
8. `SCR-008` — Crawl metrics, completeness report and alerts. **Implemented with versioned health reports and durable alert spooling.**
9. `SCR-009` — Near-free GitHub Actions/Supabase/R2 deployment. **Implemented and validated with a
   successful manual cloud crawl, category-position run and R2 backup.**
10. `SCR-010` — Seven-day reliability run and operational review. **Implemented and accepted using
    the product-owner continuity policy: seven non-empty observation dates, fresh data and valid
    listing IDs/prices. Run health, coverage and alert delivery remain non-blocking warnings.**
11. `DATA-001` — Rank observation model and permitted category-rank parser. **Implemented as
    immutable visible-category-position snapshots with strict route/grid validation and a
    health-gated once-daily hosted run.**
12. `DATA-002` — Initial rolling price/review/rank features. **Implemented with immutable,
    traceable per-listing and per-category windows, conservative maturity labels and a two-day
    idempotent hosted backfill.**
13. `DATA-003` — Category-to-product monitoring bridge. **Implemented with a bounded 20 percent
    category lane, seven-day evidence ranking, invalid-target replacement, category-first claims
    and durable cohort/overlap metrics.**
14. `FEE-001` — Versioned fee rule schema and import validator. **Implemented with immutable,
    effective-dated rules and a validation-first operator CLI.**
15. `FEE-002` — Maximum-buy-cost and margin engine with golden tests. **Implemented with explicit
    risk assumptions, price-tier/source-version resolution and property-based boundary tests.**
16. `API-001` — Real Jumia Kenya authentication spike. **Implemented and validated against the
    founder's active Kenyan shop using the documented OAuth Self Authorization flow.**
17. `SCORE-001` — Versioned category-normalized demand, margin-headroom, competition, freshness and
    confidence components with explanations. **Implemented with immutable score records,
    confidence-aware missing signals, a 14-day publication boundary, operator CLI and historical
    public-signal backtesting.**
18. `MVP-001` — Mobile-first research dashboard after `SCORE-001` provides its required signals.
    **In progress: authentication, RLS, research, pricing scenarios, sourcing, listing identity,
    private original upload, local white-canvas processing, deterministic image-quality review and
    strict category-template initial drafts are implemented. Marketplace content validation,
    approval history and manual export remain.**
19. `SCALE-001` — Activate ECS/SQS/EventBridge only after a section 7 threshold is crossed.

The first ten tickets are the critical path. UI work should not displace them, although seller-account validation and interviews should run in parallel.

## 13. Definition of success at six months

- No unexplained gaps in the retained daily history.
- Crawl policy, parser versions and raw evidence make the dataset auditable.
- Recommendations display confidence and improve measurably with history.
- At least one complete category has 90+ days of observations.
- Owned and consenting seller data calibrate demand ranges without leaking tenant-level data.
- Sellers can move from an opportunity to a validated listing and understand their maximum buy cost and expected realised margin.
- Direct marketplace automation is safe, idempotent and recoverable where Jumia has approved access.
- The system remains operationally simple: PostgreSQL, queues and containers, without premature Kubernetes, Kafka or a second analytical database.
