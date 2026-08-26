# Overnight crawler runbook

## Alert: scheduled task did not launch

1. Open the `jumia-crawler-scheduler-dlq` SQS queue and inspect, but do not delete, the newest event.
2. Check EventBridge Scheduler metrics and the scheduler execution role.
3. Verify that the referenced task definition and immutable ECR image tag exist.
4. After correcting the launch issue, run one task manually using `docs/DEPLOY_AWS.md`.
5. Delete the DLQ message only after the replacement run finishes healthy.

## Alert: ECS task exited non-zero

1. Open the `/ecs/jumia-crawler` CloudWatch log group and select the latest stream.
2. Classify the failure before retrying:
   - migration/database connection failure;
   - missing or invalid S3 seed;
   - robots denial or repeated HTTP errors;
   - parser/pipeline failure; or
   - missing or unhealthy persisted health report.
3. Do not repeatedly retry a robots denial, rate-limit response or parser regression.
4. Run a single manual replacement task after the cause is corrected.

## Alert: crawl health degraded or critical

The log contains `CRAWL_HEALTH_ALERT` and its run ID, metrics and reason codes. Compare its field
completeness and coverage with the previous healthy report. For a likely marketplace markup change:

1. set `schedule_enabled = false`, plan and apply immediately;
2. retain the failed response artifact and parser-failure row;
3. add the response as a sanitized offline fixture;
4. update and test the parser; and
5. deploy and run one manual crawl before re-enabling the schedule.

Never loosen the health thresholds just to make an unexplained failure green.

## Seed rollback

The data bucket has versioning enabled. If a seed update is wrong, restore its previous object
version, validate it locally with `market-crawler validate-url-file`, and run one task manually.

## Missed day

A historical gap cannot be recreated as if it were observed on the missed date. After recovery,
record the incident and replacement run time. Never backdate observations or manufacture snapshots.
