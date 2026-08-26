from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

from scrapy.crawler import Crawler

from jumia_scraper.schemas import DiscoveryCandidate


class DiscoveryCandidatePipeline:
    """Writes a bounded candidate file that must be reviewed before product crawling."""

    def __init__(self, crawler: Crawler) -> None:
        self._crawler = crawler
        self._output_file: Path | None = None
        self._urls: list[str] = []
        self._seen: set[str] = set()

    @classmethod
    def from_crawler(cls, crawler: Crawler) -> DiscoveryCandidatePipeline:
        return cls(crawler)

    def open_spider(self) -> None:
        output_file = getattr(self._crawler.spider, "output_file", None)
        if not isinstance(output_file, Path):
            raise RuntimeError("discovery spider did not provide a valid output path")
        self._output_file = output_file

    def process_item(self, item: dict[str, Any]) -> dict[str, Any]:
        candidate = DiscoveryCandidate.model_validate(item)
        url = str(candidate.discovered_url)
        if url not in self._seen:
            self._seen.add(url)
            self._urls.append(url)
        return item

    def close_spider(self) -> None:
        if self._output_file is None:
            return
        self._output_file.parent.mkdir(parents=True, exist_ok=True)
        if self._output_file.exists():
            raise FileExistsError(f"refusing to replace discovery output: {self._output_file}")

        content = (
            "# Generated sitemap candidates. Review every URL before product crawling.\n"
            + "\n".join(self._urls)
            + ("\n" if self._urls else "")
        )
        temporary = self._output_file.with_name(f".{self._output_file.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary, self._output_file)
        finally:
            temporary.unlink(missing_ok=True)
        self._crawler.stats.set_value("discovery/output_urls", len(self._urls))
