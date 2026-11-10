# Listing identity handoff

The listing workflow begins from a saved recommendation, never from a title, URL or uploaded image.
Migration `20260909_0017` adds `listing_projects` as the tenant-owned identity spine used by every
downstream image and listing record.

## Invariants

Each project stores:

- the seller `tenant_id`;
- the exact `saved_opportunity_id` the seller reviewed; and
- the immutable `opportunity_score_id` carried by that saved record.

A composite foreign key points those three columns at the same `saved_opportunities` row. It is not
possible to combine one tenant, another saved record and a third score. A tenant can create only one
listing project for a saved opportunity, and the project identity and creator fields cannot be
reassigned during an update.

Original-image, processed-image and initial listing-draft rows reference `listing_projects.id` and
the same immutable opportunity score.
They must not accept a marketplace identity inferred from image similarity, file names, titles or
URLs. If a sourced item differs from the recommendation, it must return to research as a different
product.

Deleting a saved opportunity intentionally cascades to its listing project. The web interface warns
that the listing workspace will also be removed before asking the database to delete it.

## Authenticated creation

The browser creates or resumes a project through:

```sql
start_tenant_listing_project(
  selected_tenant_id uuid,
  selected_saved_opportunity_id uuid
)
```

The security-definer function derives the user from the Supabase JWT, verifies tenant membership,
loads the score ID from the tenant's saved row and rejects dismissed recommendations. Creation is
idempotent: repeated calls return the existing project instead of creating a second identity.

Authenticated browser roles receive read-only access to `listing_projects` under tenant RLS. They do
not receive direct insert, update or delete privileges; the narrow creation RPC is the only browser
mutation in this phase.

## Pipeline states

The identity spine reserves `STARTED`, `IMAGING`, `DRAFTING`, `READY` and `EXPORTED`. Starting the
workspace creates `STARTED`; allocating its first private original advances it to `IMAGING`.
Processed derivatives, including their local quality report, remain attached to that same project.
Creating the immutable initial category-template draft advances it to `DRAFTING`. Later validation,
approval and export features advance it rather than making a new product record. See
[`LISTING_DRAFTS.md`](LISTING_DRAFTS.md).

The sourcing tracker presents the chain as Recommendation → Sourcing → Images → Listing. Once the
workspace starts, the recommendation and project IDs are visible and image preparation is identified
as the next available build step without pretending upload is already enabled.
