# Research dashboard contract

The SokoScope research desk is a tenant-filtered view over immutable `opportunity_scores`. It never
queries shared crawler tables from the browser and it never displays an unpublished score.

## Shortlist

`list_tenant_opportunities(selected_tenant_id, result_limit)` requires the JWT user to belong to the
requested tenant. It selects the newest date containing a publishable score in one of that tenant's
chosen categories, keeps the latest algorithm version per listing, and orders the result by weighted
score and confidence. The bounded limit accepts 1–100 rows.

Each row includes:

- the exact `opportunity_score_id` and marketplace listing identity;
- title, source URL, category and score date;
- weighted, demand, margin-headroom, competition and freshness components;
- confidence score and grade;
- current market price, 14-day price range and price/review movement;
- maximum landed cost when a verified fee rule made it calculable;
- the latest observation timestamp, rating and stock signal;
- structured explanations and warnings; and
- whether that exact score is already saved by the tenant.

The dashboard loads `list_tenant_saved_opportunities(selected_tenant_id, result_limit)` alongside
the current shortlist. This second security-definer RPC returns the tenant's exact saved score
versions—even after a newer daily score replaces them in the shortlist—and attaches the sourcing
status to each tracked card. It is bounded to 100 rows and ordered by the latest workflow update.
Shared marketplace or score tables remain inaccessible to the browser.

If no result has crossed the score publication boundary, the RPC returns an empty list. The web app
then explains that collection is active and that a complete 14-day window plus verified fee evidence
is required. It does not substitute fixtures, inferred sales or a partially mature score.

## Product history

`get_tenant_opportunity_history(selected_tenant_id, selected_score_id)` first verifies membership,
that the score is publishable, and that its category belongs to the tenant's preferences. It returns
the latest product observation on each of the 30 days ending on that score date, including price,
review count, rating, stock signal, extraction confidence and the latest matching category position
for that day when available.

The selected score ID flows unchanged into `saved_opportunities`. This preserves the recommendation
version sellers actually reviewed and provides the identity that later sourcing and listing steps
must carry forward.

## Browser security boundary

Migration `20260908_0013` revokes `anon` and `authenticated` access to the shared marketplace,
observation, feature, rank and opportunity-score tables. Only `authenticated` receives execute
permission on the research functions, including the saved-list RPC added by `20260909_0016`. The
functions use a fixed empty `search_path`, derive identity from the verified request JWT and reject
a tenant supplied by a non-member.

Saved rows continue through the `saved_opportunities` RLS policies. An insert must use the JWT user's
UUID as `created_by` and can reference only a publishable score.

The detail sheet loads the matching saved row by tenant and exact score ID. A seller can move it
through Saved, Evaluating, Supplier outreach and Purchased, or explicitly Dismiss and restore it.
The same record stores an optional working landed cost and sourcing notes. Status updates render
optimistically with pending controls and revert on a database error; every confirmed update refreshes
the row's `updated_at` timestamp.

The listing handoff calls `start_tenant_listing_project` with the tenant and saved-opportunity IDs.
Its returned project displays both the workspace and immutable recommendation references before any
listing draft is created. The handoff contract is documented in
[`LISTING_IDENTITY.md`](LISTING_IDENTITY.md).

The buying-cost panel calls `calculate_tenant_buying_scenario` with the same tenant and score IDs.
The supplier-quote form then calls `compare_tenant_landed_cost` to project profit at the score's
14-day low, observed price and 14-day high. See
[`BUYING_SCENARIOS.md`](BUYING_SCENARIOS.md) for the immutable-input, fee-tier and rounding contract.
