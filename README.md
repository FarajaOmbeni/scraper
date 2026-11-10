# Jumia Seller Automation Platform

The repository contains a working research-to-listing foundation for online marketplace sellers,
starting with Jumia Kenya as the first data source: an autonomous, robots-aware collector;
append-only marketplace evidence; rolling features and explainable scores; fee-aware buying
scenarios; and the tenant-isolated SokoScope web application. The seller workflow
currently reaches sourcing, immutable listing-project handoff, private image upload, local white-
canvas processing, deterministic image-quality review and strict category-template listing drafts.
Marketplace content validation, approval history and export are the next product slice.

The full delivery roadmap is in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Prerequisites

- Python 3.12–3.14
- Node.js 22
- Docker with Compose

## Local setup

```bash
make install
cp .env.example .env
make db-up
make migrate
make verify
```

`make install` also installs the pinned dependencies for the Next.js web application in `apps/web`.
To run the current MVP shell, configure its public Supabase values and start the development server:

```bash
cp apps/web/.env.example apps/web/.env.local
npm run dev --prefix apps/web
```

The working product name in this first shell is **SokoScope**. The app uses passwordless Supabase
Auth, creates an RLS-isolated seller workspace, lets the seller select the five reviewed research
categories, and presents publishable opportunities with their price history and score evidence.
Sellers can adjust a target margin and see the resulting maximum landed buying cost with a
traceable fee/risk allocation when verified fee data is attached to that recommendation.
`npm run build --prefix apps/web` creates a static `apps/web/out` deployment for Cloudflare Pages.
Private product-image originals use a tenant-scoped signed-upload boundary documented in
[`docs/IMAGE_UPLOADS.md`](docs/IMAGE_UPLOADS.md).
Approved 1500×1500 white-canvas derivatives are prepared locally as documented in
[`docs/IMAGE_PROCESSING.md`](docs/IMAGE_PROCESSING.md).
Unsuitable derivatives are blocked by deterministic dimension, sharpness, coverage and crop checks;
heuristic text/watermark warnings require explicit visual acknowledgement.
Once an approved derivative exists, the seller can create an immutable initial draft from a strict,
versioned category template without an AI service. See
[`docs/LISTING_DRAFTS.md`](docs/LISTING_DRAFTS.md).
Never put a Supabase service-role key in the web environment.

Parse the bundled offline fixture:

```bash
make parse-fixture
```

## Live-crawl safety gate

Live fetching is disabled by default. Before enabling it:

1. Put a real monitored email address or public contact URL in `CRAWLER_CONTACT`.
2. Review the sitemap and product-detail routes against the current marketplace robots policy.
3. Set `CRAWLER_LIVE_FETCH_ENABLED=true`.
4. Start with the configured conservative request rate.

Example after completing those steps:

```bash
.venv/bin/scrapy crawl jumia_products -a url_file=/absolute/path/to/reviewed_urls.txt
```

The crawler will refuse to start without the live-fetch flag and valid contact identity. Scrapy's
robots middleware remains enabled for every live request.

## Autonomous bounded discovery

Discovery reads only Jumia's published static sitemap index and gzip product shards. It does not
request search, seller or category pages. The hosted runner persists a bounded monitoring cohort in
PostgreSQL and then claims a different due batch on every execution.

```bash
.venv/bin/scrapy crawl jumia_sitemap_discovery \
  -a output_file=/absolute/path/to/.local/discovery/candidates.txt
.venv/bin/market-crawler validate-url-file .local/discovery/candidates.txt
```

The standalone command remains useful for auditing discovered URLs. The hosted
`run-autonomous` command performs the same validation, records previously seen targets, fills only
vacant monitoring slots and advances its sitemap-shard cursor. It never deletes observations.

The default 240-product cohort contains 144 long-lived core products, 48 rotating exploration
products and 48 products selected from recent category-position observations. All are observed
once per day across three disjoint 80-product runs. Every 30 days only the exploration lane
rotates. Until enough category evidence exists, the core lane temporarily borrows the unused
category capacity so collection is never left idle.

The category lane is reconciled from the last seven days of DATA-001 snapshots. It prioritizes
products seen on more days, then stronger current visible position and upward movement. It does
not interpret position as units sold. Existing core/exploration products are promoted when they
match; unseen category products are activated; displaced or invalid targets are retired without
deleting observations. Category targets are claimed before the other lanes on the next product
crawl, creating the product/category overlap needed by DATA-002.

After every healthy crawl, the runner reconciles each response to the original requested target.
A confirmed `404`/`410` or a product URL that redirects to a non-product page is retired
immediately. An ambiguous same-URL parse failure must recur across three healthy runs before
retirement, which prevents a marketplace-wide markup change from wiping out the cohort. Successful
responses reset the failure counter. Retired slots are filled from a later sitemap shard in the
same workflow; observations and raw evidence remain append-only.

Inspect or safely reset the cohort with:

```bash
.venv/bin/market-crawler show-monitoring
.venv/bin/market-crawler sync-category-cohort
.venv/bin/market-crawler reset-monitoring --scope exploration --dry-run
.venv/bin/market-crawler reset-monitoring --scope exploration --apply
```

Use `--scope all` only when intentionally starting a completely different cohort. A reset retires
targets; it never deletes historical observations or raw evidence.

`show-monitoring` includes the three lane counts, `category_target_count`,
`category_overlap_count` and `failing_active`, which should normally remain zero. The autonomous
run result also reports category reconciliation, invalid-retirement and replacement counts for
each batch.

## Crawl health and alerts

Every product crawl stores a versioned `crawl_health_reports` row. Health evaluation checks target
coverage, parser success, downloader/HTTP errors, pipeline errors and completeness changes against
the previous healthy run. A critical run is marked `FAILED`; a degraded run is marked `PARTIAL`.

Retryable responses and downloader failures have a bounded two-retry budget. Retries wait with a
5-second, then 10-second exponential backoff. If three consecutive targets on one domain still end
in a configured blocking, throttling or service failure after that budget, the domain circuit opens
and closes the spider with an unhealthy result. A successful terminal response resets the streak;
ordinary product `404`/`410` lifecycle outcomes do not count against the domain.

Unhealthy reports are also written atomically beneath `.local/alerts` and logged with the
`CRAWL_HEALTH_ALERT` marker. The near-free deployment exposes failures through GitHub Actions and
email notifications; the later managed tier can route the same signal to dedicated alerting.
Inspect recent reports locally with:

```bash
.venv/bin/market-crawler show-crawl-health --limit 10
```

Audit the last seven complete observation dates with:

```bash
.venv/bin/market-crawler audit-reliability
```

The command is read-only and passes when all seven dates contain stored observations, each date ends
with data no more than 26 hours old, and listing IDs and positive prices are at least 99 percent
complete. Scheduled-run health, cohort coverage, parser failures and optional alert-test latency are
reported as warnings instead of blocking continued product development.

## Daily data quality and category coverage

Each hosted crawl appends a versioned `data_quality_reports` row and a concise GitHub Actions job
summary. The report compares observations with targets planned so far that day, shows total cohort
progress, category distribution, field null rates, parser failures, duplicates, freshness, gaps and
tracked R2 artifact growth. It is informational during the initial reliability period and cannot
prevent the crawler from collecting data.

Generate or inspect reports from a configured environment with:

```bash
.venv/bin/market-crawler generate-data-quality --window-days 7
.venv/bin/market-crawler show-data-quality --limit 5
```

## Explainable opportunity scores

SCORE-001 converts rolling features into immutable, category-relative components for public demand
movement, margin headroom, price competition and freshness. Missing fee or rank evidence lowers
confidence instead of becoming a zero. Records under 14 calendar days retain their evidence but are
not publishable.

```bash
.venv/bin/market-crawler generate-scores --backfill-days 2
.venv/bin/market-crawler show-opportunities --limit 25
.venv/bin/market-crawler backtest-scores --cohort-date YYYY-MM-DD --horizon-days 7
```

See [`docs/OPPORTUNITY_SCORES.md`](docs/OPPORTUNITY_SCORES.md) for component semantics and safety
boundaries.

The customer dashboard reads those results through tenant-scoped RPCs rather than granting the
browser access to shared crawler tables. See
[`docs/RESEARCH_DASHBOARD.md`](docs/RESEARCH_DASHBOARD.md) for the returned evidence and security
contract.
The interactive pre-sourcing calculation is documented in
[`docs/BUYING_SCENARIOS.md`](docs/BUYING_SCENARIOS.md).
Saved recommendations now include a tenant-isolated sourcing tracker for the working landed cost,
notes, and progress from evaluation through purchase.
An immutable listing-project handoff then carries the exact saved recommendation into the upcoming
image and listing stages; see [`docs/LISTING_IDENTITY.md`](docs/LISTING_IDENTITY.md).

## MVP tenant foundation

Seller-owned category preferences, saved opportunities, landed-cost inputs and sourcing status use
Supabase Auth identities with PostgreSQL row-level security. An authenticated bootstrap RPC creates
the seller workspace without trusting a client-supplied user ID, and every saved item retains the
exact immutable recommendation that caused it. See
[`docs/MVP_TENANCY.md`](docs/MVP_TENANCY.md) for the security boundary and deployment check.

## Database behavior

- `marketplace_listings` stores stable marketplace identity and lifecycle metadata.
- `listing_observations` is append-only and partition-ready.
- Retrying the same planned daily observation returns the existing observation instead of adding a
  duplicate.
- A later observation window creates a new history row; it never overwrites the earlier one.

## Versioned fee schedules

Published marketplace fees are loaded through a validation-first operator CLI into immutable,
effective-dated import batches. Percentage rates use integer basis points and fixed charges use
integer minor units. The database rejects ambiguous overlapping rules, and every import retains its
source document hash and operator identity. The CSV contract and commands are documented in
[`docs/FEE_RULES.md`](docs/FEE_RULES.md). The same operator CLI calculates fee-aware margin,
required listing price and maximum landed buying cost while exposing return and cancellation
allowances explicitly.

## Visible category positions

DATA-001 collects the main-grid order from five reviewed, clean Jumia Kenya category page-1 URLs
once daily. It stores immutable snapshots separately from product observations, links cards to
known listings when possible and fails closed on ambiguous page metadata. This signal is a visible
category position, not a Jumia sales or organic rank. The route policy, schema semantics, safety
gates and commands are documented in [`docs/CATEGORY_RANKS.md`](docs/CATEGORY_RANKS.md).

## Rolling marketplace features

DATA-002 derives immutable 1-, 7-, 14- and 30-day price, review, availability and per-category
position windows. With two days of data, only the day-over-day window is available and the listing
remains `insufficient_history`; longer windows unlock automatically from real observations. Every
derived row retains its source IDs and algorithm version. See
[`docs/ROLLING_FEATURES.md`](docs/ROLLING_FEATURES.md) for exact maturity, coverage and anomaly
rules.

## Jumia Vendor API connection spike

The operator CLI can exchange an internal Self Authorization refresh token and make one read-only
shop request without printing seller credentials or shop identity details. Setup, token-rotation
behavior and the exact boundary of this check are documented in
[`docs/JUMIA_API.md`](docs/JUMIA_API.md). Seller tokens intentionally remain outside the near-free
crawler deployment.

The same secret-safe operator tool can audit the bounded read endpoints without printing or storing
marketplace records:

```bash
.venv/bin/market-crawler audit-jumia-capabilities
```

## Raw-response evidence

- Every fetched product response is gzip-compressed under `CRAWLER_ARTIFACT_ROOT` using a
  content-addressed key; URLs and product names are not used as path components.
- Product rating and review count prefer Product JSON-LD. When Jumia omits that aggregate, the
  parser accepts only an explicit product summary labelled `verified rating(s)` or
  `No ratings available`; the latter is recorded as an observed zero rather than missing data.
  Individual review-card stars are never used as the product aggregate.
- `raw_artifacts` records the URL/content hashes, HTTP metadata, parser version, sizes and retention
  reason. Request headers and crawler contact details are never stored in artifact metadata.
- Successful observations link directly to their raw artifact.
- Parse failures retain the raw response with extended retention and create an open record in
  `parser_failures`; the containing crawl run is marked `PARTIAL`.
- Local artifacts are written beneath `.local/artifacts`, which is excluded from version control.

## Near-free overnight deployment

The default hosted path is deliberately scale-to-zero:

- GitHub Actions runs three short, non-overlapping crawler batches per day.
- Supabase Free provides PostgreSQL without changing the SQLAlchemy or Alembic contracts.
- Cloudflare R2 stores compressed response evidence and rolling database backups through the
  existing S3-compatible adapter.

The workflow is committed at [`.github/workflows/daily-crawl.yml`](.github/workflows/daily-crawl.yml).
It applies migrations, autonomously discovers targets, enforces an 80-URL per-run budget, runs the
health-gated crawl, records reviewed category positions once daily, generates rolling features and
creates one compressed
database backup per day. Setup and secret names are documented in
[`docs/DEPLOY_FREE.md`](docs/DEPLOY_FREE.md).

This path is intended to cost zero while it remains inside provider free allowances. Free services
have hard limits and no production SLA, so the repository also keeps the container and AWS
infrastructure as an explicit later scale-up path.

## Container and later managed deployment

The crawler image is a non-root Linux container. Its `run-scheduled` command applies pending
migrations, downloads a bounded reviewed seed from local or S3-compatible storage, runs one crawl,
loads the resulting health report, and returns a non-zero process status unless that report is
healthy. This makes any job runner's failure state a trustworthy operational signal.

Build and inspect the image locally:

```bash
make image-check
```

For a local end-to-end scheduled invocation, keep the existing local PostgreSQL running and point
the command at the reviewed seed. This performs a live crawl, so the contact and live-fetch gate in
`.env` must already be valid:

```bash
.venv/bin/market-crawler run-scheduled --seed-uri .local/reviewed_urls.txt
```

When `CRAWLER_ARTIFACT_BUCKET` is set, the pipeline uses conditional S3-compatible writes and
preserves the same content-addressed storage-key contract as local development. The first hosted
deployment points this adapter to R2.

The AWS activation procedure remains in [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md) for the scale-up
thresholds documented in the plan. Failure recovery for both tiers is in
[docs/CRAWLER_RUNBOOK.md](docs/CRAWLER_RUNBOOK.md). Do not apply the AWS stack merely to start the
history collector.
