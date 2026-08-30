from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

from scrapy import Request, Spider
from scrapy.crawler import Crawler
from scrapy.downloadermiddlewares.retry import RetryMiddleware
from scrapy.exceptions import IgnoreRequest
from scrapy.http import Response

logger = logging.getLogger(__name__)


class ExponentialBackoffRetryMiddleware(RetryMiddleware):
    """Use Scrapy's bounded retry policy, but delay each retry exponentially."""

    def __init__(self, settings: Any) -> None:
        super().__init__(settings)
        self.backoff_base_seconds = settings.getfloat("RETRY_BACKOFF_BASE_SECONDS")
        self.backoff_max_seconds = settings.getfloat("RETRY_BACKOFF_MAX_SECONDS")

    async def process_request(
        self,
        request: Request,
        spider: Spider | None = None,
    ) -> None:
        del spider
        delay_value = request.meta.get("retry_backoff_seconds")
        if not isinstance(delay_value, (int, float)) or delay_value <= 0:
            return
        delay = float(delay_value)
        self.crawler.stats.inc_value("retry/backoff_count")
        current_total = self.crawler.stats.get_value("retry/backoff_seconds_total", 0)
        total = float(current_total) if isinstance(current_total, (int, float)) else 0.0
        self.crawler.stats.set_value("retry/backoff_seconds_total", total + delay)
        await asyncio.sleep(delay)

    def _retry(
        self,
        request: Request,
        reason: str | Exception | type[Exception],
    ) -> Request | None:
        retry = super()._retry(request, reason)
        if retry is None:
            return None
        retry_number = int(retry.meta["retry_times"])
        delay = min(
            self.backoff_max_seconds,
            self.backoff_base_seconds * (2 ** (retry_number - 1)),
        )
        retry.meta["retry_backoff_seconds"] = delay
        return retry


class DomainCircuitBreakerMiddleware:
    """Stop a crawl after consecutive targets exhaust their domain retry budgets."""

    def __init__(self, crawler: Crawler) -> None:
        self.crawler = crawler
        self.failure_threshold = crawler.settings.getint("CIRCUIT_BREAKER_FAILURE_THRESHOLD")
        self.failure_http_codes = {
            int(value) for value in crawler.settings.getlist("CIRCUIT_BREAKER_HTTP_CODES")
        }
        self._consecutive_failures: defaultdict[str, int] = defaultdict(int)
        self._open_domains: set[str] = set()
        self._close_tasks: set[asyncio.Task[None]] = set()

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> DomainCircuitBreakerMiddleware:
        return cls(crawler)

    def process_request(self, request: Request, spider: Spider | None = None) -> None:
        del spider
        domain = self._domain(request.url)
        if domain in self._open_domains:
            self.crawler.stats.inc_value("domain_circuit/rejected_requests")
            raise IgnoreRequest(f"domain circuit is open for {domain}")

    def process_response(
        self,
        request: Request,
        response: Response,
        spider: Spider | None = None,
    ) -> Response:
        domain = self._domain(request.url)
        if response.status in self.failure_http_codes:
            self._record_failure(domain, spider=spider, reason=f"HTTP {response.status}")
        else:
            self._record_success(domain)
        return response

    def process_exception(
        self,
        request: Request,
        exception: Exception,
        spider: Spider | None = None,
    ) -> None:
        if isinstance(exception, IgnoreRequest):
            return
        self._record_failure(
            self._domain(request.url),
            spider=spider,
            reason=type(exception).__name__,
        )

    @staticmethod
    def _domain(url: str) -> str:
        return (urlparse(url).hostname or "unknown").casefold()

    def _record_success(self, domain: str) -> None:
        if self._consecutive_failures[domain]:
            self.crawler.stats.set_value(f"domain_circuit/consecutive_failures/{domain}", 0)
        self._consecutive_failures[domain] = 0

    def _record_failure(
        self,
        domain: str,
        *,
        spider: Spider | None,
        reason: str,
    ) -> None:
        if domain in self._open_domains:
            return
        count = self._consecutive_failures[domain] + 1
        self._consecutive_failures[domain] = count
        self.crawler.stats.set_value(f"domain_circuit/consecutive_failures/{domain}", count)
        self.crawler.stats.inc_value("domain_circuit/terminal_failures")
        if count < self.failure_threshold:
            return

        self._open_domains.add(domain)
        self.crawler.stats.inc_value("domain_circuit/opened")
        self.crawler.stats.set_value("domain_circuit/open_domain", domain)
        self.crawler.stats.set_value("domain_circuit/open_reason", reason)
        logger.error(
            "DOMAIN_CIRCUIT_OPEN domain=%s failures=%s reason=%s",
            domain,
            count,
            reason,
            extra={"spider": spider},
        )
        self._schedule_spider_close()

    def _schedule_spider_close(self) -> None:
        """Close asynchronously after the current downloader callback releases its slot."""
        engine = self.crawler.engine
        task = asyncio.get_running_loop().create_task(
            engine.close_spider_async(reason="domain_circuit_open")
        )
        self._close_tasks.add(task)
        task.add_done_callback(self._finish_close_task)

    def _finish_close_task(self, task: asyncio.Task[None]) -> None:
        self._close_tasks.discard(task)
        try:
            task.result()
        except Exception:
            logger.exception("Failed to close spider after its domain circuit opened")
