# Visible Jumia category positions

DATA-001 records the daily order of products in the main grid of a small, reviewed set of Jumia
Kenya category pages. The signal is named `visible_category_position`: it is not a Jumia sales
rank, an organic-search rank or proof of units sold.

## Collection boundary

The route review was repeated on 2026-11-10 against
[`https://www.jumia.co.ke/robots.txt`](https://www.jumia.co.ke/robots.txt). The public policy allows
ordinary category pages for identified crawlers below 200 requests per minute. It disallows
search/query, sort (`sort=`), facet, seller, catalog, `top-sellers` and `new-products` surfaces,
among others. Plain `?page=N` pagination of category pages is not disallowed.

Jumia lists category pages in its default **Popularity** order (verified on the live page on
2026-11-10). The collector never requests a sort. The position it records is therefore Jumia's own
default order. It remains a visible position, not a sales count.

The boundary:

- HTTPS requests only to the exact `www.jumia.co.ke` host;
- one-segment category paths listed in `REVIEWED_CATEGORY_MARKETS` (`rankings.py`): 77 reviewed
  surfaces, made up of the five market families plus 72 subcategories across home & kitchen,
  phones & accessories, electronics, and fashion & beauty;
- no query except `page=2` or `page=3`, which the crawler derives itself after a full 40-card page
  (`CRAWLER_RANK_MAX_PAGES`, default 1, hosted 3); seeds must be clean page-1 URLs;
- the single `section.card.-fh` main product grid only; and
- the identified crawler user agent, Scrapy robots middleware, one concurrent request and an
  explicit fixed rate (30 requests per minute for this hosted step, AutoThrottle off). Requests run
  breadth-first: every category's page 1 before any page 2, so a cut-short run loses depth, not
  whole categories.

The reviewed map is the request boundary. Changing the text seed alone cannot expand the request
surface, and Scrapy independently checks the live robots policy before each request.
`CRAWLER_CATEGORY_RANK_ENABLED` is a separate fail-closed gate.

Every surface maps to one of the five research markets. Scoring normalizes within that market, so a
product first seen on a subcategory page stays visible to sellers who chose the market.

## Listing-card signals

Parser `jumia-category-visible-v2` also records each card's displayed signals:

- title and brand;
- price and old price, plus the discount badge;
- average rating and review count;
- Official Store, "Low Stock" and multi-seller "offers from" markers; and
- campaign tags.

Every card signal is optional. A missing value is stored as `NULL`, never as zero. Identity and
position checks remain fail-closed. `absolute_position` is `(page - 1) × 40 + position on page`.
Rolling features and the category monitoring lane use it, falling back to the page position for
earlier page-1 rows.

## Data contract

`category_rank_snapshots` contains one immutable category/page observation per UTC day, run type
and page; page 1 keeps its original daily key. `category_rank_observations` contains its contiguous visible positions. A retry in the same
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
