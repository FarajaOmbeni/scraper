from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from jumia_scraper.models import (
    CategoryRankObservation,
    CategoryRankSnapshot,
    CategoryRankWindowFeature,
    FeatureMaturity,
    ListingFeatureSnapshot,
    ListingObservation,
    ListingWindowFeature,
    MarketplaceListing,
    WindowFeatureStatus,
)

FEATURE_ALGORITHM_VERSION = "rolling-features-v1"
FEATURE_LOOKBACK_DAYS = (1, 7, 14, 30)
SOURCE = "jumia_ke"

AVAILABLE_STOCK_STATUSES = {"instock"}
UNAVAILABLE_STOCK_STATUSES = {"discontinued", "outofstock", "soldout"}


@dataclass(frozen=True, slots=True)
class FeatureGenerationResult:
    feature_date: date
    eligible_listing_count: int
    inserted_snapshot_count: int
    unchanged_snapshot_count: int
    listing_window_count: int
    rank_window_count: int
    insufficient_history_count: int
    algorithm_version: str = FEATURE_ALGORITHM_VERSION


def _latest_observation_per_date(
    rows: Iterable[ListingObservation],
) -> list[ListingObservation]:
    latest: dict[date, ListingObservation] = {}
    for row in rows:
        existing = latest.get(row.observation_date)
        if existing is None or row.observed_at > existing.observed_at:
            latest[row.observation_date] = row
    return [latest[row_date] for row_date in sorted(latest)]


def _maturity(calendar_history_days: int) -> FeatureMaturity:
    if calendar_history_days < 14:
        return FeatureMaturity.INSUFFICIENT_HISTORY
    if calendar_history_days < 30:
        return FeatureMaturity.EARLY_LOW_CONFIDENCE
    if calendar_history_days < 90:
        return FeatureMaturity.DIRECTIONAL
    return FeatureMaturity.MATURE_UNCALIBRATED


def _window_status(
    observed_dates: Sequence[date], *, start_date: date, end_date: date
) -> WindowFeatureStatus:
    if not observed_dates or observed_dates[-1] != end_date:
        return WindowFeatureStatus.MISSING_CURRENT
    if observed_dates[0] != start_date:
        return WindowFeatureStatus.INSUFFICIENT_HISTORY
    return WindowFeatureStatus.AVAILABLE


def _coverage_bps(observed_day_count: int, lookback_days: int) -> int:
    expected_days = lookback_days + 1
    return min(10_000, round(observed_day_count * 10_000 / expected_days))


def _change_bps(first: int, last: int) -> int | None:
    if first == 0:
        return None
    value = (Decimal(last - first) * Decimal(10_000) / Decimal(first)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return int(value)


def _known_availability(stock_status: str | None) -> bool | None:
    if stock_status is None:
        return None
    normalized = stock_status.casefold()
    if normalized in AVAILABLE_STOCK_STATUSES:
        return True
    if normalized in UNAVAILABLE_STOCK_STATUSES:
        return False
    return None


def _availability_counts(
    rows: Sequence[ListingObservation],
) -> tuple[int, int, int, int, int, int]:
    known = [
        availability
        for row in rows
        if (availability := _known_availability(row.stock_status)) is not None
    ]
    transitions = sum(previous != current for previous, current in pairwise(known))
    stockouts = sum(previous and not current for previous, current in pairwise(known))
    restocks = sum(not previous and current for previous, current in pairwise(known))
    available = sum(known)
    unavailable = len(known) - available
    return len(known), available, unavailable, transitions, stockouts, restocks


def _listing_window(
    snapshot: ListingFeatureSnapshot,
    observations: Sequence[ListingObservation],
    *,
    lookback_days: int,
) -> ListingWindowFeature:
    start_date = snapshot.feature_date - timedelta(days=lookback_days)
    rows = [row for row in observations if start_date <= row.observation_date]
    dates = [row.observation_date for row in rows]
    first = rows[0] if rows else None
    last = rows[-1] if rows else None
    prices = [row.price_minor for row in rows]
    review_first = first.review_count if first is not None else None
    review_last = last.review_count if last is not None else None
    review_delta = (
        review_last - review_first if review_first is not None and review_last is not None else None
    )
    review_growth = max(0, review_delta) if review_delta is not None else None
    elapsed_days = (
        (last.observation_date - first.observation_date).days
        if first is not None and last is not None
        else 0
    )
    review_velocity = (
        (Decimal(review_growth) / Decimal(elapsed_days)).quantize(Decimal("0.0001"))
        if review_growth is not None and elapsed_days > 0
        else None
    )
    known, available, unavailable, transitions, stockouts, restocks = _availability_counts(rows)
    return ListingWindowFeature(
        snapshot_id=snapshot.id,
        lookback_days=lookback_days,
        status=_window_status(dates, start_date=start_date, end_date=snapshot.feature_date),
        window_start_date=start_date,
        window_end_date=snapshot.feature_date,
        baseline_observation_date=first.observation_date if first is not None else None,
        latest_observation_date=last.observation_date if last is not None else None,
        listing_observation_count=len(rows),
        observed_day_count=len(set(dates)),
        coverage_bps=_coverage_bps(len(set(dates)), lookback_days),
        price_first_minor=first.price_minor if first is not None else None,
        price_last_minor=last.price_minor if last is not None else None,
        price_min_minor=min(prices) if prices else None,
        price_max_minor=max(prices) if prices else None,
        price_change_minor=(last.price_minor - first.price_minor) if first and last else None,
        price_change_bps=(
            _change_bps(first.price_minor, last.price_minor) if first and last else None
        ),
        review_first_count=review_first,
        review_last_count=review_last,
        review_delta=review_delta,
        review_growth_delta=review_growth,
        review_velocity_per_day=review_velocity,
        review_decrease_detected=review_delta is not None and review_delta < 0,
        availability_known_count=known,
        available_count=available,
        unavailable_count=unavailable,
        availability_transitions=transitions,
        stockout_count=stockouts,
        restock_count=restocks,
        source_observation_ids=[str(row.id) for row in rows],
    )


def _rank_position(rank: CategoryRankObservation) -> int:
    """Position in the category's default order; page-1 legacy rows have no absolute value."""
    return rank.absolute_position if rank.absolute_position is not None else rank.position_on_page


def _rank_window(
    snapshot: ListingFeatureSnapshot,
    category_key: str,
    rank_rows: Sequence[tuple[CategoryRankObservation, CategoryRankSnapshot]],
    *,
    lookback_days: int,
) -> CategoryRankWindowFeature:
    start_date = snapshot.feature_date - timedelta(days=lookback_days)
    rows = [row for row in rank_rows if start_date <= row[1].observation_date]
    dates = [rank_snapshot.observation_date for _, rank_snapshot in rows]
    positions = [_rank_position(rank) for rank, _ in rows]
    first = rows[0] if rows else None
    last = rows[-1] if rows else None
    category_name = rows[-1][1].category_name if rows else category_key
    return CategoryRankWindowFeature(
        snapshot_id=snapshot.id,
        lookback_days=lookback_days,
        category_key=category_key,
        category_name=category_name,
        status=_window_status(dates, start_date=start_date, end_date=snapshot.feature_date),
        window_start_date=start_date,
        window_end_date=snapshot.feature_date,
        baseline_observation_date=first[1].observation_date if first is not None else None,
        latest_observation_date=last[1].observation_date if last is not None else None,
        rank_observation_count=len(rows),
        observed_day_count=len(set(dates)),
        coverage_bps=_coverage_bps(len(set(dates)), lookback_days),
        position_first=_rank_position(first[0]) if first is not None else None,
        position_last=_rank_position(last[0]) if last is not None else None,
        position_best=min(positions) if positions else None,
        position_worst=max(positions) if positions else None,
        position_change=(
            _rank_position(first[0]) - _rank_position(last[0]) if first and last else None
        ),
        source_rank_observation_ids=[str(rank.id) for rank, _ in rows],
    )


def generate_features_for_date(
    session: Session,
    *,
    feature_date: date,
    source: str = SOURCE,
) -> FeatureGenerationResult:
    """Generate immutable features only for listings observed on the requested date."""
    current_by_listing: dict[UUID, ListingObservation] = {}
    for observation in session.scalars(
        select(ListingObservation)
        .where(
            ListingObservation.source == source,
            ListingObservation.observation_date == feature_date,
        )
        .order_by(ListingObservation.listing_id, ListingObservation.observed_at)
    ).all():
        existing = current_by_listing.get(observation.listing_id)
        if existing is None or observation.observed_at > existing.observed_at:
            current_by_listing[observation.listing_id] = observation
    eligible_listing_ids = set(current_by_listing)
    if not eligible_listing_ids:
        return FeatureGenerationResult(feature_date, 0, 0, 0, 0, 0, 0)

    existing_listing_ids = set(
        session.scalars(
            select(ListingFeatureSnapshot.listing_id).where(
                ListingFeatureSnapshot.source == source,
                ListingFeatureSnapshot.feature_date == feature_date,
                ListingFeatureSnapshot.algorithm_version == FEATURE_ALGORITHM_VERSION,
                ListingFeatureSnapshot.listing_id.in_(eligible_listing_ids),
            )
        ).all()
    )
    pending_listing_ids = eligible_listing_ids - existing_listing_ids
    if not pending_listing_ids:
        return FeatureGenerationResult(
            feature_date,
            len(eligible_listing_ids),
            0,
            len(existing_listing_ids),
            0,
            0,
            0,
        )

    listings = {
        listing.id: listing
        for listing in session.scalars(
            select(MarketplaceListing).where(MarketplaceListing.id.in_(pending_listing_ids))
        ).all()
    }
    history_rows = session.execute(
        select(
            ListingObservation.listing_id,
            func.min(ListingObservation.observation_date),
            func.count(func.distinct(ListingObservation.observation_date)),
        )
        .where(
            ListingObservation.listing_id.in_(pending_listing_ids),
            ListingObservation.observation_date <= feature_date,
        )
        .group_by(ListingObservation.listing_id)
    ).all()
    history = {row[0]: (row[1], int(row[2])) for row in history_rows}
    recent_start = feature_date - timedelta(days=max(FEATURE_LOOKBACK_DAYS))
    recent_observations = session.scalars(
        select(ListingObservation)
        .where(
            ListingObservation.listing_id.in_(pending_listing_ids),
            ListingObservation.observation_date >= recent_start,
            ListingObservation.observation_date <= feature_date,
        )
        .order_by(ListingObservation.listing_id, ListingObservation.observed_at)
    ).all()
    observations_by_listing: dict[UUID, list[ListingObservation]] = defaultdict(list)
    for observation in recent_observations:
        observations_by_listing[observation.listing_id].append(observation)
    for listing_id, rows in observations_by_listing.items():
        observations_by_listing[listing_id] = _latest_observation_per_date(rows)

    listing_id_by_source_id = {
        listings[listing_id].source_listing_id: listing_id for listing_id in pending_listing_ids
    }
    listing_ids_by_url: dict[str, set[UUID]] = defaultdict(set)
    for listing_id in pending_listing_ids:
        listing_ids_by_url[listings[listing_id].canonical_url].add(listing_id)
    listing_id_by_url = {
        url: next(iter(listing_ids))
        for url, listing_ids in listing_ids_by_url.items()
        if len(listing_ids) == 1
    }
    rank_query_rows = session.execute(
        select(CategoryRankObservation, CategoryRankSnapshot)
        .join(CategoryRankSnapshot, CategoryRankObservation.snapshot_id == CategoryRankSnapshot.id)
        .where(
            CategoryRankObservation.source == source,
            or_(
                CategoryRankObservation.source_listing_id.in_(listing_id_by_source_id),
                CategoryRankObservation.canonical_url.in_(listing_id_by_url),
            ),
            CategoryRankSnapshot.observation_date >= recent_start,
            CategoryRankSnapshot.observation_date <= feature_date,
        )
        .order_by(
            CategoryRankObservation.source_listing_id,
            CategoryRankSnapshot.category_key,
            CategoryRankSnapshot.observed_at,
        )
    ).all()
    rank_by_listing_and_category: dict[
        tuple[UUID, str], list[tuple[CategoryRankObservation, CategoryRankSnapshot]]
    ] = defaultdict(list)
    for rank, rank_snapshot in rank_query_rows:
        identity_match = listing_id_by_source_id.get(rank.source_listing_id)
        url_match = listing_id_by_url.get(rank.canonical_url)
        if identity_match is not None and url_match is not None and identity_match != url_match:
            continue
        matched_listing_id = identity_match or url_match
        if matched_listing_id is not None:
            rank_by_listing_and_category[(matched_listing_id, rank_snapshot.category_key)].append(
                (rank, rank_snapshot)
            )

    inserted = 0
    listing_window_count = 0
    rank_window_count = 0
    insufficient_count = 0
    for listing_id in sorted(pending_listing_ids, key=str):
        listing = listings[listing_id]
        current = current_by_listing[listing_id]
        earliest_date, observed_day_count = history[listing_id]
        calendar_history_days = (feature_date - earliest_date).days + 1
        maturity = _maturity(calendar_history_days)
        snapshot = ListingFeatureSnapshot(
            id=uuid4(),
            source=source,
            listing_id=listing_id,
            source_listing_id=listing.source_listing_id,
            feature_date=feature_date,
            algorithm_version=FEATURE_ALGORITHM_VERSION,
            maturity=maturity,
            earliest_observation_date=earliest_date,
            latest_observation_date=current.observation_date,
            calendar_history_days=calendar_history_days,
            observed_day_count=observed_day_count,
            current_price_minor=current.price_minor,
            current_review_count=current.review_count,
            current_stock_status=current.stock_status,
        )
        session.add(snapshot)
        listing_rows = observations_by_listing[listing_id]
        windows = [
            _listing_window(snapshot, listing_rows, lookback_days=lookback_days)
            for lookback_days in FEATURE_LOOKBACK_DAYS
        ]
        session.add_all(windows)
        listing_window_count += len(windows)

        category_keys = sorted(
            category_key
            for ranked_listing_id, category_key in rank_by_listing_and_category
            if ranked_listing_id == listing_id
        )
        rank_windows = [
            _rank_window(
                snapshot,
                category_key,
                rank_by_listing_and_category[(listing_id, category_key)],
                lookback_days=lookback_days,
            )
            for category_key in category_keys
            for lookback_days in FEATURE_LOOKBACK_DAYS
        ]
        session.add_all(rank_windows)
        rank_window_count += len(rank_windows)
        inserted += 1
        insufficient_count += int(maturity == FeatureMaturity.INSUFFICIENT_HISTORY)
    session.flush()
    return FeatureGenerationResult(
        feature_date=feature_date,
        eligible_listing_count=len(eligible_listing_ids),
        inserted_snapshot_count=inserted,
        unchanged_snapshot_count=len(existing_listing_ids),
        listing_window_count=listing_window_count,
        rank_window_count=rank_window_count,
        insufficient_history_count=insufficient_count,
    )


def observed_feature_dates(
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
            select(ListingObservation.observation_date)
            .where(
                ListingObservation.source == source,
                ListingObservation.observation_date >= start_date,
                ListingObservation.observation_date <= as_of,
            )
            .distinct()
            .order_by(ListingObservation.observation_date)
        ).all()
    )
