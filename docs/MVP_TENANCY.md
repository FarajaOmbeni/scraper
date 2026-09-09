# MVP authentication and tenant isolation

The first `MVP-001` foundation uses Supabase Auth identities and keeps every seller-owned record
behind PostgreSQL row-level security (RLS). Marketplace observations, features and scores remain
shared evidence; category choices, saved recommendations, landed-cost inputs and workflow status
belong to a tenant.

## Data boundary

- `app_tenants` is a seller workspace.
- `tenant_members` maps a Supabase Auth user UUID to a workspace and records the user's role.
- `tenant_category_preferences` stores the categories selected during onboarding.
- `saved_opportunities` stores seller workflow state against one exact immutable
  `opportunity_scores.id`. The recommendation is never rediscovered from a title, URL or image.

The research detail sheet exposes that record as a sourcing tracker. It stores the working landed
cost and notes and supports `SAVED`, `EVALUATING`, `SOURCING`, `PURCHASED` and `DISMISSED` states.
The first four are shown as a progress trail; dismissed recommendations can be restored without
losing their notes or immutable score identity.

`list_tenant_saved_opportunities` makes these exact historical recommendations available in the
Tracked tab after a newer daily shortlist is published. It accepts only a tenant the JWT user belongs
to and never relies on title, URL or current category selection to rediscover the saved product.

Starting a downstream listing creates one `listing_projects` identity spine for the saved record.
The project repeats the tenant and opportunity-score IDs under a composite foreign key, so the three
values cannot refer to different records. See [`LISTING_IDENTITY.md`](LISTING_IDENTITY.md) for the
handoff contract used by imaging and listing work.

The hosted migration conditionally links memberships to `auth.users` when it is running inside
Supabase. Authored tenant records keep the creator UUID for audit without cascading shared seller
work away when a user account is removed. Local vanilla PostgreSQL remains supported for crawler
development.

## Authentication flow

The browser signs a user in with Supabase Auth and sends the resulting access token only to
Supabase. PostgREST exposes the token subject through `request.jwt.claims`; the database function
`app_request_user_id()` validates and returns that UUID. No user ID supplied in a request body is
trusted as identity.

After first sign-in, create the user's workspace through the authenticated RPC:

```ts
const { data: tenantId, error } = await supabase.rpc("create_personal_tenant", {
  tenant_name: "My shop",
  tenant_slug: "my-shop",
});
```

The security-definer function validates the name and slug, derives the user from the JWT, and
atomically creates both the tenant and its owner membership. Direct tenant insertion is not granted
to authenticated clients.

The Next.js shell in `apps/web` uses the PKCE passwordless-email flow. Configure these build-time
public values in `apps/web/.env.local` for development and in Cloudflare for production:

```dotenv
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_replace_me
```

Add the deployed site as the Supabase Auth site URL and allow its exact callback URL, including the
trailing slash: `https://your-domain.example/auth/callback/`. The browser exchanges the one-time
code on that route and then removes it by returning to `/`.

## RLS behavior

- A user can see only tenants and membership rows for workspaces they belong to.
- A tenant owner can rename their workspace.
- A member can manage category preferences and saved opportunities only inside their workspace.
- Inserts must set `created_by` to the authenticated user's UUID.
- A saved recommendation must reference a score that has passed the publication boundary.
- Tenant, creator and recommendation identities cannot be reassigned during an update.
- Anonymous users receive no tenant-table privileges.
- Authenticated browsers cannot read shared marketplace, feature or score tables directly.
- `list_tenant_opportunities` returns only the latest publishable score for categories selected by
  the requested tenant; `get_tenant_opportunity_history` applies the same membership and category
  checks before returning daily observations.

Membership checks run through narrow security-definer predicates to avoid recursive RLS policies;
they return only a boolean and use a fixed empty `search_path`.

Never place a Supabase service-role key in the browser. The crawler/migration connection may retain
its privileged database role, while the web application must use the public project URL and
publishable key so these RLS policies remain the security boundary.

## Operator verification

After deploying the migration and creating a real Auth test user, verify isolation in a transaction
using that user's UUID:

```sql
begin;
set local role authenticated;
set local request.jwt.claims = '{"sub":"00000000-0000-4000-8000-000000000000"}';

select create_personal_tenant('Test shop', 'test-shop');
select * from app_tenants;
select * from tenant_members;

rollback;
```

To verify the research boundary for the same test user and tenant, replace the generated tenant UUID
below and run:

```sql
select * from list_tenant_opportunities(
  '00000000-0000-4000-8000-000000000001',
  40
);
```

Calling the function with another tenant's UUID must fail with `tenant membership required`.
Direct `select` access to `opportunity_scores` under the `authenticated` role must also fail.

Repeat the read under a second Auth user and confirm it returns no rows. Use unique temporary slugs
if the transaction is not rolled back.
