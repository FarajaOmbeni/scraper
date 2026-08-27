from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine
from jumia_scraper.models import CrawlerControl, CrawlHealthReport
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.runner import ScheduledCrawlError, run_autonomous_crawl, run_scheduled_crawl
from jumia_scraper.seeds import load_reviewed_seed

app = typer.Typer(no_args_is_help=True)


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
                "scheduled_max_urls": settings.crawler_scheduled_max_urls,
                "target_capacity": settings.crawler_target_capacity,
                "exploration_percent": settings.crawler_exploration_percent,
                "auto_rotate_days": settings.crawler_auto_rotate_days,
                "target_failure_threshold": settings.crawler_target_failure_threshold,
            },
            indent=2,
        )
    )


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
                    "active_core": summary.active_core,
                    "active_exploration": summary.active_exploration,
                    "active_total": summary.active_total,
                    "retired": summary.retired,
                    "due_today": summary.due_today,
                    "target_capacity": summary.target_capacity,
                    "discovery_shard_offset": summary.discovery_shard_offset,
                    "auto_rotate_days": summary.auto_rotate_days,
                    "failing_active": summary.failing_active,
                }
    finally:
        engine.dispose()
    typer.echo(json.dumps(payload, indent=2, sort_keys=True))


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
