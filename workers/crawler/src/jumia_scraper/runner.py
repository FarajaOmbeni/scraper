from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.config import CrawlerSettings
from jumia_scraper.db import build_engine
from jumia_scraper.models import CrawlHealthReport, CrawlHealthStatus
from jumia_scraper.seeds import materialize_reviewed_seed


class ScheduledCrawlError(RuntimeError):
    def __init__(self, message: str, *, exit_code: int) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True, slots=True)
class ScheduledCrawlResult:
    run_id: str
    status: str
    target_count: int
    created_at: datetime


def _run_command(command: list[str]) -> int:
    return subprocess.run(command, check=False).returncode


def latest_health_report(
    settings: CrawlerSettings, started_at: datetime
) -> CrawlHealthReport | None:
    engine = build_engine(settings.resolved_database_url)
    try:
        with Session(engine) as session:
            return session.scalar(
                select(CrawlHealthReport)
                .where(
                    CrawlHealthReport.source == "jumia_ke",
                    CrawlHealthReport.run_type == "daily",
                    CrawlHealthReport.created_at >= started_at,
                )
                .order_by(CrawlHealthReport.created_at.desc())
                .limit(1)
            )
    finally:
        engine.dispose()


def run_scheduled_crawl(
    settings: CrawlerSettings,
    *,
    seed_uri: str,
    migrate: bool = True,
) -> ScheduledCrawlResult:
    settings.assert_live_fetch_allowed()
    if not seed_uri.strip():
        raise ScheduledCrawlError("CRAWLER_SEED_URI or --seed-uri is required", exit_code=2)

    started_at = datetime.now(UTC)
    with TemporaryDirectory(prefix="jumia-crawl-") as temporary_directory:
        seed_path = Path(temporary_directory) / "reviewed-urls.txt"
        try:
            target_count = materialize_reviewed_seed(
                seed_uri,
                seed_path,
                region_name=settings.crawler_object_store_region,
                endpoint_url=settings.crawler_object_store_endpoint_url,
            )
        except ValueError as error:
            raise ScheduledCrawlError(f"seed validation failed: {error}", exit_code=2) from error
        if target_count > settings.crawler_scheduled_max_urls:
            raise ScheduledCrawlError(
                "seed contains "
                f"{target_count} URLs, exceeding CRAWLER_SCHEDULED_MAX_URLS="
                f"{settings.crawler_scheduled_max_urls}",
                exit_code=2,
            )

        if migrate:
            migration_exit = _run_command([sys.executable, "-m", "alembic", "upgrade", "head"])
            if migration_exit:
                raise ScheduledCrawlError(
                    f"database migration failed with exit code {migration_exit}", exit_code=2
                )

        crawl_exit = _run_command(
            [
                sys.executable,
                "-m",
                "scrapy",
                "crawl",
                "jumia_products",
                "-a",
                f"url_file={seed_path}",
            ]
        )
        if crawl_exit:
            raise ScheduledCrawlError(
                f"crawler process failed with exit code {crawl_exit}", exit_code=2
            )

    report = latest_health_report(settings, started_at)
    if report is None:
        raise ScheduledCrawlError(
            "crawler completed without a persisted health report", exit_code=3
        )
    if report.status != CrawlHealthStatus.HEALTHY:
        raise ScheduledCrawlError(
            f"SCHEDULED_CRAWL_UNHEALTHY run_id={report.crawl_run_id} status={report.status.value}",
            exit_code=3,
        )
    return ScheduledCrawlResult(
        run_id=str(report.crawl_run_id),
        status=report.status.value,
        target_count=target_count,
        created_at=report.created_at,
    )
