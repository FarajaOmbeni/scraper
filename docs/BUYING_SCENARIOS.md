# Target-margin buying scenarios

The research desk lets a seller vary the target profit margin for one exact published
recommendation and returns the maximum landed inventory cost compatible with its observed selling
price. This is a pre-sourcing ceiling, not a profit guarantee.

## Immutable inputs

`opportunity-score-v2` retains the deductions calculated from the fee schedule effective on the
score date:

- each applied rule's charge type, calculation type, amount, rate, category, price-tier bounds and
  immutable IDs;
- the total marketplace fee;
- the configured return allowance;
- the configured cancellation allowance; and
- the observed market price and original 20 percent target margin.

The calculator deliberately uses these stored values instead of resolving the latest fee schedule.
Consequently, reopening a recommendation produces the same scenario after a future fee import. A
new score version can reflect new fee evidence without rewriting the older recommendation.

## Calculation

The authenticated RPC is:

```sql
calculate_tenant_buying_scenario(
  selected_tenant_id uuid,
  selected_score_id uuid,
  selected_target_margin_bps integer
)
```

The target accepts 0–9,999 basis points. Required profit is rounded upward so the result cannot
overstate buying power:

```text
required profit = ceil(observed price × target margin / 10,000)

maximum landed cost = max(0,
  observed price
  − marketplace fees
  − return allowance
  − cancellation allowance
  − required profit
)
```

`feasible` is false when the deductions and required profit already exceed the observed price before
inventory cost. Every amount remains in integer minor currency units.

## Authorization and missing evidence

The function derives identity from the Supabase JWT. It requires membership in the supplied tenant,
a publishable score, and a score category selected by that tenant. Anonymous callers receive no
execute permission, and browser roles cannot read the underlying fee tables directly.

If the score has no verified fee inputs, the function raises an explicit unavailable error. The web
app shows the same boundary and does not substitute marketplace averages or invented rates. The
calculator becomes available after reviewed fee rules are imported and a new score is generated.

The UI defaults to the score's reviewed 20 percent target, offers 15/20/25/30 percent presets, and
accepts an exact whole percentage. It anchors the result beneath the observed selling price and
shows how that price is allocated across landed cost, marketplace fees, risk allowances and target
profit.

## Actual landed-cost comparison

After choosing a target margin, a seller can enter the actual per-unit landed cost quoted by a
supplier. The value should include unit cost, freight and duty. This comparison is intentionally
ephemeral; saving a sourcing decision is handled by the next workflow step.

The authenticated RPC is:

```sql
compare_tenant_landed_cost(
  selected_tenant_id uuid,
  selected_score_id uuid,
  selected_landed_cost_minor bigint,
  selected_target_margin_bps integer
)
```

It returns projections for the exact recommendation's 14-day low, observed price and 14-day high.
For each price it recalculates percentage fees, return and cancellation allowances, total cost,
profit, margin and whether the chosen target is met. These are projections, not realized payouts or
profit guarantees.

An applied fee's stored lower and upper price bounds must cover the scenario price. When a low or
high crosses a fee tier, that scenario is returned as unavailable instead of extrapolating a rate
that was verified only for the original observed price. Older scores without stored tier bounds are
also withheld; a newly generated score supplies the required evidence.
