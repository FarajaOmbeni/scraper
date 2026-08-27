# Fee-rule imports

The fee engine stores reviewed marketplace fee schedules as immutable import batches and
effective-dated rules. No Jumia rate is hard-coded in the application. Every imported rule retains
the source document hash, source reference, importing operator and import time.

The import command is an operator-only CLI requiring direct database credentials. It is not
exposed through the customer API. Validation is the default; persistence requires `--apply`.

```bash
.venv/bin/market-crawler import-fee-rules /absolute/path/to/jumia-ke-fees.csv \
  --source-reference 'https://durable-source-or-internal-document-reference' \
  --imported-by 'admin@example.com'

.venv/bin/market-crawler import-fee-rules /absolute/path/to/jumia-ke-fees.csv \
  --source-reference 'https://durable-source-or-internal-document-reference' \
  --imported-by 'admin@example.com' \
  --apply
```

Do not use an illustrative or transcribed document until a second person has checked it against
the published source. Re-importing the exact same file is idempotent. Corrections require a new
source file; stored batches and rules cannot be edited or deleted. A later source batch may
supersede an earlier schedule while both versions remain available for audit and historical
calculations.

## CSV contract

```csv
category_key,category_name,charge_type,calculation_type,rate_percent,amount_minor,currency,minimum_price_minor,maximum_price_minor,effective_from,effective_to,notes
```

- `category_key` is the durable marketplace category identifier. Use `*` only for a documented
  marketplace-wide rule.
- `charge_type` is `commission`, `shipping_contribution`, `order_processing` or `packaging`.
- `calculation_type` is `percentage` or `fixed`.
- Percentage rows set `rate_percent` and leave `amount_minor` and `currency` empty. A value of
  `12.50` means 12.50 percent and is stored exactly as 1,250 basis points.
- Fixed rows set `amount_minor` and a three-letter currency, and leave `rate_percent` empty. For
  KES, `1500` means KES 15.00.
- `minimum_price_minor` is inclusive and defaults to zero. `maximum_price_minor` is exclusive and
  may be empty for an open-ended tier.
- `effective_from` is inclusive. `effective_to` is exclusive and may be empty for a current rule.
- Ambiguous overlapping date and price ranges for the same category and charge type are rejected
  within one source file. Separate import batches are retained as schedule versions; the calculation
  engine resolves the newest applicable effective rule and source version deterministically.
- The entire file is validated and imported atomically, with a maximum of 10,000 rules per file.

The calculation engine uses these rules for listing-price, margin and maximum-buy-cost scenarios.
Until reviewed Kenyan rates are imported, those calculations report that fee data is unavailable
rather than assume defaults.

## Pricing scenarios

After a reviewed schedule is imported, an operator can calculate all three pre-sourcing views in
one command:

```bash
.venv/bin/market-crawler calculate-price-scenario phones \
  --market-price-minor 100000 \
  --landed-cost-minor 45000 \
  --target-margin-bps 2000 \
  --return-allowance-bps 500 \
  --cancellation-allowance-bps 200 \
  --additional-cost-minor 0 \
  --as-of 2026-09-01
```

The result contains:

- the fee, cost, profit and margin breakdown at the supplied market price;
- the lowest listing price that meets the target margin; and
- the maximum landed buying cost compatible with the market price and target margin.

Amounts are integer minor units and percentages are integer basis points. Percentage charges are
rounded half-up to the nearest minor unit. Required profit is rounded upward so maximum-buying-cost
results never overstate the target. Price-tier upper bounds and `effective_to` dates are exclusive.

Rule resolution first prefers an exact category over the `*` fallback, then the newest imported
source version that is effective on the scenario date. The calculation requires commission,
shipping contribution, order processing and packaging rules. When a charge genuinely does not
apply, the reviewed schedule must contain an explicit zero rule; missing data stops the calculation.
Return and cancellation allowances are required scenario inputs in the calculation contract and
are always returned in the breakdown—they are never hidden constants.
