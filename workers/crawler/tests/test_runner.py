from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import jumia_scraper.runner as runner_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import CrawlHealthReport, CrawlHealthStatus
from jumia_scraper.runner import ScheduledCrawlError, run_scheduled_crawl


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
        return 101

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

    with pytest.raises(ScheduledCrawlError, match="CRAWLER_SCHEDULED_MAX_URLS=100") as raised:
        run_scheduled_crawl(_settings(), seed_uri="seed.txt")

    assert raised.value.exit_code == 2
    assert command_called is False
