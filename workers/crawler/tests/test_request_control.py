from __future__ import annotations

import asyncio

import pytest
from jumia_scraper.request_control import (
    DomainCircuitBreakerMiddleware,
    ExponentialBackoffRetryMiddleware,
)
from scrapy import Request, Spider
from scrapy.crawler import Crawler
from scrapy.exceptions import IgnoreRequest
from scrapy.http import HtmlResponse
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector


class ControlTestSpider(Spider):
    name = "request_control_test"


def _crawler(**overrides: object) -> Crawler:
    values: dict[str, object] = {
        "RETRY_ENABLED": True,
        "RETRY_TIMES": 2,
        "RETRY_HTTP_CODES": [408, 429, 500, 502, 503, 504],
        "RETRY_PRIORITY_ADJUST": -1,
        "RETRY_GIVE_UP_LOG_LEVEL": "ERROR",
        "RETRY_EXCEPTIONS": [],
        "RETRY_BACKOFF_BASE_SECONDS": 5.0,
        "RETRY_BACKOFF_MAX_SECONDS": 60.0,
        "CIRCUIT_BREAKER_FAILURE_THRESHOLD": 3,
        "CIRCUIT_BREAKER_HTTP_CODES": [403, 408, 429, 500, 502, 503, 504],
    }
    values.update(overrides)
    crawler = Crawler(ControlTestSpider, Settings(values))
    crawler.stats = MemoryStatsCollector(crawler)
    crawler.spider = ControlTestSpider.from_crawler(crawler)
    return crawler


def test_retry_backoff_is_exponential_and_bounded() -> None:
    crawler = _crawler(RETRY_BACKOFF_BASE_SECONDS=20.0, RETRY_BACKOFF_MAX_SECONDS=30.0)
    middleware = ExponentialBackoffRetryMiddleware.from_crawler(crawler)
    original = Request("https://www.jumia.co.ke/product.html")
    response = HtmlResponse(original.url, status=429, request=original)

    first = middleware.process_response(original, response)
    assert isinstance(first, Request)
    assert first.meta["retry_times"] == 1
    assert first.meta["retry_backoff_seconds"] == 20.0

    second_response = HtmlResponse(first.url, status=429, request=first)
    second = middleware.process_response(first, second_response)
    assert isinstance(second, Request)
    assert second.meta["retry_times"] == 2
    assert second.meta["retry_backoff_seconds"] == 30.0
    final_response = HtmlResponse(second.url, status=429, request=second)
    assert middleware.process_response(second, final_response) is final_response


def test_retry_wait_records_count_and_total(monkeypatch: pytest.MonkeyPatch) -> None:
    crawler = _crawler()
    middleware = ExponentialBackoffRetryMiddleware.from_crawler(crawler)
    request = Request(
        "https://www.jumia.co.ke/product.html",
        meta={"retry_backoff_seconds": 5.0},
    )
    sleeps: list[float] = []

    async def record_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", record_sleep)
    asyncio.run(middleware.process_request(request))

    assert sleeps == [5.0]
    assert crawler.stats.get_value("retry/backoff_count") == 1
    assert crawler.stats.get_value("retry/backoff_seconds_total") == 5.0


def test_domain_circuit_opens_after_consecutive_terminal_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    crawler = _crawler()
    middleware = DomainCircuitBreakerMiddleware.from_crawler(crawler)
    close_requests: list[bool] = []
    monkeypatch.setattr(middleware, "_schedule_spider_close", lambda: close_requests.append(True))

    for number in range(3):
        request = Request(f"https://www.jumia.co.ke/product-{number}.html")
        response = HtmlResponse(request.url, status=429, request=request)
        assert middleware.process_response(request, response) is response

    assert close_requests == [True]
    assert crawler.stats.get_value("domain_circuit/opened") == 1
    assert crawler.stats.get_value("domain_circuit/open_domain") == "www.jumia.co.ke"
    with pytest.raises(IgnoreRequest, match="circuit is open"):
        middleware.process_request(Request("https://www.jumia.co.ke/next.html"))


def test_success_resets_domain_failure_streak(monkeypatch: pytest.MonkeyPatch) -> None:
    crawler = _crawler(CIRCUIT_BREAKER_FAILURE_THRESHOLD=2)
    middleware = DomainCircuitBreakerMiddleware.from_crawler(crawler)
    close_requests: list[bool] = []
    monkeypatch.setattr(middleware, "_schedule_spider_close", lambda: close_requests.append(True))
    request = Request("https://www.jumia.co.ke/product.html")

    middleware.process_response(request, HtmlResponse(request.url, status=503, request=request))
    middleware.process_response(request, HtmlResponse(request.url, status=200, request=request))
    middleware.process_response(request, HtmlResponse(request.url, status=503, request=request))

    assert close_requests == []
    assert crawler.stats.get_value("domain_circuit/consecutive_failures/www.jumia.co.ke") == 1


def test_expected_missing_product_does_not_count_as_domain_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    crawler = _crawler(CIRCUIT_BREAKER_FAILURE_THRESHOLD=2)
    middleware = DomainCircuitBreakerMiddleware.from_crawler(crawler)
    close_requests: list[bool] = []
    monkeypatch.setattr(middleware, "_schedule_spider_close", lambda: close_requests.append(True))
    request = Request("https://www.jumia.co.ke/missing.html")

    middleware.process_response(request, HtmlResponse(request.url, status=404, request=request))
    middleware.process_response(request, HtmlResponse(request.url, status=404, request=request))

    assert close_requests == []
    assert crawler.stats.get_value("domain_circuit/terminal_failures") is None
