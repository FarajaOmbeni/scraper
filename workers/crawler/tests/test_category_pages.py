"""Popularity-ordered category pages 1-3 with listing-card signals (real captured markup)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import jumia_scraper.spiders.jumia_category_ranks as spider_module
import pytest
from jumia_scraper.config import CrawlerSettings
from jumia_scraper.features import _rank_position  # pyright: ignore[reportPrivateUsage]
from jumia_scraper.models import (
    Base,
    CategoryRankObservation,
    CrawlRun,
    MonitoringLane,
    MonitoringTarget,
    MonitoringTargetStatus,
)
from jumia_scraper.persistence import category_rank_observation_key, persist_category_rank_page
from jumia_scraper.rankings import (
    MARKET_NAMES,
    REVIEWED_CATEGORY_MARKETS,
    CategoryRankParseError,
    category_page_number,
    category_page_url,
    is_category_seed_url,
    is_jumia_category_url,
    load_reviewed_category_seed,
    market_key_for_surface,
    parse_jumia_category_rank,
    parse_reviewed_category_seed,
)
from jumia_scraper.spiders.jumia_category_ranks import JumiaCategoryRanksSpider, page_priority
from scrapy import Request
from scrapy.crawler import Crawler
from scrapy.http import HtmlResponse
from scrapy.settings import Settings
from scrapy.statscollectors import MemoryStatsCollector
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

FIXTURES = Path(__file__).parent / "fixtures"
PAGE_1 = FIXTURES / "jumia_category_appliances_p1.html"
PAGE_2 = FIXTURES / "jumia_category_appliances_p2.html"
SEED_URL = "https://www.jumia.co.ke/home-office-appliances/"
SEED_FILE = Path(__file__).parents[3] / "config" / "jumia_category_rank_urls.txt"


def test_every_reviewed_surface_maps_to_a_research_market() -> None:
    assert set(REVIEWED_CATEGORY_MARKETS.values()) == set(MARKET_NAMES)
    for market in MARKET_NAMES:
        assert market_key_for_surface(market) == market
    assert market_key_for_surface("kitchen-dinning-small-appliances") == "home-office"
    assert market_key_for_surface("unreviewed-category") is None


def test_committed_seed_contains_only_reviewed_first_pages() -> None:
    urls = load_reviewed_category_seed(SEED_FILE)
    assert len(urls) == len(REVIEWED_CATEGORY_MARKETS)
    assert all(is_category_seed_url(url) for url in urls)


@pytest.mark.parametrize(
    ("url", "page"),
    [
        (SEED_URL, 1),
        (f"{SEED_URL}?page=2", 2),
        (f"{SEED_URL}?page=3", 3),
        (f"{SEED_URL}?page=4", None),
        (f"{SEED_URL}?page=2&sort=rating", None),
        (f"{SEED_URL}?sort=popularity", None),
        ("https://www.jumia.co.ke/top-sellers/", None),
        ("https://www.jumia.co.ke/home-kitchen/home-kitchen-dining/", None),
    ],
)
def test_page_policy(url: str, page: int | None) -> None:
    assert category_page_number(url) == page
    assert is_jumia_category_url(url) is (page is not None)


def test_seed_file_rejects_derived_page_urls() -> None:
    with pytest.raises(ValueError, match="line"):
        parse_reviewed_category_seed(f"{SEED_URL}?page=2\n")
    assert category_page_url(SEED_URL, 3) == f"{SEED_URL}?page=3"
    with pytest.raises(ValueError):
        category_page_url(SEED_URL, 4)


def test_parser_reads_real_card_signals_on_page_one() -> None:
    page = parse_jumia_category_rank(PAGE_1.read_bytes(), SEED_URL)
    assert (page.category_key, page.market_key, page.page_number) == (
        "home-office-appliances",
        "home-office",
        1,
    )
    assert len(page.items) == 40
    assert [item.absolute_position for item in page.items] == list(range(1, 41))
    first = page.items[0]
    assert first.price_minor == 1_307_000
    assert first.previous_price_minor == 1_799_900
    assert first.discount_percent == 27
    assert first.rating == Decimal("4")
    assert first.review_count == 99
    assert first.is_official_store is True
    assert first.brand == "Roch"
    assert sum(bool(item.low_stock) for item in page.items) == 3
    assert sum(bool(item.has_multiple_offers) for item in page.items) == 5
    # Unrated cards keep missing values instead of zeros.
    assert page.items[1].review_count is None
    assert page.items[1].rating is None


def test_parser_continues_absolute_positions_on_page_two() -> None:
    page = parse_jumia_category_rank(PAGE_2.read_bytes(), f"{SEED_URL}?page=2")
    assert page.page_number == 2
    assert page.items[0].position_on_page == 1
    assert page.items[0].absolute_position == 41
    assert page.items[-1].absolute_position == 80


def test_parser_rejects_unreviewed_or_sorted_urls() -> None:
    with pytest.raises(CategoryRankParseError):
        parse_jumia_category_rank(PAGE_1.read_bytes(), f"{SEED_URL}?sort=rating")


def test_page_one_key_is_unchanged_and_later_pages_are_distinct() -> None:
    day = date(2026, 11, 10)
    legacy = category_rank_observation_key("jumia_ke", "home-office", day, "category_rank_daily")
    assert legacy == category_rank_observation_key(
        "jumia_ke", "home-office", day, "category_rank_daily", 1
    )
    assert legacy != category_rank_observation_key(
        "jumia_ke", "home-office", day, "category_rank_daily", 2
    )


def test_pages_persist_card_signals_and_feature_positions(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'cards.sqlite3'}")
    Base.metadata.create_all(engine)
    observed_at = datetime(2026, 11, 10, 3, 17, tzinfo=UTC)
    with Session(engine) as session:
        run = CrawlRun(
            source="jumia_ke",
            run_type="category_rank_daily",
            scheduled_for=observed_at,
            parser_version="test",
        )
        session.add(run)
        session.flush()
        for body, url in ((PAGE_1, SEED_URL), (PAGE_2, f"{SEED_URL}?page=2")):
            parsed = parse_jumia_category_rank(body.read_bytes(), url, observed_at=observed_at)
            result = persist_category_rank_page(session, parsed, run)
            assert result.inserted
            # A same-day retry of the same page is idempotent.
            assert not persist_category_rank_page(session, parsed, run).inserted
        session.commit()
        rows = session.scalars(
            select(CategoryRankObservation).order_by(CategoryRankObservation.absolute_position)
        ).all()
        assert len(rows) == 80
        assert rows[40].absolute_position == 41
        assert _rank_position(rows[40]) == 41
        assert rows[0].price_minor == 1_307_000
        assert rows[0].is_official_store is True


def _settings(max_pages: int) -> CrawlerSettings:
    return CrawlerSettings(
        database_url="postgresql+psycopg://scraper:scraper@localhost:5432/scraper",
        crawler_contact="crawl@example.test",
        crawler_live_fetch_enabled=True,
        crawler_category_rank_enabled=True,
        crawler_rank_max_categories=100,
        crawler_rank_max_pages=max_pages,
    )


def _spider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, max_pages: int) -> Any:
    seed = tmp_path / "seed.txt"
    seed.write_text(f"{SEED_URL}\n")
    monkeypatch.setattr(spider_module, "get_settings", lambda: _settings(max_pages))
    crawler = Crawler(JumiaCategoryRanksSpider, Settings())
    crawler.stats = MemoryStatsCollector(crawler)
    return JumiaCategoryRanksSpider.from_crawler(crawler, url_file=str(seed))


def _response(path: Path, url: str) -> HtmlResponse:
    return HtmlResponse(url=url, body=path.read_bytes(), encoding="utf-8")


def test_full_page_requests_the_next_page_within_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spider = _spider(tmp_path, monkeypatch, max_pages=3)
    outputs = list(spider.parse(_response(PAGE_1, SEED_URL), seed_url=SEED_URL, page=1))
    assert isinstance(outputs[0], dict)
    follow = outputs[1]
    assert isinstance(follow, Request)
    assert follow.url == f"{SEED_URL}?page=2"
    assert follow.cb_kwargs == {"seed_url": SEED_URL, "page": 2}
    # Breadth-first: later pages always rank below every category's first page.
    assert follow.priority < page_priority(1)
    assert page_priority(2) > page_priority(3)


def test_category_spider_uses_fixed_pacing() -> None:
    custom_settings = JumiaCategoryRanksSpider.custom_settings
    assert custom_settings is not None
    assert custom_settings["AUTOTHROTTLE_ENABLED"] is False


def test_page_cap_stops_pagination(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    spider = _spider(tmp_path, monkeypatch, max_pages=1)
    outputs = list(spider.parse(_response(PAGE_1, SEED_URL), seed_url=SEED_URL, page=1))
    assert len(outputs) == 1


def test_page_mismatch_is_counted_as_a_parse_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spider = _spider(tmp_path, monkeypatch, max_pages=3)
    outputs = list(spider.parse(_response(PAGE_1, SEED_URL), seed_url=SEED_URL, page=2))
    assert outputs == []
    assert spider.crawler.stats.get_value("parser/errors") == 1


def test_monitoring_targets_accept_page_three_positions(tmp_path: Path) -> None:
    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'targets.sqlite3'}")
    Base.metadata.create_all(engine)
    now = datetime(2026, 11, 12, 7, 48, tzinfo=UTC)
    with Session(engine) as session:
        session.add(
            MonitoringTarget(
                source="jumia_ke",
                canonical_url="https://www.jumia.co.ke/example-product-1.html",
                lane=MonitoringLane.CATEGORY,
                status=MonitoringTargetStatus.ACTIVE,
                discovered_at=now,
                activated_at=now,
                category_best_position=39,
                category_latest_position=118,
                category_position_change=-33,
            )
        )
        session.commit()
