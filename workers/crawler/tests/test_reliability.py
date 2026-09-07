from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from jumia_scraper.models import (
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    CrawlRunStatus,
    DataQualityReport,
    ListingObservation,
    MarketplaceListing,
)
from jumia_scraper.reliability import audit_reliability_window, reliability_audit_payload
from sqlalchemy.orm import Session


def _add_complete_day(
    session: Session,
    report_date: date,
    *,
    coverage: float = 1.0,
    health_status: CrawlHealthStatus = CrawlHealthStatus.HEALTHY,
) -> None:
    first_run: CrawlRun | None = None
    for run_number, hour in enumerate((0, 8, 16)):
        scheduled_for = datetime.combine(report_date, datetime.min.time(), tzinfo=UTC) + timedelta(
            hours=hour
        )
        run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=scheduled_for,
            started_at=scheduled_for,
            ended_at=scheduled_for + timedelta(minutes=12),
            status=(
                CrawlRunStatus.SUCCEEDED
                if health_status == CrawlHealthStatus.HEALTHY
                else CrawlRunStatus.PARTIAL
            ),
            parser_version="test-v1",
            stats={
                "deployment/trigger_event": "schedule",
                "deployment/workflow_run_id": f"{report_date:%Y%m%d}{run_number}",
            },
        )
        session.add(run)
        session.flush()
        first_run = first_run or run
        session.add(
            CrawlHealthReport(
                crawl_run_id=run.id,
                source="jumia_ke",
                run_type="daily",
                status=health_status,
                algorithm_version="crawl-health-v2",
                metrics={
                    "field_completeness": {
                        "source_listing_id": 1.0,
                        "price_minor": 1.0,
                    }
                },
                reasons=[],
                created_at=scheduled_for + timedelta(minutes=12),
            )
        )

    assert first_run is not None
    listing = MarketplaceListing(
        source="jumia_ke",
        source_listing_id=f"LISTING-{report_date:%Y%m%d}",
        canonical_url=f"https://www.jumia.co.ke/item-{report_date:%Y%m%d}.html",
        first_seen_at=first_run.started_at,
        last_seen_at=first_run.started_at,
    )
    session.add(listing)
    session.flush()
    session.add(
        ListingObservation(
            observation_date=report_date,
            observation_key=f"observation-{report_date:%Y%m%d}",
            listing_id=listing.id,
            crawl_run_id=first_run.id,
            source="jumia_ke",
            observed_at=first_run.started_at,
            title="Reliability fixture",
            canonical_url=listing.canonical_url,
            category_path=["Fixtures"],
            currency="KES",
            price_minor=10_000,
            rating=Decimal("4.50"),
            review_count=10,
            stock_status="instock",
            response_sha256=f"{report_date:%Y%m%d}".zfill(64),
            parser_version="fixture-v1",
            extraction_confidence=Decimal("1.000"),
            source_payload={},
        )
    )

    session.add(
        DataQualityReport(
            source="jumia_ke",
            report_date=report_date,
            status=CrawlHealthStatus.HEALTHY,
            algorithm_version="daily-quality-v2",
            metrics={
                "cohort_coverage_rate": coverage,
                "planned_coverage_rate": coverage,
                "freshness_hours": 0.1,
                "parser_failure_count": 0,
                "missing_observation_dates": [],
            },
            category_breakdown=[],
            daily_observation_counts=[],
            reasons=[],
            generated_at=datetime.combine(
                report_date,
                datetime.max.time(),
                tzinfo=UTC,
            ),
        )
    )
    session.flush()


def test_reliability_window_passes_only_with_complete_data_and_verified_alert(
    session: Session,
) -> None:
    through = date(2026, 9, 5)
    for offset in range(7):
        _add_complete_day(session, through - timedelta(days=offset))

    audit = audit_reliability_window(
        session,
        through_date=through,
        alert_latency_minutes=4.5,
    )

    assert audit.status == "passed"
    assert audit.expected_scheduled_runs == 21
    assert audit.observed_scheduled_runs == 21
    assert audit.healthy_scheduled_runs == 21
    assert audit.scheduled_success_rate == 1.0
    assert audit.reasons == ()
    assert audit.warnings == ()
    assert reliability_audit_payload(audit)["window_end"] == "2026-09-05"


def test_reliability_window_treats_unverified_alert_delivery_as_a_warning(
    session: Session,
) -> None:
    through = date(2026, 9, 5)
    _add_complete_day(session, through)

    audit = audit_reliability_window(session, through_date=through, window_days=1)

    assert audit.status == "passed"
    assert audit.reasons == ()
    assert [warning["code"] for warning in audit.warnings] == ["alert_delivery_unverified"]


def test_reliability_window_reports_missing_days_as_collecting(session: Session) -> None:
    through = date(2026, 9, 5)
    _add_complete_day(session, through)

    audit = audit_reliability_window(
        session,
        through_date=through,
        window_days=2,
        alert_latency_minutes=5,
    )

    assert audit.status == "collecting"
    assert any(reason["code"] == "observation_date_missing" for reason in audit.reasons)
    assert any(warning["code"] == "scheduled_runs_missing" for warning in audit.warnings)
    assert any(warning["code"] == "quality_report_missing" for warning in audit.warnings)


def test_reliability_window_warns_for_low_coverage_when_collection_continues(
    session: Session,
) -> None:
    through = date(2026, 9, 5)
    _add_complete_day(session, through, coverage=0.90)

    audit = audit_reliability_window(
        session,
        through_date=through,
        window_days=1,
        alert_latency_minutes=5,
    )

    assert audit.status == "passed"
    assert audit.reasons == ()
    assert any(warning["code"] == "cohort_coverage_low" for warning in audit.warnings)
