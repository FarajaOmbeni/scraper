from __future__ import annotations

from collections.abc import AsyncIterator, Collection, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import scrapy
from scrapy.http import Response

from jumia_scraper.config import get_settings
from jumia_scraper.rankings import (
    CATEGORY_PAGE_SIZE,
    MAX_CATEGORY_PAGES,
    CategoryRankParseError,
    category_page_url,
    load_reviewed_category_seed,
    parse_jumia_category_rank,
)


def page_priority(page: int) -> int:
    """Breadth-first: every category's page 1 runs before any page 2, then page 3.

    If a run is cut short, it loses depth on some categories instead of whole categories.
    """
    return MAX_CATEGORY_PAGES - page


class JumiaCategoryRanksSpider(scrapy.Spider):
    name = "jumia_category_ranks"
    allowed_domains: Collection[str] = ("www.jumia.co.ke",)
    custom_settings = {  # noqa: RUF012
        # One request at a time at the configured fixed delay (<=30/min hosted). AutoThrottle's
        # latency-based delay roughly quadrupled the gap for ~1 MB category pages.
        "AUTOTHROTTLE_ENABLED": False,
        "ITEM_PIPELINES": {
            "jumia_scraper.pipelines.PostgresObservationPipeline": None,
            "jumia_scraper.rank_pipeline.PostgresCategoryRankPipeline": 300,
        },
    }

    def __init__(self, url_file: str | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        settings = get_settings()
        settings.assert_category_rank_fetch_allowed()
        if not url_file:
            raise ValueError("url_file is required and must contain reviewed category URLs")
        path = Path(url_file).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"category URL file does not exist: {path}")
        self.start_urls = load_reviewed_category_seed(path)
        self.max_pages = settings.crawler_rank_max_pages
        if len(self.start_urls) > settings.crawler_rank_max_categories:
            raise ValueError(
                f"category URL file contains {len(self.start_urls)} URLs, exceeding "
                f"CRAWLER_RANK_MAX_CATEGORIES={settings.crawler_rank_max_categories}"
            )

    async def start(self) -> AsyncIterator[Any]:
        for url in self.start_urls:
            yield scrapy.Request(
                url,
                callback=self.parse,
                cb_kwargs={"seed_url": url, "page": 1},
                priority=page_priority(1),
            )

    def parse(self, response: Response, **kwargs: Any) -> Iterator[Any]:
        seed_url: str = kwargs.get("seed_url", response.url)
        page: int = kwargs.get("page", 1)
        try:
            parsed = parse_jumia_category_rank(
                response.body,
                response.url,
                observed_at=datetime.now(UTC),
            )
        except CategoryRankParseError as error:
            self.crawler.stats.inc_value("parser/errors")
            self.logger.error("Category grid parse failed for %s: %s", response.url, error)
            return
        if parsed.page_number != page:
            # A redirect to another page of the listing would misplace every absolute position.
            self.crawler.stats.inc_value("parser/errors")
            self.logger.error("Category page %s answered as page %s", page, parsed.page_number)
            return
        self.crawler.stats.inc_value("parser/success")
        self.crawler.stats.inc_value("rank/items_parsed", len(parsed.items))
        yield parsed.model_dump(mode="python")
        # Later pages are requested only after a full page, so absolute positions stay exact.
        if page < self.max_pages and len(parsed.items) == CATEGORY_PAGE_SIZE:
            yield scrapy.Request(
                category_page_url(seed_url, page + 1),
                callback=self.parse,
                cb_kwargs={"seed_url": seed_url, "page": page + 1},
                priority=page_priority(page + 1),
            )
