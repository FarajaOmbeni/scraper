from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class CrawlerSettings(BaseSettings):
    """Runtime settings with a fail-closed live-crawl gate."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://scraper:scraper@localhost:5432/scraper"
    crawler_db_host: str = ""
    crawler_db_port: int = Field(default=5432, ge=1, le=65_535)
    crawler_db_name: str = ""
    crawler_db_user: str = ""
    crawler_db_password: SecretStr = SecretStr("")
    crawler_bot_name: str = "JumiaResearchBot"
    crawler_contact: str = ""
    crawler_requests_per_minute: int = Field(default=15, ge=1, le=60)
    crawler_concurrent_requests_per_domain: int = Field(default=1, ge=1, le=4)
    crawler_download_timeout_seconds: int = Field(default=30, ge=5, le=120)
    crawler_download_maxsize_bytes: int = Field(default=5_000_000, ge=100_000, le=25_000_000)
    crawler_retry_times: int = Field(default=2, ge=0, le=5)
    crawler_retry_backoff_base_seconds: float = Field(default=5.0, ge=0.1, le=60)
    crawler_retry_backoff_max_seconds: float = Field(default=60.0, ge=1, le=300)
    crawler_circuit_breaker_failure_threshold: int = Field(default=3, ge=2, le=20)
    crawler_artifact_root: Path = Path(".local/artifacts")
    crawler_artifact_bucket: str = ""
    crawler_artifact_prefix: str = "artifacts"
    crawler_object_store_endpoint_url: str = ""
    crawler_object_store_region: str = ""
    crawler_seed_uri: str = ""
    crawler_scheduled_max_urls: int = Field(default=80, ge=1, le=1_000)
    crawler_target_capacity: int = Field(default=240, ge=1, le=1_000)
    crawler_exploration_percent: int = Field(default=20, ge=0, le=100)
    crawler_category_percent: int = Field(default=20, ge=0, le=100)
    crawler_category_candidate_lookback_days: int = Field(default=7, ge=1, le=90)
    crawler_auto_rotate_days: int = Field(default=30, ge=0, le=365)
    crawler_target_failure_threshold: int = Field(default=3, ge=2, le=10)
    crawler_discovery_attempts_per_run: int = Field(default=2, ge=1, le=5)
    crawler_discovery_max_sitemaps: int = Field(default=1, ge=1, le=5)
    crawler_discovery_max_urls: int = Field(default=100, ge=1, le=1_000)
    crawler_category_rank_enabled: bool = False
    crawler_rank_max_categories: int = Field(default=5, ge=1, le=100)
    crawler_rank_max_pages: int = Field(default=1, ge=1, le=3)
    crawler_sitemap_max_decompressed_bytes: int = Field(
        default=15_000_000, ge=1_000_000, le=50_000_000
    )
    crawler_min_parser_success_rate: float = Field(default=0.95, ge=0, le=1)
    crawler_min_coverage_rate: float = Field(default=0.95, ge=0, le=1)
    crawler_completeness_drop_threshold: float = Field(default=0.20, ge=0.01, le=1)
    crawler_alert_spool_root: Path = Path(".local/alerts")
    crawler_live_fetch_enabled: bool = False
    jumia_api_base_url: str = "https://vendor-api.jumia.com"
    jumia_api_client_id: str = ""
    jumia_api_client_secret: SecretStr = SecretStr("")
    jumia_api_refresh_token: SecretStr = SecretStr("")
    jumia_api_refresh_token_file: Path = Path(".local/jumia/refresh_token")
    jumia_api_timeout_seconds: int = Field(default=30, ge=5, le=120)

    @field_validator("crawler_bot_name")
    @classmethod
    def validate_bot_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(character.isspace() for character in cleaned):
            raise ValueError("crawler bot name must be a non-empty HTTP product token")
        return cleaned

    @model_validator(mode="after")
    def validate_monitoring_lane_percentages(self) -> CrawlerSettings:
        total = self.crawler_exploration_percent + self.crawler_category_percent
        if total > 100:
            raise ValueError(
                "CRAWLER_EXPLORATION_PERCENT plus CRAWLER_CATEGORY_PERCENT cannot exceed 100"
            )
        return self

    @model_validator(mode="after")
    def validate_retry_backoff(self) -> CrawlerSettings:
        if self.crawler_retry_backoff_max_seconds < self.crawler_retry_backoff_base_seconds:
            raise ValueError(
                "CRAWLER_RETRY_BACKOFF_MAX_SECONDS cannot be less than "
                "CRAWLER_RETRY_BACKOFF_BASE_SECONDS"
            )
        return self

    @field_validator("jumia_api_base_url")
    @classmethod
    def validate_jumia_api_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlparse(cleaned)
        if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
            raise ValueError("JUMIA_API_BASE_URL must be an HTTPS origin or path without a query")
        return cleaned

    @property
    def download_delay_seconds(self) -> float:
        return 60.0 / self.crawler_requests_per_minute

    @property
    def resolved_database_url(self) -> str:
        """Build a DSN from cloud fields without putting its password in IaC state."""
        if not self.crawler_db_host.strip():
            return self.database_url

        password = self.crawler_db_password.get_secret_value()
        missing = [
            name
            for name, value in (
                ("CRAWLER_DB_NAME", self.crawler_db_name),
                ("CRAWLER_DB_USER", self.crawler_db_user),
                ("CRAWLER_DB_PASSWORD", password),
            )
            if not value.strip()
        ]
        if missing:
            raise ValueError(f"cloud database configuration is missing: {', '.join(missing)}")
        return URL.create(
            "postgresql+psycopg",
            username=self.crawler_db_user,
            password=password,
            host=self.crawler_db_host,
            port=self.crawler_db_port,
            database=self.crawler_db_name,
        ).render_as_string(hide_password=False)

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

    def assert_category_rank_fetch_allowed(self) -> None:
        self.assert_live_fetch_allowed()
        if not self.crawler_category_rank_enabled:
            raise RuntimeError(
                "Category-position fetching is disabled. Recheck the current robots policy and "
                "set CRAWLER_CATEGORY_RANK_ENABLED=true before collecting category positions."
            )

    def resolved_jumia_refresh_token(self) -> str:
        """Prefer the locally persisted rotated token, then fall back to the environment."""
        path = self.jumia_api_refresh_token_file
        if path.exists():
            if not path.is_file():
                raise ValueError("JUMIA_API_REFRESH_TOKEN_FILE must point to a regular file")
            if os.name == "posix" and path.stat().st_mode & 0o077:
                raise ValueError(
                    "JUMIA_API_REFRESH_TOKEN_FILE permissions must be 0600 or stricter"
                )
            token = path.read_text(encoding="utf-8").strip()
            if not token:
                raise ValueError("JUMIA_API_REFRESH_TOKEN_FILE is empty")
            return token

        token = self.jumia_api_refresh_token.get_secret_value().strip()
        if not token:
            raise ValueError("JUMIA_API_REFRESH_TOKEN or its local token file is required")
        return token


@lru_cache(maxsize=1)
def get_settings() -> CrawlerSettings:
    return CrawlerSettings()
