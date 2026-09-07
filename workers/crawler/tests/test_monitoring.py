from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from jumia_scraper.models import CrawlHealthStatus
from jumia_scraper.monitoring import COMPLETENESS_FIELDS, FileAlertSink, evaluate_crawl_health


def _healthy_stats(targets: int = 10) -> dict[str, object]:
    stats: dict[str, object] = {
        "crawl/targets_scheduled": targets,
        "parser/success": targets,
        "finish_reason": "finished",
        "elapsed_time_seconds": 12.5,
    }
    for field_name in COMPLETENESS_FIELDS:
        stats[f"fields/{field_name}/present"] = targets
    return stats


def test_health_evaluation_accepts_complete_successful_run() -> None:
    evaluation = evaluate_crawl_health(
        _healthy_stats(),
        baseline_metrics=None,
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.HEALTHY
    assert evaluation.reasons == []
    assert evaluation.metrics["coverage_rate"] == 1.0
    assert evaluation.metrics["parser_success_rate"] == 1.0


def test_health_evaluation_marks_total_parser_breakage_critical() -> None:
    evaluation = evaluate_crawl_health(
        {
            "crawl/targets_scheduled": 5,
            "parser/errors": 5,
            "finish_reason": "finished",
        },
        baseline_metrics=None,
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.CRITICAL
    assert {reason["code"] for reason in evaluation.reasons} == {
        "coverage_below_threshold",
        "parser_success_below_threshold",
    }


def test_health_evaluation_reports_field_regression_without_blocking_collection() -> None:
    stats = _healthy_stats()
    stats["fields/title/present"] = 5
    evaluation = evaluate_crawl_health(
        stats,
        baseline_metrics={"field_completeness": {"title": 1.0}},
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.HEALTHY
    assert evaluation.reasons == []
    assert evaluation.metrics["warnings"] == [
        {
            "code": "field_completeness_drop",
            "message": "title completeness dropped by 50.0%",
        }
    ]


def test_optional_brand_mix_does_not_fail_crawl_health() -> None:
    stats = _healthy_stats()
    stats["fields/brand/present"] = 5
    evaluation = evaluate_crawl_health(
        stats,
        baseline_metrics={"field_completeness": {"brand": 1.0}},
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.HEALTHY
    assert evaluation.reasons == []
    assert evaluation.metrics["field_completeness"]["brand"] == 0.5


def test_isolated_request_errors_are_warning_telemetry_when_coverage_is_healthy() -> None:
    stats = _healthy_stats()
    stats["downloader/exception_count"] = 2
    stats["downloader/response_status_count/403"] = 1

    evaluation = evaluate_crawl_health(
        stats,
        baseline_metrics=None,
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.HEALTHY
    assert evaluation.reasons == []
    assert evaluation.metrics["warnings"] == [
        {
            "code": "request_errors",
            "message": "2 downloader exception(s) and 1 HTTP error(s)",
        }
    ]


def test_partial_valid_collection_warns_without_failing_the_workflow() -> None:
    stats = _healthy_stats(targets=10)
    stats["parser/success"] = 2
    for field_name in COMPLETENESS_FIELDS:
        stats[f"fields/{field_name}/present"] = 2

    evaluation = evaluate_crawl_health(
        stats,
        baseline_metrics=None,
        min_parser_success_rate=0.95,
        min_coverage_rate=0.95,
        completeness_drop_threshold=0.20,
    )

    assert evaluation.status == CrawlHealthStatus.HEALTHY
    assert evaluation.reasons == []
    assert evaluation.metrics["warnings"] == [
        {
            "code": "coverage_below_threshold",
            "message": "parsed 2 of 10 targets (20.0%)",
        }
    ]


def test_file_alert_sink_is_atomic_and_idempotent(tmp_path: Path) -> None:
    sink = FileAlertSink(tmp_path)
    run_id = uuid.uuid4()
    payload: dict[str, Any] = {
        "run_id": str(run_id),
        "status": "critical",
        "reasons": [],
    }

    first = sink.write(run_id=run_id, payload=payload)
    second = sink.write(run_id=run_id, payload={"different": "ignored"})

    assert first == second
    assert json.loads(first.read_text()) == payload
    assert list(tmp_path.glob("*.tmp")) == []
