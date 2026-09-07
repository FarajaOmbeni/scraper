from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine
from jumia_scraper.features import generate_features_for_date, observed_feature_dates
from jumia_scraper.fees import FeeImportMetadata, import_fee_rules, load_fee_rule_csv
from jumia_scraper.jumia_api import JumiaApiClient, JumiaApiError
from jumia_scraper.models import (
    CrawlerControl,
    CrawlHealthReport,
    DataQualityReport,
    OpportunityScore,
)
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.pricing import (
    RiskScenario,
    calculate_margin,
    load_fee_schedule,
    maximum_buying_cost,
    required_listing_price,
)
from jumia_scraper.rankings import load_reviewed_category_seed
from jumia_scraper.reliability import audit_reliability_window, reliability_audit_payload
from jumia_scraper.runner import (
    ScheduledCrawlError,
    run_autonomous_crawl,
    run_category_rank_crawl,
    run_scheduled_crawl,
)
from jumia_scraper.scoring import (
    SCORE_ALGORITHM_VERSION,
    backtest_scores,
    generate_scores_for_date,
    observed_score_dates,
)
from jumia_scraper.seeds import load_reviewed_seed

app = typer.Typer(no_args_is_help=True)


def _data_quality_payload(report: DataQualityReport) -> dict[str, object]:
    return {
        "id": str(report.id),
        "source": report.source,
        "report_date": report.report_date.isoformat(),
        "status": report.status.value,
        "algorithm_version": report.algorithm_version,
        "metrics": report.metrics,
        "category_breakdown": report.category_breakdown,
        "daily_observation_counts": report.daily_observation_counts,
        "reasons": report.reasons,
        "generated_at": report.generated_at.isoformat(),
    }


def _opportunity_score_payload(score: OpportunityScore) -> dict[str, object]:
    return {
        "id": str(score.id),
        "source": score.source,
        "source_listing_id": score.source_listing_id,
        "score_date": score.score_date.isoformat(),
        "algorithm_version": score.algorithm_version,
        "category_key": score.category_key,
        "category_name": score.category_name,
        "category_sample_size": score.category_sample_size,
        "maturity": score.maturity.value,
        "publishable": score.publishable,
        "weighted_score_bps": score.weighted_score_bps,
        "components": {
            "demand_score_bps": score.demand_score_bps,
            "margin_headroom_score_bps": score.margin_headroom_score_bps,
            "competition_score_bps": score.competition_score_bps,
            "freshness_score_bps": score.freshness_score_bps,
            "confidence_score_bps": score.confidence_score_bps,
        },
        "confidence_grade": score.confidence_grade.value,
        "market_price_minor": score.market_price_minor,
        "currency": score.currency,
        "maximum_landed_cost_minor": score.maximum_landed_cost_minor,
        "explanations": score.explanations,
        "warnings": score.warnings,
        "source_observation_ids": score.source_observation_ids,
    }


def append_data_quality_summary(report: DataQualityReport, path: Path) -> None:
    metrics = report.metrics
    planned = int(metrics.get("planned_target_count", 0))
    observed = int(metrics.get("observed_planned_target_count", 0))
    coverage = metrics.get("planned_coverage_rate")
    coverage_text = f"{float(coverage):.1%}" if coverage is not None else "n/a"
    cohort_coverage_value = metrics.get("cohort_coverage_rate")
    cohort_coverage = float(cohort_coverage_value) if cohort_coverage_value is not None else 0.0
    categories = report.category_breakdown[:5]
    category_lines = (
        "\n".join(
            f"- {entry['category']}: {entry['observations']} observations" for entry in categories
        )
        or "- No observations yet"
    )
    reason_lines = (
        "\n".join(f"- {reason['code']}: {reason['message']}" for reason in report.reasons)
        or "- None"
    )
    content = (
        "\n## Daily data quality\n\n"
        f"Status: **{report.status.value}**  \n"
        f"Observed/planned: **{observed}/{planned} ({coverage_text})**  \n"
        f"Active cohort progress: **{cohort_coverage:.1%}**  \n"
        f"Parser failures today: **{metrics.get('parser_failure_count', 0)}**  \n"
        f"Failing active targets: **{metrics.get('failing_active_target_count', 0)}**\n\n"
        "Top categories:\n"
        f"{category_lines}\n\n"
        "Quality reasons:\n"
        f"{reason_lines}\n"
    )
    with path.open("a", encoding="utf-8") as handle:
        handle.write(content)


@app.command("parse-fixture")
def parse_fixture(
    fixture: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    response_url: Annotated[
        str,
        typer.Option(help="URL used to resolve canonical and relative links."),
    ] = "https://www.jumia.co.ke/example-product.html",
) -> None:
    """Parse an offline product fixture without making a network request."""
    parsed = parse_jumia_product(
        fixture.read_bytes(),
        response_url,
        observed_at=datetime.now(UTC),
    )
    typer.echo(json.dumps(parsed.model_dump(mode="json"), indent=2, sort_keys=True))


@app.command("show-live-config")
def show_live_config() -> None:
    """Validate and display non-secret live crawler controls."""
    settings = get_settings()
    settings.assert_live_fetch_allowed()
    typer.echo(
        json.dumps(
            {
                "user_agent": settings.validated_user_agent(),
                "requests_per_minute": settings.crawler_requests_per_minute,
                "concurrent_requests_per_domain": (settings.crawler_concurrent_requests_per_domain),
                "download_timeout_seconds": settings.crawler_download_timeout_seconds,
                "retry_times": settings.crawler_retry_times,
                "retry_backoff_base_seconds": settings.crawler_retry_backoff_base_seconds,
                "retry_backoff_max_seconds": settings.crawler_retry_backoff_max_seconds,
                "circuit_breaker_failure_threshold": (
                    settings.crawler_circuit_breaker_failure_threshold
                ),
                "scheduled_max_urls": settings.crawler_scheduled_max_urls,
                "target_capacity": settings.crawler_target_capacity,
                "exploration_percent": settings.crawler_exploration_percent,
                "category_percent": settings.crawler_category_percent,
                "category_candidate_lookback_days": (
                    settings.crawler_category_candidate_lookback_days
                ),
                "auto_rotate_days": settings.crawler_auto_rotate_days,
                "target_failure_threshold": settings.crawler_target_failure_threshold,
            },
            indent=2,
        )
    )


@app.command("check-jumia-connection")
def check_jumia_connection() -> None:
    """Exchange a self-authorized refresh token and make one read-only shop request."""
    settings = get_settings()
    try:
        client = JumiaApiClient(
            base_url=settings.jumia_api_base_url,
            client_id=settings.jumia_api_client_id,
            client_secret=settings.jumia_api_client_secret.get_secret_value(),
            refresh_token=settings.resolved_jumia_refresh_token(),
            timeout_seconds=settings.jumia_api_timeout_seconds,
        )
        result = client.check_connection(refresh_token_path=settings.jumia_api_refresh_token_file)
    except (JumiaApiError, OSError, ValueError) as error:
        typer.echo(f"Jumia connection check failed: {error}", err=True)
        raise typer.Exit(code=2) from error

    typer.echo(json.dumps(asdict(result), indent=2, sort_keys=True))


@app.command("audit-jumia-capabilities")
def audit_jumia_capabilities() -> None:
    """Probe documented Jumia reads without exposing or storing marketplace records."""
    settings = get_settings()
    try:
        client = JumiaApiClient(
            base_url=settings.jumia_api_base_url,
            client_id=settings.jumia_api_client_id,
            client_secret=settings.jumia_api_client_secret.get_secret_value(),
            refresh_token=settings.resolved_jumia_refresh_token(),
            timeout_seconds=settings.jumia_api_timeout_seconds,
        )
        result = client.audit_read_capabilities(
            refresh_token_path=settings.jumia_api_refresh_token_file
        )
    except (JumiaApiError, OSError, ValueError) as error:
        typer.echo(f"Jumia capability audit failed: {error}", err=True)
        raise typer.Exit(code=2) from error

    typer.echo(json.dumps(asdict(result), indent=2, sort_keys=True))
    if not result.all_read_capabilities_available:
        raise typer.Exit(code=3)


@app.command("validate-url-file")
def validate_url_file(
    url_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
) -> None:
    """Validate a reviewed product URL file without making network requests."""
    try:
        urls = load_reviewed_seed(url_file)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(json.dumps({"valid_urls": len(urls)}, indent=2))


@app.command("validate-category-url-file")
def validate_category_url_file(
    url_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
) -> None:
    """Validate reviewed, clean category URLs without making network requests."""
    try:
        urls = load_reviewed_category_seed(url_file)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(json.dumps({"valid_category_urls": len(urls)}, indent=2))


@app.command("import-fee-rules")
def import_fee_rule_file(
    fee_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
    source_reference: Annotated[
        str,
        typer.Option(help="Published fee document URL or durable internal source reference."),
    ] = "",
    imported_by: Annotated[
        str,
        typer.Option(help="Admin email or operator identifier recorded with the import."),
    ] = "",
    marketplace: Annotated[str, typer.Option(help="Marketplace identifier.")] = "jumia_ke",
    country_code: Annotated[str, typer.Option(help="Two-letter ISO country code.")] = "KE",
    apply: Annotated[
        bool,
        typer.Option("--apply/--dry-run", help="Persist an atomic import; defaults to validation."),
    ] = False,
) -> None:
    """Validate or atomically import an immutable, effective-dated fee schedule."""
    try:
        metadata = FeeImportMetadata(
            marketplace=marketplace,
            country_code=country_code,
            source_reference=source_reference,
            imported_by=imported_by,
        )
        loaded = load_fee_rule_csv(fee_file)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            try:
                result = import_fee_rules(session, loaded, metadata, apply=apply)
                if apply:
                    session.commit()
            except ValueError as error:
                session.rollback()
                raise typer.BadParameter(str(error)) from error
    finally:
        engine.dispose()
    typer.echo(json.dumps(asdict(result), indent=2, sort_keys=True))


@app.command("calculate-price-scenario")
def calculate_price_scenario(
    category_key: Annotated[str, typer.Argument(help="Marketplace category identifier.")],
    market_price_minor: Annotated[
        int, typer.Option(min=1, help="Candidate listing/market price in minor units.")
    ],
    landed_cost_minor: Annotated[
        int, typer.Option(min=0, help="Actual or quoted landed buying cost in minor units.")
    ],
    target_margin_bps: Annotated[
        int, typer.Option(min=0, max=9999, help="Target profit margin in basis points.")
    ],
    return_allowance_bps: Annotated[
        int, typer.Option(min=0, max=10000, help="Explicit return allowance in basis points.")
    ] = 0,
    cancellation_allowance_bps: Annotated[
        int, typer.Option(min=0, max=10000, help="Explicit cancellation allowance in basis points.")
    ] = 0,
    additional_cost_minor: Annotated[
        int, typer.Option(min=0, help="Other explicit per-item costs in minor units.")
    ] = 0,
    as_of: Annotated[
        str, typer.Option(help="Fee schedule date in YYYY-MM-DD; defaults to today.")
    ] = "",
    marketplace: Annotated[str, typer.Option(help="Marketplace identifier.")] = "jumia_ke",
    country_code: Annotated[str, typer.Option(help="Two-letter ISO country code.")] = "KE",
    currency: Annotated[str, typer.Option(help="Three-letter scenario currency.")] = "KES",
) -> None:
    """Calculate margin, required price and maximum buying cost from imported fee rules."""
    try:
        effective_date = date.fromisoformat(as_of) if as_of else datetime.now(UTC).date()
        risk = RiskScenario(return_allowance_bps, cancellation_allowance_bps)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            try:
                schedule = load_fee_schedule(
                    session,
                    marketplace=marketplace,
                    country_code=country_code,
                    category_key=category_key,
                    currency=currency,
                    as_of=effective_date,
                )
                at_market_price = calculate_margin(
                    schedule,
                    listing_price_minor=market_price_minor,
                    landed_cost_minor=landed_cost_minor,
                    risk=risk,
                    additional_cost_minor=additional_cost_minor,
                )
                required_price = required_listing_price(
                    schedule,
                    landed_cost_minor=landed_cost_minor,
                    target_margin_bps=target_margin_bps,
                    risk=risk,
                    additional_cost_minor=additional_cost_minor,
                )
                maximum_cost = maximum_buying_cost(
                    schedule,
                    listing_price_minor=market_price_minor,
                    target_margin_bps=target_margin_bps,
                    risk=risk,
                    additional_cost_minor=additional_cost_minor,
                )
            except ValueError as error:
                raise typer.BadParameter(str(error)) from error
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {
                "as_of": effective_date.isoformat(),
                "category_key": schedule.category_key,
                "currency": schedule.currency,
                "risk": asdict(risk),
                "target_margin_bps": target_margin_bps,
                "at_market_price": asdict(at_market_price),
                "required_listing_price": asdict(required_price),
                "maximum_buying_cost": asdict(maximum_cost),
            },
            default=str,
            indent=2,
            sort_keys=True,
        )
    )


@app.command("run-scheduled")
def run_scheduled(
    seed_uri: Annotated[
        str,
        typer.Option(help="Reviewed seed file as s3://bucket/key, file:// URI, or local path."),
    ] = "",
    migrate: Annotated[
        bool,
        typer.Option("--migrate/--skip-migrate", help="Apply pending Alembic migrations first."),
    ] = True,
) -> None:
    """Run one production crawl and fail the task unless its health report is healthy."""
    settings = get_settings()
    try:
        result = run_scheduled_crawl(
            settings,
            seed_uri=seed_uri or settings.crawler_seed_uri,
            migrate=migrate,
        )
    except (ScheduledCrawlError, RuntimeError, ValueError) as error:
        typer.echo(str(error), err=True)
        exit_code = error.exit_code if isinstance(error, ScheduledCrawlError) else 2
        raise typer.Exit(code=exit_code) from error
    typer.echo(
        json.dumps(
            {
                "run_id": result.run_id,
                "status": result.status,
                "target_count": result.target_count,
                "created_at": result.created_at.isoformat(),
            },
            indent=2,
            sort_keys=True,
        )
    )


@app.command("run-autonomous")
def run_autonomous(
    migrate: Annotated[
        bool,
        typer.Option("--migrate/--skip-migrate", help="Apply pending Alembic migrations first."),
    ] = True,
) -> None:
    """Discover, claim and crawl the next due monitoring batch."""
    settings = get_settings()
    try:
        result = run_autonomous_crawl(settings, migrate=migrate)
    except (ScheduledCrawlError, RuntimeError, ValueError) as error:
        typer.echo(str(error), err=True)
        exit_code = error.exit_code if isinstance(error, ScheduledCrawlError) else 2
        raise typer.Exit(code=exit_code) from error
    typer.echo(json.dumps(asdict(result), default=str, indent=2, sort_keys=True))


@app.command("run-category-ranks")
def run_category_ranks(
    seed_file: Annotated[
        Path,
        typer.Option(
            exists=True,
            dir_okay=False,
            readable=True,
            help="Reviewed clean first-page category URL file.",
        ),
    ] = Path("config/jumia_category_rank_urls.txt"),
    migrate: Annotated[
        bool,
        typer.Option("--migrate/--skip-migrate", help="Apply pending Alembic migrations first."),
    ] = True,
) -> None:
    """Collect permitted visible category positions and require a healthy run."""
    settings = get_settings()
    try:
        result = run_category_rank_crawl(
            settings,
            seed_file=seed_file,
            migrate=migrate,
        )
    except (ScheduledCrawlError, RuntimeError, ValueError) as error:
        typer.echo(str(error), err=True)
        exit_code = error.exit_code if isinstance(error, ScheduledCrawlError) else 2
        raise typer.Exit(code=exit_code) from error
    typer.echo(json.dumps(asdict(result), default=str, indent=2, sort_keys=True))


@app.command("show-monitoring")
def show_monitoring() -> None:
    """Display the autonomous crawler's current cohort and due-target counts."""
    from jumia_scraper.autonomy import monitoring_summary

    settings = get_settings()
    engine = build_engine(settings.resolved_database_url)
    try:
        with Session(engine) as session:
            control = session.get(CrawlerControl, "jumia_ke")
            if control is None:
                payload: dict[str, object] = {"status": "uninitialized"}
            else:
                summary = monitoring_summary(session, control, today=datetime.now(UTC).date())
                payload = {
                    "status": "ready",
                    "active_category": summary.active_category,
                    "active_core": summary.active_core,
                    "active_exploration": summary.active_exploration,
                    "active_total": summary.active_total,
                    "retired": summary.retired,
                    "due_today": summary.due_today,
                    "target_capacity": summary.target_capacity,
                    "discovery_shard_offset": summary.discovery_shard_offset,
                    "auto_rotate_days": summary.auto_rotate_days,
                    "failing_active": summary.failing_active,
                    "category_target_count": summary.category_target_count,
                    "category_overlap_count": summary.category_overlap_count,
                }
    finally:
        engine.dispose()
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command("sync-category-cohort")
def sync_category_cohort() -> None:
    """Reconcile the bounded monitoring lane from stored category observations."""
    from jumia_scraper.autonomy import reconcile_category_lane, sync_control

    settings = get_settings()
    now = datetime.now(UTC)
    engine = build_engine(settings.resolved_database_url)
    try:
        with Session(engine) as session:
            control = sync_control(session, settings, now=now)
            result = reconcile_category_lane(
                session,
                control,
                now=now,
                lookback_days=settings.crawler_category_candidate_lookback_days,
            )
            session.commit()
    finally:
        engine.dispose()
    typer.echo(json.dumps(asdict(result), indent=2, sort_keys=True))


@app.command("reset-monitoring")
def reset_monitoring(
    scope: Annotated[
        str,
        typer.Option(help="Retire only exploration targets, or all active targets."),
    ] = "exploration",
    apply: Annotated[
        bool,
        typer.Option("--apply/--dry-run", help="Apply the reset; defaults to a preview."),
    ] = False,
) -> None:
    """Safely retire targets; collected observations are never deleted."""
    from jumia_scraper.autonomy import ResetScope, monitoring_summary, retire_targets

    if scope not in {"exploration", "all"}:
        raise typer.BadParameter("scope must be 'exploration' or 'all'", param_hint="--scope")
    scope_value: ResetScope = "exploration" if scope == "exploration" else "all"
    settings = get_settings()
    engine = build_engine(settings.resolved_database_url)
    now = datetime.now(UTC)
    try:
        with Session(engine) as session:
            control = session.get(CrawlerControl, "jumia_ke")
            if control is None:
                count = 0
            else:
                summary = monitoring_summary(session, control, today=now.date())
                count = (
                    summary.active_exploration
                    if scope_value == "exploration"
                    else summary.active_total
                )
                if apply:
                    count = retire_targets(session, scope=scope_value, now=now)
                    session.commit()
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {
                "applied": apply,
                "retired_targets": count,
                "scope": scope_value,
                "history_deleted": False,
            },
            indent=2,
            sort_keys=True,
        )
    )


@app.command("show-crawl-health")
def show_crawl_health(
    limit: Annotated[int, typer.Option(min=1, max=100)] = 10,
) -> None:
    """Display recent versioned crawl health reports without changing crawler state."""
    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            reports = session.scalars(
                select(CrawlHealthReport).order_by(CrawlHealthReport.created_at.desc()).limit(limit)
            ).all()
            payload = [
                {
                    "run_id": str(report.crawl_run_id),
                    "baseline_run_id": (
                        str(report.baseline_run_id) if report.baseline_run_id else None
                    ),
                    "source": report.source,
                    "run_type": report.run_type,
                    "status": report.status.value,
                    "algorithm_version": report.algorithm_version,
                    "metrics": report.metrics,
                    "reasons": report.reasons,
                    "created_at": report.created_at.isoformat(),
                }
                for report in reports
            ]
    finally:
        engine.dispose()
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command("generate-data-quality")
def generate_data_quality(
    window_days: Annotated[int, typer.Option(min=1, max=90)] = 7,
    github_summary: Annotated[
        bool,
        typer.Option("--github-summary/--no-github-summary"),
    ] = False,
) -> None:
    """Generate and persist a versioned daily coverage and data-quality report."""
    from jumia_scraper.reporting import generate_data_quality_report

    settings = get_settings()
    engine = build_engine(settings.resolved_database_url)
    try:
        with Session(engine) as session:
            report = generate_data_quality_report(
                session,
                now=datetime.now(UTC),
                window_days=window_days,
            )
            session.commit()
            payload = _data_quality_payload(report)
            if github_summary:
                summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
                if summary_path:
                    append_data_quality_summary(report, Path(summary_path))
    finally:
        engine.dispose()
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command("generate-features")
def generate_features(
    as_of: Annotated[
        str,
        typer.Option(help="Latest feature date in YYYY-MM-DD; defaults to the current UTC date."),
    ] = "",
    backfill_days: Annotated[
        int,
        typer.Option(
            min=1,
            max=90,
            help=(
                "Recheck observed dates in this range; existing versioned snapshots are unchanged."
            ),
        ),
    ] = 1,
) -> None:
    """Generate traceable day-over-day and rolling marketplace features."""
    try:
        as_of_date = date.fromisoformat(as_of) if as_of else datetime.now(UTC).date()
    except ValueError as error:
        raise typer.BadParameter("as-of must use YYYY-MM-DD", param_hint="--as-of") from error

    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            dates = observed_feature_dates(
                session,
                as_of=as_of_date,
                backfill_days=backfill_days,
            )
            results = [
                generate_features_for_date(session, feature_date=feature_date)
                for feature_date in dates
            ]
            session.commit()
    finally:
        engine.dispose()
    payload = {
        "as_of": as_of_date.isoformat(),
        "backfill_days": backfill_days,
        "observed_dates_processed": len(results),
        "eligible_listing_count": sum(result.eligible_listing_count for result in results),
        "inserted_snapshot_count": sum(result.inserted_snapshot_count for result in results),
        "unchanged_snapshot_count": sum(result.unchanged_snapshot_count for result in results),
        "listing_window_count": sum(result.listing_window_count for result in results),
        "rank_window_count": sum(result.rank_window_count for result in results),
        "insufficient_history_count": sum(result.insufficient_history_count for result in results),
        "algorithm_version": results[-1].algorithm_version if results else "rolling-features-v1",
        "dates": [asdict(result) for result in results],
    }
    typer.echo(json.dumps(payload, default=str, indent=2, sort_keys=True))


@app.command("generate-scores")
def generate_scores(
    as_of: Annotated[
        str,
        typer.Option(help="Latest score date in YYYY-MM-DD; defaults to the current UTC date."),
    ] = "",
    backfill_days: Annotated[
        int,
        typer.Option(
            min=1,
            max=90,
            help="Recheck feature dates in this range; existing score versions are unchanged.",
        ),
    ] = 1,
) -> None:
    """Generate explainable, category-relative opportunity scores."""
    try:
        as_of_date = date.fromisoformat(as_of) if as_of else datetime.now(UTC).date()
    except ValueError as error:
        raise typer.BadParameter("as-of must use YYYY-MM-DD", param_hint="--as-of") from error

    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            dates = observed_score_dates(session, as_of=as_of_date, backfill_days=backfill_days)
            results = [
                generate_scores_for_date(session, score_date=score_date) for score_date in dates
            ]
            session.commit()
    finally:
        engine.dispose()
    payload = {
        "as_of": as_of_date.isoformat(),
        "backfill_days": backfill_days,
        "feature_dates_processed": len(results),
        "eligible_listing_count": sum(result.eligible_listing_count for result in results),
        "inserted_score_count": sum(result.inserted_score_count for result in results),
        "unchanged_score_count": sum(result.unchanged_score_count for result in results),
        "publishable_score_count": sum(result.publishable_score_count for result in results),
        "insufficient_history_count": sum(result.insufficient_history_count for result in results),
        "missing_margin_count": sum(result.missing_margin_count for result in results),
        "algorithm_version": results[-1].algorithm_version if results else SCORE_ALGORITHM_VERSION,
        "dates": [asdict(result) for result in results],
    }
    typer.echo(json.dumps(payload, default=str, indent=2, sort_keys=True))


@app.command("show-opportunities")
def show_opportunities(
    as_of: Annotated[
        str,
        typer.Option(help="Score date in YYYY-MM-DD; defaults to the latest stored date."),
    ] = "",
    limit: Annotated[int, typer.Option(min=1, max=500)] = 50,
    include_insufficient: Annotated[
        bool,
        typer.Option(help="Include records withheld because fewer than 14 history days exist."),
    ] = False,
) -> None:
    """Display ranked opportunities and their source-backed explanations."""
    try:
        requested_date = date.fromisoformat(as_of) if as_of else None
    except ValueError as error:
        raise typer.BadParameter("as-of must use YYYY-MM-DD", param_hint="--as-of") from error
    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            score_date = requested_date or session.scalar(
                select(OpportunityScore.score_date)
                .order_by(OpportunityScore.score_date.desc())
                .limit(1)
            )
            if score_date is None:
                scores: list[OpportunityScore] = []
            else:
                query = select(OpportunityScore).where(
                    OpportunityScore.score_date == score_date,
                    OpportunityScore.algorithm_version == SCORE_ALGORITHM_VERSION,
                )
                if not include_insufficient:
                    query = query.where(OpportunityScore.publishable.is_(True))
                scores = list(
                    session.scalars(
                        query.order_by(
                            OpportunityScore.weighted_score_bps.desc().nullslast(),
                            OpportunityScore.confidence_score_bps.desc(),
                            OpportunityScore.source_listing_id,
                        ).limit(limit)
                    ).all()
                )
    finally:
        engine.dispose()
    typer.echo(
        json.dumps(
            {
                "score_date": score_date.isoformat() if score_date is not None else None,
                "algorithm_version": SCORE_ALGORITHM_VERSION,
                "count": len(scores),
                "scores": [_opportunity_score_payload(score) for score in scores],
            },
            indent=2,
            sort_keys=True,
        )
    )


@app.command("backtest-scores")
def backtest_opportunity_scores(
    cohort_date: Annotated[str, typer.Option(help="Earlier score date in YYYY-MM-DD")],
    horizon_days: Annotated[int, typer.Option()] = 7,
) -> None:
    """Compare an earlier score cohort with later public movement signals."""
    try:
        parsed_cohort_date = date.fromisoformat(cohort_date)
    except ValueError as error:
        raise typer.BadParameter(
            "cohort-date must use YYYY-MM-DD", param_hint="--cohort-date"
        ) from error
    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            result = backtest_scores(
                session,
                cohort_date=parsed_cohort_date,
                horizon_days=horizon_days,
            )
    finally:
        engine.dispose()
    typer.echo(json.dumps(asdict(result), default=str, indent=2, sort_keys=True))


@app.command("show-data-quality")
def show_data_quality(
    limit: Annotated[int, typer.Option(min=1, max=100)] = 5,
) -> None:
    """Display recent persisted daily data-quality reports."""
    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            reports = session.scalars(
                select(DataQualityReport)
                .order_by(DataQualityReport.generated_at.desc())
                .limit(limit)
            ).all()
            payload = [_data_quality_payload(report) for report in reports]
    finally:
        engine.dispose()
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


@app.command("audit-reliability")
def audit_reliability(
    through: Annotated[
        str,
        typer.Option(
            help="Last complete UTC observation date in YYYY-MM-DD; defaults to yesterday."
        ),
    ] = "",
    window_days: Annotated[int, typer.Option(min=1, max=30)] = 7,
    alert_latency_minutes: Annotated[
        float | None,
        typer.Option(
            min=0,
            help="Optional alert-test latency retained as non-blocking operational telemetry.",
        ),
    ] = None,
) -> None:
    """Verify seven-day collection continuity without changing stored data."""
    try:
        through_date = (
            date.fromisoformat(through) if through else datetime.now(UTC).date() - timedelta(days=1)
        )
    except ValueError as error:
        raise typer.BadParameter("through must use YYYY-MM-DD", param_hint="--through") from error

    engine = build_engine(get_settings().resolved_database_url)
    try:
        with Session(engine) as session:
            audit = audit_reliability_window(
                session,
                through_date=through_date,
                window_days=window_days,
                alert_latency_minutes=alert_latency_minutes,
            )
    finally:
        engine.dispose()
    typer.echo(json.dumps(reliability_audit_payload(audit), indent=2, sort_keys=True))
    if audit.status != "passed":
        raise typer.Exit(code=3)
