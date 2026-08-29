from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from jumia_scraper.autonomy import SOURCE
from jumia_scraper.models import (
    CrawlerControl,
    CrawlHealthStatus,
    DataQualityReport,
    ListingObservation,
    MonitoringTarget,
    MonitoringTargetStatus,
    ParserFailure,
    RawArtifact,
)

QUALITY_REPORT_VERSION = "daily-quality-v2"


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _utc_bounds(report_date: date) -> tuple[datetime, datetime]:
    start = datetime.combine(report_date, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


def _category_family(path: list[str]) -> str:
    cleaned = [part.strip() for part in path if part.strip()]
    if not cleaned:
        return "Uncategorized"
    if cleaned[0].casefold() == "home" and len(cleaned) > 1:
        return cleaned[1]
    return cleaned[0]


def _database_size_bytes(session: Session) -> int | None:
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return None
    value = session.scalar(text("SELECT pg_database_size(current_database())"))
    return int(value) if value is not None else None


def _daily_counts(
    session: Session,
    *,
    report_date: date,
    window_days: int,
) -> tuple[list[dict[str, Any]], list[str]]:
    earliest = session.scalar(
        select(func.min(ListingObservation.observation_date)).where(
            ListingObservation.source == SOURCE
        )
    )
    if earliest is None:
        return [], []
    window_start = max(earliest, report_date - timedelta(days=window_days - 1))
    rows = session.execute(
        select(ListingObservation.observation_date, func.count())
        .where(
            ListingObservation.source == SOURCE,
            ListingObservation.observation_date >= window_start,
            ListingObservation.observation_date <= report_date,
        )
        .group_by(ListingObservation.observation_date)
        .order_by(ListingObservation.observation_date)
    ).all()
    counts = {row[0]: int(row[1]) for row in rows}
    output: list[dict[str, Any]] = []
    missing: list[str] = []
    day = window_start
    while day <= report_date:
        count = counts.get(day, 0)
        output.append({"date": day.isoformat(), "observations": count})
        if count == 0:
            missing.append(day.isoformat())
        day += timedelta(days=1)
    return output, missing


def _quality_status(
    *,
    planned_count: int,
    planned_coverage_rate: float | None,
    duplicate_count: int,
    freshness_hours: float | None,
) -> tuple[CrawlHealthStatus, list[dict[str, str]]]:
    status = CrawlHealthStatus.HEALTHY
    reasons: list[dict[str, str]] = []

    if planned_count == 0:
        status = CrawlHealthStatus.DEGRADED
        reasons.append(
            {"code": "no_targets_planned", "message": "No monitoring targets were planned today."}
        )
    elif planned_coverage_rate is not None and planned_coverage_rate < 0.95:
        status = (
            CrawlHealthStatus.CRITICAL
            if planned_coverage_rate < 0.50
            else CrawlHealthStatus.DEGRADED
        )
        reasons.append(
            {
                "code": "planned_coverage_low",
                "message": f"Observed {planned_coverage_rate:.1%} of targets planned so far today.",
            }
        )
    if duplicate_count:
        if status == CrawlHealthStatus.HEALTHY:
            status = CrawlHealthStatus.DEGRADED
        reasons.append(
            {
                "code": "duplicate_observations",
                "message": f"Found {duplicate_count} duplicate observation keys.",
            }
        )
    if freshness_hours is not None and freshness_hours > 26:
        status = CrawlHealthStatus.CRITICAL
        reasons.append(
            {
                "code": "observations_stale",
                "message": f"Newest observation is {freshness_hours:.1f} hours old.",
            }
        )
    return status, reasons


def generate_data_quality_report(
    session: Session,
    *,
    now: datetime,
    window_days: int = 7,
) -> DataQualityReport:
    if not 1 <= window_days <= 90:
        raise ValueError("window_days must be between 1 and 90")
    now = now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)
    report_date = now.date()
    day_start, day_end = _utc_bounds(report_date)

    control = session.get(CrawlerControl, SOURCE)
    target_capacity = control.target_capacity if control is not None else 0
    active_targets = int(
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
    active_target_urls = set(
        session.scalars(
            select(MonitoringTarget.canonical_url).where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.status == MonitoringTargetStatus.ACTIVE,
            )
        ).all()
    )
    planned_targets = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.last_planned_date == report_date,
            )
        )
        or 0
    )
    planned_target_urls = set(
        session.scalars(
            select(MonitoringTarget.canonical_url).where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.last_planned_date == report_date,
            )
        ).all()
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
    retired_today = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.retired_at >= day_start,
                MonitoringTarget.retired_at < day_end,
            )
        )
        or 0
    )
    activated_today = int(
        session.scalar(
            select(func.count())
            .select_from(MonitoringTarget)
            .where(
                MonitoringTarget.source == SOURCE,
                MonitoringTarget.activated_at >= day_start,
                MonitoringTarget.activated_at < day_end,
            )
        )
        or 0
    )

    observations = session.scalars(
        select(ListingObservation).where(
            ListingObservation.source == SOURCE,
            ListingObservation.observation_date == report_date,
        )
    ).all()
    observation_count = len(observations)
    distinct_listing_count = len({observation.listing_id for observation in observations})
    observed_target_urls = {observation.canonical_url for observation in observations}
    observed_target_urls.update(
        session.scalars(
            select(RawArtifact.requested_url)
            .join(
                ListingObservation,
                ListingObservation.raw_artifact_id == RawArtifact.id,
            )
            .where(
                ListingObservation.source == SOURCE,
                ListingObservation.observation_date == report_date,
            )
        ).all()
    )
    observed_planned_target_count = len(observed_target_urls & planned_target_urls)
    observed_active_target_count = len(observed_target_urls & active_target_urls)
    duplicate_count = observation_count - len(
        {observation.observation_key for observation in observations}
    )
    newest_observed_at = max(
        (observation.observed_at for observation in observations),
        default=None,
    )
    if newest_observed_at is not None and newest_observed_at.tzinfo is None:
        newest_observed_at = newest_observed_at.replace(tzinfo=UTC)
    freshness_hours = (
        round((now - newest_observed_at).total_seconds() / 3600, 2)
        if newest_observed_at is not None
        else None
    )

    missing_counts = {
        "brand": sum(observation.brand is None for observation in observations),
        "category": sum(not observation.category_path for observation in observations),
        "rating": sum(observation.rating is None for observation in observations),
        "review_count": sum(observation.review_count is None for observation in observations),
        "stock_status": sum(observation.stock_status is None for observation in observations),
        "exposed_stock_quantity": sum(
            observation.exposed_stock_quantity is None for observation in observations
        ),
    }
    null_rates = {
        field: _ratio(count, observation_count) for field, count in missing_counts.items()
    }
    zero_price_count = sum(observation.price_minor == 0 for observation in observations)

    categories = Counter(
        _category_family(observation.category_path) for observation in observations
    )
    category_breakdown = [
        {
            "category": category,
            "observations": count,
            "share": _ratio(count, observation_count),
        }
        for category, count in sorted(categories.items(), key=lambda item: (-item[1], item[0]))
    ]

    parser_failure_count = int(
        session.scalar(
            select(func.count())
            .select_from(ParserFailure)
            .join(RawArtifact, ParserFailure.raw_artifact_id == RawArtifact.id)
            .where(
                RawArtifact.source == SOURCE,
                ParserFailure.occurred_at >= day_start,
                ParserFailure.occurred_at < day_end,
            )
        )
        or 0
    )
    artifacts_today = session.scalars(
        select(RawArtifact).where(
            RawArtifact.source == SOURCE,
            RawArtifact.fetched_at >= day_start,
            RawArtifact.fetched_at < day_end,
        )
    ).all()
    artifact_bytes_today = sum(artifact.compressed_size for artifact in artifacts_today)
    artifact_bytes_total = int(
        session.scalar(
            select(func.sum(RawArtifact.compressed_size)).where(RawArtifact.source == SOURCE)
        )
        or 0
    )
    recent_start = day_start - timedelta(days=window_days - 1)
    recent_artifact_bytes = int(
        session.scalar(
            select(func.sum(RawArtifact.compressed_size)).where(
                RawArtifact.source == SOURCE,
                RawArtifact.fetched_at >= recent_start,
                RawArtifact.fetched_at < day_end,
            )
        )
        or 0
    )
    earliest_recent_artifact = session.scalar(
        select(func.min(RawArtifact.fetched_at)).where(
            RawArtifact.source == SOURCE,
            RawArtifact.fetched_at >= recent_start,
            RawArtifact.fetched_at < day_end,
        )
    )
    observed_artifact_days = (
        min(window_days, (report_date - earliest_recent_artifact.date()).days + 1)
        if earliest_recent_artifact is not None
        else 1
    )
    average_daily_artifact_bytes = round(recent_artifact_bytes / observed_artifact_days)
    projected_artifact_bytes = artifact_bytes_total + average_daily_artifact_bytes * 30

    daily_counts, missing_dates = _daily_counts(
        session,
        report_date=report_date,
        window_days=window_days,
    )
    total_observation_rows = int(
        session.scalar(
            select(func.count())
            .select_from(ListingObservation)
            .where(ListingObservation.source == SOURCE)
        )
        or 0
    )
    observed_window_days = max(1, len(daily_counts))
    recent_observation_rows = sum(int(entry["observations"]) for entry in daily_counts)
    average_daily_observation_rows = round(recent_observation_rows / observed_window_days)
    projected_observation_rows = total_observation_rows + average_daily_observation_rows * 30
    database_size_bytes = _database_size_bytes(session)
    previous_report = session.scalar(
        select(DataQualityReport)
        .where(
            DataQualityReport.source == SOURCE,
            DataQualityReport.report_date < report_date,
        )
        .order_by(DataQualityReport.report_date.desc(), DataQualityReport.generated_at.desc())
        .limit(1)
    )
    projected_database_size: int | None = None
    if database_size_bytes is not None and previous_report is not None:
        previous_size = previous_report.metrics.get("database_size_bytes")
        elapsed_days = (report_date - previous_report.report_date).days
        if isinstance(previous_size, int) and elapsed_days > 0:
            daily_growth = max(0, database_size_bytes - previous_size) / elapsed_days
            projected_database_size = database_size_bytes + round(daily_growth * 30)

    planned_coverage_rate = _ratio(observed_planned_target_count, planned_targets)
    cohort_coverage_rate = _ratio(observed_active_target_count, active_targets)
    status, reasons = _quality_status(
        planned_count=planned_targets,
        planned_coverage_rate=planned_coverage_rate,
        duplicate_count=duplicate_count,
        freshness_hours=freshness_hours,
    )
    if missing_dates:
        if status == CrawlHealthStatus.HEALTHY:
            status = CrawlHealthStatus.DEGRADED
        reasons.append(
            {
                "code": "observation_gap",
                "message": f"Missing observations on {', '.join(missing_dates)}.",
            }
        )

    metrics: dict[str, Any] = {
        "target_capacity": target_capacity,
        "active_target_count": active_targets,
        "planned_target_count": planned_targets,
        "observation_count": observation_count,
        "distinct_listing_count": distinct_listing_count,
        "observed_planned_target_count": observed_planned_target_count,
        "observed_active_target_count": observed_active_target_count,
        "planned_coverage_rate": planned_coverage_rate,
        "cohort_coverage_rate": cohort_coverage_rate,
        "duplicate_observation_count": duplicate_count,
        "parser_failure_count": parser_failure_count,
        "zero_price_count": zero_price_count,
        "null_rates": null_rates,
        "failing_active_target_count": failing_active,
        "retired_target_count_today": retired_today,
        "activated_target_count_today": activated_today,
        "newest_observed_at": newest_observed_at.isoformat() if newest_observed_at else None,
        "freshness_hours": freshness_hours,
        "missing_observation_dates": missing_dates,
        "total_observation_rows": total_observation_rows,
        "average_daily_observation_rows": average_daily_observation_rows,
        "projected_observation_rows_after_30_days": projected_observation_rows,
        "database_size_bytes": database_size_bytes,
        "projected_database_size_after_30_days": projected_database_size,
        "tracked_artifact_count_today": len(artifacts_today),
        "tracked_artifact_bytes_today": artifact_bytes_today,
        "tracked_artifact_bytes_total": artifact_bytes_total,
        "projected_artifact_bytes_after_30_days": projected_artifact_bytes,
    }
    report = DataQualityReport(
        source=SOURCE,
        report_date=report_date,
        status=status,
        algorithm_version=QUALITY_REPORT_VERSION,
        metrics=metrics,
        category_breakdown=category_breakdown,
        daily_observation_counts=daily_counts,
        reasons=reasons,
        generated_at=now,
    )
    session.add(report)
    session.flush()
    return report
