from __future__ import annotations

import math
from collections.abc import Collection
from pathlib import Path
from typing import Any

import scrapy
from scrapy.http import Response
from scrapy.settings import BaseSettings

from jumia_scraper.config import get_settings
from jumia_scraper.discovery import (
    JUMIA_SITEMAP_INDEX_URL,
    parse_product_sitemap,
    parse_sitemap_index,
)


def _bounded_argument(
    value: str | int | None,
    *,
    default: int,
    name: str,
    minimum: int,
    maximum: int,
) -> int:
    try:
        parsed = default if value is None else int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be an integer") from error
    if not minimum <= parsed <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}")
    return parsed


class JumiaSitemapDiscoverySpider(scrapy.Spider):
    name = "jumia_sitemap_discovery"
    allowed_domains: Collection[str] = ("static.jumia.co.ke",)

    @classmethod
    def update_settings(cls, settings: BaseSettings) -> None:
        super().update_settings(settings)
        settings.set(
            "ITEM_PIPELINES",
            {"jumia_scraper.discovery_pipeline.DiscoveryCandidatePipeline": 300},
            priority="spider",
        )

    def __init__(
        self,
        output_file: str | None = None,
        max_sitemaps: str | int | None = None,
        max_urls: str | int | None = None,
        shard_offset: str | int | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        settings = get_settings()
        settings.assert_live_fetch_allowed()
        if not output_file:
            raise ValueError("output_file is required for sitemap discovery")
        self.output_file = Path(output_file).expanduser().resolve()
        if self.output_file.exists():
            raise ValueError(f"discovery output already exists: {self.output_file}")

        self.max_sitemaps = _bounded_argument(
            max_sitemaps,
            default=settings.crawler_discovery_max_sitemaps,
            name="max_sitemaps",
            minimum=1,
            maximum=5,
        )
        self.max_urls = _bounded_argument(
            max_urls,
            default=settings.crawler_discovery_max_urls,
            name="max_urls",
            minimum=1,
            maximum=1_000,
        )
        self.shard_offset = _bounded_argument(
            shard_offset,
            default=0,
            name="shard_offset",
            minimum=0,
            maximum=10_000,
        )
        self.max_decompressed_bytes = settings.crawler_sitemap_max_decompressed_bytes
        self.start_urls = [JUMIA_SITEMAP_INDEX_URL]

    def parse(self, response: Response, **kwargs: Any) -> Any:
        sitemap_urls = parse_sitemap_index(
            response.body,
            max_decompressed_bytes=self.max_decompressed_bytes,
            shard_offset=self.shard_offset,
            max_sitemaps=self.max_sitemaps,
        )
        self.crawler.stats.set_value("discovery/sitemaps_selected", len(sitemap_urls))
        quota = math.ceil(self.max_urls / len(sitemap_urls))
        remaining = self.max_urls
        for sitemap_url in sitemap_urls:
            url_limit = min(quota, remaining)
            remaining -= url_limit
            yield scrapy.Request(
                sitemap_url,
                callback=self.parse_product_sitemap,
                cb_kwargs={"url_limit": url_limit},
            )

    def parse_product_sitemap(self, response: Response, url_limit: int) -> Any:
        candidates = parse_product_sitemap(
            response.body,
            max_decompressed_bytes=self.max_decompressed_bytes,
            max_urls=url_limit,
        )
        self.crawler.stats.inc_value("discovery/sitemaps_parsed")
        self.crawler.stats.inc_value("discovery/candidates", len(candidates))
        for candidate in candidates:
            yield {
                "source": "jumia_ke",
                "discovered_url": candidate,
                "source_sitemap": response.url,
            }
