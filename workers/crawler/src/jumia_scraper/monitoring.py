from __future__ import annotations

import json
import os
import uuid
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from jumia_scraper.models import CrawlHealthStatus
from jumia_scraper.schemas import ParsedListing

HEALTH_ALGORITHM_VERSION = "crawl-health-v2"
COMPLETENESS_FIELDS = (
    "source_listing_id",
    "title",
    "brand",
    "category_path",
    "currency",
    "price_minor",
    "rating",
    "review_count",
    "stock_status",
)
REGRESSION_GATED_FIELDS = (
    "source_listing_id",
    "title",
    "category_path",
    "currency",
    "price_minor",
)


@dataclass(frozen=True, slots=True)
class HealthEvaluation:
    status: CrawlHealthStatus
    metrics: dict[str, Any]
    reasons: list[dict[str, str]]


def _count(stats: dict[str, Any], key: str) -> int:
    value = stats.get(key, 0)
    return int(value) if isinstance(value, (int, float)) else 0


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def field_is_present(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict, tuple, set)):
        return len(cast(Collection[object], value)) > 0
    return True


def record_field_presence(stats: Any, parsed: ParsedListing) -> None:
    for field_name in COMPLETENESS_FIELDS:
        if field_is_present(getattr(parsed, field_name)):
            stats.inc_value(f"fields/{field_name}/present")


def _http_error_count(stats: dict[str, Any]) -> int:
    total = 0
    prefix = "downloader/response_status_count/"
    for key, value in stats.items():
        if not key.startswith(prefix):
            continue
        try:
            status = int(key.removeprefix(prefix))
        except ValueError:
            continue
        if status >= 400 and isinstance(value, (int, float)):
            total += int(value)
    return total


def evaluate_crawl_health(
    stats: dict[str, Any],
    *,
    baseline_metrics: dict[str, Any] | None,
    min_parser_success_rate: float,
    min_coverage_rate: float,
    completeness_drop_threshold: float,
) -> HealthEvaluation:
    targets = _count(stats, "crawl/targets_scheduled")
    parsed = _count(stats, "parser/success")
    parse_errors = _count(stats, "parser/errors")
    attempted = parsed + parse_errors
    pipeline_errors = _count(stats, "pipeline/errors")
    downloader_exceptions = _count(stats, "downloader/exception_count")
    http_errors = _http_error_count(stats)
    completeness = {
        field_name: _rate(_count(stats, f"fields/{field_name}/present"), parsed)
        for field_name in COMPLETENESS_FIELDS
    }
    coverage_rate = _rate(parsed, targets)
    parser_success_rate = _rate(parsed, attempted)
    metrics: dict[str, Any] = {
        "targets_scheduled": targets,
        "responses_parsed": parsed,
        "parse_errors": parse_errors,
        "pipeline_errors": pipeline_errors,
        "downloader_exceptions": downloader_exceptions,
        "http_errors": http_errors,
        "coverage_rate": coverage_rate,
        "parser_success_rate": parser_success_rate,
        "field_completeness": completeness,
        "finish_reason": str(stats.get("finish_reason", "unknown")),
        "elapsed_time_seconds": float(stats.get("elapsed_time_seconds", 0.0) or 0.0),
    }
    reasons: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    critical = False

    def add_reason(code: str, message: str, *, is_critical: bool = False) -> None:
        nonlocal critical
        reasons.append({"code": code, "message": message})
        critical = critical or is_critical

    def add_warning(code: str, message: str) -> None:
        warnings.append({"code": code, "message": message})

    if targets <= 0:
        add_reason(
            "no_targets", "crawl started without scheduled product targets", is_critical=True
        )
    elif coverage_rate < min_coverage_rate:
        coverage_message = f"parsed {parsed} of {targets} targets ({coverage_rate:.1%})"
        if parsed == 0:
            add_reason("coverage_below_threshold", coverage_message, is_critical=True)
        else:
            add_warning("coverage_below_threshold", coverage_message)

    if attempted == 0:
        add_reason(
            "no_product_responses", "no product responses reached the parser", is_critical=True
        )
    elif parser_success_rate < min_parser_success_rate:
        parser_message = (
            f"parser success rate {parser_success_rate:.1%} is below the configured threshold"
        )
        if parsed == 0:
            add_reason("parser_success_below_threshold", parser_message, is_critical=True)
        else:
            add_warning("parser_success_below_threshold", parser_message)

    if pipeline_errors:
        add_reason(
            "pipeline_errors",
            f"{pipeline_errors} item pipeline error(s) occurred",
            is_critical=True,
        )
    if downloader_exceptions or http_errors:
        # A marketplace crawl is expected to encounter occasional transport noise and stale
        # product URLs. Coverage and parser-success gates already decide whether that noise made
        # the collected batch unusable, so retain the raw request counts as warning telemetry
        # without turning an otherwise complete collection into a failed workflow.
        add_warning(
            "request_errors",
            (f"{downloader_exceptions} downloader exception(s) and {http_errors} HTTP error(s)"),
        )
    finish_reason = stats.get("finish_reason")
    if finish_reason not in {None, "finished"}:
        add_reason(
            "abnormal_finish",
            f"crawler finished with reason {finish_reason}",
            is_critical=True,
        )

    baseline_value = baseline_metrics.get("field_completeness") if baseline_metrics else None
    if isinstance(baseline_value, dict) and parsed:
        baseline_completeness = cast(dict[str, object], baseline_value)
        for field_name in REGRESSION_GATED_FIELDS:
            current_rate = completeness[field_name]
            previous_rate: object = baseline_completeness.get(field_name)
            if not isinstance(previous_rate, (int, float)):
                continue
            drop = float(previous_rate) - current_rate
            if drop >= completeness_drop_threshold:
                add_warning(
                    "field_completeness_drop",
                    f"{field_name} completeness dropped by {drop:.1%}",
                )

    if warnings:
        metrics["warnings"] = warnings

    status = (
        CrawlHealthStatus.CRITICAL
        if critical
        else CrawlHealthStatus.DEGRADED
        if reasons
        else CrawlHealthStatus.HEALTHY
    )
    return HealthEvaluation(status=status, metrics=metrics, reasons=reasons)


class FileAlertSink:
    """Durable local alert spool; cloud deployment forwards matching error logs."""

    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()

    def write(self, *, run_id: uuid.UUID, payload: dict[str, Any]) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        destination = self.root / f"crawl-{run_id}.json"
        if destination.exists():
            return destination
        temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return destination
