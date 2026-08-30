from __future__ import annotations

from pathlib import Path

import pytest
from jumia_scraper.config import CrawlerSettings
from pydantic import SecretStr, ValidationError


def test_user_agent_contains_identified_contact() -> None:
    settings = CrawlerSettings(crawler_contact="crawl@example.test")

    assert settings.validated_user_agent() == ("JumiaResearchBot/0.1 (+mailto:crawl@example.test)")
    assert settings.download_delay_seconds == 4.0


def test_live_fetch_is_fail_closed() -> None:
    settings = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=False,
    )

    with pytest.raises(RuntimeError, match="Live fetching is disabled"):
        settings.assert_live_fetch_allowed()


def test_live_fetch_requires_contact() -> None:
    settings = CrawlerSettings(crawler_contact="", crawler_live_fetch_enabled=True)

    with pytest.raises(ValueError, match="CRAWLER_CONTACT"):
        settings.assert_live_fetch_allowed()


def test_http_contact_is_accepted() -> None:
    settings = CrawlerSettings(
        crawler_contact="https://example.test/crawler",
        crawler_live_fetch_enabled=True,
    )

    settings.assert_live_fetch_allowed()
    assert settings.validated_user_agent().endswith("(+https://example.test/crawler)")


def test_invalid_contact_is_rejected() -> None:
    settings = CrawlerSettings(crawler_contact="not-a-contact")

    with pytest.raises(ValueError, match="monitored email"):
        settings.validated_user_agent()


def test_request_rate_has_conservative_hard_limit() -> None:
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_requests_per_minute=61)


def test_retry_controls_are_bounded_and_backoff_cap_follows_base() -> None:
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_retry_times=6)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_circuit_breaker_failure_threshold=1)
    with pytest.raises(ValidationError, match="BACKOFF_MAX_SECONDS"):
        CrawlerSettings(
            crawler_retry_backoff_base_seconds=30,
            crawler_retry_backoff_max_seconds=10,
        )


def test_discovery_has_hard_safety_limits() -> None:
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_discovery_max_sitemaps=6)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_discovery_max_urls=1_001)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_scheduled_max_urls=1_001)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_target_capacity=1_001)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_exploration_percent=101)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_category_percent=101)
    with pytest.raises(ValidationError, match="cannot exceed 100"):
        CrawlerSettings(crawler_exploration_percent=60, crawler_category_percent=41)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_auto_rotate_days=366)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_target_failure_threshold=1)


def test_cloud_database_fields_build_encoded_dsn() -> None:
    settings = CrawlerSettings(
        crawler_db_host="database.internal",
        crawler_db_name="market_data",
        crawler_db_user="crawler",
        crawler_db_password=SecretStr("p@ss:/word"),
    )

    assert settings.resolved_database_url == (
        "postgresql+psycopg://crawler:p%40ss%3A%2Fword@database.internal:5432/market_data"
    )


def test_cloud_database_fields_are_all_required() -> None:
    settings = CrawlerSettings(crawler_db_host="database.internal")

    with pytest.raises(ValueError, match="CRAWLER_DB_NAME"):
        _ = settings.resolved_database_url


def test_jumia_api_requires_https() -> None:
    with pytest.raises(ValidationError, match="JUMIA_API_BASE_URL"):
        CrawlerSettings(jumia_api_base_url="http://vendor-api.example.test")


def test_rotated_jumia_refresh_token_file_takes_precedence(tmp_path: Path) -> None:
    token_path = tmp_path / "refresh_token"
    token_path.write_text("rotated-token\n")
    token_path.chmod(0o600)
    settings = CrawlerSettings(
        jumia_api_refresh_token=SecretStr("stale-env-token"),
        jumia_api_refresh_token_file=token_path,
    )

    assert settings.resolved_jumia_refresh_token() == "rotated-token"


def test_jumia_refresh_token_file_rejects_open_permissions(tmp_path: Path) -> None:
    token_path = tmp_path / "refresh_token"
    token_path.write_text("token\n")
    token_path.chmod(0o644)
    settings = CrawlerSettings(jumia_api_refresh_token_file=token_path)

    with pytest.raises(ValueError, match="0600"):
        settings.resolved_jumia_refresh_token()
