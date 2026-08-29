from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from jumia_scraper.autonomy import activate_candidates, claim_due_targets, sync_control
from jumia_scraper.cli import append_data_quality_summary
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    CrawlHealthStatus,
    CrawlRun,
    DataQualityReport,
    MonitoringLane,
    MonitoringTarget,
    MonitoringTargetStatus,
    ParserFailure,
    RawArtifact,
)
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.persistence import persist_observation
from jumia_scraper.reporting import generate_data_quality_report
from sqlalchemy.orm import Session

FIXTURES = Path(__file__).parent / "fixtures"


def test_daily_report_tracks_coverage_categories_quality_and_storage(
    session: Session,
    tmp_path: Path,
) -> None:
    now = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)
    settings = CrawlerSettings(
        crawler_target_capacity=4,
        crawler_exploration_percent=0,
    )
    control = sync_control(session, settings, now=now)
    urls = [f"https://www.jumia.co.ke/product-{number}.html" for number in range(4)]
    activate_candidates(session, control, urls, now=now)
    assert len(claim_due_targets(session, planned_date=now.date(), limit=4)) == 4

    run = CrawlRun(
        source="jumia_ke",
        run_type="daily",
        scheduled_for=now,
        parser_version="test-v1",
    )
    session.add(run)
    session.flush()
    body = (FIXTURES / "jumia_product.html").read_bytes()
    categories = [
        ["Home", "Electronics", "Portable Audio"],
        ["Home", "Electronics", "Accessories"],
        ["Home", "Beauty", "Skin Care"],
    ]
    for index, category_path in enumerate(categories):
        parsed = parse_jumia_product(
            body,
            urls[index],
            observed_at=now - timedelta(minutes=5 - index),
        ).model_copy(
            update={
                "source_listing_id": f"REPORT-{index}",
                "canonical_url": urls[index],
                "category_path": category_path,
                "brand": None if index == 2 else "Acme",
                "stock_status": None if index == 2 else "instock",
            }
        )
        persist_observation(session, parsed, run)

    artifact = RawArtifact(
        crawl_run_id=run.id,
        source="jumia_ke",
        requested_url=urls[3],
        response_url="https://www.jumia.co.ke/fashion/?oos=1",
        url_sha256="a" * 64,
        storage_backend="test",
        storage_key="tests/report-failure.html.gz",
        content_type="text/html",
        content_encoding="gzip",
        http_status=200,
        response_headers={},
        content_sha256="b" * 64,
        uncompressed_size=200,
        compressed_size=100,
        parser_version="test-v1",
        retention_class=ArtifactRetentionClass.EXTENDED,
        retention_reason=ArtifactRetentionReason.PARSE_FAILURE,
        fetched_at=now,
    )
    session.add(artifact)
    session.flush()
    session.add(
        ParserFailure(
            raw_artifact_id=artifact.id,
            parser_version="test-v1",
            error_type="ProductParseError",
            error_message="no Product JSON-LD object found",
            occurred_at=now,
        )
    )
    session.flush()

    report = generate_data_quality_report(session, now=now)

    assert report.status == CrawlHealthStatus.DEGRADED
    assert report.metrics["planned_target_count"] == 4
    assert report.metrics["distinct_listing_count"] == 3
    assert report.metrics["observed_planned_target_count"] == 3
    assert report.metrics["observed_active_target_count"] == 3
    assert report.metrics["planned_coverage_rate"] == 0.75
    assert report.metrics["parser_failure_count"] == 1
    assert report.metrics["duplicate_observation_count"] == 0
    assert report.metrics["null_rates"]["brand"] == 0.3333
    assert report.metrics["tracked_artifact_bytes_total"] == 100
    assert report.metrics["projected_artifact_bytes_after_30_days"] == 3_100
    assert report.metrics["database_size_bytes"] is None
    assert report.metrics["total_observation_rows"] == 3
    assert report.metrics["projected_observation_rows_after_30_days"] == 93
    assert report.category_breakdown == [
        {"category": "Electronics", "observations": 2, "share": 0.6667},
        {"category": "Beauty", "observations": 1, "share": 0.3333},
    ]
    assert report.daily_observation_counts == [{"date": "2026-08-27", "observations": 3}]
    assert report.reasons[0]["code"] == "planned_coverage_low"

    summary_path = tmp_path / "summary.md"
    append_data_quality_summary(report, summary_path)
    summary = summary_path.read_text()
    assert "Observed/planned: **3/4 (75.0%)**" in summary
    assert "Electronics: 2 observations" in summary


def test_coverage_excludes_observed_targets_retired_during_rebalance(
    session: Session,
) -> None:
    now = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)
    settings = CrawlerSettings(
        crawler_target_capacity=2,
        crawler_exploration_percent=0,
        crawler_category_percent=0,
    )
    control = sync_control(session, settings, now=now)
    urls = [f"https://www.jumia.co.ke/product-{number}.html" for number in range(3)]
    activate_candidates(session, control, urls[:2], now=now)
    claim_due_targets(session, planned_date=now.date(), limit=2)

    run = CrawlRun(
        source="jumia_ke",
        run_type="daily",
        scheduled_for=now,
        parser_version="test-v1",
    )
    session.add(run)
    session.flush()
    body = (FIXTURES / "jumia_product.html").read_bytes()
    for index, url in enumerate(urls[:2]):
        parsed = parse_jumia_product(body, url, observed_at=now).model_copy(
            update={
                "source_listing_id": f"ROTATED-{index}",
                "canonical_url": url,
            }
        )
        persist_observation(session, parsed, run)

    retired = session.query(MonitoringTarget).filter_by(canonical_url=urls[0]).one()
    retired.status = MonitoringTargetStatus.RETIRED
    retired.retired_at = now
    retired.retirement_reason = "category_lane_rebalance"
    replacement = MonitoringTarget(
        source="jumia_ke",
        canonical_url=urls[2],
        lane=MonitoringLane.CORE,
        status=MonitoringTargetStatus.ACTIVE,
        discovered_at=now,
        activated_at=now,
        last_planned_date=now.date(),
    )
    session.add(replacement)
    session.flush()

    report = generate_data_quality_report(session, now=now)

    assert report.metrics["distinct_listing_count"] == 2
    assert report.metrics["planned_target_count"] == 3
    assert report.metrics["observed_planned_target_count"] == 2
    assert report.metrics["planned_coverage_rate"] == 0.6667
    assert report.metrics["active_target_count"] == 2
    assert report.metrics["observed_active_target_count"] == 1
    assert report.metrics["cohort_coverage_rate"] == 0.5


def test_data_quality_reports_are_append_only(session: Session) -> None:
    now = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)
    first = generate_data_quality_report(session, now=now)
    second = generate_data_quality_report(session, now=now + timedelta(minutes=5))

    assert first.id != second.id
    assert session.query(DataQualityReport).count() == 2
