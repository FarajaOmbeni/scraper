# Deploy the near-free autonomous crawler

This is the default deployment while the project is building its observation history and first
customer cohort. It uses GitHub Actions for short-lived compute, Supabase Free for PostgreSQL and
Cloudflare R2 Free for compressed response evidence and database backups. No always-on server is
required.

The repository also retains the AWS Terraform stack as a measured scale-up path. Do not apply that
stack merely to start collecting data.

## 1. Free-tier operating envelope

Keep the initial collector within all of these boundaries:

- three sequential runs per day, each claiming at most 80 different due products;
- five reviewed category page-1 requests once daily (and on an intentional manual dispatch);
- a 240-product active cohort: 144 long-lived core, 48 rotating exploration and up to 48
  category-derived targets (core temporarily uses any unfilled category slots);
- one crawler job at a time, at 10 requests per minute;
- less than 1,500 GitHub Actions minutes per month, preserving headroom below the private-repository
  allowance;
- less than 350 MB of Supabase database data, preserving headroom below its 500 MB limit;
- less than 8 GB in R2, preserving headroom below its 10 GB allowance; and
- 30 days of rolling database backups in R2.

These are internal guardrails, not promises from the providers. Check provider usage dashboards
weekly because free-plan limits can change.

## 2. Create the Supabase project

1. Create one Free project in the closest practical region.
2. In **Connect**, copy the session-pooler connection string. A pooler is usually easier for GitHub's
   IPv4 runners than a direct IPv6-only endpoint.
3. Change its scheme to `postgresql+psycopg://` for SQLAlchemy. Percent-encode special characters
   in the password if the generated URL has not already done so.
4. Do not run migrations manually. The first workflow dispatch applies the committed Alembic
   migrations before crawling.

The connection string is a secret. Never put it in `.env.example`, workflow YAML, an issue or a
commit.

## 3. Create the R2 bucket

1. Create a private bucket, for example `jumia-market-data`.
2. Create an R2 API token restricted to object read/write for that bucket.
3. Copy the access-key ID, secret access key and S3 endpoint URL.
4. Add a lifecycle rule that deletes objects under `backups/` after 30 days. Do not expire
   `artifacts/`; those responses are evidence for the historical observations and parser versions.

## 4. Add GitHub Actions secrets

In the repository, open **Settings → Secrets and variables → Actions** and create:

| Secret | Value |
|---|---|
| `SUPABASE_DATABASE_URL` | SQLAlchemy URL beginning with `postgresql+psycopg://` |
| `CRAWLER_CONTACT` | Monitored email address or public crawler-contact URL |
| `R2_BUCKET` | Private R2 bucket name |
| `R2_ENDPOINT_URL` | R2 S3 endpoint URL |
| `R2_ACCESS_KEY_ID` | Bucket-scoped R2 access key |
| `R2_SECRET_ACCESS_KEY` | Bucket-scoped R2 secret key |

There is no URL seed secret. The runner discovers validated product-detail URLs from the published
sitemap, stores the monitoring cohort in PostgreSQL and advances its durable shard cursor.

## 5. Test before enabling the schedule

1. Push the repository to GitHub.
2. Open **Actions → Autonomous marketplace crawl → Run workflow**.
3. Confirm both `crawl` and `backup` finish successfully.
4. In Supabase, confirm that the migration tables, crawl run, observations and health report exist.
   Also confirm one `category_rank_snapshots` row per reviewed category and its child
   `category_rank_observations` after the manual dispatch.
5. In R2, confirm that `artifacts/` and `backups/` contain new compressed objects.
6. Run `market-crawler show-monitoring` against the hosted database and confirm the active
   category/core/exploration, category-overlap and remaining-due counts.
7. Enable GitHub email notifications for failed workflows.
8. Run a second manual dispatch with `test_failure_alert` enabled. It fails before checkout, makes
   no marketplace or database request and skips the backup. Record when a recipient receives the
   workflow-failure email; delivery must take no more than 30 minutes.

Every crawler execution also generates a persisted daily data-quality snapshot and writes its
coverage/category summary to the workflow page. The step is initially non-blocking: crawl-health
failures still fail the workflow, while a reporting-only defect does not interrupt collection.

Every successful collection also runs an idempotent two-day DATA-002 backfill. It creates the
day-over-day window as soon as consecutive observations exist and leaves 7/14/30-day rows marked
`insufficient_history` until their exact endpoints mature. Feature-generation failure is blocking:
derived-data defects should be fixed rather than silently skipped.

The committed cron runs at 00:17, 08:17 and 16:17 UTC: 03:17, 11:17 and 19:17 in Nairobi. The
17-minute offset avoids GitHub Actions' documented top-of-hour congestion, where scheduled events
can be delayed or dropped. Each run claims a different 80-target batch. Only the 03:17 run creates
a database backup. GitHub schedules may still begin late during busy periods; health is measured
by daily cohort coverage rather than an exact start minute.

The first schedule and manual dispatches also run the separately gated category-position collector
for the five committed reviewed categories, then reconcile its products into the bounded category
lane. Every autonomous product run reconciles the latest stored category history before claiming
targets; category targets are claimed first. The later two schedules do not repeat category-page
collection. See [`CATEGORY_RANKS.md`](CATEGORY_RANKS.md) before changing its seed or route boundary.

Each scheduled product run stores its GitHub trigger type and workflow run ID as non-secret health
metadata. After seven complete dates, evaluate the reliability gate from a trusted environment
configured with the hosted `DATABASE_URL`:

```bash
market-crawler audit-reliability --through YYYY-MM-DD
```

Use the last fully completed observation date for `--through`. The command requires a non-empty set
of stored observations on every date, freshness within 26 hours of each date's end, and at least 99
percent valid listing IDs and positive prices. It exits `3` while a date is missing or a blocking
data-validity gate fails. Scheduled-run count and health, cohort coverage, parser failures and
optional alert-test latency are retained in the payload as non-blocking operational warnings.

## 6. Deploy the MVP web shell

The `apps/web` Next.js application exports static files, talks to Supabase with the publishable
browser key and uses a Pages Function only to sign and verify private R2 image transfers. In
Cloudflare Pages:

1. Connect this repository and set `apps/web` as the Pages root directory so Cloudflare discovers
   `apps/web/functions` alongside the static export.
2. Use `npm ci && npm run build` as the build command.
3. Use `out` as the output directory and Node.js 22 as the runtime.
4. Add `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` as build variables.
5. Add `R2_BUCKET` and `R2_ENDPOINT_URL` as runtime variables. Add `R2_ACCESS_KEY_ID` and
   `R2_SECRET_ACCESS_KEY` as encrypted runtime secrets; the token must be restricted to object
   read/write on this bucket.
6. Set the private bucket CORS policy for the deployed origin. Allow only `GET` and `PUT`, allow the
   `Content-Type` header and expose `ETag`. Add the local Pages development origin separately when
   testing locally; do not use a wildcard production origin. See [`IMAGE_UPLOADS.md`](IMAGE_UPLOADS.md)
   for the exact policy.
7. Set the Supabase Auth site URL to the deployed origin and add
   `https://your-domain.example/auth/callback/` to its redirect allow-list.
8. Confirm migrations `20260908_0012` through `20261110_0021` have run before onboarding a user.

Create one real Auth test user, complete onboarding, then repeat the isolation check in
[`MVP_TENANCY.md`](MVP_TENANCY.md) with a second user. The browser bundle must contain only the
publishable key; a service-role key in Pages variables or generated assets is a release blocker.
After onboarding, the research desk should either show tenant-filtered publishable opportunities or
the explicit collection/preparing state. A direct browser query to `opportunity_scores` or the raw
observation tables must be denied; the two research RPCs are the browser read boundary.
For a recommendation with verified fee evidence, change the target margin and confirm the buying
ceiling recalculates. The `calculate_tenant_buying_scenario` RPC must reject the same score when
called under a user outside the tenant.
Retain one quality-approved image, create its deterministic initial listing draft and confirm a
second user cannot select the corresponding `listing_drafts` row or call
`create_tenant_listing_draft` for that project.

## 7. Cohort rotation and reset

The default automatic rotation is 30 days and affects only the 20 percent exploration lane. The
separate 20 percent category lane is refreshed from the last seven days of stored category
positions. Set
`CRAWLER_AUTO_ROTATE_DAYS=0` in the workflow to disable it. Change the interval only after measuring
whether 30 days provides enough review and price movement.

From a trusted local environment configured with the hosted `DATABASE_URL`:

```bash
market-crawler show-monitoring
market-crawler sync-category-cohort
market-crawler reset-monitoring --scope exploration --dry-run
market-crawler reset-monitoring --scope exploration --apply
market-crawler reset-monitoring --scope all --apply
```

The next scheduled run automatically fills retired slots from later sitemap shards. Previously
monitored URLs are not selected again, and observations are never removed.

Invalid targets are handled automatically after a run passes the global crawl-health gate:

- `404`/`410` responses and failed redirects away from the requested product URL retire immediately;
- an otherwise ambiguous parse failure retires after
  `CRAWLER_TARGET_FAILURE_THRESHOLD` consecutive healthy runs (default: three);
- a successful parse clears the target's failure counter; and
- the same workflow advances discovery and fills any newly vacant slots.

Keep the threshold at three initially. Lowering it increases churn and makes isolated parser issues
more likely to be mistaken for dead products.

## 8. Cost and failure guardrails

- Keep paid AWS resources unprovisioned during this stage.
- Leave provider auto-upgrades and paid overages disabled where supported.
- Review GitHub Actions minutes, Supabase database size and R2 storage every Monday.
- A failed workflow must remain failed; do not add automatic retry loops around robots denials,
  repeated rate limits or parser regressions.
- Product requests use two bounded retries with exponential delays. Three consecutive terminal
  blocking, throttling or service failures open the domain circuit and fail the crawl rather than
  continuing through the cohort.
- Never use GitHub workflow artifacts for raw marketplace responses or database dumps. Their short
  retention and quota make them the wrong data store.

## 9. When this deployment has outgrown the free tier

Scale because a measured threshold was crossed, not because a calendar date arrived:

| Signal | Threshold | First upgrade |
|---|---:|---|
| Actions consumption | 1,500 minutes/month or a crawl regularly exceeds 40 minutes | Move crawler jobs to the existing ECS/Fargate stack or another paid job runner |
| Scheduling reliability | Less than 98% healthy/missed-run alerting over 30 days | Managed scheduler and queue |
| Database size | 350 MB or projected to reach 500 MB within 60 days | Supabase Pro or managed PostgreSQL; retain Alembic schema |
| Database recovery need | First paying customer or marketplace OAuth credentials stored | Paid automated backups/PITR and managed secret storage |
| R2 storage | 8 GB | Pay R2 storage overage; keep the same S3-compatible code |
| Daily target set | More than 1,000 permitted URLs or parallel category jobs are required | Queue-backed workers with bounded per-domain concurrency |
| Web/API traffic | 75,000 Worker requests/day or CPU limits affect users | Cloudflare Workers Paid and/or deploy FastAPI containers |
| Product revenue | Three consecutive months covering infrastructure by at least 3× | Add paid AI/image conveniences only when retention data supports them |

Before migration, take and restore-test a database backup. Run the free and paid collectors in
shadow mode for one observation window, but allow only one of them to write the planned daily
observation. After the paid path is healthy, disable the GitHub cron and keep the verification
workflow.
