from datetime import UTC, datetime
from pathlib import Path

import jumia_scraper.rank_pipeline as pipeline_module
import jumia_scraper.spiders.jumia_category_ranks as spider_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.models import Base, CategoryRankObservation, CategoryRankSnapshot, CrawlRun
from jumia_scraper.rank_pipeline import PostgresCategoryRankPipeline
from jumia_scraper.rankings import parse_jumia_category_rank
from jumia_scraper.spiders.jumia_category_ranks import JumiaCategoryRanksSpider
from scrapy import Spider
from scrapy.crawler import Crawler
from scrapy.http import HtmlResponse
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session

FIXTURE = Path(__file__).parent / "fixtures" / "jumia_category.html"
CATEGORY_URL = "https://www.jumia.co.ke/phones-tablets/"


def _allowed_settings(
    database_url: str = "postgresql+psycopg://scraper:scraper@localhost:5432/scraper",
) -> CrawlerSettings:
    return CrawlerSettings(
        database_url=database_url,
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_category_rank_enabled=True,
    )


def _crawler(spider_class: type[Spider]) -> Crawler:
    crawler = Crawler(spider_class, Settings())
    crawler.stats = MemoryStatsCollector(crawler)
    return crawler


def test_category_spider_requires_separate_rank_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = tmp_path / "categories.txt"
    seed.write_text(f"{CATEGORY_URL}\n")
    disabled = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: disabled)

    with pytest.raises(RuntimeError, match="Category-position fetching is disabled"):
        JumiaCategoryRanksSpider(url_file=str(seed))


def test_category_spider_parses_grid_and_records_fail_closed_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed = tmp_path / "categories.txt"
    seed.write_text(f"{CATEGORY_URL}\n")
    monkeypatch.setattr(spider_module, "get_settings", _allowed_settings)
    crawler = _crawler(JumiaCategoryRanksSpider)
    spider = JumiaCategoryRanksSpider.from_crawler(crawler, url_file=str(seed))

    parsed_outputs = list(
        spider.parse(
            HtmlResponse(
                url=CATEGORY_URL,
                body=FIXTURE.read_bytes(),
                encoding="utf-8",
            )
        )
    )
    failed_outputs = list(
        spider.parse(
            HtmlResponse(
                url=CATEGORY_URL,
                body=b"<html><body>changed</body></html>",
                encoding="utf-8",
            )
        )
    )

    # A short page (3 cards) never requests a later page.
    assert len(parsed_outputs) == 1
    parsed_item: dict[str, list[object]] = parsed_outputs[0]
    assert len(parsed_item["items"]) == 3
    assert failed_outputs == []
    assert crawler.stats.get_value("parser/success") == 1
    assert crawler.stats.get_value("parser/errors") == 1
    assert crawler.stats.get_value("rank/items_parsed") == 3


class CategoryPipelineSpider(Spider):
    name = "category_pipeline_fixture"


def test_category_pipeline_persists_snapshot_and_idempotent_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'category-ranks.sqlite3'}"
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return engine

    monkeypatch.setattr(pipeline_module, "build_engine", return_engine)
    monkeypatch.setattr(
        pipeline_module,
        "get_settings",
        lambda: _allowed_settings(database_url),
    )
    crawler = _crawler(CategoryPipelineSpider)
    spider = CategoryPipelineSpider.from_crawler(crawler)
    spider.start_urls = [CATEGORY_URL]
    crawler.spider = spider
    crawler.stats.set_value("parser/success", 1)
    pipeline = PostgresCategoryRankPipeline.from_crawler(crawler)
    pipeline.open_spider()
    parsed = parse_jumia_category_rank(
        FIXTURE.read_bytes(),
        CATEGORY_URL,
        observed_at=datetime(2026, 8, 28, 9, 0, tzinfo=UTC),
    )
    item = parsed.model_dump(mode="python")

    assert pipeline.process_item(item) == item
    assert pipeline.process_item(item) == item
    pipeline.close_spider()

    with Session(engine) as session:
        run = session.scalar(select(CrawlRun))
        assert run is not None
        assert run.run_type == "category_rank_daily"
        assert session.scalar(select(func.count()).select_from(CategoryRankSnapshot)) == 1
        assert session.scalar(select(func.count()).select_from(CategoryRankObservation)) == 3
    assert crawler.stats.get_value("persistence/category_snapshots_inserted") == 1
    assert crawler.stats.get_value("persistence/category_snapshots_unchanged") == 1
    assert crawler.stats.get_value("persistence/category_positions_inserted") == 3
    engine.dispose()
