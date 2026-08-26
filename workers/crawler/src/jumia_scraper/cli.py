from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer

from jumia_scraper.config import get_settings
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
