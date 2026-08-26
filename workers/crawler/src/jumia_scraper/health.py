from __future__ import annotations

import uuid
from datetime import UTC, datetime

from scrapy import Spider, signals
from scrapy.crawler import Crawler
from sqlalchemy.orm import Session

from jumia_scraper.config import get_settings
from jumia_scraper.db import build_engine
from jumia_scraper.models import CrawlHealthStatus, CrawlRun, CrawlRunStatus
from jumia_scraper.monitoring import (
    HEALTH_ALGORITHM_VERSION,
    FileAlertSink,
    evaluate_crawl_health,
)
from jumia_scraper.persistence import persist_health_report, previous_healthy_report


class CrawlHealthExtension:
    """Finalizes product crawl health after Scrapy supplies the authoritative close reason."""

    def __init__(self, crawler: Crawler) -> None:
        self._crawler = crawler

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> CrawlHealthExtension:
        extension = cls(crawler)
        crawler.signals.connect(extension.spider_closed, signal=signals.spider_closed)
        return extension

    def spider_closed(self, spider: Spider, reason: str) -> None:
        run_id_value = self._crawler.stats.get_value("crawl/run_id")
        if not isinstance(run_id_value, str):
            return
        try:
            run_id = uuid.UUID(run_id_value)
        except ValueError:
            spider.logger.error("Invalid crawl run ID in stats: %s", run_id_value)
            return

        settings = get_settings()
        engine = build_engine(settings.resolved_database_url)
        try:
            with Session(engine) as session:
                crawl_run = session.get(CrawlRun, run_id)
                if crawl_run is None:
                    spider.logger.error(
                        "Crawl run %s was not found during health finalization", run_id
                    )
                    return
                if crawl_run.ended_at is not None:
                    return

                ended_at = datetime.now(UTC)
                started_at = crawl_run.started_at
                if started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=UTC)
                elapsed_seconds = max(0.0, (ended_at - started_at).total_seconds())
                self._crawler.stats.set_value("finish_reason", reason)
                self._crawler.stats.set_value("elapsed_time_seconds", elapsed_seconds)
                stats = self._crawler.stats.get_stats()
                baseline = previous_healthy_report(session, crawl_run)
                evaluation = evaluate_crawl_health(
                    stats,
                    baseline_metrics=baseline.metrics if baseline else None,
                    min_parser_success_rate=settings.crawler_min_parser_success_rate,
                    min_coverage_rate=settings.crawler_min_coverage_rate,
                    completeness_drop_threshold=settings.crawler_completeness_drop_threshold,
                )
                crawl_run.status = {
                    CrawlHealthStatus.HEALTHY: CrawlRunStatus.SUCCEEDED,
                    CrawlHealthStatus.DEGRADED: CrawlRunStatus.PARTIAL,
                    CrawlHealthStatus.CRITICAL: CrawlRunStatus.FAILED,
                }[evaluation.status]
                crawl_run.error_summary = (
                    "; ".join(item["message"] for item in evaluation.reasons) or None
                )
                crawl_run.ended_at = ended_at
                self._crawler.stats.set_value("health/status", evaluation.status.value)
                self._crawler.stats.set_value("health/reason_count", len(evaluation.reasons))

                if evaluation.status != CrawlHealthStatus.HEALTHY:
                    self._spool_alert(
                        spider=spider,
                        crawl_run=crawl_run,
                        evaluation_status=evaluation.status,
                        metrics=evaluation.metrics,
                        reasons=evaluation.reasons,
                        ended_at=ended_at,
                        alert_sink=FileAlertSink(settings.crawler_alert_spool_root),
                    )

                persist_health_report(
                    session,
                    crawl_run,
                    baseline=baseline,
                    status=evaluation.status,
                    algorithm_version=HEALTH_ALGORITHM_VERSION,
                    metrics=evaluation.metrics,
                    reasons=evaluation.reasons,
                )
                final_stats = self._crawler.stats.get_stats()
                crawl_run.stats = {
                    str(key): value
                    for key, value in final_stats.items()
                    if isinstance(value, (str, int, float, bool)) or value is None
                }
                session.commit()
        finally:
            engine.dispose()

    def _spool_alert(
        self,
        *,
        spider: Spider,
        crawl_run: CrawlRun,
        evaluation_status: CrawlHealthStatus,
        metrics: dict[str, object],
        reasons: list[dict[str, str]],
        ended_at: datetime,
        alert_sink: FileAlertSink,
    ) -> None:
        payload = {
            "run_id": str(crawl_run.id),
            "source": crawl_run.source,
            "run_type": crawl_run.run_type,
            "status": evaluation_status.value,
            "algorithm_version": HEALTH_ALGORITHM_VERSION,
            "metrics": metrics,
            "reasons": reasons,
            "created_at": ended_at.isoformat(),
        }
        try:
            alert_path = alert_sink.write(run_id=crawl_run.id, payload=payload)
            self._crawler.stats.inc_value("alerts/spooled")
            spider.logger.error(
                "CRAWL_HEALTH_ALERT status=%s run_id=%s reasons=%s alert=%s",
                evaluation_status.value,
                crawl_run.id,
                reasons,
                alert_path,
            )
        except Exception:
            self._crawler.stats.inc_value("alerts/spool_errors")
            spider.logger.exception("Failed to spool crawl health alert for run %s", crawl_run.id)
