from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from scrapy.crawler import Crawler
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine, build_session_factory
from jumia_scraper.models import CrawlRun
from jumia_scraper.persistence import persist_category_rank_page
from jumia_scraper.rankings import RANK_PARSER_VERSION
from jumia_scraper.schemas import ParsedCategoryRankPage


class PostgresCategoryRankPipeline:
    """Persist immutable visible category positions without altering product metadata."""

    def __init__(self, crawler: Crawler | None = None) -> None:
        self._crawler = crawler
        self._engine: Engine | None = None
        self._factory: sessionmaker[Session] | None = None
        self._session: Session | None = None
        self._run: CrawlRun | None = None

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> PostgresCategoryRankPipeline:
        return cls(crawler)

    def open_spider(self) -> None:
        settings = get_settings()
        self._engine = build_engine(settings.resolved_database_url)
        self._factory = build_session_factory(self._engine)
        self._session = self._factory()
        self._run = CrawlRun(
            source="jumia_ke",
            run_type="category_rank_daily",
            scheduled_for=datetime.now(UTC),
            parser_version=RANK_PARSER_VERSION,
        )
        self._session.add(self._run)
        self._session.commit()
        if self._crawler is not None:
            self._crawler.stats.set_value("crawl/run_id", str(self._run.id))
            spider = self._crawler.spider
            start_urls: object = getattr(spider, "start_urls", []) if spider else []
            target_count = (
                len(cast(list[object], start_urls)) if isinstance(start_urls, list) else 0
            )
            self._crawler.stats.set_value("crawl/targets_scheduled", target_count)

    def process_item(self, item: dict[str, Any]) -> dict[str, Any]:
        if self._session is None or self._run is None:
            raise RuntimeError("category rank pipeline has not been opened")
        try:
            parsed = ParsedCategoryRankPage.model_validate(item)
            result = persist_category_rank_page(self._session, parsed, self._run)
            if self._crawler is not None:
                self._crawler.stats.inc_value(
                    "persistence/category_snapshots_inserted", int(result.inserted)
                )
                self._crawler.stats.inc_value(
                    "persistence/category_snapshots_unchanged", int(not result.inserted)
                )
                self._crawler.stats.inc_value(
                    "persistence/category_positions_inserted",
                    result.observation_count if result.inserted else 0,
                )
            self._session.commit()
        except Exception:
            self._session.rollback()
            if self._crawler is not None:
                self._crawler.stats.inc_value("pipeline/errors")
            raise
        return item

    def close_spider(self) -> None:
        if self._session is not None:
            self._session.close()
        if self._engine is not None:
            self._engine.dispose()
