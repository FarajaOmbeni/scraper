from datetime import UTC, datetime
from pathlib import Path

import pytest
from jumia_scraper.models import (
    Base,
    CategoryRankObservation,
    CategoryRankSnapshot,
    CrawlRun,
    ImmutableObservationError,
    MarketplaceListing,
)
from jumia_scraper.persistence import persist_category_rank_page
from jumia_scraper.rankings import RANK_PARSER_VERSION, parse_jumia_category_rank
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

FIXTURE = Path(__file__).parent / "fixtures" / "jumia_category.html"


def test_category_rank_persistence_is_idempotent_linked_and_append_only() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    observed_at = datetime(2026, 8, 28, 9, 0, tzinfo=UTC)
    parsed = parse_jumia_category_rank(
        FIXTURE.read_bytes(),
        "https://www.jumia.co.ke/phones-tablets/",
        observed_at=observed_at,
    )

    with Session(engine) as session:
        known = MarketplaceListing(
            source="jumia_ke",
            source_listing_id="PHONE-002",
            canonical_url="https://www.jumia.co.ke/fixture-phone-1002.html",
            first_seen_at=observed_at,
            last_seen_at=observed_at,
        )
        run = CrawlRun(
            source="jumia_ke",
            run_type="category_rank_daily",
            scheduled_for=observed_at,
            parser_version=RANK_PARSER_VERSION,
        )
        session.add_all([known, run])
        session.flush()

        first = persist_category_rank_page(session, parsed, run)
        second = persist_category_rank_page(session, parsed, run)
        session.commit()

        assert first.inserted is True
        assert second.inserted is False
        assert second.snapshot_id == first.snapshot_id
        assert first.observation_count == 3
        assert session.scalar(select(func.count()).select_from(CategoryRankSnapshot)) == 1
        assert session.scalar(select(func.count()).select_from(CategoryRankObservation)) == 3
        linked = session.scalar(
            select(CategoryRankObservation).where(
                CategoryRankObservation.source_listing_id == "PHONE-002"
            )
        )
        assert linked is not None
        assert linked.listing_id == known.id
        assert known.last_seen_at.replace(tzinfo=UTC) == observed_at

        snapshot = session.get(CategoryRankSnapshot, first.snapshot_id)
        assert snapshot is not None
        snapshot.category_name = "Changed"
        with pytest.raises(ImmutableObservationError, match="append-only"):
            session.flush()
        session.rollback()

    engine.dispose()
