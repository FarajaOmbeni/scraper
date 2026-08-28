from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from jumia_scraper.autonomy import (
    activate_candidates,
    claim_due_targets,
    maybe_auto_rotate,
    monitoring_summary,
    ranked_category_candidates,
    reconcile_category_lane,
    reconcile_healthy_run_targets,
    retire_targets,
    sync_control,
)
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    CategoryRankObservation,
    CategoryRankSnapshot,
    CrawlRun,
    MonitoringLane,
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
        crawler_category_percent=overrides.get("category", 0),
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


def _rank_snapshot(
    session: Session,
    *,
    run: CrawlRun,
    category_key: str,
    observed_at: datetime,
    products: list[tuple[str, int]],
) -> None:
    snapshot = CategoryRankSnapshot(
        observation_date=observed_at.date(),
        observation_key=hashlib.sha256(f"{category_key}:{observed_at.date()}".encode()).hexdigest(),
        crawl_run_id=run.id,
        source="jumia_ke",
        category_key=category_key,
        category_name=category_key.replace("-", " ").title(),
        category_url=f"https://www.jumia.co.ke/{category_key}/",
        page_number=1,
        rank_type="category_first_page",
        observed_at=observed_at,
        item_count=len(products),
        response_sha256=hashlib.sha256(str(products).encode()).hexdigest(),
        parser_version="test-v1",
    )
    session.add(snapshot)
    session.flush()
    for canonical_url, position in products:
        session.add(
            CategoryRankObservation(
                snapshot_id=snapshot.id,
                source="jumia_ke",
                source_listing_id=canonical_url.rsplit("-", 1)[-1].removesuffix(".html"),
                canonical_url=canonical_url,
                position_on_page=position,
                tracking_position=position,
            )
        )
    session.flush()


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


def test_category_history_rebalances_bounded_cohort_and_claims_it_first(
    session: Session,
) -> None:
    first_day = datetime(2026, 8, 26, 6, 0, tzinfo=UTC)
    now = first_day + timedelta(days=1)
    settings = _settings(capacity=10, exploration=20, category=20)
    control = sync_control(session, settings, now=first_day)
    sitemap_urls = _urls(100, 110)

    # Until category observations exist, the core lane temporarily uses that capacity.
    assert activate_candidates(session, control, sitemap_urls, now=first_day) == 10
    initial = monitoring_summary(session, control, today=first_day.date())
    assert (initial.active_core, initial.active_exploration, initial.active_category) == (8, 2, 0)

    matching_url = sitemap_urls[0]
    category_only_url = _urls(200, 201)[0]
    reserve_url = _urls(300, 301)[0]
    first_run = _crawl_run(session, first_day)
    _rank_snapshot(
        session,
        run=first_run,
        category_key="phones-tablets",
        observed_at=first_day,
        products=[(matching_url, 20), (category_only_url, 30), (reserve_url, 2)],
    )
    second_run = _crawl_run(session, now)
    _rank_snapshot(
        session,
        run=second_run,
        category_key="phones-tablets",
        observed_at=now,
        products=[(matching_url, 5), (category_only_url, 10)],
    )
    # The same product on another surface must not create a cross-category movement.
    _rank_snapshot(
        session,
        run=second_run,
        category_key="electronics",
        observed_at=now + timedelta(minutes=1),
        products=[(matching_url, 50)],
    )

    ranked = ranked_category_candidates(session, as_of=now.date(), lookback_days=7)
    matching = next(candidate for candidate in ranked if candidate.canonical_url == matching_url)
    assert matching.position_change == 15
    assert matching.category_keys == ("electronics", "phones-tablets")

    result = reconcile_category_lane(session, control, now=now, lookback_days=7)
    summary = monitoring_summary(session, control, today=now.date())

    assert result.candidate_count == 3
    assert result.desired_count == 2
    assert result.promoted_count == 1
    assert result.activated_count == 1
    assert result.retired_other_count == 1
    assert (summary.active_core, summary.active_exploration, summary.active_category) == (6, 2, 2)
    assert summary.active_total == 10
    assert summary.retired == 1
    assert set(claim_due_targets(session, planned_date=now.date(), limit=2)) == {
        matching_url,
        category_only_url,
    }

    matching_target = session.scalar(
        select(MonitoringTarget).where(MonitoringTarget.canonical_url == matching_url)
    )
    assert matching_target is not None
    assert matching_target.lane == MonitoringLane.CATEGORY
    assert matching_target.category_seen_days == 2

    # A confirmed invalid URL stays retired and the next-ranked category URL replaces it.
    matching_target.status = MonitoringTargetStatus.RETIRED
    matching_target.retired_at = now
    matching_target.retirement_reason = "http_gone"
    replacement = reconcile_category_lane(
        session,
        control,
        now=now + timedelta(minutes=2),
        lookback_days=7,
    )
    reserve_target = session.scalar(
        select(MonitoringTarget).where(MonitoringTarget.canonical_url == reserve_url)
    )

    assert replacement.activated_count == 1
    assert reserve_target is not None
    assert reserve_target.status == MonitoringTargetStatus.ACTIVE
    assert reserve_target.lane == MonitoringLane.CATEGORY
    assert matching_target.status == MonitoringTargetStatus.RETIRED
    assert matching_target.retirement_reason == "http_gone"
    assert monitoring_summary(session, control, today=now.date()).active_total == 10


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
