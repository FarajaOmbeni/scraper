from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any, cast

from scrapy.crawler import Crawler
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from jumia_scraper.artifacts import ArtifactStore, LocalGzipArtifactStore, S3GzipArtifactStore
from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine, build_session_factory
from jumia_scraper.models import CrawlRun
from jumia_scraper.monitoring import record_field_presence
from jumia_scraper.parser import PARSER_VERSION
from jumia_scraper.persistence import (
    persist_observation,
    persist_parser_failure,
    persist_raw_artifact,
)
from jumia_scraper.schemas import CrawledResponse


class PostgresObservationPipeline:
    def __init__(self, crawler: Crawler | None = None) -> None:
        self._crawler = crawler
        self._engine: Engine | None = None
        self._factory: sessionmaker[Session] | None = None
        self._session: Session | None = None
        self._run: CrawlRun | None = None
        self._artifact_store: ArtifactStore | None = None

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> PostgresObservationPipeline:
        return cls(crawler)

    def open_spider(self) -> None:
        settings = get_settings()
        self._engine = build_engine(settings.resolved_database_url)
        self._factory = build_session_factory(self._engine)
        self._session = self._factory()
        self._artifact_store = (
            S3GzipArtifactStore(
                bucket=settings.crawler_artifact_bucket,
                prefix=settings.crawler_artifact_prefix,
                region_name=settings.crawler_object_store_region,
                endpoint_url=settings.crawler_object_store_endpoint_url,
            )
            if settings.crawler_artifact_bucket
            else LocalGzipArtifactStore(settings.crawler_artifact_root)
        )
        self._run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=datetime.now(UTC),
            parser_version=PARSER_VERSION,
        )
        self._session.add(self._run)
        self._session.commit()
        if self._crawler is not None:
            self._crawler.stats.set_value("crawl/run_id", str(self._run.id))
            self._crawler.stats.set_value(
                "deployment/trigger_event",
                os.environ.get("GITHUB_EVENT_NAME", "local"),
            )
            workflow_run_id = os.environ.get("GITHUB_RUN_ID")
            if workflow_run_id:
                self._crawler.stats.set_value("deployment/workflow_run_id", workflow_run_id)
            spider = self._crawler.spider
            start_urls: object = getattr(spider, "start_urls", []) if spider else []
            target_count = (
                len(cast(list[object], start_urls)) if isinstance(start_urls, list) else 0
            )
            self._crawler.stats.set_value("crawl/targets_scheduled", target_count)

    def process_item(self, item: dict[str, Any]) -> dict[str, Any]:
        if self._session is None or self._run is None or self._artifact_store is None:
            raise RuntimeError("pipeline has not been opened")
        try:
            capture = CrawledResponse.model_validate(item)
            stored = self._artifact_store.store(
                source=capture.source,
                response_url=str(capture.response_url),
                fetched_at=capture.fetched_at,
                body=capture.body,
                content_type=capture.content_type,
            )
            artifact, artifact_inserted = persist_raw_artifact(
                self._session,
                capture,
                self._run,
                stored,
                parser_version=PARSER_VERSION,
            )

            stats = self._crawler.stats if self._crawler is not None else None
            if stats is not None:
                stats.inc_value("artifacts/metadata_inserted", int(artifact_inserted))
                stats.inc_value("artifacts/objects_written", int(stored.created))

            if capture.parsed_listing is not None:
                if stats is not None:
                    record_field_presence(stats, capture.parsed_listing)
                result = persist_observation(
                    self._session,
                    capture.parsed_listing,
                    self._run,
                    raw_artifact_id=artifact.id,
                )
                if stats is not None:
                    stats.inc_value("persistence/observations_inserted", int(result.inserted))
                    stats.inc_value("persistence/observations_unchanged", int(not result.inserted))
            else:
                _, quarantined = persist_parser_failure(
                    self._session,
                    capture,
                    artifact,
                    parser_version=PARSER_VERSION,
                )
                if stats is not None:
                    stats.inc_value("parser/quarantined", int(quarantined))

            self._session.commit()
        except Exception:
            self._session.rollback()
            if self._crawler is not None:
                self._crawler.stats.inc_value("pipeline/errors")
            raise
        return item

    def close_spider(self) -> None:
        if self._session is None:
            return
        self._session.close()
        if self._engine is not None:
            self._engine.dispose()
