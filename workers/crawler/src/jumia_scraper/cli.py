from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine
from jumia_scraper.discovery import is_jumia_product_url
from jumia_scraper.models import CrawlHealthReport
from jumia_scraper.parser import parse_jumia_product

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
            },
            indent=2,
        )
    )


@app.command("validate-url-file")
def validate_url_file(
    url_file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
) -> None:
    """Validate a reviewed product URL file without making network requests."""
    entries = [
        (line_number, line.strip())
        for line_number, line in enumerate(url_file.read_text().splitlines(), start=1)
        if line.strip() and not line.lstrip().startswith("#")
    ]
    invalid_lines = [line_number for line_number, url in entries if not is_jumia_product_url(url)]
    urls = [url for _, url in entries]
    duplicate_count = len(urls) - len(set(urls))
    if not urls:
        raise typer.BadParameter("URL file contains no crawl targets")
    if invalid_lines:
        lines = ", ".join(str(line_number) for line_number in invalid_lines[:10])
        raise typer.BadParameter(f"invalid or disallowed product URL on line(s): {lines}")
    if duplicate_count:
        raise typer.BadParameter(f"URL file contains {duplicate_count} duplicate URL(s)")
    typer.echo(json.dumps({"valid_urls": len(urls)}, indent=2))


@app.command("show-crawl-health")
def show_crawl_health(
    limit: Annotated[int, typer.Option(min=1, max=100)] = 10,
) -> None:
    """Display recent versioned crawl health reports without changing crawler state."""
    engine = build_engine(get_settings().database_url)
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
