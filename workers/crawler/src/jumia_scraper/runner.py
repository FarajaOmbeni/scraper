from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from jumia_scraper.config import CrawlerSettings
from jumia_scraper.db import build_engine
from jumia_scraper.models import CrawlHealthReport, CrawlHealthStatus
from jumia_scraper.rankings import load_reviewed_category_seed
from jumia_scraper.seeds import load_reviewed_seed, materialize_reviewed_seed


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


@dataclass(frozen=True, slots=True)
class AutonomousCrawlResult:
    status: str
    target_count: int
    discovered_count: int
    rotated_count: int
    invalid_retired_count: int
    replacement_count: int
    category_candidate_count: int
    category_active_count: int
    category_activated_count: int
    category_promoted_count: int
    category_reactivated_count: int
    category_retired_count: int
    run_id: str | None
    created_at: datetime


def _run_command(command: list[str]) -> int:
    return subprocess.run(command, check=False).returncode


def _fill_monitoring_deficit(
    settings: CrawlerSettings,
    engine: Engine,
    temporary_root: Path,
    *,
    now: datetime,
    phase: str,
) -> int:
    from jumia_scraper.autonomy import (
        activate_candidates,
        active_deficit,
        advance_discovery_shard,
        sync_control,
    )

    activated = 0
    for attempt in range(settings.crawler_discovery_attempts_per_run):
        with Session(engine) as session:
            control = sync_control(session, settings, now=now)
            if active_deficit(session, control) == 0:
                break
            shard_offset = control.discovery_shard_offset

        discovery_path = temporary_root / f"discovery-{phase}-{attempt}.txt"
        discovery_exit = _run_command(
            [
                sys.executable,
                "-m",
                "scrapy",
                "crawl",
                "jumia_sitemap_discovery",
                "-a",
                f"output_file={discovery_path}",
                "-a",
                f"max_sitemaps={settings.crawler_discovery_max_sitemaps}",
                "-a",
                f"max_urls={settings.crawler_discovery_max_urls}",
                "-a",
                f"shard_offset={shard_offset}",
            ]
        )
        if discovery_exit:
            raise ScheduledCrawlError(
                f"autonomous discovery failed with exit code {discovery_exit}",
                exit_code=2,
            )
        candidates = load_reviewed_seed(discovery_path)
        with Session(engine) as session:
            control = sync_control(session, settings, now=now)
            activated += activate_candidates(session, control, candidates, now=now)
            advance_discovery_shard(
                control,
                amount=settings.crawler_discovery_max_sitemaps,
                now=now,
            )
            session.commit()
    return activated


def latest_health_report(
    settings: CrawlerSettings,
    started_at: datetime,
    *,
    run_type: str = "daily",
) -> CrawlHealthReport | None:
    engine = build_engine(settings.resolved_database_url)
    try:
        with Session(engine) as session:
            return session.scalar(
                select(CrawlHealthReport)
                .where(
                    CrawlHealthReport.source == "jumia_ke",
                    CrawlHealthReport.run_type == run_type,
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


def run_category_rank_crawl(
    settings: CrawlerSettings,
    *,
    seed_file: Path,
    migrate: bool = True,
) -> ScheduledCrawlResult:
    """Collect one daily visible-position snapshot from each reviewed category page."""
    settings.assert_category_rank_fetch_allowed()
    try:
        target_urls = load_reviewed_category_seed(seed_file)
    except (OSError, ValueError) as error:
        raise ScheduledCrawlError(
            f"category seed validation failed: {error}", exit_code=2
        ) from error
    if len(target_urls) > settings.crawler_rank_max_categories:
        raise ScheduledCrawlError(
            f"category seed contains {len(target_urls)} URLs, exceeding "
            f"CRAWLER_RANK_MAX_CATEGORIES={settings.crawler_rank_max_categories}",
            exit_code=2,
        )

    if migrate:
        migration_exit = _run_command([sys.executable, "-m", "alembic", "upgrade", "head"])
        if migration_exit:
            raise ScheduledCrawlError(
                f"database migration failed with exit code {migration_exit}", exit_code=2
            )

    started_at = datetime.now(UTC)
    crawl_exit = _run_command(
        [
            sys.executable,
            "-m",
            "scrapy",
            "crawl",
            "jumia_category_ranks",
            "-a",
            f"url_file={seed_file.expanduser().resolve()}",
        ]
    )
    if crawl_exit:
        raise ScheduledCrawlError(
            f"category-position crawler failed with exit code {crawl_exit}", exit_code=2
        )

    report = latest_health_report(
        settings,
        started_at,
        run_type="category_rank_daily",
    )
    if report is None:
        raise ScheduledCrawlError(
            "category-position crawler completed without a persisted health report",
            exit_code=3,
        )
    if report.status != CrawlHealthStatus.HEALTHY:
        raise ScheduledCrawlError(
            "CATEGORY_RANK_CRAWL_UNHEALTHY "
            f"run_id={report.crawl_run_id} status={report.status.value}",
            exit_code=3,
        )
    return ScheduledCrawlResult(
        run_id=str(report.crawl_run_id),
        status=report.status.value,
        target_count=len(target_urls),
        created_at=report.created_at,
    )


def run_autonomous_crawl(
    settings: CrawlerSettings,
    *,
    migrate: bool = True,
) -> AutonomousCrawlResult:
    from jumia_scraper.autonomy import (
        claim_due_targets,
        maybe_auto_rotate,
        reconcile_category_lane,
        reconcile_healthy_run_targets,
        release_claimed_targets,
        sync_control,
    )

    settings.assert_live_fetch_allowed()
    if migrate:
        migration_exit = _run_command([sys.executable, "-m", "alembic", "upgrade", "head"])
        if migration_exit:
            raise ScheduledCrawlError(
                f"database migration failed with exit code {migration_exit}", exit_code=2
            )

    now = datetime.now(UTC)
    planned_date = now.date()
    discovered_count = 0
    engine = build_engine(settings.resolved_database_url)
    claimed_urls: list[str] = []
    try:
        with TemporaryDirectory(prefix="jumia-autonomous-") as temporary_directory:
            temporary_root = Path(temporary_directory)
            with Session(engine) as session:
                control = sync_control(session, settings, now=now)
                rotated_count = maybe_auto_rotate(session, control, now=now)
                category_sync = reconcile_category_lane(
                    session,
                    control,
                    now=now,
                    lookback_days=settings.crawler_category_candidate_lookback_days,
                )
                session.commit()

            category_candidate_count = category_sync.candidate_count
            category_active_count = category_sync.active_count
            category_activated_count = category_sync.activated_count
            category_promoted_count = category_sync.promoted_count
            category_reactivated_count = category_sync.reactivated_count
            category_retired_count = (
                category_sync.retired_category_count + category_sync.retired_other_count
            )

            discovered_count += _fill_monitoring_deficit(
                settings,
                engine,
                temporary_root,
                now=now,
                phase="before-crawl",
            )

            with Session(engine) as session:
                control = sync_control(session, settings, now=now)
                claimed_urls = claim_due_targets(
                    session,
                    planned_date=planned_date,
                    limit=settings.crawler_scheduled_max_urls,
                )
                session.commit()

            if not claimed_urls:
                return AutonomousCrawlResult(
                    status="idle",
                    target_count=0,
                    discovered_count=discovered_count,
                    rotated_count=rotated_count,
                    invalid_retired_count=0,
                    replacement_count=0,
                    category_candidate_count=category_candidate_count,
                    category_active_count=category_active_count,
                    category_activated_count=category_activated_count,
                    category_promoted_count=category_promoted_count,
                    category_reactivated_count=category_reactivated_count,
                    category_retired_count=category_retired_count,
                    run_id=None,
                    created_at=now,
                )

            seed_path = temporary_root / "claimed-targets.txt"
            seed_path.write_text("\n".join(claimed_urls) + "\n", encoding="utf-8")
            try:
                result = run_scheduled_crawl(
                    settings,
                    seed_uri=str(seed_path),
                    migrate=False,
                )
            except Exception:
                with Session(engine) as session:
                    release_claimed_targets(
                        session,
                        claimed_urls,
                        planned_date=planned_date,
                    )
                    session.commit()
                raise

            with Session(engine) as session:
                reconciliation = reconcile_healthy_run_targets(
                    session,
                    crawl_run_id=result.run_id,
                    claimed_urls=claimed_urls,
                    failure_threshold=settings.crawler_target_failure_threshold,
                    now=datetime.now(UTC),
                )
                session.commit()

            replacement_count = 0
            if reconciliation.retired:
                category_now = datetime.now(UTC)
                with Session(engine) as session:
                    control = sync_control(session, settings, now=category_now)
                    category_replacement = reconcile_category_lane(
                        session,
                        control,
                        now=category_now,
                        lookback_days=settings.crawler_category_candidate_lookback_days,
                    )
                    session.commit()
                category_candidate_count = category_replacement.candidate_count
                category_active_count = category_replacement.active_count
                category_activated_count += category_replacement.activated_count
                category_promoted_count += category_replacement.promoted_count
                category_reactivated_count += category_replacement.reactivated_count
                category_retired_count += (
                    category_replacement.retired_category_count
                    + category_replacement.retired_other_count
                )
                category_filled_count = (
                    category_replacement.activated_count + category_replacement.reactivated_count
                )
                sitemap_filled_count = _fill_monitoring_deficit(
                    settings,
                    engine,
                    temporary_root,
                    now=datetime.now(UTC),
                    phase="after-crawl",
                )
                replacement_count = category_filled_count + sitemap_filled_count
                discovered_count += sitemap_filled_count

            return AutonomousCrawlResult(
                status=result.status,
                target_count=result.target_count,
                discovered_count=discovered_count,
                rotated_count=rotated_count,
                invalid_retired_count=reconciliation.retired,
                replacement_count=replacement_count,
                category_candidate_count=category_candidate_count,
                category_active_count=category_active_count,
                category_activated_count=category_activated_count,
                category_promoted_count=category_promoted_count,
                category_reactivated_count=category_reactivated_count,
                category_retired_count=category_retired_count,
                run_id=result.run_id,
                created_at=result.created_at,
            )
    finally:
        engine.dispose()
