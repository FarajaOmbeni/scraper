from __future__ import annotations

from datetime import UTC, datetime, timedelta

from jumia_scraper.autonomy import (
    activate_candidates,
    claim_due_targets,
    maybe_auto_rotate,
    monitoring_summary,
    retire_targets,
    sync_control,
)
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import MonitoringTarget, MonitoringTargetStatus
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
