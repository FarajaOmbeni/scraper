# Overnight crawler runbook

## Near-free deployment: workflow did not launch

1. Open **GitHub → Actions → Autonomous marketplace crawl** and confirm the workflow exists on the
   default branch. Scheduled workflows do not run from an unmerged branch.
2. Check whether GitHub disabled an inactive scheduled workflow or the account exhausted its
   included Actions minutes.
3. Check that all secrets listed in `docs/DEPLOY_FREE.md` still exist. Do not print their values.
4. After correcting the launch problem, use **Run workflow** once and verify both the crawl and
   backup jobs.
5. Record the missed date. Never backdate the replacement observation.

## Near-free deployment: workflow exited non-zero

1. Open the failed step without enabling debug-secret logging.
2. Classify the failure before retrying:
   - migration or Supabase connection failure;
   - autonomous discovery, shard-cursor or due-target claiming failure;
   - R2 credentials, artifact or backup failure;
   - robots denial or repeated HTTP errors;
   - parser/pipeline failure; or
   - missing or unhealthy persisted health report.
3. Inspect the latest `crawl_health_reports` row and retained R2 response evidence when available.
4. Do not repeatedly retry a robots denial, rate-limit response or parser regression.
5. Run one manual replacement workflow only after the cause is corrected.

## Alert: crawl health degraded or critical

The log contains `CRAWL_HEALTH_ALERT` and its run ID, metrics and reason codes. Compare its field
completeness and coverage with the previous healthy report.

`DOMAIN_CIRCUIT_OPEN` means three consecutive targets exhausted their bounded retries with a
blocking, throttling or service failure on the same domain. Do not immediately rerun it. Check the
live robots policy and the response codes retained in the failed run, then wait for a marketplace
recovery or correct the crawler fault before one manual replacement run. A successful response
resets the circuit streak; product `404`/`410` outcomes are handled by target lifecycle rules and do
not open the circuit.

The health gate compares completeness regressions only for identity, title, category, currency and
price. Brand, rating, review and stock completeness remain visible metrics but do not independently
fail a run because their natural availability varies by category and cohort composition.

For a likely marketplace markup change:

1. disable the active schedule so the broken parser cannot create more bad observations;
2. retain the failed response artifact and parser-failure row;
3. add the response as a sanitized offline fixture;
4. update and test the parser; and
5. deploy and run one manual crawl before re-enabling the schedule.

On the near-free tier, disable the workflow schedule in GitHub. On the later AWS tier, set
`schedule_enabled = false` and apply the Terraform change. Never loosen the health thresholds just
to make an unexplained failure green.

For a `category_rank_daily` failure, check the current Jumia robots policy before inspecting the
main category grid. Do not replace the seed with search, sorted, seller, catalog or top-seller URLs.
The metric is allowed to have a historical gap; never backdate a missing category snapshot.

## Monitoring-cohort reset

Inspect `market-crawler show-monitoring` first. Preview a reset with
`market-crawler reset-monitoring --scope exploration --dry-run`, then add `--apply` only when the
count is expected. Use `--scope all` only for an intentional complete cohort change. A reset retires
targets and causes the next run to discover replacements; it never deletes observations.

## Category-derived cohort is empty or stale

Run `market-crawler show-monitoring` and compare `active_category`, `category_target_count` and
`category_overlap_count`. Then run `market-crawler sync-category-cohort` once from a trusted
environment. An empty category lane is expected before the first healthy DATA-001 snapshot; core
targets temporarily occupy those slots, so total collection capacity remains full.

If category targets remain empty after healthy category snapshots exist, inspect the latest
category workflow and the seven-day lookback setting. Do not turn a position into a sales claim or
manually delete targets. The reconciler promotes or activates the strongest eligible candidates,
retires displaced rows and preserves their full observation history. Targets retired as
`http_gone`, `invalid_redirect` or `repeated_parse_failure` are not automatically reactivated.

## Active target failures or automatic retirement

Run `market-crawler show-monitoring` and inspect `failing_active`. A non-zero value means one or more
same-URL parse failures are below the configured retirement threshold; it does not mean their
history was deleted. Check the retained R2 artifacts before changing the threshold.

The `run-autonomous` result reports targets retired as invalid and replacements activated. If the
replacement count is lower than the retired count, leave the next scheduled run enabled: it will
continue from the next sitemap shard. Investigate only if the active cohort remains below capacity
after all configured discovery attempts, or if invalid redirects increase sharply across a batch.

## Daily data-quality report is degraded

Run `market-crawler show-data-quality --limit 5` and compare planned coverage, parser failures,
freshness, null rates and category distribution. Coverage is measured against targets planned so
far and only observations matching those target URLs count, so each of the three daily batches can
be assessed without waiting for the final run. The separate cohort-coverage value counts only the
currently active target URLs and should approach 100 percent after the 19:17 Nairobi batch.

Treat a single missing optional field as a baseline input, not automatically as parser breakage.
Investigate abrupt changes, a missing observation date, duplicate keys, freshness above 26 hours or
planned coverage below 95 percent. Raw R2 artifacts remain the evidence for parser diagnosis.

## Missed day

A historical gap cannot be recreated as if it were observed on the missed date. After recovery,
record the incident and replacement run time. Never backdate observations or manufacture snapshots.

## Seven-day reliability review

The first window begins only after the trigger-metadata, retry-backoff and circuit-breaker revision
is deployed. Do not count earlier runs or manual dispatches. After seven full observation dates:

```bash
market-crawler audit-reliability \
  --through YYYY-MM-DD \
  --alert-latency-minutes MINUTES
```

The alert latency comes from the recipient of the safe `test_failure_alert` workflow dispatch; the
database cannot infer email delivery. A `collecting` result means scheduled-run or daily-report
evidence is still missing. A `failed` result means a completed gate is below its threshold. Do not
start scoring/dashboard work until the command returns `passed`.

## Later AWS scale tier

After a documented scale threshold activates AWS, use its provider-specific controls:

1. inspect the `jumia-crawler-scheduler-dlq` SQS queue without deleting its newest event;
2. check EventBridge Scheduler, ECS task state and `/ecs/jumia-crawler` CloudWatch logs;
3. verify the referenced immutable ECR image and RDS connectivity;
4. run one replacement task using `docs/DEPLOY_AWS.md`; and
5. delete a DLQ event only after that replacement run is healthy.
