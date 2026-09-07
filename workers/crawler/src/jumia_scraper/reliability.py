from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.models import (
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    DataQualityReport,
    ListingObservation,
    MarketplaceListing,
)

SOURCE = "jumia_ke"


@dataclass(frozen=True, slots=True)
class ReliabilityDay:
    report_date: date
    observation_count: int
    scheduled_run_count: int
    healthy_scheduled_run_count: int
    cohort_coverage_rate: float | None
    planned_coverage_rate: float | None
    freshness_hours: float | None
    parser_failure_count: int | None
    minimum_listing_id_completeness: float | None
    minimum_price_completeness: float | None
    reasons: tuple[dict[str, str], ...]
    warnings: tuple[dict[str, str], ...]


@dataclass(frozen=True, slots=True)
class ReliabilityAudit:
    status: str
    window_start: date
    window_end: date
    expected_scheduled_runs: int
    observed_scheduled_runs: int
    healthy_scheduled_runs: int
    scheduled_success_rate: float
    alert_latency_minutes: float | None
    days: tuple[ReliabilityDay, ...]
    reasons: tuple[dict[str, str], ...]
    warnings: tuple[dict[str, str], ...]


def _aware_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _optional_float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _optional_int(value: object) -> int | None:
    return int(value) if isinstance(value, (int, float)) else None


def audit_reliability_window(
    session: Session,
    *,
    through_date: date,
    window_days: int = 7,
    expected_runs_per_day: int = 3,
    minimum_coverage_rate: float = 0.95,
    minimum_required_field_completeness: float = 0.99,
    alert_latency_minutes: float | None = None,
) -> ReliabilityAudit:
    if not 1 <= window_days <= 30:
        raise ValueError("window_days must be between 1 and 30")
    if not 1 <= expected_runs_per_day <= 24:
        raise ValueError("expected_runs_per_day must be between 1 and 24")
    if not 0 <= minimum_coverage_rate <= 1:
        raise ValueError("minimum_coverage_rate must be between 0 and 1")
    if not 0 <= minimum_required_field_completeness <= 1:
        raise ValueError("minimum_required_field_completeness must be between 0 and 1")
    if alert_latency_minutes is not None and alert_latency_minutes < 0:
        raise ValueError("alert_latency_minutes cannot be negative")

    window_start = through_date - timedelta(days=window_days - 1)
    start_at = datetime.combine(window_start, time.min, tzinfo=UTC)
    end_at = datetime.combine(through_date + timedelta(days=1), time.min, tzinfo=UTC)

    observation_rows = session.execute(
        select(
            ListingObservation.observation_date,
            ListingObservation.observed_at,
            ListingObservation.price_minor,
            MarketplaceListing.source_listing_id,
        )
        .join(MarketplaceListing, MarketplaceListing.id == ListingObservation.listing_id)
        .where(
            ListingObservation.source == SOURCE,
            ListingObservation.observation_date >= window_start,
            ListingObservation.observation_date <= through_date,
        )
        .order_by(ListingObservation.observation_date, ListingObservation.observed_at)
    ).all()
    observations_by_date: dict[date, list[tuple[datetime, int, str]]] = {}
    for observation_date, observed_at, price_minor, source_listing_id in observation_rows:
        observations_by_date.setdefault(observation_date, []).append(
            (observed_at, int(price_minor), source_listing_id)
        )

    health_reports = session.scalars(
        select(CrawlHealthReport)
        .join(CrawlRun, CrawlHealthReport.crawl_run_id == CrawlRun.id)
        .where(
            CrawlHealthReport.source == SOURCE,
            CrawlHealthReport.run_type == "daily",
            CrawlRun.scheduled_for >= start_at,
            CrawlRun.scheduled_for < end_at,
        )
        .order_by(CrawlRun.scheduled_for)
    ).all()
    scheduled_by_date: dict[date, list[CrawlHealthReport]] = {}
    for report in health_reports:
        if report.crawl_run.stats.get("deployment/trigger_event") != "schedule":
            continue
        scheduled_date = _aware_utc(report.crawl_run.scheduled_for).date()
        scheduled_by_date.setdefault(scheduled_date, []).append(report)

    quality_reports = session.scalars(
        select(DataQualityReport)
        .where(
            DataQualityReport.source == SOURCE,
            DataQualityReport.report_date >= window_start,
            DataQualityReport.report_date <= through_date,
        )
        .order_by(DataQualityReport.report_date, DataQualityReport.generated_at.desc())
    ).all()
    latest_quality_by_date: dict[date, DataQualityReport] = {}
    for report in quality_reports:
        latest_quality_by_date.setdefault(report.report_date, report)

    days: list[ReliabilityDay] = []
    overall_reasons: list[dict[str, str]] = []
    overall_warnings: list[dict[str, str]] = []
    day = window_start
    while day <= through_date:
        scheduled = scheduled_by_date.get(day, [])
        quality = latest_quality_by_date.get(day)
        observations = observations_by_date.get(day, [])
        reasons: list[dict[str, str]] = []
        warnings: list[dict[str, str]] = []

        if len(scheduled) < expected_runs_per_day:
            warnings.append(
                {
                    "code": "scheduled_runs_missing",
                    "message": (
                        f"{day.isoformat()} has {len(scheduled)} recorded scheduled run(s); "
                        f"expected {expected_runs_per_day}."
                    ),
                }
            )
        unhealthy_count = sum(report.status != CrawlHealthStatus.HEALTHY for report in scheduled)
        if unhealthy_count:
            warnings.append(
                {
                    "code": "scheduled_run_unhealthy",
                    "message": (
                        f"{day.isoformat()} has {unhealthy_count} unhealthy scheduled run(s)."
                    ),
                }
            )

        observation_count = len(observations)
        if not observations:
            freshness = None
            listing_id_completeness = None
            price_completeness = None
            reasons.append(
                {
                    "code": "observation_date_missing",
                    "message": f"{day.isoformat()} has no stored marketplace observations.",
                }
            )
        else:
            newest_observed_at = max(_aware_utc(row[0]) for row in observations)
            day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=UTC)
            freshness = max(0.0, (day_end - newest_observed_at).total_seconds() / 3600)
            valid_listing_ids = sum(bool(row[2].strip()) for row in observations)
            valid_prices = sum(row[1] > 0 for row in observations)
            listing_id_completeness = valid_listing_ids / observation_count
            price_completeness = valid_prices / observation_count
            if freshness > 26:
                reasons.append(
                    {
                        "code": "freshness_gate_failed",
                        "message": (
                            f"{day.isoformat()} ended with observations {freshness:.2f} hours old; "
                            "maximum is 26."
                        ),
                    }
                )
            for field_name, completeness in (
                ("source_listing_id", listing_id_completeness),
                ("price_minor", price_completeness),
            ):
                if completeness < minimum_required_field_completeness:
                    reasons.append(
                        {
                            "code": "required_field_completeness_low",
                            "message": (
                                f"{day.isoformat()} {field_name} completeness is "
                                f"{completeness:.1%}; minimum is "
                                f"{minimum_required_field_completeness:.1%}."
                            ),
                        }
                    )

        if quality is None:
            cohort_coverage = None
            planned_coverage = None
            parser_failures = None
            warnings.append(
                {
                    "code": "quality_report_missing",
                    "message": (
                        f"{day.isoformat()} has no daily data-quality report; continuity was "
                        "verified from stored observations."
                    ),
                }
            )
        else:
            cohort_coverage = _optional_float(quality.metrics.get("cohort_coverage_rate"))
            planned_coverage = _optional_float(quality.metrics.get("planned_coverage_rate"))
            parser_failures = _optional_int(quality.metrics.get("parser_failure_count"))
            if cohort_coverage is None or cohort_coverage < minimum_coverage_rate:
                warnings.append(
                    {
                        "code": "cohort_coverage_low",
                        "message": (
                            f"{day.isoformat()} cohort coverage is "
                            f"{cohort_coverage if cohort_coverage is not None else 'unknown'}; "
                            f"minimum is {minimum_coverage_rate:.1%}."
                        ),
                    }
                )
            if parser_failures:
                warnings.append(
                    {
                        "code": "parser_failures",
                        "message": (
                            f"{day.isoformat()} reports {parser_failures} parser failure(s)."
                        ),
                    }
                )
            missing_dates = quality.metrics.get("missing_observation_dates")
            if isinstance(missing_dates, list) and missing_dates:
                warnings.append(
                    {
                        "code": "observation_gap",
                        "message": f"{day.isoformat()} reports historical gaps outside this check.",
                    }
                )

        days.append(
            ReliabilityDay(
                report_date=day,
                observation_count=observation_count,
                scheduled_run_count=len(scheduled),
                healthy_scheduled_run_count=sum(
                    report.status == CrawlHealthStatus.HEALTHY for report in scheduled
                ),
                cohort_coverage_rate=cohort_coverage,
                planned_coverage_rate=planned_coverage,
                freshness_hours=freshness,
                parser_failure_count=parser_failures,
                minimum_listing_id_completeness=listing_id_completeness,
                minimum_price_completeness=price_completeness,
                reasons=tuple(reasons),
                warnings=tuple(warnings),
            )
        )
        overall_reasons.extend(reasons)
        overall_warnings.extend(warnings)
        day += timedelta(days=1)

    expected_runs = window_days * expected_runs_per_day
    observed_runs = sum(item.scheduled_run_count for item in days)
    healthy_runs = sum(item.healthy_scheduled_run_count for item in days)
    success_rate = (
        round(min(healthy_runs, expected_runs) / expected_runs, 4) if expected_runs else 0.0
    )
    if success_rate < 0.98:
        overall_warnings.append(
            {
                "code": "scheduled_success_rate_low",
                "message": (f"Healthy scheduled-run rate is {success_rate:.1%}; minimum is 98.0%."),
            }
        )

    if alert_latency_minutes is None:
        overall_warnings.append(
            {
                "code": "alert_delivery_unverified",
                "message": (
                    "Controlled workflow alert delivery has not been timed; this does not block "
                    "collection continuity."
                ),
            }
        )
    elif alert_latency_minutes > 30:
        overall_warnings.append(
            {
                "code": "alert_delivery_slow",
                "message": (
                    f"Controlled workflow alert delivery took {alert_latency_minutes:.1f} minutes."
                ),
            }
        )

    collecting_codes = {"observation_date_missing"}
    status = (
        "passed"
        if not overall_reasons
        else "collecting"
        if any(reason["code"] in collecting_codes for reason in overall_reasons)
        else "failed"
    )
    return ReliabilityAudit(
        status=status,
        window_start=window_start,
        window_end=through_date,
        expected_scheduled_runs=expected_runs,
        observed_scheduled_runs=observed_runs,
        healthy_scheduled_runs=healthy_runs,
        scheduled_success_rate=success_rate,
        alert_latency_minutes=alert_latency_minutes,
        days=tuple(days),
        reasons=tuple(overall_reasons),
        warnings=tuple(overall_warnings),
    )


def reliability_audit_payload(audit: ReliabilityAudit) -> dict[str, Any]:
    return {
        "status": audit.status,
        "window_start": audit.window_start.isoformat(),
        "window_end": audit.window_end.isoformat(),
        "expected_scheduled_runs": audit.expected_scheduled_runs,
        "observed_scheduled_runs": audit.observed_scheduled_runs,
        "healthy_scheduled_runs": audit.healthy_scheduled_runs,
        "scheduled_success_rate": audit.scheduled_success_rate,
        "alert_latency_minutes": audit.alert_latency_minutes,
        "days": [
            {
                "report_date": day.report_date.isoformat(),
                "observation_count": day.observation_count,
                "scheduled_run_count": day.scheduled_run_count,
                "healthy_scheduled_run_count": day.healthy_scheduled_run_count,
                "cohort_coverage_rate": day.cohort_coverage_rate,
                "planned_coverage_rate": day.planned_coverage_rate,
                "freshness_hours": day.freshness_hours,
                "parser_failure_count": day.parser_failure_count,
                "minimum_listing_id_completeness": day.minimum_listing_id_completeness,
                "minimum_price_completeness": day.minimum_price_completeness,
                "reasons": list(day.reasons),
                "warnings": list(day.warnings),
            }
            for day in audit.days
        ],
        "reasons": list(audit.reasons),
        "warnings": list(audit.warnings),
    }
