from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from jumia_scraper.features import FEATURE_ALGORITHM_VERSION
from jumia_scraper.models import (
    CategoryRankWindowFeature,
    FeatureMaturity,
    ListingFeatureSnapshot,
    ListingObservation,
    ListingWindowFeature,
    OpportunityScore,
    ScoreConfidenceGrade,
    WindowFeatureStatus,
)
from jumia_scraper.pricing import (
    FeeDataUnavailableError,
    PricingCalculationError,
    RiskScenario,
    load_fee_schedule,
    maximum_buying_cost,
)
from jumia_scraper.rankings import MARKET_NAMES, market_key_for_surface

SCORE_ALGORITHM_VERSION = "opportunity-score-v3"
SOURCE = "jumia_ke"
DEFAULT_TARGET_MARGIN_BPS = 2_000
DEFAULT_RETURN_ALLOWANCE_BPS = 500
DEFAULT_CANCELLATION_ALLOWANCE_BPS = 200
COMPONENT_WEIGHTS = {
    "demand": 35,
    "margin_headroom": 30,
    "competition": 20,
    "freshness": 15,
}


class PartialScoreSetError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ScoreGenerationResult:
    score_date: date
    eligible_listing_count: int
    inserted_score_count: int
    unchanged_score_count: int
    publishable_score_count: int
    insufficient_history_count: int
    missing_margin_count: int
    algorithm_version: str = SCORE_ALGORITHM_VERSION


@dataclass(frozen=True, slots=True)
class ScoreBacktestResult:
    algorithm_version: str
    cohort_date: date
    outcome_date: date
    horizon_days: int
    scored_listing_count: int
    outcome_listing_count: int
    top_group_count: int
    overall_average_review_growth: float | None
    top_average_review_growth: float | None
    overall_average_rank_improvement: float | None
    top_average_rank_improvement: float | None
    warnings: tuple[dict[str, str], ...]


@dataclass(frozen=True, slots=True)
class _Candidate:
    snapshot: ListingFeatureSnapshot
    observation: ListingObservation
    listing_window: ListingWindowFeature | None
    rank_window: CategoryRankWindowFeature | None
    category_key: str
    category_name: str
    demand_raw: float | None
    competition_raw: float
    margin_raw: float | None
    maximum_landed_cost_minor: int | None
    marketplace_fee_minor: int | None
    return_allowance_minor: int | None
    cancellation_allowance_minor: int | None
    applied_fees: tuple[dict[str, object], ...]
    fee_rule_ids: tuple[str, ...]
    margin_warning: str | None


def score_category_identity(path: object) -> tuple[str, str]:
    category_name = "Uncategorized"
    if isinstance(path, list):
        first = next(
            (
                item.strip()
                for item in cast(list[object], path)
                if isinstance(item, str)
                and item.strip()
                and item.strip().casefold() not in {"home", "jumia"}
            ),
            None,
        )
        if first is not None:
            category_name = first
    category_key = re.sub(r"[^a-z0-9]+", "-", category_name.casefold()).strip("-")
    category_key = {"fashion": "category-fashion-by-jumia"}.get(category_key, category_key)
    return category_key or "uncategorized", category_name


def _preferred_listing_window(
    windows: Sequence[ListingWindowFeature],
) -> ListingWindowFeature | None:
    available = [window for window in windows if window.status == WindowFeatureStatus.AVAILABLE]
    if available:
        return max(available, key=lambda window: window.lookback_days)
    current = [window for window in windows if window.status != WindowFeatureStatus.MISSING_CURRENT]
    return max(current, key=lambda window: window.observed_day_count, default=None)


def _preferred_rank_window(
    windows: Sequence[CategoryRankWindowFeature],
) -> CategoryRankWindowFeature | None:
    available = [window for window in windows if window.status == WindowFeatureStatus.AVAILABLE]
    if available:
        return max(available, key=lambda window: window.lookback_days)
    current = [window for window in windows if window.status != WindowFeatureStatus.MISSING_CURRENT]
    return max(current, key=lambda window: window.observed_day_count, default=None)


def _demand_raw(
    listing_window: ListingWindowFeature | None,
    rank_window: CategoryRankWindowFeature | None,
) -> float | None:
    signals: list[float] = []
    if listing_window is not None and listing_window.review_velocity_per_day is not None:
        velocity = max(0.0, float(listing_window.review_velocity_per_day))
        signals.append(math.log1p(velocity) * 2.0)
    if rank_window is not None and rank_window.position_last is not None:
        visibility = (101 - rank_window.position_last) / 100
        improvement = max(0, rank_window.position_change or 0) / 100
        signals.append(visibility + improvement)
    return sum(signals) / len(signals) if signals else None


def _percentile_scores(values: dict[UUID, float]) -> dict[UUID, int]:
    if not values:
        return {}
    if len(values) == 1:
        return {next(iter(values)): 5_000}
    ordered = sorted(values.items(), key=lambda item: (item[1], str(item[0])))
    result: dict[UUID, int] = {}
    position = 0
    while position < len(ordered):
        end = position + 1
        while end < len(ordered) and ordered[end][1] == ordered[position][1]:
            end += 1
        average_rank = (position + end - 1) / 2
        score = round(average_rank * 10_000 / (len(ordered) - 1))
        for index in range(position, end):
            result[ordered[index][0]] = score
        position = end
    return result


def _normalize_by_category(
    candidates: Sequence[_Candidate],
    field: str,
) -> dict[UUID, int]:
    grouped: dict[str, dict[UUID, float]] = defaultdict(dict)
    for candidate in candidates:
        value = getattr(candidate, field)
        if isinstance(value, (int, float)):
            grouped[candidate.category_key][candidate.snapshot.listing_id] = float(value)
    normalized: dict[UUID, int] = {}
    for values in grouped.values():
        normalized.update(_percentile_scores(values))
    return normalized


def _confidence(
    candidate: _Candidate,
    *,
    category_sample_size: int,
    available_component_count: int,
) -> tuple[int, ScoreConfidenceGrade]:
    history = min(1.0, candidate.snapshot.calendar_history_days / 90)
    coverage = (
        candidate.listing_window.coverage_bps / 10_000
        if candidate.listing_window is not None
        else 0.0
    )
    signals = available_component_count / len(COMPONENT_WEIGHTS)
    sample = min(1.0, category_sample_size / 10)
    score = round((0.35 * history + 0.30 * coverage + 0.20 * signals + 0.15 * sample) * 10_000)
    if candidate.snapshot.maturity == FeatureMaturity.INSUFFICIENT_HISTORY:
        return score, ScoreConfidenceGrade.INSUFFICIENT
    if score < 5_000:
        return score, ScoreConfidenceGrade.LOW
    if score < 7_500:
        return score, ScoreConfidenceGrade.MEDIUM
    return score, ScoreConfidenceGrade.HIGH


def _weighted_score(components: dict[str, int | None]) -> int | None:
    available = [
        (score, COMPONENT_WEIGHTS[name]) for name, score in components.items() if score is not None
    ]
    if not available:
        return None
    numerator = sum(score * weight for score, weight in available)
    denominator = sum(weight for _, weight in available)
    return round(numerator / denominator)


def _score_explanations(
    *,
    candidate: _Candidate,
    components: dict[str, int | None],
    confidence_score: int,
) -> list[dict[str, object]]:
    review_velocity = (
        str(candidate.listing_window.review_velocity_per_day)
        if candidate.listing_window is not None
        and candidate.listing_window.review_velocity_per_day is not None
        else "unavailable"
    )
    rank_change = (
        candidate.rank_window.position_change if candidate.rank_window is not None else None
    )
    margin_text = (
        f"Maximum landed cost is {candidate.maximum_landed_cost_minor} minor units."
        if candidate.maximum_landed_cost_minor is not None
        else "Fee data is unavailable, so margin headroom is omitted."
    )
    return [
        {
            "component": "demand",
            "score_bps": components["demand"],
            "summary": (
                "Category-relative public movement signal; it is not a sales estimate. "
                f"Review velocity={review_velocity}, visible-position change={rank_change}."
            ),
        },
        {
            "component": "margin_headroom",
            "score_bps": components["margin_headroom"],
            "summary": margin_text,
        },
        {
            "component": "competition",
            "score_bps": components["competition"],
            "summary": (
                "Price competitiveness relative only to observed listings in "
                f"{candidate.category_name}; lower observed prices score higher."
            ),
        },
        {
            "component": "freshness",
            "score_bps": components["freshness"],
            "summary": (
                f"Latest source observation is dated {candidate.snapshot.latest_observation_date}."
            ),
        },
        {
            "component": "confidence",
            "score_bps": confidence_score,
            "summary": (
                "Confidence reflects history length, observation coverage, available signals, "
                "and comparable-category sample size."
            ),
        },
    ]


def _source_ids(candidate: _Candidate) -> list[str]:
    values: set[str] = set()
    if candidate.listing_window is not None:
        values.update(candidate.listing_window.source_observation_ids)
    if candidate.rank_window is not None:
        values.update(candidate.rank_window.source_rank_observation_ids)
    return sorted(values)


def _candidate_warnings(
    candidate: _Candidate,
    *,
    category_sample_size: int,
) -> list[dict[str, str]]:
    warnings: list[dict[str, str]] = []
    if candidate.snapshot.maturity == FeatureMaturity.INSUFFICIENT_HISTORY:
        warnings.append(
            {
                "code": "insufficient_history",
                "message": "Fewer than 14 calendar days are available; ranking is withheld.",
            }
        )
    if candidate.demand_raw is None:
        warnings.append(
            {
                "code": "demand_signal_missing",
                "message": "Neither review movement nor visible category position is available.",
            }
        )
    if candidate.margin_warning is not None:
        warnings.append({"code": "fee_data_unavailable", "message": candidate.margin_warning})
    if category_sample_size < 5:
        warnings.append(
            {
                "code": "small_category_sample",
                "message": (
                    f"Only {category_sample_size} comparable listing(s) are available in this "
                    "category."
                ),
            }
        )
    if (
        candidate.listing_window is None
        or candidate.listing_window.status != WindowFeatureStatus.AVAILABLE
    ):
        warnings.append(
            {
                "code": "partial_feature_window",
                "message": "No complete supported listing window is available yet.",
            }
        )
    return warnings


def generate_scores_for_date(
    session: Session,
    *,
    score_date: date,
    source: str = SOURCE,
    target_margin_bps: int = DEFAULT_TARGET_MARGIN_BPS,
    return_allowance_bps: int = DEFAULT_RETURN_ALLOWANCE_BPS,
    cancellation_allowance_bps: int = DEFAULT_CANCELLATION_ALLOWANCE_BPS,
) -> ScoreGenerationResult:
    """Generate immutable category-relative scores from that date's feature snapshots."""
    if (
        target_margin_bps != DEFAULT_TARGET_MARGIN_BPS
        or return_allowance_bps != DEFAULT_RETURN_ALLOWANCE_BPS
        or cancellation_allowance_bps != DEFAULT_CANCELLATION_ALLOWANCE_BPS
    ):
        raise ValueError(
            "opportunity-score-v3 uses fixed target-margin and risk assumptions; "
            "change the algorithm version before changing them"
        )
    risk = RiskScenario(return_allowance_bps, cancellation_allowance_bps)
    snapshots = session.scalars(
        select(ListingFeatureSnapshot)
        .options(
            selectinload(ListingFeatureSnapshot.windows),
            selectinload(ListingFeatureSnapshot.rank_windows),
        )
        .where(
            ListingFeatureSnapshot.source == source,
            ListingFeatureSnapshot.feature_date == score_date,
            ListingFeatureSnapshot.algorithm_version == FEATURE_ALGORITHM_VERSION,
        )
        .order_by(ListingFeatureSnapshot.listing_id)
    ).all()
    if not snapshots:
        return ScoreGenerationResult(score_date, 0, 0, 0, 0, 0, 0)

    listing_ids = {snapshot.listing_id for snapshot in snapshots}
    existing_listing_ids = set(
        session.scalars(
            select(OpportunityScore.listing_id).where(
                OpportunityScore.source == source,
                OpportunityScore.score_date == score_date,
                OpportunityScore.algorithm_version == SCORE_ALGORITHM_VERSION,
                OpportunityScore.listing_id.in_(listing_ids),
            )
        ).all()
    )
    pending = [
        snapshot for snapshot in snapshots if snapshot.listing_id not in existing_listing_ids
    ]
    if existing_listing_ids and pending:
        raise PartialScoreSetError(
            f"{score_date.isoformat()} already has {len(existing_listing_ids)} "
            f"{SCORE_ALGORITHM_VERSION} record(s) for {len(snapshots)} feature snapshots; "
            "use a new algorithm version rather than mixing category-normalization cohorts"
        )
    if not pending:
        return ScoreGenerationResult(
            score_date, len(snapshots), 0, len(existing_listing_ids), 0, 0, 0
        )

    current_by_listing: dict[UUID, ListingObservation] = {}
    for observation in session.scalars(
        select(ListingObservation)
        .where(
            ListingObservation.listing_id.in_({snapshot.listing_id for snapshot in pending}),
            ListingObservation.observation_date == score_date,
        )
        .order_by(ListingObservation.listing_id, ListingObservation.observed_at)
    ).all():
        current_by_listing[observation.listing_id] = observation

    candidates: list[_Candidate] = []
    for snapshot in pending:
        observation = current_by_listing.get(snapshot.listing_id)
        if observation is None:
            continue
        listing_window = _preferred_listing_window(snapshot.windows)
        rank_window = _preferred_rank_window(snapshot.rank_windows)
        market_key = (
            market_key_for_surface(rank_window.category_key) if rank_window is not None else None
        )
        if rank_window is not None and market_key is not None:
            # Subcategory surfaces normalize within their research market, so a product seen on
            # a subcategory page stays visible to sellers who chose that market.
            category_key = market_key
            category_name = MARKET_NAMES.get(market_key, rank_window.category_name)
        elif rank_window is not None:
            category_key = rank_window.category_key
            category_name = rank_window.category_name
        else:
            category_key, category_name = score_category_identity(observation.category_path)
        maximum_cost: int | None = None
        marketplace_fee_minor: int | None = None
        return_allowance_minor: int | None = None
        cancellation_allowance_minor: int | None = None
        applied_fees: tuple[dict[str, object], ...] = ()
        margin_raw: float | None = None
        fee_rule_ids: tuple[str, ...] = ()
        margin_warning: str | None = None
        try:
            schedule = load_fee_schedule(
                session,
                marketplace=source,
                country_code="KE",
                category_key=category_key,
                currency=observation.currency,
                as_of=score_date,
            )
            maximum = maximum_buying_cost(
                schedule,
                listing_price_minor=snapshot.current_price_minor,
                target_margin_bps=target_margin_bps,
                risk=risk,
            )
            maximum_cost = maximum.maximum_landed_cost_minor
            marketplace_fee_minor = maximum.breakdown.marketplace_fee_minor
            return_allowance_minor = maximum.breakdown.return_allowance_minor
            cancellation_allowance_minor = maximum.breakdown.cancellation_allowance_minor
            applied_fees = tuple(
                {
                    "charge_type": fee.charge_type.value,
                    "calculation_type": fee.calculation_type.value,
                    "amount_minor": fee.amount_minor,
                    "rate_bps": fee.rate_bps,
                    "category_key": fee.category_key,
                    "rule_id": str(fee.rule_id),
                    "import_batch_id": str(fee.import_batch_id),
                    "source_reference": fee.source_reference,
                    "minimum_price_minor": fee.minimum_price_minor,
                    "maximum_price_minor": fee.maximum_price_minor,
                }
                for fee in maximum.breakdown.applied_fees
            )
            margin_raw = maximum_cost / snapshot.current_price_minor
            fee_rule_ids = tuple(str(fee.rule_id) for fee in maximum.breakdown.applied_fees)
        except (FeeDataUnavailableError, PricingCalculationError) as error:
            margin_warning = str(error)
        candidates.append(
            _Candidate(
                snapshot=snapshot,
                observation=observation,
                listing_window=listing_window,
                rank_window=rank_window,
                category_key=category_key,
                category_name=category_name,
                demand_raw=_demand_raw(listing_window, rank_window),
                competition_raw=-math.log(max(1, snapshot.current_price_minor)),
                margin_raw=margin_raw,
                maximum_landed_cost_minor=maximum_cost,
                marketplace_fee_minor=marketplace_fee_minor,
                return_allowance_minor=return_allowance_minor,
                cancellation_allowance_minor=cancellation_allowance_minor,
                applied_fees=applied_fees,
                fee_rule_ids=fee_rule_ids,
                margin_warning=margin_warning,
            )
        )

    demand_scores = _normalize_by_category(candidates, "demand_raw")
    competition_scores = _normalize_by_category(candidates, "competition_raw")
    margin_scores = _normalize_by_category(candidates, "margin_raw")
    category_sizes: dict[str, int] = defaultdict(int)
    for candidate in candidates:
        category_sizes[candidate.category_key] += 1

    publishable_count = 0
    insufficient_count = 0
    missing_margin_count = 0
    for candidate in candidates:
        listing_id = candidate.snapshot.listing_id
        age_days = max(0, (score_date - candidate.snapshot.latest_observation_date).days)
        freshness_score = max(0, 10_000 - age_days * 2_500)
        components: dict[str, int | None] = {
            "demand": demand_scores.get(listing_id),
            "margin_headroom": margin_scores.get(listing_id),
            "competition": competition_scores.get(listing_id),
            "freshness": freshness_score,
        }
        available_count = sum(value is not None for value in components.values())
        category_sample_size = category_sizes[candidate.category_key]
        confidence_score, confidence_grade = _confidence(
            candidate,
            category_sample_size=category_sample_size,
            available_component_count=available_count,
        )
        publishable = candidate.snapshot.maturity != FeatureMaturity.INSUFFICIENT_HISTORY
        weighted_score = _weighted_score(components) if publishable else None
        warnings = _candidate_warnings(
            candidate,
            category_sample_size=category_sample_size,
        )
        session.add(
            OpportunityScore(
                id=uuid4(),
                source=source,
                listing_id=listing_id,
                feature_snapshot_id=candidate.snapshot.id,
                source_listing_id=candidate.snapshot.source_listing_id,
                score_date=score_date,
                algorithm_version=SCORE_ALGORITHM_VERSION,
                category_key=candidate.category_key,
                category_name=candidate.category_name,
                category_sample_size=category_sample_size,
                maturity=candidate.snapshot.maturity,
                publishable=publishable,
                weighted_score_bps=weighted_score,
                demand_score_bps=components["demand"],
                margin_headroom_score_bps=components["margin_headroom"],
                competition_score_bps=components["competition"],
                freshness_score_bps=freshness_score,
                confidence_score_bps=confidence_score,
                confidence_grade=confidence_grade,
                market_price_minor=candidate.snapshot.current_price_minor,
                currency=candidate.observation.currency,
                maximum_landed_cost_minor=candidate.maximum_landed_cost_minor,
                target_margin_bps=target_margin_bps,
                return_allowance_bps=return_allowance_bps,
                cancellation_allowance_bps=cancellation_allowance_bps,
                component_inputs={
                    "demand_raw": candidate.demand_raw,
                    "competition_price_minor": candidate.snapshot.current_price_minor,
                    "margin_headroom_ratio": candidate.margin_raw,
                    "marketplace_fee_minor": candidate.marketplace_fee_minor,
                    "return_allowance_minor": candidate.return_allowance_minor,
                    "cancellation_allowance_minor": candidate.cancellation_allowance_minor,
                    "applied_fees": list(candidate.applied_fees),
                    "history_days": candidate.snapshot.calendar_history_days,
                    "feature_algorithm_version": candidate.snapshot.algorithm_version,
                    "feature_coverage_bps": (
                        candidate.listing_window.coverage_bps
                        if candidate.listing_window is not None
                        else 0
                    ),
                    "fee_rule_ids": list(candidate.fee_rule_ids),
                },
                explanations=_score_explanations(
                    candidate=candidate,
                    components=components,
                    confidence_score=confidence_score,
                ),
                warnings=warnings,
                source_observation_ids=_source_ids(candidate),
            )
        )
        publishable_count += int(publishable)
        insufficient_count += int(not publishable)
        missing_margin_count += int(candidate.margin_raw is None)
    session.flush()
    return ScoreGenerationResult(
        score_date=score_date,
        eligible_listing_count=len(snapshots),
        inserted_score_count=len(candidates),
        unchanged_score_count=len(existing_listing_ids),
        publishable_score_count=publishable_count,
        insufficient_history_count=insufficient_count,
        missing_margin_count=missing_margin_count,
    )


def observed_score_dates(
    session: Session,
    *,
    as_of: date,
    backfill_days: int,
    source: str = SOURCE,
) -> list[date]:
    if not 1 <= backfill_days <= 90:
        raise ValueError("backfill_days must be between 1 and 90")
    start_date = as_of - timedelta(days=backfill_days - 1)
    return list(
        session.scalars(
            select(ListingFeatureSnapshot.feature_date)
            .where(
                ListingFeatureSnapshot.source == source,
                ListingFeatureSnapshot.feature_date >= start_date,
                ListingFeatureSnapshot.feature_date <= as_of,
                ListingFeatureSnapshot.algorithm_version == FEATURE_ALGORITHM_VERSION,
            )
            .distinct()
            .order_by(ListingFeatureSnapshot.feature_date)
        ).all()
    )


def _average(values: Iterable[int]) -> float | None:
    items = list(values)
    return round(sum(items) / len(items), 4) if items else None


def backtest_scores(
    session: Session,
    *,
    cohort_date: date,
    horizon_days: int = 7,
    source: str = SOURCE,
) -> ScoreBacktestResult:
    """Compare an earlier score cohort with later public movement signals."""
    if horizon_days not in {1, 7, 14, 30}:
        raise ValueError("horizon_days must be one of 1, 7, 14 or 30")
    outcome_date = cohort_date + timedelta(days=horizon_days)
    scores = session.scalars(
        select(OpportunityScore)
        .where(
            OpportunityScore.source == source,
            OpportunityScore.score_date == cohort_date,
            OpportunityScore.algorithm_version == SCORE_ALGORITHM_VERSION,
            OpportunityScore.publishable.is_(True),
            OpportunityScore.weighted_score_bps.is_not(None),
        )
        .order_by(OpportunityScore.weighted_score_bps.desc())
    ).all()
    listing_ids = {score.listing_id for score in scores}
    outcomes = session.scalars(
        select(ListingFeatureSnapshot)
        .options(
            selectinload(ListingFeatureSnapshot.windows),
            selectinload(ListingFeatureSnapshot.rank_windows),
        )
        .where(
            ListingFeatureSnapshot.source == source,
            ListingFeatureSnapshot.feature_date == outcome_date,
            ListingFeatureSnapshot.algorithm_version == FEATURE_ALGORITHM_VERSION,
            ListingFeatureSnapshot.listing_id.in_(listing_ids),
        )
    ).all()
    outcome_by_listing = {snapshot.listing_id: snapshot for snapshot in outcomes}
    review_growth: dict[UUID, int] = {}
    rank_improvement: dict[UUID, int] = {}
    for listing_id, snapshot in outcome_by_listing.items():
        listing_window = next(
            (window for window in snapshot.windows if window.lookback_days == horizon_days), None
        )
        if listing_window is not None and listing_window.review_growth_delta is not None:
            review_growth[listing_id] = listing_window.review_growth_delta
        rank_values = [
            window.position_change
            for window in snapshot.rank_windows
            if window.lookback_days == horizon_days and window.position_change is not None
        ]
        if rank_values:
            rank_improvement[listing_id] = max(rank_values)

    top_count = max(1, math.ceil(len(scores) / 4)) if scores else 0
    top_ids = {score.listing_id for score in scores[:top_count]}
    warnings: list[dict[str, str]] = []
    if len(scores) < 20:
        warnings.append(
            {
                "code": "small_backtest_sample",
                "message": f"Only {len(scores)} publishable score(s) are available.",
            }
        )
    if not outcomes:
        warnings.append(
            {
                "code": "outcome_window_missing",
                "message": f"No feature outcomes are available for {outcome_date.isoformat()}.",
            }
        )
    return ScoreBacktestResult(
        algorithm_version=SCORE_ALGORITHM_VERSION,
        cohort_date=cohort_date,
        outcome_date=outcome_date,
        horizon_days=horizon_days,
        scored_listing_count=len(scores),
        outcome_listing_count=len(outcomes),
        top_group_count=top_count,
        overall_average_review_growth=_average(review_growth.values()),
        top_average_review_growth=_average(
            value for listing_id, value in review_growth.items() if listing_id in top_ids
        ),
        overall_average_rank_improvement=_average(rank_improvement.values()),
        top_average_rank_improvement=_average(
            value for listing_id, value in rank_improvement.items() if listing_id in top_ids
        ),
        warnings=tuple(warnings),
    )
