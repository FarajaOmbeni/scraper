from __future__ import annotations

from collections.abc import AsyncIterator, Collection
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import scrapy
from pydantic import HttpUrl
from scrapy.http import Response

from jumia_scraper.config import get_settings
from jumia_scraper.parser import ProductParseError, parse_jumia_product
from jumia_scraper.schemas import CrawledResponse
from jumia_scraper.seeds import load_reviewed_seed

RETAINED_RESPONSE_HEADERS = (
    b"Content-Type",
    b"Content-Length",
    b"ETag",
    b"Last-Modified",
    b"Cache-Control",
)


def _retained_headers(response: Response) -> dict[str, str]:
    retained: dict[str, str] = {}
    for name in RETAINED_RESPONSE_HEADERS:
        value = response.headers.get(name)
        if value is not None:
            retained[name.decode("ascii").casefold()] = value.decode("latin-1")
    return retained


class JumiaProductsSpider(scrapy.Spider):
    name = "jumia_products"
    allowed_domains: Collection[str] = ("www.jumia.co.ke", "jumia.co.ke")
    handle_httpstatus_list: ClassVar[list[int]] = [404, 410]

    def __init__(self, url_file: str | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        get_settings().assert_live_fetch_allowed()
        if not url_file:
            raise ValueError("url_file is required and must contain reviewed product URLs")
        path = Path(url_file).expanduser().resolve()
        if not path.is_file():
            raise ValueError(f"URL file does not exist: {path}")
        self.start_urls = load_reviewed_seed(path)

    async def start(self) -> AsyncIterator[Any]:
        for url in self.start_urls:
            yield scrapy.Request(
                url,
                callback=self.parse,
                meta={"monitoring_target_url": url},
            )

    def parse(self, response: Response, **kwargs: Any) -> Any:
        fetched_at = datetime.now(UTC)
        parsed = None
        error_type = None
        error_message = None
        try:
            parsed = parse_jumia_product(response.body, response.url, observed_at=fetched_at)
        except ProductParseError as error:
            self.crawler.stats.inc_value("parser/errors")
            self.logger.error("Product parse failed for %s: %s", response.url, error)
            error_type = type(error).__name__
            error_message = str(error)
        else:
            self.crawler.stats.inc_value("parser/success")

        headers = _retained_headers(response)
        request = getattr(response, "request", None)
        requested_url = (
            request.meta.get("monitoring_target_url", response.url)
            if request is not None
            else response.url
        )
        capture = CrawledResponse(
            requested_url=HttpUrl(requested_url),
            response_url=HttpUrl(response.url),
            fetched_at=fetched_at,
            http_status=response.status,
            content_type=headers.get("content-type", "application/octet-stream"),
            response_headers=headers,
            body=response.body,
            parsed_listing=parsed,
            parse_error_type=error_type,
            parse_error_message=error_message,
        )
        return capture.model_dump(mode="python")
