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
