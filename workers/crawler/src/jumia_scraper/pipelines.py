from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from scrapy.crawler import Crawler
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from jumia_scraper.artifacts import LocalGzipArtifactStore
from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine, build_session_factory
from jumia_scraper.models import CrawlRun, CrawlRunStatus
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
        self._artifact_store: LocalGzipArtifactStore | None = None

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> PostgresObservationPipeline:
        return cls(crawler)

    def open_spider(self) -> None:
        settings = get_settings()
        self._engine = build_engine(settings.database_url)
        self._factory = build_session_factory(self._engine)
        self._session = self._factory()
        self._artifact_store = LocalGzipArtifactStore(settings.crawler_artifact_root)
        self._run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=datetime.now(UTC),
            parser_version=PARSER_VERSION,
        )
        self._session.add(self._run)
        self._session.commit()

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
            raise
        return item

    def close_spider(self) -> None:
        if self._session is None or self._run is None:
            return
        stats = self._crawler.stats.get_stats() if self._crawler is not None else {}
        failure_count = sum(
            int(stats.get(key, 0))
            for key in (
                "parser/errors",
                "spider_exceptions/count",
                "item_dropped_count",
            )
        )
        self._run.status = CrawlRunStatus.PARTIAL if failure_count else CrawlRunStatus.SUCCEEDED
        self._run.error_summary = (
            f"{failure_count} response or pipeline failure(s) require review"
            if failure_count
            else None
        )
        self._run.ended_at = datetime.now(UTC)
        self._run.stats = {
            str(key): value
            for key, value in stats.items()
            if isinstance(value, (str, int, float, bool)) or value is None
        }
        self._session.commit()
        self._session.close()
        if self._engine is not None:
            self._engine.dispose()
