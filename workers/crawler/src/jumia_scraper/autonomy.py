from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionReason,
    CategoryRankObservation,
    CategoryRankSnapshot,
    CrawlerControl,
    MonitoringLane,
    MonitoringTarget,
    MonitoringTargetStatus,
    RawArtifact,
)

SOURCE = "jumia_ke"
ResetScope = Literal["exploration", "all"]


@dataclass(frozen=True, slots=True)
class MonitoringSummary:
    active_category: int
    active_core: int
    active_exploration: int
    retired: int
    due_today: int
    target_capacity: int
    discovery_shard_offset: int
    auto_rotate_days: int
    failing_active: int
    category_target_count: int
    category_overlap_count: int

    @property
    def active_total(self) -> int:
        return self.active_category + self.active_core + self.active_exploration


@dataclass(frozen=True, slots=True)
class CategoryMonitoringCandidate:
    canonical_url: str
    source_listing_id: str
    category_keys: tuple[str, ...]
    first_seen_at: datetime
    last_seen_at: datetime
    seen_days: int
    best_position: int
    latest_position: int
    position_change: int
    priority_score: int


@dataclass(frozen=True, slots=True)
class CategoryLaneReconciliation:
    candidate_count: int
    desired_count: int
    active_count: int
    activated_count: int
    promoted_count: int
    reactivated_count: int
    retired_category_count: int
    retired_other_count: int


@dataclass(frozen=True, slots=True)
class TargetReconciliation:
    checked: int
    succeeded: int
    failed: int
    retired: int


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def sync_control(
    session: Session,
    settings: CrawlerSettings,
    *,
    now: datetime,
) -> CrawlerControl:
    control = session.get(CrawlerControl, SOURCE)
    if control is None:
        control = CrawlerControl(
            source=SOURCE,
            discovery_shard_offset=0,
            target_capacity=settings.crawler_target_capacity,
            exploration_percent=settings.crawler_exploration_percent,
            category_percent=settings.crawler_category_percent,
            auto_rotate_days=settings.crawler_auto_rotate_days,
            last_rotation_at=now,
            updated_at=now,
        )
        session.add(control)
        session.flush()
        return control

    control.target_capacity = settings.crawler_target_capacity
    control.exploration_percent = settings.crawler_exploration_percent
    control.category_percent = settings.crawler_category_percent
    control.auto_rotate_days = settings.crawler_auto_rotate_days
    control.updated_at = now
    session.flush()
    return control


def _active_lane_count(session: Session, lane: MonitoringLane) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
                MonitoringTarget.lane == lane,
            )
        )
        or 0
    )


def desired_lane_counts(control: CrawlerControl) -> tuple[int, int, int]:
    exploration = round(control.target_capacity * control.exploration_percent / 100)
    exploration = min(control.target_capacity, max(0, exploration))
    category = round(control.target_capacity * control.category_percent / 100)
    category = min(control.target_capacity - exploration, max(0, category))
    return control.target_capacity - exploration - category, exploration, category


def _absolute_position(rank: CategoryRankObservation) -> int:
    """Position across collected pages; legacy page-1 rows have only their page position."""
    return rank.absolute_position if rank.absolute_position is not None else rank.position_on_page


def ranked_category_candidates(
    session: Session,
    *,
    as_of: date,
    lookback_days: int,
) -> list[CategoryMonitoringCandidate]:
    """Rank product URLs without mixing position movement across category surfaces."""
    if not 1 <= lookback_days <= 90:
        raise ValueError("lookback_days must be between 1 and 90")
    window_start = as_of - timedelta(days=lookback_days - 1)
    rows = session.execute(
        select(CategoryRankObservation, CategoryRankSnapshot)
        .join(CategoryRankSnapshot, CategoryRankObservation.snapshot_id == CategoryRankSnapshot.id)
        .where(
            CategoryRankObservation.source == SOURCE,
            CategoryRankSnapshot.observation_date >= window_start,
            CategoryRankSnapshot.observation_date <= as_of,
        )
        .order_by(
            CategoryRankObservation.canonical_url,
            CategoryRankSnapshot.category_key,
            CategoryRankSnapshot.observed_at,
        )
    ).all()
    by_url_and_category: dict[
        tuple[str, str], list[tuple[CategoryRankObservation, CategoryRankSnapshot]]
    ] = defaultdict(list)
    for rank, snapshot in rows:
        by_url_and_category[(rank.canonical_url, snapshot.category_key)].append((rank, snapshot))

    category_rows_by_url: dict[
        str, list[tuple[str, list[tuple[CategoryRankObservation, CategoryRankSnapshot]]]]
    ] = defaultdict(list)
    for (url, category_key), category_rows in by_url_and_category.items():
        category_rows_by_url[url].append((category_key, category_rows))

    candidates: list[CategoryMonitoringCandidate] = []
    for url, grouped_categories in category_rows_by_url.items():
        all_rows = [row for _, category_rows in grouped_categories for row in category_rows]
        first_seen_at = min(snapshot.observed_at for _, snapshot in all_rows)
        last_rank, last_snapshot = max(all_rows, key=lambda row: row[1].observed_at)
        seen_dates = {snapshot.observation_date for _, snapshot in all_rows}
        latest_positions = [
            _absolute_position(max(category_rows, key=lambda row: row[1].observed_at)[0])
            for _, category_rows in grouped_categories
        ]
        movements = [
            _absolute_position(category_rows[0][0]) - _absolute_position(category_rows[-1][0])
            for _, category_rows in grouped_categories
        ]
        best_position = min(_absolute_position(rank) for rank, _ in all_rows)
        latest_position = min(latest_positions)
        position_change = max(movements)
        category_keys = tuple(sorted(category_key for category_key, _ in grouped_categories))
        priority_score = (
            min(len(seen_dates), 90) * 100_000
            + (301 - latest_position) * 1_000
            + max(-100, min(100, position_change)) * 10
            + len(category_keys)
        )
        candidates.append(
            CategoryMonitoringCandidate(
                canonical_url=url,
                source_listing_id=last_rank.source_listing_id,
                category_keys=category_keys,
                first_seen_at=first_seen_at,
                last_seen_at=last_snapshot.observed_at,
                seen_days=len(seen_dates),
                best_position=best_position,
                latest_position=latest_position,
                position_change=position_change,
                priority_score=priority_score,
            )
        )
    return sorted(
        candidates,
        key=lambda candidate: (
            -candidate.priority_score,
            -_aware_utc(candidate.last_seen_at).timestamp(),
            candidate.canonical_url,
        ),
    )


def _apply_category_evidence(
    target: MonitoringTarget,
    candidate: CategoryMonitoringCandidate,
) -> None:
    target.category_source_listing_id = candidate.source_listing_id
    target.category_keys = list(candidate.category_keys)
    target.category_first_seen_at = candidate.first_seen_at
    target.category_last_seen_at = candidate.last_seen_at
    target.category_seen_days = candidate.seen_days
    target.category_best_position = candidate.best_position
    target.category_latest_position = candidate.latest_position
    target.category_position_change = candidate.position_change
    target.category_priority_score = candidate.priority_score


def _retire_lane_surplus(
    session: Session,
    *,
    lane: MonitoringLane,
    desired_count: int,
    now: datetime,
) -> int:
    surplus = max(0, _active_lane_count(session, lane) - desired_count)
    if surplus == 0:
        return 0
    targets = session.scalars(
        select(MonitoringTarget)
        .where(
            MonitoringTarget.source == SOURCE,
            MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
            MonitoringTarget.lane == lane,
        )
        .order_by(
            MonitoringTarget.last_success_at.is_(None).desc(),
            MonitoringTarget.activated_at.desc(),
            MonitoringTarget.canonical_url,
        )
        .limit(surplus)
    ).all()
    for target in targets:
        target.status = MonitoringTargetStatus.RETIRED
        target.retired_at = now
        target.retirement_reason = "category_lane_rebalance"
    return len(targets)


def reconcile_category_lane(
    session: Session,
    control: CrawlerControl,
    *,
    now: datetime,
    lookback_days: int,
) -> CategoryLaneReconciliation:
    candidates = ranked_category_candidates(
        session,
        as_of=now.date(),
        lookback_days=lookback_days,
    )
    desired_core, desired_exploration, desired_category = desired_lane_counts(control)
    targets = {
        target.canonical_url: target
        for target in session.scalars(
            select(MonitoringTarget).where(MonitoringTarget.source == SOURCE)
        ).all()
    }
    reactivatable_reasons = {"category_lane_rebalance", "category_priority_replaced"}
    eligible = [
        candidate
        for candidate in candidates
        if (target := targets.get(candidate.canonical_url)) is None
        or target.status == MonitoringTargetStatus.ACTIVE
        or target.retirement_reason in reactivatable_reasons
    ]
    selected = eligible[:desired_category]
    selected_urls = {candidate.canonical_url for candidate in selected}

    for candidate in candidates:
        target = targets.get(candidate.canonical_url)
        if target is not None:
            _apply_category_evidence(target, candidate)

    retired_category = 0
    active_category_targets = session.scalars(
        select(MonitoringTarget).where(
            MonitoringTarget.source == SOURCE,
            MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
            MonitoringTarget.lane == MonitoringLane.CATEGORY,
        )
    ).all()
    for target in active_category_targets:
        if target.canonical_url not in selected_urls:
            target.status = MonitoringTargetStatus.RETIRED
            target.retired_at = now
            target.retirement_reason = "category_priority_replaced"
            retired_category += 1

    activated = 0
    promoted = 0
    reactivated = 0
    for candidate in selected:
        target = targets.get(candidate.canonical_url)
        if target is None:
            target = MonitoringTarget(
                source=SOURCE,
                canonical_url=candidate.canonical_url,
                lane=MonitoringLane.CATEGORY,
                status=MonitoringTargetStatus.ACTIVE,
                discovered_at=candidate.first_seen_at,
                activated_at=now,
            )
            _apply_category_evidence(target, candidate)
            session.add(target)
            targets[candidate.canonical_url] = target
            activated += 1
        elif target.status == MonitoringTargetStatus.RETIRED:
            target.status = MonitoringTargetStatus.ACTIVE
            target.lane = MonitoringLane.CATEGORY
            target.activated_at = now
            target.last_planned_date = None
            target.retired_at = None
            target.retirement_reason = None
            target.consecutive_failures = 0
            reactivated += 1
        elif target.lane != MonitoringLane.CATEGORY:
            target.lane = MonitoringLane.CATEGORY
            promoted += 1
        _apply_category_evidence(target, candidate)

    session.flush()
    active_category = _active_lane_count(session, MonitoringLane.CATEGORY)
    effective_core = desired_core + max(0, desired_category - active_category)
    retired_other = _retire_lane_surplus(
        session,
        lane=MonitoringLane.CORE,
        desired_count=effective_core,
        now=now,
    ) + _retire_lane_surplus(
        session,
        lane=MonitoringLane.EXPLORATION,
        desired_count=desired_exploration,
        now=now,
    )
    session.flush()
    return CategoryLaneReconciliation(
        candidate_count=len(candidates),
        desired_count=desired_category,
        active_count=active_category,
        activated_count=activated,
        promoted_count=promoted,
        reactivated_count=reactivated,
        retired_category_count=retired_category,
        retired_other_count=retired_other,
    )


def active_deficit(session: Session, control: CrawlerControl) -> int:
    active = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
            )
        )
        or 0
    )
    return max(0, control.target_capacity - active)


def maybe_auto_rotate(
    session: Session,
    control: CrawlerControl,
    *,
    now: datetime,
) -> int:
    if control.auto_rotate_days == 0:
        return 0
    due_at = _aware_utc(control.last_rotation_at) + timedelta(days=control.auto_rotate_days)
    if now < due_at:
        return 0
    retired = retire_targets(
        session,
        scope="exploration",
        now=now,
        reason="scheduled_rotation",
    )
    control.last_rotation_at = now
    control.updated_at = now
    session.flush()
    return retired


def retire_targets(
    session: Session,
    *,
    scope: ResetScope,
    now: datetime,
    reason: str = "manual_reset",
) -> int:
    conditions = [
        MonitoringTarget.source == SOURCE,
        MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
    ]
    if scope == "exploration":
        conditions.append(MonitoringTarget.lane == MonitoringLane.EXPLORATION)
    targets = session.scalars(select(MonitoringTarget).where(*conditions)).all()
    for target in targets:
        target.status = MonitoringTargetStatus.RETIRED
        target.retired_at = now
        target.retirement_reason = reason
    control = session.get(CrawlerControl, SOURCE)
    if control is not None:
        control.last_rotation_at = now
        control.updated_at = now
    session.flush()
    return len(targets)


def reconcile_healthy_run_targets(
    session: Session,
    *,
    crawl_run_id: str,
    claimed_urls: list[str],
    failure_threshold: int,
    now: datetime,
) -> TargetReconciliation:
    """Apply target outcomes only after the run has passed the global health gate."""
    if not claimed_urls:
        return TargetReconciliation(checked=0, succeeded=0, failed=0, retired=0)

    try:
        run_id = uuid.UUID(crawl_run_id)
    except ValueError:
        return TargetReconciliation(checked=0, succeeded=0, failed=0, retired=0)

    targets = {
        target.canonical_url: target
        for target in session.scalars(
            select(MonitoringTarget).where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
                MonitoringTarget.canonical_url.in_(claimed_urls),
            )
        ).all()
    }
    artifacts_by_target: dict[str, RawArtifact] = {}
    artifacts = session.scalars(
        select(RawArtifact)
        .where(
            RawArtifact.crawl_run_id == run_id,
            RawArtifact.source == SOURCE,
            RawArtifact.requested_url.in_(claimed_urls),
        )
        .order_by(RawArtifact.fetched_at)
    ).all()
    for artifact in artifacts:
        artifacts_by_target[artifact.requested_url] = artifact

    succeeded = 0
    failed = 0
    retired = 0
    for url, artifact in artifacts_by_target.items():
        target = targets.get(url)
        if target is None:
            continue
        target.last_checked_at = artifact.fetched_at
        if artifact.retention_reason != ArtifactRetentionReason.PARSE_FAILURE:
            target.consecutive_failures = 0
            target.last_success_at = artifact.fetched_at
            succeeded += 1
            continue

        failed += 1
        target.last_failure_at = artifact.fetched_at
        target.consecutive_failures += 1
        retirement_reason: str | None = None
        if artifact.http_status in {404, 410}:
            retirement_reason = "http_gone"
        elif artifact.response_url != artifact.requested_url:
            retirement_reason = "invalid_redirect"
        elif target.consecutive_failures >= failure_threshold:
            retirement_reason = "repeated_parse_failure"

        if retirement_reason is not None:
            target.status = MonitoringTargetStatus.RETIRED
            target.retired_at = now
            target.retirement_reason = retirement_reason
            retired += 1

    session.flush()
    return TargetReconciliation(
        checked=len(artifacts_by_target),
        succeeded=succeeded,
        failed=failed,
        retired=retired,
    )


def activate_candidates(
    session: Session,
    control: CrawlerControl,
    candidates: list[str],
    *,
    now: datetime,
) -> int:
    if not candidates:
        return 0
    previously_seen = set(
        session.scalars(
            select(MonitoringTarget.canonical_url).where(MonitoringTarget.source == SOURCE)
        ).all()
    )
    unique_new = set(candidates) - previously_seen
    ordered = sorted(
        unique_new,
        key=lambda url: hashlib.sha256(f"{SOURCE}\x1f{url}".encode()).digest(),
    )

    desired_core, desired_exploration, desired_category = desired_lane_counts(control)
    category_deficit = max(
        0, desired_category - _active_lane_count(session, MonitoringLane.CATEGORY)
    )
    core_deficit = max(
        0,
        desired_core + category_deficit - _active_lane_count(session, MonitoringLane.CORE),
    )
    exploration_deficit = max(
        0,
        desired_exploration - _active_lane_count(session, MonitoringLane.EXPLORATION),
    )
    added = 0
    for lane, deficit in (
        (MonitoringLane.CORE, core_deficit),
        (MonitoringLane.EXPLORATION, exploration_deficit),
    ):
        for _ in range(deficit):
            if not ordered:
                break
            session.add(
                MonitoringTarget(
                    source=SOURCE,
                    canonical_url=ordered.pop(),
                    lane=lane,
                    status=MonitoringTargetStatus.ACTIVE,
                    discovered_at=now,
                    activated_at=now,
                )
            )
            added += 1
    session.flush()
    return added


def advance_discovery_shard(control: CrawlerControl, *, amount: int, now: datetime) -> None:
    control.discovery_shard_offset += amount
    control.updated_at = now


def claim_due_targets(
    session: Session,
    *,
    planned_date: date,
    limit: int,
) -> list[str]:
    targets = session.scalars(
        select(MonitoringTarget)
        .where(
            MonitoringTarget.source == SOURCE,
            MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
            or_(
                MonitoringTarget.last_planned_date.is_(None),
                MonitoringTarget.last_planned_date < planned_date,
            ),
        )
        .order_by(
            case(
                (MonitoringTarget.lane == MonitoringLane.CATEGORY, 0),
                (MonitoringTarget.lane == MonitoringLane.CORE, 1),
                else_=2,
            ),
            func.coalesce(MonitoringTarget.category_priority_score, -1).desc(),
            MonitoringTarget.activated_at,
            MonitoringTarget.canonical_url,
        )
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for target in targets:
        target.last_planned_date = planned_date
    session.flush()
    return [target.canonical_url for target in targets]


def release_claimed_targets(
    session: Session,
    urls: list[str],
    *,
    planned_date: date,
) -> int:
    if not urls:
        return 0
    targets = session.scalars(
        select(MonitoringTarget).where(
            MonitoringTarget.source == SOURCE,
            MonitoringTarget.canonical_url.in_(urls),
            MonitoringTarget.last_planned_date == planned_date,
        )
    ).all()
    for target in targets:
        target.last_planned_date = None
    session.flush()
    return len(targets)


def monitoring_summary(
    session: Session,
    control: CrawlerControl,
    *,
    today: date,
) -> MonitoringSummary:
    retired = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.RETIRED,
            )
        )
        or 0
    )
    failing_active = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
                MonitoringTarget.consecutive_failures > 0,
            )
        )
        or 0
    )
    due = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
                or_(
                    MonitoringTarget.last_planned_date.is_(None),
                    MonitoringTarget.last_planned_date < today,
                ),
            )
        )
        or 0
    )
    return MonitoringSummary(
        active_category=_active_lane_count(session, MonitoringLane.CATEGORY),
        active_core=_active_lane_count(session, MonitoringLane.CORE),
        active_exploration=_active_lane_count(session, MonitoringLane.EXPLORATION),
        retired=retired,
        due_today=due,
        target_capacity=control.target_capacity,
        discovery_shard_offset=control.discovery_shard_offset,
        auto_rotate_days=control.auto_rotate_days,
        failing_active=failing_active,
        category_target_count=int(
            session.scalar(
                select(func.count())
                .select_from(MonitoringTarget)
                .where(
                    MonitoringTarget.source == SOURCE,
                    MonitoringTarget.category_seen_days > 0,
                )
            )
            or 0
        ),
        category_overlap_count=int(
            session.scalar(
                select(func.count())
                .select_from(MonitoringTarget)
                .where(
                    MonitoringTarget.source == SOURCE,
                    MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
                    MonitoringTarget.category_seen_days > 0,
                    MonitoringTarget.last_success_at.is_not(None),
                )
            )
            or 0
        ),
    )
