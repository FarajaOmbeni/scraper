from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class CrawlerSettings(BaseSettings):
    """Runtime settings with a fail-closed live-crawl gate."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://scraper:scraper@localhost:5432/scraper"
    crawler_bot_name: str = "JumiaResearchBot"
    crawler_contact: str = ""
    crawler_requests_per_minute: int = Field(default=15, ge=1, le=60)
    crawler_concurrent_requests_per_domain: int = Field(default=1, ge=1, le=4)
    crawler_download_timeout_seconds: int = Field(default=30, ge=5, le=120)
    crawler_download_maxsize_bytes: int = Field(default=5_000_000, ge=100_000, le=25_000_000)
    crawler_artifact_root: Path = Path(".local/artifacts")
    crawler_discovery_max_sitemaps: int = Field(default=1, ge=1, le=5)
    crawler_discovery_max_urls: int = Field(default=100, ge=1, le=1_000)
    crawler_sitemap_max_decompressed_bytes: int = Field(
        default=15_000_000, ge=1_000_000, le=50_000_000
    )
    crawler_min_parser_success_rate: float = Field(default=0.95, ge=0, le=1)
    crawler_min_coverage_rate: float = Field(default=0.95, ge=0, le=1)
    crawler_completeness_drop_threshold: float = Field(default=0.20, ge=0.01, le=1)
    crawler_alert_spool_root: Path = Path(".local/alerts")
    crawler_live_fetch_enabled: bool = False

    @field_validator("crawler_bot_name")
    @classmethod
    def validate_bot_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(character.isspace() for character in cleaned):
            raise ValueError("crawler bot name must be a non-empty HTTP product token")
        return cleaned

    @property
    def download_delay_seconds(self) -> float:
        return 60.0 / self.crawler_requests_per_minute

    def validated_user_agent(self) -> str:
        contact = self.crawler_contact.strip()
        if not contact:
            raise ValueError("CRAWLER_CONTACT is required before live fetching")

        if "@" not in contact:
            parsed = urlparse(contact)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("CRAWLER_CONTACT must be a monitored email or an HTTP(S) URL")

        contact_marker = (
            contact if contact.startswith(("http://", "https://")) else f"mailto:{contact}"
        )
        return f"{self.crawler_bot_name}/0.1 (+{contact_marker})"

    def assert_live_fetch_allowed(self) -> None:
        if not self.crawler_live_fetch_enabled:
            raise RuntimeError(
                "Live fetching is disabled. Review the target URLs and set "
                "CRAWLER_LIVE_FETCH_ENABLED=true before crawling."
            )
        self.validated_user_agent()


@lru_cache(maxsize=1)
def get_settings() -> CrawlerSettings:
    return CrawlerSettings()
