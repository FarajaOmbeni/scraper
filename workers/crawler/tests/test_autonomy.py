from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from jumia_scraper.autonomy import (
    activate_candidates,
    claim_due_targets,
    maybe_auto_rotate,
    monitoring_summary,
    reconcile_healthy_run_targets,
    retire_targets,
    sync_control,
)
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    CrawlRun,
    MonitoringTarget,
    MonitoringTargetStatus,
    RawArtifact,
)
from sqlalchemy import select
from sqlalchemy.orm import Session


def _settings(**overrides: int) -> CrawlerSettings:
    return CrawlerSettings(
        crawler_target_capacity=overrides.get("capacity", 10),
        crawler_exploration_percent=overrides.get("exploration", 20),
        crawler_auto_rotate_days=overrides.get("rotation_days", 30),
    )


def _urls(start: int, stop: int) -> list[str]:
    return [f"https://www.jumia.co.ke/product-{number}.html" for number in range(start, stop)]


def _artifact(
    session: Session,
    *,
    run: CrawlRun,
    requested_url: str,
    response_url: str,
    fetched_at: datetime,
    failed: bool,
    http_status: int = 200,
) -> RawArtifact:
    url_hash = hashlib.sha256(response_url.encode()).hexdigest()
    content_hash = hashlib.sha256(f"{run.id}:{requested_url}".encode()).hexdigest()
    artifact = RawArtifact(
        crawl_run_id=run.id,
        source="jumia_ke",
        requested_url=requested_url,
        response_url=response_url,
        url_sha256=url_hash,
        storage_backend="test",
        storage_key=f"tests/{run.id}/{content_hash}.html.gz",
        content_type="text/html",
        content_encoding="gzip",
        http_status=http_status,
        response_headers={},
        content_sha256=content_hash,
        uncompressed_size=100,
        compressed_size=50,
        parser_version="test-v1",
        retention_class=(
            ArtifactRetentionClass.EXTENDED if failed else ArtifactRetentionClass.STANDARD
        ),
        retention_reason=(
            ArtifactRetentionReason.PARSE_FAILURE
            if failed
            else ArtifactRetentionReason.NORMAL_SAMPLE
        ),
        fetched_at=fetched_at,
    )
    session.add(artifact)
    session.flush()
    return artifact


def _crawl_run(session: Session, now: datetime) -> CrawlRun:
    run = CrawlRun(
        source="jumia_ke",
        run_type="daily",
        scheduled_for=now,
        parser_version="test-v1",
    )
    session.add(run)
    session.flush()
    return run


def test_candidates_form_core_and_exploration_lanes_and_claim_disjoint_batches(
    session: Session,
) -> None:
    now = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
    control = sync_control(session, _settings(), now=now)

    assert activate_candidates(session, control, _urls(100, 110), now=now) == 10
    summary = monitoring_summary(session, control, today=now.date())
    assert summary.active_core == 8
    assert summary.active_exploration == 2
    assert summary.due_today == 10

    first = claim_due_targets(session, planned_date=now.date(), limit=4)
    second = claim_due_targets(session, planned_date=now.date(), limit=4)
    third = claim_due_targets(session, planned_date=now.date(), limit=4)
    fourth = claim_due_targets(session, planned_date=now.date(), limit=4)

    assert len(first) == 4
    assert len(second) == 4
    assert len(third) == 2
    assert fourth == []
    assert len(set(first + second + third)) == 10
    next_day = claim_due_targets(
        session,
        planned_date=now.date() + timedelta(days=1),
        limit=4,
    )
    assert len(next_day) == 4


def test_auto_rotation_replaces_only_exploration_and_never_deletes_history(
    session: Session,
) -> None:
    now = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
    control = sync_control(session, _settings(), now=now)
    activate_candidates(session, control, _urls(100, 110), now=now)
    control.last_rotation_at = now - timedelta(days=30)

    assert maybe_auto_rotate(session, control, now=now) == 2
    assert activate_candidates(session, control, _urls(200, 202), now=now) == 2

    summary = monitoring_summary(session, control, today=now.date())
    assert summary.active_core == 8
    assert summary.active_exploration == 2
    assert summary.retired == 2
    assert session.scalar(select(MonitoringTarget).limit(1)) is not None


def test_manual_full_reset_retires_targets_without_deleting_rows(session: Session) -> None:
    now = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
    control = sync_control(session, _settings(capacity=4), now=now)
    activate_candidates(session, control, _urls(100, 104), now=now)

    assert retire_targets(session, scope="all", now=now) == 4
    targets = session.scalars(select(MonitoringTarget)).all()
    assert len(targets) == 4
    assert all(target.status == MonitoringTargetStatus.RETIRED for target in targets)


def test_healthy_run_retires_invalid_redirect_and_accepts_replacement(
    session: Session,
) -> None:
    now = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
    control = sync_control(session, _settings(capacity=2, exploration=0), now=now)
    urls = _urls(100, 102)
    activate_candidates(session, control, urls, now=now)
    run = _crawl_run(session, now)
    _artifact(
        session,
        run=run,
        requested_url=urls[0],
        response_url=urls[0],
        fetched_at=now,
        failed=False,
    )
    _artifact(
        session,
        run=run,
        requested_url=urls[1],
        response_url="https://www.jumia.co.ke/womens-jeans/?oos=1",
        fetched_at=now,
        failed=True,
    )

    result = reconcile_healthy_run_targets(
        session,
        crawl_run_id=str(run.id),
        claimed_urls=urls,
        failure_threshold=3,
        now=now,
    )

    assert result.checked == 2
    assert result.succeeded == 1
    assert result.failed == 1
    assert result.retired == 1
    retired = session.scalar(
        select(MonitoringTarget).where(MonitoringTarget.status == MonitoringTargetStatus.RETIRED)
    )
    assert retired is not None
    assert retired.retirement_reason == "invalid_redirect"
    assert activate_candidates(session, control, _urls(200, 201), now=now) == 1
    assert monitoring_summary(session, control, today=now.date()).active_total == 2


def test_ambiguous_parse_failure_requires_repeated_healthy_runs(session: Session) -> None:
    now = datetime(2026, 8, 27, 0, 0, tzinfo=UTC)
    control = sync_control(session, _settings(capacity=1, exploration=0), now=now)
    url = _urls(100, 101)[0]
    activate_candidates(session, control, [url], now=now)

    first_run = _crawl_run(session, now)
    _artifact(
        session,
        run=first_run,
        requested_url=url,
        response_url=url,
        fetched_at=now,
        failed=True,
    )
    first = reconcile_healthy_run_targets(
        session,
        crawl_run_id=str(first_run.id),
        claimed_urls=[url],
        failure_threshold=2,
        now=now,
    )
    target = session.scalar(select(MonitoringTarget))
    assert target is not None
    assert first.retired == 0
    assert target.status == MonitoringTargetStatus.ACTIVE
    assert target.consecutive_failures == 1

    next_day = now + timedelta(days=1)
    second_run = _crawl_run(session, next_day)
    _artifact(
        session,
        run=second_run,
        requested_url=url,
        response_url=url,
        fetched_at=next_day,
        failed=True,
    )
    second = reconcile_healthy_run_targets(
        session,
        crawl_run_id=str(second_run.id),
        claimed_urls=[url],
        failure_threshold=2,
        now=next_day,
    )

    assert second.retired == 1
    assert target.status == MonitoringTargetStatus.RETIRED
    assert target.retirement_reason == "repeated_parse_failure"
