# Visible Jumia category positions

DATA-001 records the daily order of products in the main grid of a small, reviewed set of Jumia
Kenya category pages. The signal is named `visible_category_position`: it is not a Jumia sales
rank, an organic-search rank or proof of units sold.

## Collection boundary

The route review was repeated on 2026-08-28 against
[`https://www.jumia.co.ke/robots.txt`](https://www.jumia.co.ke/robots.txt). The current public policy
allows ordinary category pages and asks identified crawlers to stay below 200 requests per minute.
It disallows search/query, sort/facet, seller, catalog and top-seller surfaces, among others.

This implementation is narrower than the currently permitted boundary:

- HTTPS requests only to the exact `www.jumia.co.ke` host;
- clean category URLs with no query, fragment, credentials or port;
- page 1 only, without pagination, sort or filters;
- at most five reviewed categories and one scheduled collection per day;
- the single `section.card.-fh` main product grid only; and
- the identified crawler user agent, Scrapy robots middleware, one concurrent request and the
  repository's conservative rate limit.

The URL validator accepts only the five paths reviewed in code and rejects search, `top-sellers`,
seller, catalog, product-detail and ambiguous routes before Scrapy starts. Changing the text seed
alone cannot expand the request surface. Scrapy independently checks the live robots policy before each
request. `CRAWLER_CATEGORY_RANK_ENABLED` is a separate fail-closed gate, so enabling ordinary
product collection does not silently enable this collector.

The reviewed seed is [`config/jumia_category_rank_urls.txt`](../config/jumia_category_rank_urls.txt).
Re-review the live robots policy and page structure before changing it or enabling the collector in
another environment.

## Data contract

`category_rank_snapshots` contains one immutable category/page observation per UTC day and run
type. `category_rank_observations` contains its contiguous visible positions. A retry in the same
daily window returns the existing snapshot. Database triggers and SQLAlchemy events reject updates
and deletes.

Every card must have matching GA4/GTM listing identifiers and matching tracking/DOM positions.
The parser stops the run if those signals disagree, the grid is absent or ambiguous, positions are
not contiguous, or a card does not link to a valid Jumia Kenya product page. Known marketplace
listings are linked by source listing ID. Unseen cards remain rank observations until the explicit
category-cohort reconciler selects them; selection creates a monitoring target, and only a later
successful product-detail crawl creates a fully observed marketplace listing.

Only the response SHA-256 is retained for these category snapshots. Raw product-detail responses
remain in R2 under the existing evidence policy. A category parser failure fails the health gate;
capture and sanitize the affected page as an offline fixture before changing the parser.

## Commands and schedule

Validate the committed seed without a network request:

```bash
market-crawler validate-category-url-file config/jumia_category_rank_urls.txt
```

Run it manually only after the separate gate and the ordinary live-fetch gate are enabled:

```bash
CRAWLER_LIVE_FETCH_ENABLED=true \
CRAWLER_CATEGORY_RANK_ENABLED=true \
market-crawler run-category-ranks --seed-file config/jumia_category_rank_urls.txt
```

The near-free workflow runs category collection at the 03:17 Africa/Nairobi schedule and on manual
workflow dispatches. The 11:17 and 19:17 jobs continue collecting disjoint product-detail batches
but do not repeat category pages. This provides a comparable daily snapshot without consuming
requests on duplicate intraday positions that the initial scoring model does not yet use.

After the daily category run, `market-crawler sync-category-cohort` ranks candidates over a
seven-day lookback and reconciles up to 20 percent of the bounded monitoring cohort. Repeated daily
presence is favored first, followed by stronger latest position and upward movement calculated
within the same category surface. The next autonomous crawl claims these products first. This
creates comparable product-detail history for visible category products; it does not convert
visible position into a sales estimate.

If a category-position run is unhealthy, do not repeatedly retry it. Check the robots response and
page structure first. Historical gaps are recorded as gaps and are never backdated.
