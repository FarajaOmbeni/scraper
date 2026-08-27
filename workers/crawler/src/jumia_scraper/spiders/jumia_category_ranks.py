from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import scrapy
from scrapy.http import Response

from jumia_scraper.config import get_settings
from jumia_scraper.rankings import (
    CategoryRankParseError,
    load_reviewed_category_seed,
    parse_jumia_category_rank,
)


class JumiaCategoryRanksSpider(scrapy.Spider):
    name = "jumia_category_ranks"
    allowed_domains: ClassVar[list[str]] = ["www.jumia.co.ke"]
    custom_settings = {  # noqa: RUF012
        "ITEM_PIPELINES": {
            "jumia_scraper.pipelines.PostgresObservationPipeline": None,
            "jumia_scraper.rank_pipeline.PostgresCategoryRankPipeline": 300,
        }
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
        if len(self.start_urls) > settings.crawler_rank_max_categories:
            raise ValueError(
                f"category URL file contains {len(self.start_urls)} URLs, exceeding "
                f"CRAWLER_RANK_MAX_CATEGORIES={settings.crawler_rank_max_categories}"
            )

    async def start(self) -> AsyncIterator[Any]:
        for url in self.start_urls:
            yield scrapy.Request(url, callback=self.parse)

    def parse(self, response: Response, **kwargs: Any) -> dict[str, Any] | None:
        del kwargs
        try:
            parsed = parse_jumia_category_rank(
                response.body,
                response.url,
                observed_at=datetime.now(UTC),
            )
        except CategoryRankParseError as error:
            self.crawler.stats.inc_value("parser/errors")
            self.logger.error("Category grid parse failed for %s: %s", response.url, error)
            return None
        self.crawler.stats.inc_value("parser/success")
        self.crawler.stats.inc_value("rank/items_parsed", len(parsed.items))
        return parsed.model_dump(mode="python")
