from __future__ import annotations

import gzip
from datetime import UTC, datetime
from pathlib import Path

import jumia_scraper.health as health_module
import jumia_scraper.pipelines as pipeline_module
import jumia_scraper.spiders.jumia_products as spider_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.health import CrawlHealthExtension
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    Base,
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    CrawlRunStatus,
    ListingObservation,
    ParserFailure,
    ParserFailureStatus,
    RawArtifact,
)
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.pipelines import PostgresObservationPipeline
from jumia_scraper.schemas import CrawledResponse
from jumia_scraper.spiders.jumia_products import JumiaProductsSpider
from pydantic import HttpUrl
from scrapy import Spider
from scrapy.crawler import Crawler
from scrapy.http import HtmlResponse, Request
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector
from sqlalchemy import Engine, create_engine, func, select

FIXTURES = Path(__file__).parent / "fixtures"


def _crawler(spider_class: type[Spider] = Spider) -> Crawler:
    crawler = Crawler(spider_class, Settings())
    crawler.stats = MemoryStatsCollector(crawler)
    return crawler


class FixturePipelineSpider(Spider):
    name = "fixture_pipeline"


def _pipeline_crawler() -> Crawler:
    crawler = _crawler(FixturePipelineSpider)
    spider = FixturePipelineSpider.from_crawler(crawler)
    spider.start_urls = ["https://www.jumia.co.ke/fixture-product-123.html"]
    crawler.spider = spider
    return crawler


def test_spider_requires_live_gate_and_reviewed_url_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: allowed)
    url_file = tmp_path / "urls.txt"
    url_file.write_text("# reviewed\nhttps://www.jumia.co.ke/fixture-product-123.html\n")

    spider = JumiaProductsSpider(url_file=str(url_file))

    assert spider.start_urls == ["https://www.jumia.co.ke/fixture-product-123.html"]


def test_spider_rejects_missing_url_file(monkeypatch: pytest.MonkeyPatch) -> None:
    allowed = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: allowed)

    with pytest.raises(ValueError, match="url_file is required"):
        JumiaProductsSpider()


def test_spider_rejects_invalid_or_duplicate_seed_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: allowed)
    invalid_file = tmp_path / "invalid.txt"
    invalid_file.write_text("https://www.jumia.co.ke/product.html?q=phone\n")

    with pytest.raises(ValueError, match="invalid or disallowed"):
        JumiaProductsSpider(url_file=str(invalid_file))

    duplicate_file = tmp_path / "duplicates.txt"
    duplicate_file.write_text(
        "https://www.jumia.co.ke/fixture-product-123.html\n"
        "https://www.jumia.co.ke/fixture-product-123.html\n"
    )
    with pytest.raises(ValueError, match="duplicate"):
        JumiaProductsSpider(url_file=str(duplicate_file))


def test_spider_parses_response_and_counts_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: allowed)
    url_file = tmp_path / "urls.txt"
    url_file.write_text("https://www.jumia.co.ke/fixture-product-123.html\n")
    crawler = _crawler(JumiaProductsSpider)
    spider = JumiaProductsSpider.from_crawler(crawler, url_file=str(url_file))
    response = HtmlResponse(
        url="https://www.jumia.co.ke/product.html",
        body=(FIXTURES / "jumia_product.html").read_bytes(),
        encoding="utf-8",
        request=Request(
            "https://www.jumia.co.ke/fixture-product-123.html",
            meta={"monitoring_target_url": "https://www.jumia.co.ke/fixture-product-123.html"},
        ),
    )

    item = spider.parse(response)

    assert item is not None
    assert item["parsed_listing"]["source_listing_id"] == "ACME-SPK-001"
    assert str(item["requested_url"]) == "https://www.jumia.co.ke/fixture-product-123.html"
    assert item["body"] == response.body
    assert item["parse_error_message"] is None
    assert crawler.stats.get_value("parser/success") == 1


def test_spider_records_parse_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    allowed = CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
    )
    monkeypatch.setattr(spider_module, "get_settings", lambda: allowed)
    url_file = tmp_path / "urls.txt"
    url_file.write_text("https://www.jumia.co.ke/fixture-product-123.html\n")
    crawler = _crawler(JumiaProductsSpider)
    spider = JumiaProductsSpider.from_crawler(crawler, url_file=str(url_file))
    response = HtmlResponse(
        url="https://www.jumia.co.ke/product.html",
        body=b"<html>not a product</html>",
        encoding="utf-8",
    )

    item = spider.parse(response)

    assert item is not None
    assert item["parsed_listing"] is None
    assert item["parse_error_type"] == "ProductParseError"
    assert item["parse_error_message"] == "no Product JSON-LD object found"
    assert crawler.stats.get_value("parser/errors") == 1


def test_pipeline_persists_and_closes_successfully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("GITHUB_RUN_ID", "123456")
    database_path = tmp_path / "pipeline.sqlite3"
    database_url = f"sqlite+pysqlite:///{database_path}"
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return engine

    monkeypatch.setattr(pipeline_module, "build_engine", return_engine)
    settings = CrawlerSettings(
        database_url=database_url,
        crawler_artifact_root=tmp_path / "artifacts",
        crawler_alert_spool_root=tmp_path / "alerts",
    )
    monkeypatch.setattr(pipeline_module, "get_settings", lambda: settings)
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)
    monkeypatch.setattr(health_module, "build_engine", return_engine)
    crawler = _pipeline_crawler()
    crawler.stats.set_value("parser/success", 1)
    pipeline = PostgresObservationPipeline.from_crawler(crawler)
    pipeline.open_spider()
    body = (FIXTURES / "jumia_product.html").read_bytes()
    parsed = parse_jumia_product(
        body,
        "https://www.jumia.co.ke/product.html",
        observed_at=datetime(2026, 8, 27, 8, 0, tzinfo=UTC),
    )
    capture = CrawledResponse(
        response_url=parsed.canonical_url,
        fetched_at=parsed.observed_at,
        http_status=200,
        content_type="text/html; charset=utf-8",
        response_headers={"content-type": "text/html; charset=utf-8"},
        body=body,
        parsed_listing=parsed,
    )

    item = capture.model_dump(mode="python")
    assert pipeline.process_item(item) == item
    pipeline.close_spider()
    assert crawler.spider is not None
    CrawlHealthExtension(crawler).spider_closed(crawler.spider, "finished")

    with pipeline_module.Session(engine) as session:
        observation = session.scalar(select(ListingObservation))
        artifact = session.scalar(select(RawArtifact))
        assert observation is not None
        assert artifact is not None
        assert observation.raw_artifact_id == artifact.id
        assert artifact.retention_reason == ArtifactRetentionReason.NORMAL_SAMPLE
        assert artifact.compressed_size < artifact.uncompressed_size
        assert gzip.decompress((tmp_path / "artifacts" / artifact.storage_key).read_bytes()) == body
        assert session.scalar(select(func.count()).select_from(ParserFailure)) == 0
        run = session.scalar(select(CrawlRun))
        assert run is not None
        assert run.status == CrawlRunStatus.SUCCEEDED
        assert run.stats["deployment/trigger_event"] == "schedule"
        assert run.stats["deployment/workflow_run_id"] == "123456"
        health = session.scalar(select(CrawlHealthReport))
        assert health is not None
        assert health.status == CrawlHealthStatus.HEALTHY
    assert crawler.stats.get_value("artifacts/metadata_inserted") == 1
    assert crawler.stats.get_value("artifacts/objects_written") == 1
    assert crawler.stats.get_value("persistence/observations_inserted") == 1
    engine.dispose()


def test_pipeline_quarantines_parse_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_url = f"sqlite+pysqlite:///{tmp_path / 'failure.sqlite3'}"
    engine: Engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    def return_engine(database_url: str | None = None) -> Engine:
        del database_url
        return engine

    monkeypatch.setattr(pipeline_module, "build_engine", return_engine)
    settings = CrawlerSettings(
        database_url=database_url,
        crawler_artifact_root=tmp_path / "artifacts",
        crawler_alert_spool_root=tmp_path / "alerts",
    )
    monkeypatch.setattr(pipeline_module, "get_settings", lambda: settings)
    monkeypatch.setattr(health_module, "get_settings", lambda: settings)
    monkeypatch.setattr(health_module, "build_engine", return_engine)
    crawler = _pipeline_crawler()
    crawler.stats.set_value("parser/errors", 1)
    pipeline = PostgresObservationPipeline.from_crawler(crawler)
    pipeline.open_spider()
    body = b"<html><body>changed product markup</body></html>"
    capture = CrawledResponse(
        response_url=HttpUrl("https://www.jumia.co.ke/changed-product.html"),
        fetched_at=datetime(2026, 8, 27, 9, 0, tzinfo=UTC),
        http_status=200,
        content_type="text/html",
        response_headers={"content-type": "text/html"},
        body=body,
        parse_error_type="ProductParseError",
        parse_error_message="no Product JSON-LD object found",
    )

    pipeline.process_item(capture.model_dump(mode="python"))
    pipeline.close_spider()
    assert crawler.spider is not None
    CrawlHealthExtension(crawler).spider_closed(crawler.spider, "finished")

    with pipeline_module.Session(engine) as session:
        artifact = session.scalar(select(RawArtifact))
        failure = session.scalar(select(ParserFailure))
        run = session.scalar(select(CrawlRun))
        assert artifact is not None
        assert failure is not None
        assert run is not None
        assert artifact.retention_class == ArtifactRetentionClass.EXTENDED
        assert artifact.retention_reason == ArtifactRetentionReason.PARSE_FAILURE
        assert failure.raw_artifact_id == artifact.id
        assert failure.status == ParserFailureStatus.OPEN
        assert run.status == CrawlRunStatus.FAILED
        assert run.error_summary is not None
        assert "parsed 0 of 1 targets" in run.error_summary
        health = session.scalar(select(CrawlHealthReport))
        assert health is not None
        assert health.status == CrawlHealthStatus.CRITICAL
        assert session.scalar(select(func.count()).select_from(ListingObservation)) == 0
        assert gzip.decompress((tmp_path / "artifacts" / artifact.storage_key).read_bytes()) == body
    assert crawler.stats.get_value("parser/quarantined") == 1
    assert crawler.stats.get_value("alerts/spooled") == 1
    assert len(list((tmp_path / "alerts").glob("crawl-*.json"))) == 1
    engine.dispose()
