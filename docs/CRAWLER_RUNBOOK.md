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
completeness and coverage with the previous healthy report. For a likely marketplace markup change:

1. disable the active schedule so the broken parser cannot create more bad observations;
2. retain the failed response artifact and parser-failure row;
3. add the response as a sanitized offline fixture;
4. update and test the parser; and
5. deploy and run one manual crawl before re-enabling the schedule.

On the near-free tier, disable the workflow schedule in GitHub. On the later AWS tier, set
`schedule_enabled = false` and apply the Terraform change. Never loosen the health thresholds just
to make an unexplained failure green.

## Monitoring-cohort reset

Inspect `market-crawler show-monitoring` first. Preview a reset with
`market-crawler reset-monitoring --scope exploration --dry-run`, then add `--apply` only when the
count is expected. Use `--scope all` only for an intentional complete cohort change. A reset retires
targets and causes the next run to discover replacements; it never deletes observations.

## Active target failures or automatic retirement

Run `market-crawler show-monitoring` and inspect `failing_active`. A non-zero value means one or more
same-URL parse failures are below the configured retirement threshold; it does not mean their
history was deleted. Check the retained R2 artifacts before changing the threshold.

The `run-autonomous` result reports targets retired as invalid and replacements activated. If the
replacement count is lower than the retired count, leave the next scheduled run enabled: it will
continue from the next sitemap shard. Investigate only if the active cohort remains below capacity
after all configured discovery attempts, or if invalid redirects increase sharply across a batch.

## Missed day

A historical gap cannot be recreated as if it were observed on the missed date. After recovery,
record the incident and replacement run time. Never backdate observations or manufacture snapshots.

## Later AWS scale tier

After a documented scale threshold activates AWS, use its provider-specific controls:

1. inspect the `jumia-crawler-scheduler-dlq` SQS queue without deleting its newest event;
2. check EventBridge Scheduler, ECS task state and `/ecs/jumia-crawler` CloudWatch logs;
3. verify the referenced immutable ECR image and RDS connectivity;
4. run one replacement task using `docs/DEPLOY_AWS.md`; and
5. delete a DLQ event only after that replacement run is healthy.
