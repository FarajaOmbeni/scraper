from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionReason,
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
    active_core: int
    active_exploration: int
    retired: int
    due_today: int
    target_capacity: int
    discovery_shard_offset: int
    auto_rotate_days: int
    failing_active: int

    @property
    def active_total(self) -> int:
        return self.active_core + self.active_exploration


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
            auto_rotate_days=settings.crawler_auto_rotate_days,
            last_rotation_at=now,
            updated_at=now,
        )
        session.add(control)
        session.flush()
        return control

    control.target_capacity = settings.crawler_target_capacity
    control.exploration_percent = settings.crawler_exploration_percent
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


def desired_lane_counts(control: CrawlerControl) -> tuple[int, int]:
    exploration = round(control.target_capacity * control.exploration_percent / 100)
    exploration = min(control.target_capacity, max(0, exploration))
    return control.target_capacity - exploration, exploration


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

    desired_core, desired_exploration = desired_lane_counts(control)
    core_deficit = max(0, desired_core - _active_lane_count(session, MonitoringLane.CORE))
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
            MonitoringTarget.lane,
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
        active_core=_active_lane_count(session, MonitoringLane.CORE),
        active_exploration=_active_lane_count(session, MonitoringLane.EXPLORATION),
        retired=retired,
        due_today=due,
        target_capacity=control.target_capacity,
        discovery_shard_offset=control.discovery_shard_offset,
        auto_rotate_days=control.auto_rotate_days,
        failing_active=failing_active,
    )
