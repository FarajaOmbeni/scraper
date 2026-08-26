# Jumia Seller Automation Platform

The repository currently contains the first scraper vertical slice: configuration, a robots-aware
Scrapy spider, a structured-data-first Jumia parser, PostgreSQL models, append-only/idempotent
observation persistence, compressed raw-response evidence, parser-failure quarantine, migrations
and offline tests.

The full delivery roadmap is in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md).

## Prerequisites

- Python 3.12–3.14
- Docker with Compose

## Local setup

```bash
make install
cp .env.example .env
make db-up
make migrate
make verify
```

Parse the bundled offline fixture:

```bash
make parse-fixture
```

## Live-crawl safety gate

Live fetching is disabled by default. Before enabling it:

1. Put a real monitored email address or public contact URL in `CRAWLER_CONTACT`.
2. Review the exact seed URLs against the current marketplace robots policy.
3. Set `CRAWLER_LIVE_FETCH_ENABLED=true`.
4. Start with the configured conservative request rate.

Example after completing those steps:

```bash
.venv/bin/scrapy crawl jumia_products -a url_file=/absolute/path/to/reviewed_urls.txt
```

The crawler will refuse to start without the live-fetch flag and valid contact identity. Scrapy's
robots middleware remains enabled for every live request.

## Bounded sitemap discovery

Discovery reads only Jumia's published static sitemap index and gzip product shards. It does not
request product, search, seller or category pages. Defaults are deliberately limited to one shard
and 100 candidate URLs.

```bash
.venv/bin/scrapy crawl jumia_sitemap_discovery \
  -a output_file=/absolute/path/to/.local/discovery/candidates.txt
.venv/bin/market-crawler validate-url-file .local/discovery/candidates.txt
```

The output file is created atomically and never replaces an existing file. Review its URLs before
passing it to `jumia_products`; discovery never starts a product crawl automatically. Rotate through
shards with `-a shard_offset=N`, keeping `max_sitemaps` at or below 5 and `max_urls` at or below
1,000.

## Crawl health and alerts

Every product crawl stores a versioned `crawl_health_reports` row. Health evaluation checks target
coverage, parser success, downloader/HTTP errors, pipeline errors and completeness changes against
the previous healthy run. A critical run is marked `FAILED`; a degraded run is marked `PARTIAL`.

Unhealthy reports are also written atomically beneath `.local/alerts` and logged with the
`CRAWL_HEALTH_ALERT` marker. SCR-009 will route that marker to CloudWatch notifications. Inspect
recent reports locally with:

```bash
.venv/bin/market-crawler show-crawl-health --limit 10
```

## Database behavior

- `marketplace_listings` stores stable marketplace identity and lifecycle metadata.
- `listing_observations` is append-only and partition-ready.
- Retrying the same planned daily observation returns the existing observation instead of adding a
  duplicate.
- A later observation window creates a new history row; it never overwrites the earlier one.

## Raw-response evidence

- Every fetched product response is gzip-compressed under `CRAWLER_ARTIFACT_ROOT` using a
  content-addressed key; URLs and product names are not used as path components.
- `raw_artifacts` records the URL/content hashes, HTTP metadata, parser version, sizes and retention
  reason. Request headers and crawler contact details are never stored in artifact metadata.
- Successful observations link directly to their raw artifact.
- Parse failures retain the raw response with extended retention and create an open record in
  `parser_failures`; the containing crawl run is marked `PARTIAL`.
- Local artifacts are written beneath `.local/artifacts`, which is excluded from version control.

## Production container and scheduled runner

The production image is a non-root Linux container. Its `run-scheduled` command applies pending
migrations, downloads a bounded reviewed seed from S3, runs one crawl, loads the resulting health
report, and returns a non-zero process status unless that report is healthy. This makes ECS task
failure a trustworthy operational signal.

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

When `CRAWLER_ARTIFACT_BUCKET` is set, the pipeline uses conditional S3 writes and preserves the
same content-addressed storage-key contract as local development. ECS receives the RDS-managed
password at task startup and assembles the database URL without storing that password in Terraform.

The AWS activation procedure is in [docs/DEPLOY_AWS.md](docs/DEPLOY_AWS.md), with failure recovery
in [docs/CRAWLER_RUNBOOK.md](docs/CRAWLER_RUNBOOK.md). The schedule is disabled by default until a
manual cloud task has completed successfully.
