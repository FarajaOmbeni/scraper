# Versioned rolling marketplace features

DATA-002 converts append-only product and category-position observations into traceable derived
signals. Version 1 is `rolling-features-v1`. SCORE-001 consumes these features through the separate
`opportunity-score-v1` contract documented in [`OPPORTUNITY_SCORES.md`](OPPORTUNITY_SCORES.md); no
component is presented as exact monthly sales.

## What works with two days

Two observations on consecutive dates unlock the 1-day comparison:

- price change in minor units and basis points;
- review-count change and non-negative review growth;
- known availability counts, stockouts and restocks; and
- visible category-position movement, separately for each category surface.

The listing snapshot remains `insufficient_history` until it has 14 calendar days of history.
Every 7-, 14- and 30-day row is still created, but its status remains `insufficient_history` until
the exact start and end dates for that lookback exist. Consumers must check `status` before using a
movement value.

A review-count decrease is stored as an anomaly: `review_decrease_detected=true`, the signed
`review_delta` remains visible, and `review_growth_delta` is zero. It is never treated as negative
sales or allowed to inflate future demand calculations.

Availability transitions distinguish `stockout_count` from `restock_count`. A restock is retained
as inventory movement and is not interpreted as negative sales.

## Data contract

`listing_feature_snapshots` stores one listing/date/algorithm-version record. It carries current
values, calendar history, actual observed-day count and one of these maturity labels:

| Calendar history | Maturity label | Product behavior |
|---|---|---|
| Under 14 days | `insufficient_history` | Snapshot and day-over-day evidence only |
| 14–29 days | `early_low_confidence` | Early movement, explicitly low confidence |
| 30–89 days | `directional` | Directional features; no calibrated unit claim |
| 90+ days | `mature_uncalibrated` | Mature history, still awaiting seller-sales calibration |

`listing_window_features` stores 1-, 7-, 14- and 30-day price, review and availability features.
Coverage is stored in integer basis points. The source observation UUIDs are retained for
traceability.

`category_rank_window_features` stores the same lookbacks for visible category positions. Each row
is scoped to one `category_key`; positions from different category pages are never mixed. A
positive `position_change` means the product moved closer to position 1. Source rank-observation
UUIDs are retained. Rank cards reconcile to product history by marketplace ID, with an unambiguous
canonical-URL fallback when the category-card identifier differs from the product-page identifier.

All three tables are append-only in both SQLAlchemy and PostgreSQL. Re-running the same
listing/date/version is idempotent. Algorithm changes must use a new version so historical outputs
remain reproducible.

## Window rules

A lookback of `N` days compares the feature date with exactly `N` days earlier and expects `N + 1`
calendar observations. The row status is:

- `available` when both exact endpoints exist;
- `insufficient_history` when the current endpoint exists but the baseline does not; or
- `missing_current` for a category surface that has historical evidence but is absent today.

Partial evidence remains stored with its coverage, but must not be presented as a complete rolling
window. Unknown stock statuses remain unknown rather than being guessed as in or out of stock.

## Operation

Generate today's features:

```bash
market-crawler generate-features
```

Safely backfill the last two observed dates:

```bash
market-crawler generate-features --backfill-days 2
```

The hosted crawler runs the two-day idempotent backfill after collection. This immediately creates
day-over-day features for products with two dates and automatically unlocks longer windows as real
history accumulates. Historical gaps are not filled or invented.
