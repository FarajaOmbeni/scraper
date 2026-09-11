from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import jumia_scraper.scoring as scoring_module
import pytest
from jumia_scraper.features import generate_features_for_date
from jumia_scraper.models import (
    Base,
    CrawlRun,
    FeeCalculationType,
    FeeChargeType,
    FeeImportBatch,
    FeeRule,
    ImmutableObservationError,
    ListingObservation,
    MarketplaceListing,
    OpportunityScore,
    ScoreConfidenceGrade,
)
from jumia_scraper.scoring import (
    SCORE_ALGORITHM_VERSION,
    PartialScoreSetError,
    backtest_scores,
    generate_scores_for_date,
    observed_score_dates,
    score_category_identity,
)
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


def _at(day: date) -> datetime:
    return datetime.combine(day, time(hour=9), tzinfo=UTC)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (["Home", "Phones & Tablets", "Smartphones"], ("phones-tablets", "Phones & Tablets")),
        (["Home", "Fashion", "Women"], ("category-fashion-by-jumia", "Fashion")),
        (["Jumia", "Electronics"], ("electronics", "Electronics")),
    ],
)
def test_category_identity_skips_storefront_breadcrumbs(
    path: list[str], expected: tuple[str, str]
) -> None:
    assert score_category_identity(path) == expected


def _add_fee_rules(session: Session, *, effective_from: date) -> None:
    batch = FeeImportBatch(
        marketplace="jumia_ke",
        country_code="KE",
        source_reference="fixture://score-fees",
        source_sha256="a" * 64,
        imported_by="test",
        row_count=4,
        imported_at=_at(effective_from),
    )
    session.add(batch)
    session.flush()
    definitions = (
        (FeeChargeType.COMMISSION, FeeCalculationType.PERCENTAGE, 1_000, None, None),
        (FeeChargeType.SHIPPING_CONTRIBUTION, FeeCalculationType.FIXED, None, 2_000, "KES"),
        (FeeChargeType.ORDER_PROCESSING, FeeCalculationType.FIXED, None, 1_000, "KES"),
        (FeeChargeType.PACKAGING, FeeCalculationType.FIXED, None, 500, "KES"),
    )
    for charge_type, calculation_type, rate_bps, amount_minor, currency in definitions:
        session.add(
            FeeRule(
                import_batch_id=batch.id,
                marketplace="jumia_ke",
                country_code="KE",
                category_key="*",
                category_name="All",
                charge_type=charge_type,
                calculation_type=calculation_type,
                rate_bps=rate_bps,
                amount_minor=amount_minor,
                currency=currency,
                minimum_price_minor=0,
                effective_from=effective_from,
            )
        )
    session.flush()


def _add_listings(
    session: Session,
    *,
    end_date: date,
    history_days: int,
    count: int = 3,
    start_number: int = 0,
) -> tuple[CrawlRun, list[MarketplaceListing]]:
    start_date = end_date - timedelta(days=history_days - 1)
    run = CrawlRun(
        source="jumia_ke",
        run_type="daily",
        scheduled_for=_at(end_date),
        parser_version="fixture-v1",
    )
    session.add(run)
    session.flush()
    listings: list[MarketplaceListing] = []
    for listing_number in range(start_number, start_number + count):
        listing = MarketplaceListing(
            source="jumia_ke",
            source_listing_id=f"SCORE-{listing_number}",
            canonical_url=f"https://www.jumia.co.ke/score-{listing_number}.html",
            first_seen_at=_at(start_date),
            last_seen_at=_at(end_date),
        )
        session.add(listing)
        session.flush()
        listings.append(listing)
        for offset in range(history_days):
            observed_date = start_date + timedelta(days=offset)
            session.add(
                ListingObservation(
                    observation_date=observed_date,
                    observation_key=f"score-{listing_number}-{observed_date}",
                    listing_id=listing.id,
                    crawl_run_id=run.id,
                    source="jumia_ke",
                    observed_at=_at(observed_date),
                    title=f"Score fixture {listing_number}",
                    canonical_url=listing.canonical_url,
                    category_path=["Home", "Phones & Tablets"],
                    currency="KES",
                    price_minor=100_000 + listing_number * 50_000,
                    rating=Decimal("4.50"),
                    review_count=10 + offset * (listing_number + 1),
                    stock_status="instock",
                    response_sha256=f"{listing_number * 100 + offset:064x}",
                    parser_version="fixture-v1",
                    extraction_confidence=Decimal("1.000"),
                    source_payload={},
                )
            )
    session.flush()
    return run, listings


def _add_future_observations(
    session: Session,
    run: CrawlRun,
    listings: list[MarketplaceListing],
    *,
    after: date,
    days: int,
) -> None:
    for offset in range(1, days + 1):
        observed_date = after + timedelta(days=offset)
        for listing_number, listing in enumerate(listings):
            session.add(
                ListingObservation(
                    observation_date=observed_date,
                    observation_key=f"future-{listing_number}-{observed_date}",
                    listing_id=listing.id,
                    crawl_run_id=run.id,
                    source="jumia_ke",
                    observed_at=_at(observed_date),
                    title=f"Score fixture {listing_number}",
                    canonical_url=listing.canonical_url,
                    category_path=["Home", "Phones & Tablets"],
                    currency="KES",
                    price_minor=100_000 + listing_number * 50_000,
                    rating=Decimal("4.50"),
                    review_count=100 + offset * (listing_number + 1),
                    stock_status="instock",
                    response_sha256=f"{500 + listing_number * 100 + offset:064x}",
                    parser_version="fixture-v1",
                    extraction_confidence=Decimal("1.000"),
                    source_payload={},
                )
            )
    session.flush()


def test_scores_are_versioned_category_relative_explainable_and_idempotent() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    score_date = date(2026, 9, 10)
    with Session(engine) as session:
        _add_listings(session, end_date=score_date, history_days=14)
        _add_fee_rules(session, effective_from=score_date - timedelta(days=30))
        generate_features_for_date(session, feature_date=score_date)

        first = generate_scores_for_date(session, score_date=score_date)
        second = generate_scores_for_date(session, score_date=score_date)
        session.commit()

        assert first.inserted_score_count == 3
        assert first.publishable_score_count == 3
        assert first.missing_margin_count == 0
        assert second.inserted_score_count == 0
        assert second.unchanged_score_count == 3
        scores = list(
            session.scalars(
                select(OpportunityScore).order_by(OpportunityScore.market_price_minor)
            ).all()
        )
        assert {score.algorithm_version for score in scores} == {SCORE_ALGORITHM_VERSION}
        assert [score.competition_score_bps for score in scores] == [10_000, 5_000, 0]
        assert [score.demand_score_bps for score in scores] == [0, 5_000, 10_000]
        assert all(score.margin_headroom_score_bps is not None for score in scores)
        assert all(score.weighted_score_bps is not None for score in scores)
        assert all(score.category_key == "phones-tablets" for score in scores)
        assert all(score.category_sample_size == 3 for score in scores)
        assert all(len(score.explanations) == 5 for score in scores)
        assert all(score.source_observation_ids for score in scores)
        assert all(score.maximum_landed_cost_minor is not None for score in scores)
        assert all(score.component_inputs["marketplace_fee_minor"] is not None for score in scores)
        assert all(score.component_inputs["return_allowance_minor"] is not None for score in scores)
        assert all(
            score.component_inputs["cancellation_allowance_minor"] is not None for score in scores
        )
        assert all(len(score.component_inputs["applied_fees"]) == 4 for score in scores)
        assert {fee["charge_type"] for fee in scores[0].component_inputs["applied_fees"]} == {
            "commission",
            "shipping_contribution",
            "order_processing",
            "packaging",
        }
        assert all(
            fee["minimum_price_minor"] == 0 and fee["maximum_price_minor"] is None
            for fee in scores[0].component_inputs["applied_fees"]
        )
        for score in scores:
            required_profit = (score.market_price_minor * score.target_margin_bps + 9_999) // 10_000
            reconstructed_maximum = (
                score.market_price_minor
                - score.component_inputs["marketplace_fee_minor"]
                - score.component_inputs["return_allowance_minor"]
                - score.component_inputs["cancellation_allowance_minor"]
                - required_profit
            )
            assert reconstructed_maximum == score.maximum_landed_cost_minor

        scores[0].weighted_score_bps = 1
        with pytest.raises(ImmutableObservationError, match="append-only"):
            session.flush()
        session.rollback()
    engine.dispose()


def test_insufficient_history_and_missing_fees_are_explicit() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    score_date = date(2026, 9, 3)
    with Session(engine) as session:
        _add_listings(session, end_date=score_date, history_days=7, count=1)
        generate_features_for_date(session, feature_date=score_date)

        result = generate_scores_for_date(session, score_date=score_date)
        score = session.scalar(select(OpportunityScore))

        assert result.insufficient_history_count == 1
        assert result.missing_margin_count == 1
        assert score is not None
        assert score.publishable is False
        assert score.weighted_score_bps is None
        assert score.margin_headroom_score_bps is None
        assert score.component_inputs["marketplace_fee_minor"] is None
        assert score.component_inputs["applied_fees"] == []
        assert score.confidence_grade == ScoreConfidenceGrade.INSUFFICIENT
        assert {warning["code"] for warning in score.warnings} >= {
            "insufficient_history",
            "fee_data_unavailable",
            "small_category_sample",
        }
    engine.dispose()


def test_score_backtest_uses_later_feature_window_without_claiming_sales() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    cohort_date = date(2026, 9, 10)
    with Session(engine) as session:
        run, listings = _add_listings(session, end_date=cohort_date, history_days=14)
        _add_fee_rules(session, effective_from=cohort_date - timedelta(days=30))
        generate_features_for_date(session, feature_date=cohort_date)
        generate_scores_for_date(session, score_date=cohort_date)
        _add_future_observations(session, run, listings, after=cohort_date, days=7)
        generate_features_for_date(session, feature_date=cohort_date + timedelta(days=7))

        result = backtest_scores(session, cohort_date=cohort_date, horizon_days=7)

        assert result.scored_listing_count == 3
        assert result.outcome_listing_count == 3
        assert result.top_group_count == 1
        assert result.overall_average_review_growth is not None
        assert result.top_average_review_growth is not None
        assert result.warnings[0]["code"] == "small_backtest_sample"
        with pytest.raises(ValueError, match="one of"):
            backtest_scores(session, cohort_date=cohort_date, horizon_days=2)
    engine.dispose()


def test_observed_score_dates_are_bounded_to_feature_dates() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    score_date = date(2026, 9, 10)
    with Session(engine) as session:
        _add_listings(session, end_date=score_date, history_days=2, count=1)
        generate_features_for_date(session, feature_date=score_date)

        assert observed_score_dates(session, as_of=score_date, backfill_days=2) == [score_date]
        with pytest.raises(ValueError, match="between 1 and 90"):
            observed_score_dates(session, as_of=score_date, backfill_days=91)
        with pytest.raises(ValueError, match="fixed target-margin"):
            generate_scores_for_date(session, score_date=score_date, target_margin_bps=10_000)
    engine.dispose()


def test_partial_score_set_is_rejected_to_preserve_category_normalization() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    score_date = date(2026, 9, 10)
    with Session(engine) as session:
        _add_listings(session, end_date=score_date, history_days=14, count=1)
        generate_features_for_date(session, feature_date=score_date)
        generate_scores_for_date(session, score_date=score_date)
        _add_listings(
            session,
            end_date=score_date,
            history_days=14,
            count=1,
            start_number=1,
        )
        generate_features_for_date(session, feature_date=score_date)

        with pytest.raises(PartialScoreSetError, match="mixing category-normalization cohorts"):
            generate_scores_for_date(session, score_date=score_date)
    engine.dispose()


def test_new_score_version_rebuilds_an_expanded_cohort(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    score_date = date(2026, 9, 10)
    with Session(engine) as session:
        _add_listings(session, end_date=score_date, history_days=14, count=1)
        generate_features_for_date(session, feature_date=score_date)
        monkeypatch.setattr(scoring_module, "SCORE_ALGORITHM_VERSION", "opportunity-score-v2")
        generate_scores_for_date(session, score_date=score_date)

        _add_listings(
            session,
            end_date=score_date,
            history_days=14,
            count=1,
            start_number=1,
        )
        generate_features_for_date(session, feature_date=score_date)
        monkeypatch.setattr(scoring_module, "SCORE_ALGORITHM_VERSION", SCORE_ALGORITHM_VERSION)

        result = generate_scores_for_date(session, score_date=score_date)
        scores = list(session.scalars(select(OpportunityScore)).all())

        assert result.inserted_score_count == 2
        assert [score.algorithm_version for score in scores].count("opportunity-score-v2") == 1
        current_scores = [
            score for score in scores if score.algorithm_version == SCORE_ALGORITHM_VERSION
        ]
        assert len(current_scores) == 2
        assert {score.category_sample_size for score in current_scores} == {2}
    engine.dispose()
