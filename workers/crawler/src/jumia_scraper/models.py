from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class CrawlRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"


class ListingLifecycle(StrEnum):
    ACTIVE = "active"
    UNAVAILABLE = "unavailable"
    DISAPPEARED = "disappeared"
    REDISCOVERED = "rediscovered"


class ArtifactRetentionClass(StrEnum):
    STANDARD = "standard"
    EXTENDED = "extended"


class ArtifactRetentionReason(StrEnum):
    NORMAL_SAMPLE = "normal_sample"
    CHANGED_RESPONSE = "changed_response"
    PARSE_FAILURE = "parse_failure"
    COMPLIANCE_EVIDENCE = "compliance_evidence"


class ParserFailureStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class CrawlHealthStatus(StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"


class MonitoringLane(StrEnum):
    CATEGORY = "category"
    CORE = "core"
    EXPLORATION = "exploration"


class MonitoringTargetStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"


class FeeChargeType(StrEnum):
    COMMISSION = "commission"
    SHIPPING_CONTRIBUTION = "shipping_contribution"
    ORDER_PROCESSING = "order_processing"
    PACKAGING = "packaging"


class FeeCalculationType(StrEnum):
    PERCENTAGE = "percentage"
    FIXED = "fixed"


class FeatureMaturity(StrEnum):
    INSUFFICIENT_HISTORY = "insufficient_history"
    EARLY_LOW_CONFIDENCE = "early_low_confidence"
    DIRECTIONAL = "directional"
    MATURE_UNCALIBRATED = "mature_uncalibrated"


class WindowFeatureStatus(StrEnum):
    AVAILABLE = "available"
    INSUFFICIENT_HISTORY = "insufficient_history"
    MISSING_CURRENT = "missing_current"


class ScoreConfidenceGrade(StrEnum):
    INSUFFICIENT = "insufficient"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TenantMemberRole(StrEnum):
    OWNER = "owner"
    MEMBER = "member"


class SourcingStatus(StrEnum):
    SAVED = "saved"
    EVALUATING = "evaluating"
    SOURCING = "sourcing"
    PURCHASED = "purchased"
    DISMISSED = "dismissed"


class ListingProjectStatus(StrEnum):
    STARTED = "started"
    IMAGING = "imaging"
    DRAFTING = "drafting"
    READY = "ready"
    EXPORTED = "exported"


class ListingImageStatus(StrEnum):
    PENDING_UPLOAD = "pending_upload"
    UPLOADED = "uploaded"


class ListingImageRole(StrEnum):
    ORIGINAL = "original"
    PROCESSED = "processed"


class CrawlRun(Base):
    __tablename__ = "crawl_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False, default="daily")
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[CrawlRunStatus] = mapped_column(
        Enum(CrawlRunStatus, native_enum=False), nullable=False, default=CrawlRunStatus.RUNNING
    )
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    stats: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    error_summary: Mapped[str | None] = mapped_column(Text)

    observations: Mapped[list[ListingObservation]] = relationship(back_populates="crawl_run")
    category_rank_snapshots: Mapped[list[CategoryRankSnapshot]] = relationship(
        back_populates="crawl_run"
    )
    raw_artifacts: Mapped[list[RawArtifact]] = relationship(back_populates="crawl_run")
    health_report: Mapped[CrawlHealthReport | None] = relationship(
        back_populates="crawl_run",
        foreign_keys="CrawlHealthReport.crawl_run_id",
    )


class MarketplaceListing(Base):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        UniqueConstraint("source", "source_listing_id", name="uq_listing_source_identity"),
        Index("ix_listing_source_last_seen", "source", "last_seen_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_listing_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lifecycle_state: Mapped[ListingLifecycle] = mapped_column(
        Enum(ListingLifecycle, native_enum=False), nullable=False, default=ListingLifecycle.ACTIVE
    )

    observations: Mapped[list[ListingObservation]] = relationship(back_populates="listing")
    category_rank_observations: Mapped[list[CategoryRankObservation]] = relationship(
        back_populates="listing"
    )
    feature_snapshots: Mapped[list[ListingFeatureSnapshot]] = relationship(back_populates="listing")
    opportunity_scores: Mapped[list[OpportunityScore]] = relationship(back_populates="listing")


class ListingObservation(Base):
    __tablename__ = "listing_observations"
    __table_args__ = (
        UniqueConstraint(
            "observation_key", "observation_date", name="uq_observation_idempotency_window"
        ),
        Index("ix_observation_listing_time", "listing_id", "observed_at"),
        Index("ix_observation_source_date", "source", "observation_date"),
        {"postgresql_partition_by": "RANGE (observation_date)"},
    )

    # PostgreSQL requires a partition key to be part of primary/unique constraints.
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    observation_date: Mapped[date] = mapped_column(Date, primary_key=True)
    observation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("marketplace_listings.id"), nullable=False
    )
    crawl_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("crawl_runs.id"), nullable=False
    )
    raw_artifact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("raw_artifacts.id"))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    brand: Mapped[str | None] = mapped_column(String(255))
    category_path: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    previous_price_minor: Mapped[int | None] = mapped_column(BigInteger)
    discount_percent: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    review_count: Mapped[int | None] = mapped_column(Integer)
    stock_status: Mapped[str | None] = mapped_column(String(64))
    exposed_stock_quantity: Mapped[int | None] = mapped_column(Integer)
    response_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    extraction_confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    source_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)

    listing: Mapped[MarketplaceListing] = relationship(back_populates="observations")
    crawl_run: Mapped[CrawlRun] = relationship(back_populates="observations")


class CategoryRankSnapshot(Base):
    """One immutable observation of a clean category page's visible product order."""

    __tablename__ = "category_rank_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "observation_key",
            "observation_date",
            name="uq_category_rank_snapshot_window",
        ),
        CheckConstraint("page_number BETWEEN 1 AND 3", name="ck_category_rank_page_range"),
        CheckConstraint(
            "item_count BETWEEN 1 AND 100",
            name="ck_category_rank_item_count",
        ),
        Index(
            "ix_category_rank_source_category_time",
            "source",
            "category_key",
            "observed_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    observation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    crawl_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("crawl_runs.id"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_url: Mapped[str] = mapped_column(Text, nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    market_key: Mapped[str | None] = mapped_column(String(64))
    rank_type: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    response_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)

    crawl_run: Mapped[CrawlRun] = relationship(back_populates="category_rank_snapshots")
    observations: Mapped[list[CategoryRankObservation]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
    )


class CategoryRankObservation(Base):
    """A product's immutable visible position within one category snapshot."""

    __tablename__ = "category_rank_observations"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id",
            "source_listing_id",
            name="uq_category_rank_snapshot_listing",
        ),
        UniqueConstraint(
            "snapshot_id",
            "position_on_page",
            name="uq_category_rank_snapshot_position",
        ),
        CheckConstraint(
            "position_on_page BETWEEN 1 AND 100",
            name="ck_category_rank_position",
        ),
        CheckConstraint(
            "tracking_position = position_on_page",
            name="ck_category_rank_tracking_position",
        ),
        CheckConstraint(
            "absolute_position IS NULL OR absolute_position BETWEEN 1 AND 300",
            name="ck_category_rank_absolute_position",
        ),
        CheckConstraint(
            "(price_minor IS NULL OR price_minor > 0) "
            "AND (previous_price_minor IS NULL OR previous_price_minor > 0)",
            name="ck_category_rank_card_price",
        ),
        CheckConstraint(
            "(rating IS NULL OR rating BETWEEN 0 AND 5) "
            "AND (review_count IS NULL OR review_count >= 0) "
            "AND (discount_percent IS NULL OR discount_percent BETWEEN 0 AND 99)",
            name="ck_category_rank_card_rating",
        ),
        Index(
            "ix_category_rank_listing_time",
            "source",
            "source_listing_id",
            "snapshot_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("category_rank_snapshots.id"), nullable=False
    )
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("marketplace_listings.id")
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    source_listing_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    position_on_page: Mapped[int] = mapped_column(Integer, nullable=False)
    tracking_position: Mapped[int] = mapped_column(Integer, nullable=False)
    absolute_position: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(String(255))
    price_minor: Mapped[int | None] = mapped_column(BigInteger)
    previous_price_minor: Mapped[int | None] = mapped_column(BigInteger)
    discount_percent: Mapped[int | None] = mapped_column(SmallInteger)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    review_count: Mapped[int | None] = mapped_column(Integer)
    is_official_store: Mapped[bool | None] = mapped_column(Boolean)
    low_stock: Mapped[bool | None] = mapped_column(Boolean)
    has_multiple_offers: Mapped[bool | None] = mapped_column(Boolean)
    tags: Mapped[str | None] = mapped_column(Text)

    snapshot: Mapped[CategoryRankSnapshot] = relationship(back_populates="observations")
    listing: Mapped[MarketplaceListing | None] = relationship(
        back_populates="category_rank_observations"
    )


class ListingFeatureSnapshot(Base):
    """Versioned derived features for one listing on one observation date."""

    __tablename__ = "listing_feature_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "listing_id",
            "feature_date",
            "algorithm_version",
            name="uq_listing_feature_version_window",
        ),
        CheckConstraint("calendar_history_days > 0", name="ck_feature_history_days_positive"),
        CheckConstraint("observed_day_count > 0", name="ck_feature_observed_days_positive"),
        Index(
            "ix_listing_feature_source_date_maturity",
            "source",
            "feature_date",
            "maturity",
        ),
        Index("ix_listing_feature_listing_date", "listing_id", "feature_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("marketplace_listings.id"), nullable=False
    )
    source_listing_id: Mapped[str] = mapped_column(String(255), nullable=False)
    feature_date: Mapped[date] = mapped_column(Date, nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    maturity: Mapped[FeatureMaturity] = mapped_column(
        Enum(FeatureMaturity, native_enum=False), nullable=False
    )
    earliest_observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    latest_observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    calendar_history_days: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    current_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    current_review_count: Mapped[int | None] = mapped_column(Integer)
    current_stock_status: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    listing: Mapped[MarketplaceListing] = relationship(back_populates="feature_snapshots")
    windows: Mapped[list[ListingWindowFeature]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    rank_windows: Mapped[list[CategoryRankWindowFeature]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )
    opportunity_scores: Mapped[list[OpportunityScore]] = relationship(
        back_populates="feature_snapshot"
    )


class ListingWindowFeature(Base):
    """Price, review and availability movement over one explicit lookback."""

    __tablename__ = "listing_window_features"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "lookback_days", name="uq_listing_feature_lookback"),
        CheckConstraint("lookback_days IN (1, 7, 14, 30)", name="ck_feature_supported_lookback"),
        CheckConstraint("coverage_bps BETWEEN 0 AND 10000", name="ck_feature_coverage_bps"),
        CheckConstraint("observed_day_count >= 0", name="ck_feature_window_days_nonnegative"),
        CheckConstraint(
            "review_growth_delta IS NULL OR review_growth_delta >= 0",
            name="ck_feature_review_growth_nonnegative",
        ),
        Index("ix_listing_window_status_lookback", "status", "lookback_days"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("listing_feature_snapshots.id"), nullable=False
    )
    lookback_days: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[WindowFeatureStatus] = mapped_column(
        Enum(WindowFeatureStatus, native_enum=False), nullable=False
    )
    window_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    window_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    baseline_observation_date: Mapped[date | None] = mapped_column(Date)
    latest_observation_date: Mapped[date | None] = mapped_column(Date)
    listing_observation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    price_first_minor: Mapped[int | None] = mapped_column(BigInteger)
    price_last_minor: Mapped[int | None] = mapped_column(BigInteger)
    price_min_minor: Mapped[int | None] = mapped_column(BigInteger)
    price_max_minor: Mapped[int | None] = mapped_column(BigInteger)
    price_change_minor: Mapped[int | None] = mapped_column(BigInteger)
    price_change_bps: Mapped[int | None] = mapped_column(Integer)
    review_first_count: Mapped[int | None] = mapped_column(Integer)
    review_last_count: Mapped[int | None] = mapped_column(Integer)
    review_delta: Mapped[int | None] = mapped_column(Integer)
    review_growth_delta: Mapped[int | None] = mapped_column(Integer)
    review_velocity_per_day: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    review_decrease_detected: Mapped[bool] = mapped_column(nullable=False, default=False)
    availability_known_count: Mapped[int] = mapped_column(Integer, nullable=False)
    available_count: Mapped[int] = mapped_column(Integer, nullable=False)
    unavailable_count: Mapped[int] = mapped_column(Integer, nullable=False)
    availability_transitions: Mapped[int] = mapped_column(Integer, nullable=False)
    stockout_count: Mapped[int] = mapped_column(Integer, nullable=False)
    restock_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source_observation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)

    snapshot: Mapped[ListingFeatureSnapshot] = relationship(back_populates="windows")


class CategoryRankWindowFeature(Base):
    """Visible-position movement for one listing, lookback and category surface."""

    __tablename__ = "category_rank_window_features"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id",
            "lookback_days",
            "category_key",
            name="uq_category_rank_feature_surface",
        ),
        CheckConstraint(
            "lookback_days IN (1, 7, 14, 30)", name="ck_rank_feature_supported_lookback"
        ),
        CheckConstraint("coverage_bps BETWEEN 0 AND 10000", name="ck_rank_feature_coverage_bps"),
        Index(
            "ix_category_rank_window_surface_status",
            "category_key",
            "lookback_days",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("listing_feature_snapshots.id"), nullable=False
    )
    lookback_days: Mapped[int] = mapped_column(Integer, nullable=False)
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[WindowFeatureStatus] = mapped_column(
        Enum(WindowFeatureStatus, native_enum=False), nullable=False
    )
    window_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    window_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    baseline_observation_date: Mapped[date | None] = mapped_column(Date)
    latest_observation_date: Mapped[date | None] = mapped_column(Date)
    rank_observation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_day_count: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    position_first: Mapped[int | None] = mapped_column(Integer)
    position_last: Mapped[int | None] = mapped_column(Integer)
    position_best: Mapped[int | None] = mapped_column(Integer)
    position_worst: Mapped[int | None] = mapped_column(Integer)
    position_change: Mapped[int | None] = mapped_column(Integer)
    source_rank_observation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)

    snapshot: Mapped[ListingFeatureSnapshot] = relationship(back_populates="rank_windows")


class OpportunityScore(Base):
    """Immutable, explainable opportunity score derived from one feature snapshot."""

    __tablename__ = "opportunity_scores"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "listing_id",
            "score_date",
            "algorithm_version",
            name="uq_opportunity_score_version_window",
        ),
        CheckConstraint(
            "weighted_score_bps IS NULL OR weighted_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_weighted_score_bps",
        ),
        CheckConstraint(
            "demand_score_bps IS NULL OR demand_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_demand_score_bps",
        ),
        CheckConstraint(
            "margin_headroom_score_bps IS NULL OR margin_headroom_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_margin_score_bps",
        ),
        CheckConstraint(
            "competition_score_bps IS NULL OR competition_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_competition_score_bps",
        ),
        CheckConstraint(
            "freshness_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_freshness_score_bps",
        ),
        CheckConstraint(
            "confidence_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_confidence_score_bps",
        ),
        CheckConstraint("category_sample_size > 0", name="ck_opportunity_category_sample"),
        CheckConstraint(
            "maximum_landed_cost_minor IS NULL OR maximum_landed_cost_minor >= 0",
            name="ck_opportunity_maximum_cost_nonnegative",
        ),
        Index(
            "ix_opportunity_source_date_score",
            "source",
            "score_date",
            "publishable",
            "weighted_score_bps",
        ),
        Index("ix_opportunity_category_date", "category_key", "score_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("marketplace_listings.id"), nullable=False
    )
    feature_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("listing_feature_snapshots.id"), nullable=False
    )
    source_listing_id: Mapped[str] = mapped_column(String(255), nullable=False)
    score_date: Mapped[date] = mapped_column(Date, nullable=False)
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False)
    category_sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    maturity: Mapped[FeatureMaturity] = mapped_column(
        Enum(FeatureMaturity, native_enum=False), nullable=False
    )
    publishable: Mapped[bool] = mapped_column(nullable=False)
    weighted_score_bps: Mapped[int | None] = mapped_column(Integer)
    demand_score_bps: Mapped[int | None] = mapped_column(Integer)
    margin_headroom_score_bps: Mapped[int | None] = mapped_column(Integer)
    competition_score_bps: Mapped[int | None] = mapped_column(Integer)
    freshness_score_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence_score_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence_grade: Mapped[ScoreConfidenceGrade] = mapped_column(
        Enum(ScoreConfidenceGrade, native_enum=False), nullable=False
    )
    market_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    maximum_landed_cost_minor: Mapped[int | None] = mapped_column(BigInteger)
    target_margin_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    return_allowance_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    cancellation_allowance_bps: Mapped[int] = mapped_column(Integer, nullable=False)
    component_inputs: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    explanations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    warnings: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False)
    source_observation_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    listing: Mapped[MarketplaceListing] = relationship(back_populates="opportunity_scores")
    feature_snapshot: Mapped[ListingFeatureSnapshot] = relationship(
        back_populates="opportunity_scores"
    )
    saved_opportunities: Mapped[list[SavedOpportunity]] = relationship(
        back_populates="opportunity_score"
    )


class AppTenant(Base):
    """Seller workspace isolated from every other customer workspace."""

    __tablename__ = "app_tenants"
    __table_args__ = (
        CheckConstraint("slug = lower(slug)", name="ck_app_tenant_slug_lowercase"),
        CheckConstraint("length(trim(name)) > 0", name="ck_app_tenant_name_nonempty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    members: Mapped[list[TenantMember]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
    category_preferences: Mapped[list[TenantCategoryPreference]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )
    saved_opportunities: Mapped[list[SavedOpportunity]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )


class TenantMember(Base):
    """Supabase Auth user membership in a seller workspace."""

    __tablename__ = "tenant_members"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_tenant_member_identity"),
        CheckConstraint("role IN ('OWNER', 'MEMBER')", name="ck_tenant_member_role"),
        Index("ix_tenant_member_user", "user_id", "tenant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("app_tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    role: Mapped[TenantMemberRole] = mapped_column(
        Enum(TenantMemberRole, native_enum=False), nullable=False
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    tenant: Mapped[AppTenant] = relationship(back_populates="members")


class TenantCategoryPreference(Base):
    """Category selected for a tenant's research experience."""

    __tablename__ = "tenant_category_preferences"
    __table_args__ = (
        UniqueConstraint("tenant_id", "category_key", name="uq_tenant_category_preference"),
        CheckConstraint("length(trim(category_key)) > 0", name="ck_tenant_category_key_nonempty"),
        Index("ix_tenant_category_preference_tenant", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("app_tenants.id", ondelete="CASCADE"), nullable=False
    )
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    tenant: Mapped[AppTenant] = relationship(back_populates="category_preferences")


class SavedOpportunity(Base):
    """Tenant-owned workflow state tied to an exact immutable recommendation."""

    __tablename__ = "saved_opportunities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "opportunity_score_id", name="uq_tenant_saved_opportunity"),
        UniqueConstraint(
            "tenant_id",
            "id",
            "opportunity_score_id",
            name="uq_saved_opportunity_identity_chain",
        ),
        CheckConstraint(
            "landed_cost_minor IS NULL OR landed_cost_minor >= 0",
            name="ck_saved_opportunity_landed_cost_nonnegative",
        ),
        CheckConstraint(
            "status IN ('SAVED', 'EVALUATING', 'SOURCING', 'PURCHASED', 'DISMISSED')",
            name="ck_saved_opportunity_status",
        ),
        Index("ix_saved_opportunity_tenant_status", "tenant_id", "status", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("app_tenants.id", ondelete="CASCADE"), nullable=False
    )
    opportunity_score_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("opportunity_scores.id"), nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[SourcingStatus] = mapped_column(
        Enum(SourcingStatus, native_enum=False), nullable=False, default=SourcingStatus.SAVED
    )
    landed_cost_minor: Mapped[int | None] = mapped_column(BigInteger)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )

    tenant: Mapped[AppTenant] = relationship(back_populates="saved_opportunities")
    opportunity_score: Mapped[OpportunityScore] = relationship(back_populates="saved_opportunities")


class ListingProject(Base):
    """Immutable identity spine for sourcing, image and listing work."""

    __tablename__ = "listing_projects"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "saved_opportunity_id", "opportunity_score_id"],
            [
                "saved_opportunities.tenant_id",
                "saved_opportunities.id",
                "saved_opportunities.opportunity_score_id",
            ],
            name="fk_listing_project_saved_identity",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id", "saved_opportunity_id", name="uq_tenant_saved_listing_project"
        ),
        UniqueConstraint(
            "tenant_id",
            "id",
            "opportunity_score_id",
            name="uq_listing_project_image_identity",
        ),
        CheckConstraint(
            "status IN ('STARTED', 'IMAGING', 'DRAFTING', 'READY', 'EXPORTED')",
            name="ck_listing_project_status",
        ),
        Index("ix_listing_project_tenant_status", "tenant_id", "status", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    saved_opportunity_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    opportunity_score_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    status: Mapped[ListingProjectStatus] = mapped_column(
        Enum(ListingProjectStatus, native_enum=False),
        nullable=False,
        default=ListingProjectStatus.STARTED,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class ListingImageAsset(Base):
    """Private original image attached to one immutable listing project."""

    __tablename__ = "listing_image_assets"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "listing_project_id", "opportunity_score_id"],
            [
                "listing_projects.tenant_id",
                "listing_projects.id",
                "listing_projects.opportunity_score_id",
            ],
            name="fk_listing_image_project_identity",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "source_image_asset_id"],
            ["listing_image_assets.tenant_id", "listing_image_assets.id"],
            name="fk_listing_image_source_identity",
            ondelete="CASCADE",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_listing_image_tenant_identity"),
        UniqueConstraint("object_key", name="uq_listing_image_object_key"),
        UniqueConstraint(
            "listing_project_id",
            "content_sha256",
            "asset_role",
            name="uq_listing_image_project_content_role",
        ),
        CheckConstraint(
            "asset_role IN ('ORIGINAL', 'PROCESSED')",
            name="ck_listing_image_asset_role",
        ),
        CheckConstraint(
            "(asset_role = 'ORIGINAL' AND source_image_asset_id IS NULL "
            "AND width_pixels IS NULL AND height_pixels IS NULL "
            "AND processing_profile IS NULL AND processing_metadata IS NULL) OR "
            "(asset_role = 'PROCESSED' AND source_image_asset_id IS NOT NULL "
            "AND width_pixels = 1500 AND height_pixels = 1500 "
            "AND processing_profile = 'WHITE_CANVAS_V1' "
            "AND processing_metadata IS NOT NULL)",
            name="ck_listing_image_processing_shape",
        ),
        CheckConstraint(
            "status IN ('PENDING_UPLOAD', 'UPLOADED')",
            name="ck_listing_image_status",
        ),
        CheckConstraint(
            "content_type IN ('image/jpeg', 'image/png', 'image/webp')",
            name="ck_listing_image_content_type",
        ),
        CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_listing_image_size",
        ),
        CheckConstraint(
            "length(content_sha256) = 64",
            name="ck_listing_image_sha256",
        ),
        Index(
            "ix_listing_image_project_status",
            "listing_project_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    listing_project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    opportunity_score_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_image_asset_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    asset_role: Mapped[ListingImageRole] = mapped_column(
        Enum(ListingImageRole, native_enum=False),
        nullable=False,
        default=ListingImageRole.ORIGINAL,
    )
    status: Mapped[ListingImageStatus] = mapped_column(
        Enum(ListingImageStatus, native_enum=False),
        nullable=False,
        default=ListingImageStatus.PENDING_UPLOAD,
    )
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(32), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    width_pixels: Mapped[int | None] = mapped_column(Integer)
    height_pixels: Mapped[int | None] = mapped_column(Integer)
    processing_profile: Mapped[str | None] = mapped_column(String(32))
    processing_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    etag: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ListingDraft(Base):
    """Immutable first draft generated from a reviewed deterministic template."""

    __tablename__ = "listing_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "listing_project_id", "opportunity_score_id"],
            [
                "listing_projects.tenant_id",
                "listing_projects.id",
                "listing_projects.opportunity_score_id",
            ],
            name="fk_listing_draft_project_identity",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "listing_project_id",
            "draft_number",
            name="uq_listing_project_draft_number",
        ),
        CheckConstraint("draft_number = 1", name="ck_listing_draft_initial_number"),
        CheckConstraint(
            "schema_version = 'listing-draft-v1'",
            name="ck_listing_draft_schema_version",
        ),
        CheckConstraint(
            "template_version = 'deterministic-category-v1'",
            name="ck_listing_draft_template_version",
        ),
        Index(
            "ix_listing_draft_tenant_created",
            "tenant_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    listing_project_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    opportunity_score_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    draft_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    schema_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="listing-draft-v1"
    )
    template_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="deterministic-category-v1"
    )
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    generated_content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class RawArtifact(Base):
    __tablename__ = "raw_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "crawl_run_id",
            "url_sha256",
            "content_sha256",
            name="uq_raw_artifact_run_url_content",
        ),
        Index("ix_raw_artifact_content_hash", "content_sha256"),
        Index("ix_raw_artifact_reason_created", "retention_reason", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    crawl_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("crawl_runs.id"), nullable=False
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_url: Mapped[str] = mapped_column(Text, nullable=False)
    response_url: Mapped[str] = mapped_column(Text, nullable=False)
    url_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(String(255), nullable=False)
    content_encoding: Mapped[str] = mapped_column(String(32), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_headers: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False, default=dict)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    uncompressed_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    compressed_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    retention_class: Mapped[ArtifactRetentionClass] = mapped_column(
        Enum(ArtifactRetentionClass, native_enum=False), nullable=False
    )
    retention_reason: Mapped[ArtifactRetentionReason] = mapped_column(
        Enum(ArtifactRetentionReason, native_enum=False), nullable=False
    )
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    crawl_run: Mapped[CrawlRun] = relationship(back_populates="raw_artifacts")
    parse_failure: Mapped[ParserFailure | None] = relationship(back_populates="raw_artifact")


class ParserFailure(Base):
    __tablename__ = "parser_failures"
    __table_args__ = (Index("ix_parser_failure_status_time", "status", "occurred_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    raw_artifact_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("raw_artifacts.id"), nullable=False, unique=True
    )
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    error_type: Mapped[str] = mapped_column(String(255), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ParserFailureStatus] = mapped_column(
        Enum(ParserFailureStatus, native_enum=False),
        nullable=False,
        default=ParserFailureStatus.OPEN,
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    raw_artifact: Mapped[RawArtifact] = relationship(back_populates="parse_failure")


class CrawlHealthReport(Base):
    __tablename__ = "crawl_health_reports"
    __table_args__ = (
        Index("ix_crawl_health_source_time", "source", "created_at"),
        Index("ix_crawl_health_status_time", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    crawl_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("crawl_runs.id"), nullable=False, unique=True
    )
    baseline_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("crawl_runs.id"))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    run_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[CrawlHealthStatus] = mapped_column(
        Enum(CrawlHealthStatus, native_enum=False), nullable=False
    )
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    reasons: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    crawl_run: Mapped[CrawlRun] = relationship(
        back_populates="health_report",
        foreign_keys=[crawl_run_id],
    )


class DataQualityReport(Base):
    __tablename__ = "data_quality_reports"
    __table_args__ = (
        Index("ix_data_quality_source_date", "source", "report_date", "generated_at"),
        Index("ix_data_quality_status_time", "status", "generated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[CrawlHealthStatus] = mapped_column(
        Enum(CrawlHealthStatus, native_enum=False), nullable=False
    )
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    category_breakdown: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    daily_observation_counts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    reasons: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class CrawlerControl(Base):
    __tablename__ = "crawler_controls"
    __table_args__ = (
        CheckConstraint("discovery_shard_offset >= 0", name="ck_crawler_shard_offset_nonnegative"),
        CheckConstraint("target_capacity > 0", name="ck_crawler_target_capacity_positive"),
        CheckConstraint(
            "exploration_percent BETWEEN 0 AND 100",
            name="ck_crawler_exploration_percent",
        ),
        CheckConstraint(
            "category_percent BETWEEN 0 AND 100",
            name="ck_crawler_category_percent",
        ),
        CheckConstraint(
            "exploration_percent + category_percent <= 100",
            name="ck_crawler_lane_percent_total",
        ),
        CheckConstraint(
            "auto_rotate_days BETWEEN 0 AND 365",
            name="ck_crawler_auto_rotate_days",
        ),
    )

    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    discovery_shard_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    target_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    exploration_percent: Mapped[int] = mapped_column(Integer, nullable=False)
    category_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    auto_rotate_days: Mapped[int] = mapped_column(Integer, nullable=False)
    last_rotation_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MonitoringTarget(Base):
    __tablename__ = "monitoring_targets"
    __table_args__ = (
        UniqueConstraint("source", "canonical_url", name="uq_monitoring_target_source_url"),
        CheckConstraint(
            "consecutive_failures >= 0",
            name="ck_monitoring_target_failures_nonnegative",
        ),
        Index(
            "ix_monitoring_target_due",
            "source",
            "status",
            "last_planned_date",
        ),
        Index("ix_monitoring_target_lane", "source", "status", "lane"),
        Index(
            "ix_monitoring_target_category_priority",
            "source",
            "status",
            "lane",
            "category_priority_score",
        ),
        CheckConstraint(
            "category_seen_days >= 0", name="ck_monitoring_category_seen_days_nonnegative"
        ),
        CheckConstraint(
            "category_best_position IS NULL OR category_best_position BETWEEN 1 AND 300",
            name="ck_monitoring_category_best_position",
        ),
        CheckConstraint(
            "category_latest_position IS NULL OR category_latest_position BETWEEN 1 AND 300",
            name="ck_monitoring_category_latest_position",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(
        String(32), ForeignKey("crawler_controls.source"), nullable=False
    )
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_sitemap: Mapped[str | None] = mapped_column(Text)
    lane: Mapped[MonitoringLane] = mapped_column(
        Enum(MonitoringLane, native_enum=False), nullable=False
    )
    status: Mapped[MonitoringTargetStatus] = mapped_column(
        Enum(MonitoringTargetStatus, native_enum=False),
        nullable=False,
        default=MonitoringTargetStatus.ACTIVE,
    )
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_planned_date: Mapped[date | None] = mapped_column(Date)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retirement_reason: Mapped[str | None] = mapped_column(String(64))
    category_source_listing_id: Mapped[str | None] = mapped_column(String(255))
    category_keys: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    category_first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category_last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category_seen_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    category_best_position: Mapped[int | None] = mapped_column(Integer)
    category_latest_position: Mapped[int | None] = mapped_column(Integer)
    category_position_change: Mapped[int | None] = mapped_column(Integer)
    category_priority_score: Mapped[int | None] = mapped_column(Integer)


class FeeImportBatch(Base):
    __tablename__ = "fee_import_batches"
    __table_args__ = (
        UniqueConstraint(
            "marketplace",
            "country_code",
            "source_sha256",
            name="uq_fee_import_source_document",
        ),
        Index("ix_fee_import_market_time", "marketplace", "country_code", "imported_at"),
        CheckConstraint("row_count > 0", name="ck_fee_import_nonempty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    marketplace: Mapped[str] = mapped_column(String(32), nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    source_reference: Mapped[str] = mapped_column(Text, nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    imported_by: Mapped[str] = mapped_column(String(255), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    rules: Mapped[list[FeeRule]] = relationship(back_populates="import_batch")


class FeeRule(Base):
    __tablename__ = "fee_rules"
    __table_args__ = (
        UniqueConstraint(
            "import_batch_id",
            "category_key",
            "charge_type",
            "minimum_price_minor",
            "effective_from",
            name="uq_fee_rule_batch_scope",
        ),
        Index(
            "ix_fee_rule_effective_lookup",
            "marketplace",
            "country_code",
            "category_key",
            "charge_type",
            "effective_from",
            "effective_to",
        ),
        CheckConstraint("minimum_price_minor >= 0", name="ck_fee_rule_minimum_price"),
        CheckConstraint(
            "maximum_price_minor IS NULL OR maximum_price_minor > minimum_price_minor",
            name="ck_fee_rule_price_range",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="ck_fee_rule_effective_range",
        ),
        CheckConstraint(
            "(calculation_type = 'PERCENTAGE' AND rate_bps IS NOT NULL "
            "AND rate_bps BETWEEN 0 AND 10000 AND amount_minor IS NULL AND currency IS NULL) "
            "OR (calculation_type = 'FIXED' AND rate_bps IS NULL "
            "AND amount_minor IS NOT NULL AND amount_minor >= 0 AND currency IS NOT NULL)",
            name="ck_fee_rule_calculation_value",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    import_batch_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("fee_import_batches.id"), nullable=False
    )
    marketplace: Mapped[str] = mapped_column(String(32), nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), nullable=False)
    category_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category_name: Mapped[str] = mapped_column(String(255), nullable=False)
    charge_type: Mapped[FeeChargeType] = mapped_column(
        Enum(FeeChargeType, native_enum=False), nullable=False
    )
    calculation_type: Mapped[FeeCalculationType] = mapped_column(
        Enum(FeeCalculationType, native_enum=False), nullable=False
    )
    rate_bps: Mapped[int | None] = mapped_column(Integer)
    amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    minimum_price_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    maximum_price_minor: Mapped[int | None] = mapped_column(BigInteger)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    import_batch: Mapped[FeeImportBatch] = relationship(back_populates="rules")


class ImmutableObservationError(RuntimeError):
    pass


@event.listens_for(ListingObservation, "before_update")
@event.listens_for(ListingObservation, "before_delete")
def prevent_observation_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "listing observations are append-only; write a correction observation instead"
    )


@event.listens_for(CategoryRankSnapshot, "before_update")
@event.listens_for(CategoryRankSnapshot, "before_delete")
@event.listens_for(CategoryRankObservation, "before_update")
@event.listens_for(CategoryRankObservation, "before_delete")
def prevent_category_rank_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "category rank observations are append-only; collect a new snapshot instead"
    )


@event.listens_for(ListingFeatureSnapshot, "before_update")
@event.listens_for(ListingFeatureSnapshot, "before_delete")
@event.listens_for(ListingWindowFeature, "before_update")
@event.listens_for(ListingWindowFeature, "before_delete")
@event.listens_for(CategoryRankWindowFeature, "before_update")
@event.listens_for(CategoryRankWindowFeature, "before_delete")
@event.listens_for(OpportunityScore, "before_update")
@event.listens_for(OpportunityScore, "before_delete")
def prevent_feature_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "derived features are append-only; compute a new algorithm version instead"
    )


@event.listens_for(RawArtifact, "before_update")
@event.listens_for(RawArtifact, "before_delete")
def prevent_raw_artifact_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "raw artifact metadata is append-only; write a new artifact record instead"
    )


@event.listens_for(ListingDraft, "before_update")
@event.listens_for(ListingDraft, "before_delete")
def prevent_listing_draft_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "generated listing drafts are immutable; create an explicit edited revision instead"
    )


@event.listens_for(CrawlHealthReport, "before_update")
@event.listens_for(CrawlHealthReport, "before_delete")
def prevent_health_report_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "crawl health reports are append-only; write a new report instead"
    )


@event.listens_for(DataQualityReport, "before_update")
@event.listens_for(DataQualityReport, "before_delete")
def prevent_data_quality_report_mutation(*_: object) -> None:
    raise ImmutableObservationError(
        "data quality reports are append-only; generate a new report instead"
    )


@event.listens_for(FeeImportBatch, "before_update")
@event.listens_for(FeeImportBatch, "before_delete")
@event.listens_for(FeeRule, "before_update")
@event.listens_for(FeeRule, "before_delete")
def prevent_fee_schedule_mutation(*_: object) -> None:
    raise ImmutableObservationError("fee schedules are immutable; import a new effective version")
