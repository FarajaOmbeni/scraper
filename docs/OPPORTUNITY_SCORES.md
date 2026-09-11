# Explainable opportunity scores

SCORE-001 converts immutable `rolling-features-v1` snapshots into immutable
`opportunity-score-v3` records. Scores compare products only with observed listings in the same
normalized category. They prioritize research; they do not claim measured sales or guaranteed
profit.

Version 3 retains the version 2 formula and category mapping while moving hosted generation to
closed UTC dates. This prevents a same-day retry from expanding a category-normalization cohort
after immutable scores have already been written. Earlier version rows remain immutable and
auditable; the app selects the newest version for each listing and score date.

Version 2 aligned score categories with the reviewed market keys used by onboarding. It prefers an
observed category-rank surface when one exists; otherwise it skips generic storefront breadcrumbs
such as `Home` and normalizes the first meaningful product category. Version 1 rows remain immutable
and auditable but are not selected once a version 2 row exists for the same listing and score date.

## Components

- `demand_score_bps` combines non-negative review velocity and permitted visible-position movement,
  then ranks that public movement signal within the comparable category.
- `margin_headroom_score_bps` uses the versioned fee schedule, a 20 percent target margin, a 5
  percent return allowance and a 2 percent cancellation allowance. It ranks the resulting maximum
  landed-cost ratio within the category. When effective fee rules are unavailable, the component is
  omitted and confidence falls.
- `competition_score_bps` measures relative price competitiveness within the observed category.
  Lower prices score higher; this is not a seller-count or market-saturation claim.
- `freshness_score_bps` decays from the feature date when the latest observation is stale.
- `confidence_score_bps` combines calendar history, feature-window coverage, available components
  and category sample size. Missing evidence is never silently imputed as zero.

Available components are combined with versioned weights: 35 percent demand, 30 percent margin
headroom, 20 percent competition and 15 percent freshness. If a component is unavailable, remaining
weights are normalized and the warning is retained. The weighted ranking is withheld entirely for
listings with fewer than 14 calendar days of history.

Each record retains the feature snapshot, observation identifiers, fee-rule identifiers, raw inputs,
component explanations, maturity, confidence grade and warnings. Database and SQLAlchemy guards make
the records append-only. A formula change must create a new algorithm version.

Version 2 also retains the exact applied-fee breakdown plus marketplace-fee, return-allowance and
cancellation-allowance totals in `component_inputs`. These immutable inputs let the customer-facing
calculator vary the target profit while keeping the fee evidence anchored to the recommendation the
seller actually opened. Missing fee evidence leaves these values null and disables the calculator.

## Operation

Generate scores for the current feature date or safely recheck two dates:

```bash
market-crawler generate-scores
market-crawler generate-scores --backfill-days 2
```

The hosted workflow generates scores after the final daily product batch for closed UTC dates, when
the comparable category cohort can no longer grow through same-day retries. It rechecks two closed
dates so an interrupted workflow can recover safely. A partially existing score set is rejected
because adding later rows would change percentile normalization; formula or cohort corrections
require a new algorithm version rather than mutating stored scores.

Inspect publishable opportunities:

```bash
market-crawler show-opportunities --limit 50
```

Include withheld evidence during internal review:

```bash
market-crawler show-opportunities --include-insufficient
```

Compare an earlier score cohort with a later public-signal window:

```bash
market-crawler backtest-scores --cohort-date YYYY-MM-DD --horizon-days 7
```

The backtest reports review growth and visible-position improvement for the full cohort and top
quartile. These are validation proxies, not units sold. Samples below 20 receive an explicit warning.
