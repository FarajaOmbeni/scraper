from __future__ import annotations

import gzip
from pathlib import Path

import jumia_scraper.spiders.jumia_sitemap_discovery as spider_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.discovery_pipeline import DiscoveryCandidatePipeline
from jumia_scraper.spiders.jumia_sitemap_discovery import JumiaSitemapDiscoverySpider
from scrapy import Spider
from scrapy.crawler import Crawler
from scrapy.http import Response
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector

FIXTURES = Path(__file__).parent / "fixtures"


def _crawler(spider_class: type[Spider] = JumiaSitemapDiscoverySpider) -> Crawler:
    crawler = Crawler(spider_class, Settings())
    crawler.stats = MemoryStatsCollector(crawler)
    return crawler


def _allowed_settings(tmp_path: Path) -> CrawlerSettings:
    return CrawlerSettings(
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_artifact_root=tmp_path / "artifacts",
    )


def test_discovery_spider_is_bounded_and_emits_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spider_module, "get_settings", lambda: _allowed_settings(tmp_path))
    crawler = _crawler()
    spider = JumiaSitemapDiscoverySpider.from_crawler(
        crawler,
        output_file=str(tmp_path / "candidates.txt"),
        max_sitemaps=2,
        max_urls=3,
        shard_offset=0,
    )
    index_response = Response(
        url="https://static.jumia.co.ke/index-sitemap.xml",
        body=(FIXTURES / "sitemap_index.xml").read_bytes(),
    )

    requests = list(spider.parse(index_response))

    assert len(requests) == 2
    assert [request.cb_kwargs["url_limit"] for request in requests] == [2, 1]
    product_response = Response(
        url=requests[0].url,
        body=gzip.compress((FIXTURES / "product_sitemap.xml").read_bytes(), mtime=0),
    )
    candidates = list(spider.parse_product_sitemap(product_response, url_limit=2))
    assert [candidate["discovered_url"] for candidate in candidates] == [
        "https://www.jumia.co.ke/acme-speaker-1001.html",
        "https://www.jumia.co.ke/lesia-phone-mpg1002.html",
    ]
    assert crawler.stats.get_value("discovery/sitemaps_selected") == 2
    assert crawler.stats.get_value("discovery/candidates") == 2


def test_discovery_spider_rejects_unbounded_or_existing_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spider_module, "get_settings", lambda: _allowed_settings(tmp_path))

    with pytest.raises(ValueError, match="max_urls must be between"):
        JumiaSitemapDiscoverySpider(output_file=str(tmp_path / "new.txt"), max_urls=1001)

    existing = tmp_path / "existing.txt"
    existing.write_text("keep me")
    with pytest.raises(ValueError, match="output already exists"):
        JumiaSitemapDiscoverySpider(output_file=str(existing))


def test_discovery_pipeline_writes_reviewable_file_without_overwriting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spider_module, "get_settings", lambda: _allowed_settings(tmp_path))
    crawler = _crawler()
    output_file = tmp_path / "candidates.txt"
    spider = JumiaSitemapDiscoverySpider.from_crawler(
        crawler,
        output_file=str(output_file),
    )
    crawler.spider = spider
    pipeline = DiscoveryCandidatePipeline.from_crawler(crawler)
    pipeline.open_spider()
    item = {
        "source": "jumia_ke",
        "discovered_url": "https://www.jumia.co.ke/acme-speaker-1001.html",
        "source_sitemap": "https://static.jumia.co.ke/products-sitemap.xml.gz",
    }

    assert pipeline.process_item(item) == item
    pipeline.process_item(item)
    pipeline.close_spider()

    assert output_file.read_text().splitlines() == [
        "# Generated sitemap candidates. Review every URL before product crawling.",
        "https://www.jumia.co.ke/acme-speaker-1001.html",
    ]
    assert crawler.stats.get_value("discovery/output_urls") == 1
