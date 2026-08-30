from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from jumia_scraper.models import (
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    CrawlRunStatus,
    DataQualityReport,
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
    assert reliability_audit_payload(audit)["window_end"] == "2026-09-05"


def test_reliability_window_requires_recipient_confirmed_alert_latency(
    session: Session,
) -> None:
    through = date(2026, 9, 5)
    _add_complete_day(session, through)

    audit = audit_reliability_window(session, through_date=through, window_days=1)

    assert audit.status == "failed"
    assert [reason["code"] for reason in audit.reasons] == ["alert_delivery_unverified"]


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
    assert any(reason["code"] == "scheduled_runs_missing" for reason in audit.reasons)
    assert any(reason["code"] == "quality_report_missing" for reason in audit.reasons)


def test_reliability_window_fails_a_complete_low_coverage_window(session: Session) -> None:
    through = date(2026, 9, 5)
    _add_complete_day(session, through, coverage=0.90)

    audit = audit_reliability_window(
        session,
        through_date=through,
        window_days=1,
        alert_latency_minutes=5,
    )

    assert audit.status == "failed"
    assert any(reason["code"] == "cohort_coverage_low" for reason in audit.reasons)
