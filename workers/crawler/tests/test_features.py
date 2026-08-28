from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from jumia_scraper.features import (
    FEATURE_ALGORITHM_VERSION,
    generate_features_for_date,
    observed_feature_dates,
)
from jumia_scraper.models import (
    Base,
    CategoryRankObservation,
    CategoryRankSnapshot,
    CategoryRankWindowFeature,
    CrawlRun,
    FeatureMaturity,
    ImmutableObservationError,
    ListingFeatureSnapshot,
    ListingObservation,
    ListingWindowFeature,
    MarketplaceListing,
    WindowFeatureStatus,
)
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session


def _observed_at(observation_date: date) -> datetime:
    return datetime.combine(observation_date, time(hour=9), tzinfo=UTC)


def _add_listing_history(
    session: Session,
    run: CrawlRun,
    *,
    source_listing_id: str,
    end_date: date,
    history_days: int,
    review_decreases: bool = False,
) -> MarketplaceListing:
    start_date = end_date - timedelta(days=history_days - 1)
    listing = MarketplaceListing(
        source="jumia_ke",
        source_listing_id=source_listing_id,
        canonical_url=f"https://www.jumia.co.ke/fixture-{source_listing_id.casefold()}-1001.html",
        first_seen_at=_observed_at(start_date),
        last_seen_at=_observed_at(end_date),
    )
    session.add(listing)
    session.flush()
    for offset in range(history_days):
        observation_date = start_date + timedelta(days=offset)
        review_count = 5 - offset if history_days == 2 and review_decreases else 10 + offset
        stock_status = "instock"
        if history_days > 20 and offset == 15:
            stock_status = "outofstock"
        session.add(
            ListingObservation(
                observation_date=observation_date,
                observation_key=f"{source_listing_id}-{observation_date}",
                listing_id=listing.id,
                crawl_run_id=run.id,
                source="jumia_ke",
                observed_at=_observed_at(observation_date),
                title=f"Fixture {source_listing_id}",
                canonical_url=listing.canonical_url,
                category_path=["Phones & Tablets"],
                currency="KES",
                price_minor=100_000 + offset * 100,
                rating=Decimal("4.50"),
                review_count=review_count,
                stock_status=stock_status,
                response_sha256=f"{offset:064x}",
                parser_version="fixture-v1",
                extraction_confidence=Decimal("1.000"),
                source_payload={},
            )
        )
    session.flush()
    return listing


def _add_rank_history(
    session: Session,
    run: CrawlRun,
    *,
    listing: MarketplaceListing,
    end_date: date,
    history_days: int,
    category_key: str,
    rank_source_listing_id: str | None = None,
) -> None:
    start_date = end_date - timedelta(days=history_days - 1)
    for offset in range(history_days):
        observation_date = start_date + timedelta(days=offset)
        snapshot = CategoryRankSnapshot(
            observation_date=observation_date,
            observation_key=f"{category_key}-{observation_date}",
            crawl_run_id=run.id,
            source="jumia_ke",
            category_key=category_key,
            category_name=category_key.replace("-", " ").title(),
            category_url=f"https://www.jumia.co.ke/{category_key}/",
            page_number=1,
            rank_type="visible_category_position",
            observed_at=_observed_at(observation_date),
            item_count=1,
            response_sha256=f"{offset + 100:064x}",
            parser_version="rank-fixture-v1",
        )
        session.add(snapshot)
        session.flush()
        position = history_days - offset + 9
        session.add(
            CategoryRankObservation(
                snapshot_id=snapshot.id,
                listing_id=listing.id,
                source="jumia_ke",
                source_listing_id=rank_source_listing_id or listing.source_listing_id,
                canonical_url=listing.canonical_url,
                position_on_page=position,
                tracking_position=position,
            )
        )
    session.flush()


def test_two_days_unlock_day_over_day_but_not_long_windows() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    feature_date = date(2026, 8, 28)
    with Session(engine) as session:
        run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=_observed_at(feature_date),
            parser_version="fixture-v1",
        )
        session.add(run)
        session.flush()
        listing = _add_listing_history(
            session,
            run,
            source_listing_id="TWO-DAY",
            end_date=feature_date,
            history_days=2,
            review_decreases=True,
        )
        _add_rank_history(
            session,
            run,
            listing=listing,
            end_date=feature_date,
            history_days=2,
            category_key="electronics",
            rank_source_listing_id="CARD-ID-DIFFERS",
        )

        result = generate_features_for_date(session, feature_date=feature_date)
        session.commit()

        assert result.inserted_snapshot_count == 1
        assert result.insufficient_history_count == 1
        snapshot = session.scalar(select(ListingFeatureSnapshot))
        assert snapshot is not None
        assert snapshot.maturity == FeatureMaturity.INSUFFICIENT_HISTORY
        assert snapshot.calendar_history_days == 2
        windows = {
            feature.lookback_days: feature
            for feature in session.scalars(select(ListingWindowFeature)).all()
        }
        day_over_day = windows[1]
        assert day_over_day.status == WindowFeatureStatus.AVAILABLE
        assert day_over_day.coverage_bps == 10_000
        assert day_over_day.price_change_minor == 100
        assert day_over_day.price_change_bps == 10
        assert day_over_day.review_delta == -1
        assert day_over_day.review_growth_delta == 0
        assert day_over_day.review_velocity_per_day == Decimal("0.0000")
        assert day_over_day.review_decrease_detected is True
        assert windows[7].status == WindowFeatureStatus.INSUFFICIENT_HISTORY
        assert windows[14].status == WindowFeatureStatus.INSUFFICIENT_HISTORY
        assert windows[30].status == WindowFeatureStatus.INSUFFICIENT_HISTORY

        rank_windows = {
            feature.lookback_days: feature
            for feature in session.scalars(select(CategoryRankWindowFeature)).all()
        }
        assert rank_windows[1].status == WindowFeatureStatus.AVAILABLE
        assert rank_windows[1].position_change == 1
        assert rank_windows[7].status == WindowFeatureStatus.INSUFFICIENT_HISTORY
        assert len(day_over_day.source_observation_ids) == 2
        assert len(rank_windows[1].source_rank_observation_ids) == 2
    engine.dispose()


def test_mature_windows_are_versioned_idempotent_and_surface_specific() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    feature_date = date(2026, 8, 28)
    with Session(engine) as session:
        run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=_observed_at(feature_date),
            parser_version="fixture-v1",
        )
        session.add(run)
        session.flush()
        listing = _add_listing_history(
            session,
            run,
            source_listing_id="THIRTY-ONE-DAY",
            end_date=feature_date,
            history_days=31,
        )
        _add_rank_history(
            session,
            run,
            listing=listing,
            end_date=feature_date,
            history_days=31,
            category_key="phones-tablets",
        )

        first = generate_features_for_date(session, feature_date=feature_date)
        second = generate_features_for_date(session, feature_date=feature_date)
        session.commit()

        assert first.inserted_snapshot_count == 1
        assert second.inserted_snapshot_count == 0
        assert second.unchanged_snapshot_count == 1
        snapshot = session.scalar(select(ListingFeatureSnapshot))
        assert snapshot is not None
        assert snapshot.algorithm_version == FEATURE_ALGORITHM_VERSION
        assert snapshot.maturity == FeatureMaturity.DIRECTIONAL
        assert session.scalar(select(func.count()).select_from(ListingFeatureSnapshot)) == 1
        assert session.scalar(select(func.count()).select_from(ListingWindowFeature)) == 4
        assert session.scalar(select(func.count()).select_from(CategoryRankWindowFeature)) == 4
        thirty_day = session.scalar(
            select(ListingWindowFeature).where(ListingWindowFeature.lookback_days == 30)
        )
        assert thirty_day is not None
        assert thirty_day.status == WindowFeatureStatus.AVAILABLE
        assert thirty_day.review_growth_delta == 30
        assert thirty_day.review_velocity_per_day == Decimal("1.0000")
        assert thirty_day.availability_transitions == 2
        assert thirty_day.stockout_count == 1
        assert thirty_day.restock_count == 1
        rank_thirty_day = session.scalar(
            select(CategoryRankWindowFeature).where(CategoryRankWindowFeature.lookback_days == 30)
        )
        assert rank_thirty_day is not None
        assert rank_thirty_day.category_key == "phones-tablets"
        assert rank_thirty_day.position_change == 30
        assert rank_thirty_day.position_best == 10
        assert rank_thirty_day.position_worst == 40

        snapshot.current_price_minor = 1
        with pytest.raises(ImmutableObservationError, match="append-only"):
            session.flush()
        session.rollback()
    engine.dispose()


def test_observed_feature_dates_are_bounded_to_real_data() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    feature_date = date(2026, 8, 28)
    with Session(engine) as session:
        run = CrawlRun(
            source="jumia_ke",
            run_type="daily",
            scheduled_for=_observed_at(feature_date),
            parser_version="fixture-v1",
        )
        session.add(run)
        session.flush()
        _add_listing_history(
            session,
            run,
            source_listing_id="TWO-DAY",
            end_date=feature_date,
            history_days=2,
        )

        dates = observed_feature_dates(session, as_of=feature_date, backfill_days=2)

        assert dates == [date(2026, 8, 27), feature_date]
        with pytest.raises(ValueError, match="between 1 and 90"):
            observed_feature_dates(session, as_of=feature_date, backfill_days=91)
    engine.dispose()
