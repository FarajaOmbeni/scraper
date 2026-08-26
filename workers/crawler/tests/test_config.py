from __future__ import annotations

import pytest
from jumia_scraper.config import CrawlerSettings
from pydantic import ValidationError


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


def test_discovery_has_hard_safety_limits() -> None:
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_discovery_max_sitemaps=6)
    with pytest.raises(ValidationError):
        CrawlerSettings(crawler_discovery_max_urls=1_001)
