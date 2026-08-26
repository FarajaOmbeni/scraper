from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from jumia_scraper.models import (
    CrawlRun,
    ImmutableObservationError,
    ListingObservation,
    MarketplaceListing,
)
from jumia_scraper.parser import parse_jumia_product
from jumia_scraper.persistence import persist_observation
from sqlalchemy import func, select
from sqlalchemy.orm import Session

FIXTURES = Path(__file__).parent / "fixtures"


def _crawl_run(scheduled_for: datetime) -> CrawlRun:
    return CrawlRun(
        source="jumia_ke",
        run_type="daily",
        scheduled_for=scheduled_for,
        parser_version="jumia-jsonld-v1",
    )


def test_retry_is_idempotent_but_next_day_appends(session: Session) -> None:
    first_time = datetime(2026, 8, 27, 2, 0, tzinfo=UTC)
    parsed = parse_jumia_product(
        (FIXTURES / "jumia_product.html").read_bytes(),
        "https://www.jumia.co.ke/product.html",
        observed_at=first_time,
    )
    run = _crawl_run(first_time)
    session.add(run)
    session.flush()

    first = persist_observation(session, parsed, run)
    retry = persist_observation(session, parsed, run)
    session.commit()

    assert first.inserted is True
    assert retry.inserted is False
    assert retry.observation_id == first.observation_id
    assert session.scalar(select(func.count()).select_from(MarketplaceListing)) == 1
    assert session.scalar(select(func.count()).select_from(ListingObservation)) == 1

    next_time = first_time + timedelta(days=1)
    next_parsed = parsed.model_copy(update={"observed_at": next_time, "price_minor": 139_900})
    next_run = _crawl_run(next_time)
    session.add(next_run)
    session.flush()

    next_result = persist_observation(session, next_parsed, next_run)
    session.commit()

    assert next_result.inserted is True
    assert session.scalar(select(func.count()).select_from(MarketplaceListing)) == 1
    assert session.scalar(select(func.count()).select_from(ListingObservation)) == 2

    history = session.scalars(
        select(ListingObservation).order_by(ListingObservation.observed_at)
    ).all()
    assert [row.price_minor for row in history] == [149_900, 139_900]


def test_observation_cannot_be_updated(session: Session) -> None:
    observed_at = datetime(2026, 8, 27, 2, 0, tzinfo=UTC)
    parsed = parse_jumia_product(
        (FIXTURES / "jumia_product.html").read_bytes(),
        "https://www.jumia.co.ke/product.html",
        observed_at=observed_at,
    )
    run = _crawl_run(observed_at)
    session.add(run)
    session.flush()
    result = persist_observation(
        session,
        parsed,
        run,
        planned_observation_date=date(2026, 8, 27),
    )
    session.commit()

    observation = session.get(
        ListingObservation,
        {"id": result.observation_id, "observation_date": date(2026, 8, 27)},
    )
    assert observation is not None
    observation.price_minor = 1

    with pytest.raises(ImmutableObservationError, match="append-only"):
        session.commit()
    session.rollback()
