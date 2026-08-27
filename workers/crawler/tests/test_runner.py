from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import jumia_scraper.runner as runner_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    Base,
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    MonitoringTarget,
    MonitoringTargetStatus,
    RawArtifact,
)
from jumia_scraper.runner import (
    ScheduledCrawlError,
    ScheduledCrawlResult,
    run_autonomous_crawl,
    run_category_rank_crawl,
    run_scheduled_crawl,
)
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


def _settings() -> CrawlerSettings:
    return CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )


def _report(status: CrawlHealthStatus) -> CrawlHealthReport:
    now = datetime.now(UTC)
    return CrawlHealthReport(
        crawl_run_id=UUID("80c95ba3-2fb4-4d9c-b3ed-ff67e4fd999c"),
        source="jumia_ke",
        run_type="daily",
        status=status,
        algorithm_version="crawl-health-v1",
        metrics={},
        reasons=[],
        created_at=now,
    )


def _materialize_one(*_args: object, **_kwargs: object) -> int:
    return 1


def _successful_command(_command: list[str]) -> int:
    return 0


def _failed_command(_command: list[str]) -> int:
    return 7


def _healthy_report(_settings: CrawlerSettings, _started_at: datetime) -> CrawlHealthReport:
    return _report(CrawlHealthStatus.HEALTHY)


def _degraded_report(_settings: CrawlerSettings, _started_at: datetime) -> CrawlHealthReport:
    return _report(CrawlHealthStatus.DEGRADED)


def test_scheduled_runner_migrates_crawls_and_requires_healthy_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    def materialize(seed_uri: str, destination: Path, **_: object) -> int:
        assert seed_uri == "s3://crawler-data/seeds/reviewed.txt"
        destination.write_text("https://www.jumia.co.ke/product-123.html\n")
        return 1

    def run_command(command: list[str]) -> int:
        commands.append(command)
        return 0

    monkeypatch.setattr(runner_module, "materialize_reviewed_seed", materialize)
    monkeypatch.setattr(runner_module, "_run_command", run_command)
    monkeypatch.setattr(runner_module, "latest_health_report", _healthy_report)

    result = run_scheduled_crawl(_settings(), seed_uri="s3://crawler-data/seeds/reviewed.txt")

    assert result.status == "healthy"
    assert result.target_count == 1
    assert commands[0][-3:] == ["alembic", "upgrade", "head"]
    assert commands[1][2:5] == ["scrapy", "crawl", "jumia_products"]


def test_scheduled_runner_fails_when_health_is_unhealthy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "materialize_reviewed_seed", _materialize_one)
    monkeypatch.setattr(runner_module, "_run_command", _successful_command)
    monkeypatch.setattr(runner_module, "latest_health_report", _degraded_report)

    with pytest.raises(ScheduledCrawlError, match="SCHEDULED_CRAWL_UNHEALTHY") as raised:
        run_scheduled_crawl(_settings(), seed_uri="seed.txt", migrate=False)

    assert raised.value.exit_code == 3


def test_scheduled_runner_stops_when_migration_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "materialize_reviewed_seed", _materialize_one)
    monkeypatch.setattr(runner_module, "_run_command", _failed_command)

    with pytest.raises(ScheduledCrawlError, match="migration failed") as raised:
        run_scheduled_crawl(_settings(), seed_uri="seed.txt")

    assert raised.value.exit_code == 2


def test_scheduled_runner_stops_when_seed_exceeds_daily_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def materialize_too_many(*_args: object, **_kwargs: object) -> int:
        return 81

    monkeypatch.setattr(
        runner_module,
        "materialize_reviewed_seed",
        materialize_too_many,
    )
    command_called = False

    def run_command(_command: list[str]) -> int:
        nonlocal command_called
        command_called = True
        return 0

    monkeypatch.setattr(runner_module, "_run_command", run_command)

    with pytest.raises(ScheduledCrawlError, match="CRAWLER_SCHEDULED_MAX_URLS=80") as raised:
        run_scheduled_crawl(_settings(), seed_uri="seed.txt")

    assert raised.value.exit_code == 2
    assert command_called is False


def test_category_rank_runner_is_bounded_migrated_and_health_gated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = tmp_path / "categories.txt"
    seed.write_text("https://www.jumia.co.ke/phones-tablets/\n")
    commands: list[list[str]] = []

    def run_command(command: list[str]) -> int:
        commands.append(command)
        return 0

    def healthy_report(
        settings: CrawlerSettings,
        started_at: datetime,
        *,
        run_type: str = "daily",
    ) -> CrawlHealthReport:
        del settings, started_at
        assert run_type == "category_rank_daily"
        report = _report(CrawlHealthStatus.HEALTHY)
        report.run_type = run_type
        return report

    monkeypatch.setattr(runner_module, "_run_command", run_command)
    monkeypatch.setattr(runner_module, "latest_health_report", healthy_report)
    settings = _settings().model_copy(
        update={"crawler_category_rank_enabled": True, "crawler_rank_max_categories": 1}
    )

    result = run_category_rank_crawl(settings, seed_file=seed)

    assert result.status == "healthy"
    assert result.target_count == 1
    assert commands[0][-3:] == ["alembic", "upgrade", "head"]
    assert commands[1][2:5] == ["scrapy", "crawl", "jumia_category_ranks"]


def test_category_rank_runner_rejects_excess_seed_before_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = tmp_path / "categories.txt"
    seed.write_text(
        "https://www.jumia.co.ke/phones-tablets/\nhttps://www.jumia.co.ke/electronics/\n"
    )
    command_called = False

    def run_command(_command: list[str]) -> int:
        nonlocal command_called
        command_called = True
        return 0

    monkeypatch.setattr(runner_module, "_run_command", run_command)
    settings = _settings().model_copy(
        update={"crawler_category_rank_enabled": True, "crawler_rank_max_categories": 1}
    )

    with pytest.raises(ScheduledCrawlError, match="CRAWLER_RANK_MAX_CATEGORIES=1"):
        run_category_rank_crawl(settings, seed_file=seed)

    assert command_called is False


def test_autonomous_runner_discovers_and_claims_disjoint_batches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'autonomous.sqlite3'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    settings = CrawlerSettings(
        database_url=database_url,
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_target_capacity=3,
        crawler_exploration_percent=33,
        crawler_scheduled_max_urls=2,
        crawler_discovery_max_urls=3,
        crawler_discovery_attempts_per_run=1,
    )
    commands: list[list[str]] = []

    def run_command(command: list[str]) -> int:
        commands.append(command)
        output_argument = next(
            (argument for argument in command if argument.startswith("output_file=")),
            None,
        )
        if output_argument is not None:
            Path(output_argument.removeprefix("output_file=")).write_text(
                "\n".join(
                    [
                        "https://www.jumia.co.ke/product-100.html",
                        "https://www.jumia.co.ke/product-101.html",
                        "https://www.jumia.co.ke/product-102.html",
                    ]
                )
                + "\n"
            )
        return 0

    def scheduled_result(
        _settings: CrawlerSettings, *, seed_uri: str, migrate: bool
    ) -> ScheduledCrawlResult:
        assert migrate is False
        urls = Path(seed_uri).read_text().splitlines()
        assert 1 <= len(urls) <= 2
        return ScheduledCrawlResult(
            run_id="80c95ba3-2fb4-4d9c-b3ed-ff67e4fd999c",
            status="healthy",
            target_count=len(urls),
            created_at=datetime.now(UTC),
        )

    monkeypatch.setattr(runner_module, "_run_command", run_command)
    monkeypatch.setattr(runner_module, "run_scheduled_crawl", scheduled_result)

    first = run_autonomous_crawl(settings)
    second = run_autonomous_crawl(settings, migrate=False)
    third = run_autonomous_crawl(settings, migrate=False)

    assert first.discovered_count == 3
    assert first.target_count == 2
    assert second.discovered_count == 0
    assert second.target_count == 1
    assert third.status == "idle"
    assert third.target_count == 0
    assert sum("jumia_sitemap_discovery" in command for command in commands) == 1


def test_autonomous_runner_releases_claims_after_failed_crawl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'release.sqlite3'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    settings = CrawlerSettings(
        database_url=database_url,
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_target_capacity=1,
        crawler_scheduled_max_urls=1,
        crawler_discovery_max_urls=1,
        crawler_discovery_attempts_per_run=1,
    )

    def run_command(command: list[str]) -> int:
        output_argument = next(
            (argument for argument in command if argument.startswith("output_file=")),
            None,
        )
        if output_argument is not None:
            Path(output_argument.removeprefix("output_file=")).write_text(
                "https://www.jumia.co.ke/product-100.html\n"
            )
        return 0

    def fail_crawl(
        _settings: CrawlerSettings, *, seed_uri: str, migrate: bool
    ) -> ScheduledCrawlResult:
        del seed_uri, migrate
        raise ScheduledCrawlError("crawl failed", exit_code=3)

    monkeypatch.setattr(runner_module, "_run_command", run_command)
    monkeypatch.setattr(runner_module, "run_scheduled_crawl", fail_crawl)

    with pytest.raises(ScheduledCrawlError, match="crawl failed"):
        run_autonomous_crawl(settings, migrate=False)

    engine = create_engine(database_url)
    with Session(engine) as session:
        target = session.scalar(select(MonitoringTarget))
        assert target is not None
        assert target.last_planned_date is None
    engine.dispose()


def test_autonomous_runner_replaces_invalid_target_in_same_workflow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'replacement.sqlite3'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    engine.dispose()
    settings = CrawlerSettings(
        database_url=database_url,
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_target_capacity=1,
        crawler_exploration_percent=0,
        crawler_scheduled_max_urls=1,
        crawler_discovery_max_urls=1,
        crawler_discovery_attempts_per_run=1,
    )
    discovered_urls = iter(
        [
            "https://www.jumia.co.ke/product-100.html",
            "https://www.jumia.co.ke/product-101.html",
        ]
    )

    def run_command(command: list[str]) -> int:
        output_argument = next(
            (argument for argument in command if argument.startswith("output_file=")),
            None,
        )
        if output_argument is not None:
            Path(output_argument.removeprefix("output_file=")).write_text(
                f"{next(discovered_urls)}\n"
            )
        return 0

    run_id = UUID("80c95ba3-2fb4-4d9c-b3ed-ff67e4fd999c")

    def scheduled_result(
        _settings: CrawlerSettings, *, seed_uri: str, migrate: bool
    ) -> ScheduledCrawlResult:
        assert migrate is False
        requested_url = Path(seed_uri).read_text().strip()
        fetched_at = datetime.now(UTC)
        database_engine = create_engine(database_url)
        with Session(database_engine) as session:
            session.add(
                CrawlRun(
                    id=run_id,
                    source="jumia_ke",
                    run_type="daily",
                    scheduled_for=fetched_at,
                    parser_version="test-v1",
                )
            )
            session.add(
                RawArtifact(
                    crawl_run_id=run_id,
                    source="jumia_ke",
                    requested_url=requested_url,
                    response_url="https://www.jumia.co.ke/womens-jeans/?oos=1",
                    url_sha256="a" * 64,
                    storage_backend="test",
                    storage_key="tests/invalid.html.gz",
                    content_type="text/html",
                    content_encoding="gzip",
                    http_status=200,
                    response_headers={},
                    content_sha256="b" * 64,
                    uncompressed_size=100,
                    compressed_size=50,
                    parser_version="test-v1",
                    retention_class=ArtifactRetentionClass.EXTENDED,
                    retention_reason=ArtifactRetentionReason.PARSE_FAILURE,
                    fetched_at=fetched_at,
                )
            )
            session.commit()
        database_engine.dispose()
        return ScheduledCrawlResult(
            run_id=str(run_id),
            status="healthy",
            target_count=1,
            created_at=fetched_at,
        )

    monkeypatch.setattr(runner_module, "_run_command", run_command)
    monkeypatch.setattr(runner_module, "run_scheduled_crawl", scheduled_result)

    result = run_autonomous_crawl(settings, migrate=False)

    assert result.invalid_retired_count == 1
    assert result.replacement_count == 1
    assert result.discovered_count == 2
    database_engine = create_engine(database_url)
    with Session(database_engine) as session:
        active = session.scalar(
            select(MonitoringTarget).where(MonitoringTarget.status == MonitoringTargetStatus.ACTIVE)
        )
        assert active is not None
        assert active.canonical_url == "https://www.jumia.co.ke/product-101.html"
    database_engine.dispose()
