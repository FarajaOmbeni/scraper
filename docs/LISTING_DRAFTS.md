# Deterministic initial listing drafts

The first listing draft is generated from seller-confirmed facts through a reviewed category
template. It does not call an AI service, infer attributes from an image or copy unverified claims
from a marketplace listing.

## Generation boundary

The composition desk opens only for a listing project with an uploaded `PROCESSED` image whose
retained quality report is `pass` or an explicitly reviewed `warning`. The observed marketplace
title and price are starting values, not asserted product facts. The seller must supply three
category-specific facts and confirm the package contents before generation.

The five versioned templates ask for:

- phones and tablets: connectivity, storage/capacity and battery/package details;
- electronics: primary function, power/connectivity and compatibility;
- health and beauty: size/quantity, product details and usage guidance;
- home and office: material/dimensions, primary use and care/assembly; and
- fashion: material, size/fit and care guidance.

`deterministic-category-v1` joins only those supplied values. Missing data causes validation to
fail; it is never filled with a generated claim. The seller sees the exact structured result before
creating the immutable initial draft.

## Strict schema

[`apps/web/lib/listing-draft.ts`](../apps/web/lib/listing-draft.ts) publishes the canonical JSON
Schema and a matching fail-closed browser validator. `additionalProperties` is false at the draft,
feature and source-identity levels. The contract includes:

- category, title, nullable brand/model, seller SKU and new-condition marker;
- a deterministic description and exactly three labelled category facts;
- one to ten package-content items;
- integer-minor-unit price and three-letter currency; and
- the immutable opportunity-score and marketplace-listing identities.

Migration `20261110_0021` implements the same bounds in PostgreSQL through
`app_is_valid_listing_draft_v1`. The database rejects unknown keys, invalid types, out-of-range
lengths and mismatched recommendation identity even if the browser is bypassed.

## Tenant and version behavior

The authenticated RPC is:

```sql
create_tenant_listing_draft(
  selected_listing_project_id uuid,
  selected_content jsonb
)
```

It derives the user from the Supabase JWT, checks project membership, verifies the quality-approved
image dependency and binds the draft to the project's tenant and exact recommendation. A repeated
request with identical content is idempotent. A different second initial draft is rejected.

Generated draft content is immutable and tenant-readable under RLS. Browser roles receive no direct
insert, update or delete privilege. Deleting the owning saved opportunity still cascades through
its listing project and draft. Successful creation moves the project from `STARTED` or `IMAGING`
to `DRAFTING`.

This phase preserves the initial generated record. The next phase adds deterministic marketplace
content rules, edited revisions, approval and a generated-versus-edited diff without changing this
source draft.
