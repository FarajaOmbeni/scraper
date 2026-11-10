from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from jumia_scraper.artifacts import StoredArtifact
from jumia_scraper.models import (
    ArtifactRetentionClass,
    ArtifactRetentionReason,
    CategoryRankObservation,
    CategoryRankSnapshot,
    CrawlHealthReport,
    CrawlHealthStatus,
    CrawlRun,
    ListingObservation,
    MarketplaceListing,
    ParserFailure,
    RawArtifact,
)
from jumia_scraper.schemas import (
    CrawledResponse,
    ParsedCategoryRankPage,
    ParsedListing,
    PersistenceResult,
    RankPersistenceResult,
)


def observation_key(
    source: str,
    source_listing_id: str,
    observation_date: date,
    run_type: str,
) -> str:
    value = f"{source}\x1f{source_listing_id}\x1f{observation_date.isoformat()}\x1f{run_type}"
    return hashlib.sha256(value.encode()).hexdigest()


def category_rank_observation_key(
    source: str,
    category_key: str,
    observation_date: date,
    run_type: str,
    page_number: int = 1,
) -> str:
    value = f"{source}\x1f{category_key}\x1f{observation_date.isoformat()}\x1f{run_type}"
    # Page 1 keeps the original key so retries of existing daily snapshots stay idempotent.
    if page_number != 1:
        value = f"{value}\x1fpage={page_number}"
    return hashlib.sha256(value.encode()).hexdigest()


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _get_or_create_listing(session: Session, parsed: ParsedListing) -> MarketplaceListing:
    listing = session.scalar(
        select(MarketplaceListing).where(
            MarketplaceListing.source == parsed.source,
            MarketplaceListing.source_listing_id == parsed.source_listing_id,
        )
    )
    if listing is None:
        listing = MarketplaceListing(
            source=parsed.source,
            source_listing_id=parsed.source_listing_id,
            canonical_url=str(parsed.canonical_url),
            first_seen_at=parsed.observed_at,
            last_seen_at=parsed.observed_at,
        )
        session.add(listing)
        session.flush()
        return listing

    # Listing identity metadata is mutable; historical values remain on observations.
    listing.last_seen_at = max(_aware_utc(listing.last_seen_at), _aware_utc(parsed.observed_at))
    listing.canonical_url = str(parsed.canonical_url)
    return listing


def persist_observation(
    session: Session,
    parsed: ParsedListing,
    crawl_run: CrawlRun,
    *,
    planned_observation_date: date | None = None,
    raw_artifact_id: uuid.UUID | None = None,
) -> PersistenceResult:
    window = planned_observation_date or parsed.observed_at.date()
    key = observation_key(parsed.source, parsed.source_listing_id, window, crawl_run.run_type)

    existing = session.scalar(
        select(ListingObservation).where(
            ListingObservation.observation_key == key,
            ListingObservation.observation_date == window,
        )
    )
    if existing is not None:
        return PersistenceResult(
            listing_id=existing.listing_id,
            observation_id=existing.id,
            inserted=False,
        )

    listing = _get_or_create_listing(session, parsed)
    observation_id = uuid.uuid4()
    observation = ListingObservation(
        id=observation_id,
        observation_date=window,
        observation_key=key,
        listing_id=listing.id,
        crawl_run_id=crawl_run.id,
        raw_artifact_id=raw_artifact_id,
        source=parsed.source,
        observed_at=parsed.observed_at,
        title=parsed.title,
        canonical_url=str(parsed.canonical_url),
        brand=parsed.brand,
        category_path=parsed.category_path,
        currency=parsed.currency,
        price_minor=parsed.price_minor,
        previous_price_minor=parsed.previous_price_minor,
        discount_percent=parsed.discount_percent,
        rating=parsed.rating,
        review_count=parsed.review_count,
        stock_status=parsed.stock_status,
        exposed_stock_quantity=parsed.exposed_stock_quantity,
        response_sha256=parsed.response_sha256,
        parser_version=parsed.parser_version,
        extraction_confidence=parsed.extraction_confidence,
        source_payload=parsed.source_payload,
    )
    session.add(observation)
    session.flush()

    return PersistenceResult(
        listing_id=listing.id,
        observation_id=observation_id,
        inserted=True,
    )


def persist_category_rank_page(
    session: Session,
    parsed: ParsedCategoryRankPage,
    crawl_run: CrawlRun,
    *,
    planned_observation_date: date | None = None,
) -> RankPersistenceResult:
    """Append a daily category snapshot and link cards to known product records when possible."""
    window = planned_observation_date or parsed.observed_at.date()
    key = category_rank_observation_key(
        parsed.source,
        parsed.category_key,
        window,
        crawl_run.run_type,
        parsed.page_number,
    )
    existing = session.scalar(
        select(CategoryRankSnapshot).where(
            CategoryRankSnapshot.observation_key == key,
            CategoryRankSnapshot.observation_date == window,
        )
    )
    if existing is not None:
        return RankPersistenceResult(
            snapshot_id=existing.id,
            observation_count=existing.item_count,
            inserted=False,
        )

    listing_ids = {item.source_listing_id for item in parsed.items}
    known_listings = session.scalars(
        select(MarketplaceListing).where(
            MarketplaceListing.source == parsed.source,
            MarketplaceListing.source_listing_id.in_(listing_ids),
        )
    ).all()
    known_by_source_id = {listing.source_listing_id: listing.id for listing in known_listings}

    snapshot = CategoryRankSnapshot(
        observation_date=window,
        observation_key=key,
        crawl_run_id=crawl_run.id,
        source=parsed.source,
        category_key=parsed.category_key,
        category_name=parsed.category_name,
        category_url=str(parsed.category_url),
        page_number=parsed.page_number,
        market_key=parsed.market_key,
        rank_type=parsed.rank_type,
        observed_at=parsed.observed_at,
        item_count=len(parsed.items),
        response_sha256=parsed.response_sha256,
        parser_version=parsed.parser_version,
    )
    session.add(snapshot)
    session.flush()
    session.add_all(
        [
            CategoryRankObservation(
                snapshot_id=snapshot.id,
                listing_id=known_by_source_id.get(item.source_listing_id),
                source=parsed.source,
                source_listing_id=item.source_listing_id,
                canonical_url=str(item.canonical_url),
                position_on_page=item.position_on_page,
                tracking_position=item.tracking_position,
                absolute_position=item.absolute_position,
                title=item.title,
                brand=item.brand,
                price_minor=item.price_minor,
                previous_price_minor=item.previous_price_minor,
                discount_percent=item.discount_percent,
                rating=item.rating,
                review_count=item.review_count,
                is_official_store=item.is_official_store,
                low_stock=item.low_stock,
                has_multiple_offers=item.has_multiple_offers,
                tags=item.tags,
            )
            for item in parsed.items
        ]
    )
    session.flush()
    return RankPersistenceResult(
        snapshot_id=snapshot.id,
        observation_count=len(parsed.items),
        inserted=True,
    )


def persist_raw_artifact(
    session: Session,
    capture: CrawledResponse,
    crawl_run: CrawlRun,
    stored: StoredArtifact,
    *,
    parser_version: str,
) -> tuple[RawArtifact, bool]:
    response_url = str(capture.response_url)
    # Identity follows the requested monitoring target so several dead products that redirect to
    # the same category page still retain separate outcome records.
    url_sha256 = hashlib.sha256(capture.target_url.encode()).hexdigest()
    if hashlib.sha256(capture.body).hexdigest() != stored.content_sha256:
        raise ValueError("stored artifact content hash does not match response body")

    existing = session.scalar(
        select(RawArtifact).where(
            RawArtifact.crawl_run_id == crawl_run.id,
            RawArtifact.url_sha256 == url_sha256,
            RawArtifact.content_sha256 == stored.content_sha256,
        )
    )
    if existing is not None:
        return existing, False

    failed = capture.parsed_listing is None
    artifact = RawArtifact(
        crawl_run_id=crawl_run.id,
        source=capture.source,
        requested_url=capture.target_url,
        response_url=response_url,
        url_sha256=url_sha256,
        storage_backend=stored.storage_backend,
        storage_key=stored.storage_key,
        content_type=capture.content_type,
        content_encoding="gzip",
        http_status=capture.http_status,
        response_headers=capture.response_headers,
        content_sha256=stored.content_sha256,
        uncompressed_size=stored.uncompressed_size,
        compressed_size=stored.compressed_size,
        parser_version=parser_version,
        retention_class=(
            ArtifactRetentionClass.EXTENDED if failed else ArtifactRetentionClass.STANDARD
        ),
        retention_reason=(
            ArtifactRetentionReason.PARSE_FAILURE
            if failed
            else ArtifactRetentionReason.NORMAL_SAMPLE
        ),
        fetched_at=capture.fetched_at,
    )
    session.add(artifact)
    session.flush()
    return artifact, True


def persist_parser_failure(
    session: Session,
    capture: CrawledResponse,
    artifact: RawArtifact,
    *,
    parser_version: str,
) -> tuple[ParserFailure, bool]:
    if capture.parsed_listing is not None:
        raise ValueError("cannot quarantine a successfully parsed response")
    if not capture.parse_error_type or not capture.parse_error_message:
        raise ValueError("parse failure details are required for quarantine")

    existing = session.scalar(
        select(ParserFailure).where(ParserFailure.raw_artifact_id == artifact.id)
    )
    if existing is not None:
        return existing, False

    failure = ParserFailure(
        raw_artifact_id=artifact.id,
        parser_version=parser_version,
        error_type=capture.parse_error_type,
        error_message=capture.parse_error_message,
        occurred_at=capture.fetched_at,
    )
    session.add(failure)
    session.flush()
    return failure, True


def previous_healthy_report(
    session: Session,
    crawl_run: CrawlRun,
) -> CrawlHealthReport | None:
    return session.scalar(
        select(CrawlHealthReport)
        .where(
            CrawlHealthReport.source == crawl_run.source,
            CrawlHealthReport.run_type == crawl_run.run_type,
            CrawlHealthReport.status == CrawlHealthStatus.HEALTHY,
            CrawlHealthReport.crawl_run_id != crawl_run.id,
        )
        .order_by(CrawlHealthReport.created_at.desc())
        .limit(1)
    )


def persist_health_report(
    session: Session,
    crawl_run: CrawlRun,
    *,
    baseline: CrawlHealthReport | None,
    status: CrawlHealthStatus,
    algorithm_version: str,
    metrics: dict[str, object],
    reasons: list[dict[str, str]],
) -> CrawlHealthReport:
    report = CrawlHealthReport(
        crawl_run_id=crawl_run.id,
        baseline_run_id=baseline.crawl_run_id if baseline else None,
        source=crawl_run.source,
        run_type=crawl_run.run_type,
        status=status,
        algorithm_version=algorithm_version,
        metrics=metrics,
        reasons=reasons,
    )
    session.add(report)
    session.flush()
    return report
