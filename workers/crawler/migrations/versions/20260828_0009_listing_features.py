"""Add immutable versioned listing and category-position features.

Revision ID: 20260828_0009
Revises: 20260828_0008
Create Date: 2026-08-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0009"
down_revision: str | None = "20260828_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "listing_feature_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("source_listing_id", sa.String(length=255), nullable=False),
        sa.Column("feature_date", sa.Date(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("maturity", sa.String(length=20), nullable=False),
        sa.Column("earliest_observation_date", sa.Date(), nullable=False),
        sa.Column("latest_observation_date", sa.Date(), nullable=False),
        sa.Column("calendar_history_days", sa.Integer(), nullable=False),
        sa.Column("observed_day_count", sa.Integer(), nullable=False),
        sa.Column("current_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("current_review_count", sa.Integer(), nullable=True),
        sa.Column("current_stock_status", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("calendar_history_days > 0", name="ck_feature_history_days_positive"),
        sa.CheckConstraint("observed_day_count > 0", name="ck_feature_observed_days_positive"),
        sa.ForeignKeyConstraint(["listing_id"], ["marketplace_listings.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "listing_id",
            "feature_date",
            "algorithm_version",
            name="uq_listing_feature_version_window",
        ),
    )
    op.create_index(
        "ix_listing_feature_source_date_maturity",
        "listing_feature_snapshots",
        ["source", "feature_date", "maturity"],
    )
    op.create_index(
        "ix_listing_feature_listing_date",
        "listing_feature_snapshots",
        ["listing_id", "feature_date"],
    )

    op.create_table(
        "listing_window_features",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("lookback_days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("window_start_date", sa.Date(), nullable=False),
        sa.Column("window_end_date", sa.Date(), nullable=False),
        sa.Column("baseline_observation_date", sa.Date(), nullable=True),
        sa.Column("latest_observation_date", sa.Date(), nullable=True),
        sa.Column("listing_observation_count", sa.Integer(), nullable=False),
        sa.Column("observed_day_count", sa.Integer(), nullable=False),
        sa.Column("coverage_bps", sa.Integer(), nullable=False),
        sa.Column("price_first_minor", sa.BigInteger(), nullable=True),
        sa.Column("price_last_minor", sa.BigInteger(), nullable=True),
        sa.Column("price_min_minor", sa.BigInteger(), nullable=True),
        sa.Column("price_max_minor", sa.BigInteger(), nullable=True),
        sa.Column("price_change_minor", sa.BigInteger(), nullable=True),
        sa.Column("price_change_bps", sa.Integer(), nullable=True),
        sa.Column("review_first_count", sa.Integer(), nullable=True),
        sa.Column("review_last_count", sa.Integer(), nullable=True),
        sa.Column("review_delta", sa.Integer(), nullable=True),
        sa.Column("review_growth_delta", sa.Integer(), nullable=True),
        sa.Column("review_velocity_per_day", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("review_decrease_detected", sa.Boolean(), nullable=False),
        sa.Column("availability_known_count", sa.Integer(), nullable=False),
        sa.Column("available_count", sa.Integer(), nullable=False),
        sa.Column("unavailable_count", sa.Integer(), nullable=False),
        sa.Column("availability_transitions", sa.Integer(), nullable=False),
        sa.Column("stockout_count", sa.Integer(), nullable=False),
        sa.Column("restock_count", sa.Integer(), nullable=False),
        sa.Column("source_observation_ids", sa.JSON(), nullable=False),
        sa.CheckConstraint("lookback_days IN (1, 7, 14, 30)", name="ck_feature_supported_lookback"),
        sa.CheckConstraint("coverage_bps BETWEEN 0 AND 10000", name="ck_feature_coverage_bps"),
        sa.CheckConstraint("observed_day_count >= 0", name="ck_feature_window_days_nonnegative"),
        sa.CheckConstraint(
            "review_growth_delta IS NULL OR review_growth_delta >= 0",
            name="ck_feature_review_growth_nonnegative",
        ),
        sa.ForeignKeyConstraint(["snapshot_id"], ["listing_feature_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("snapshot_id", "lookback_days", name="uq_listing_feature_lookback"),
    )
    op.create_index(
        "ix_listing_window_status_lookback",
        "listing_window_features",
        ["status", "lookback_days"],
    )

    op.create_table(
        "category_rank_window_features",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("lookback_days", sa.Integer(), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("category_name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("window_start_date", sa.Date(), nullable=False),
        sa.Column("window_end_date", sa.Date(), nullable=False),
        sa.Column("baseline_observation_date", sa.Date(), nullable=True),
        sa.Column("latest_observation_date", sa.Date(), nullable=True),
        sa.Column("rank_observation_count", sa.Integer(), nullable=False),
        sa.Column("observed_day_count", sa.Integer(), nullable=False),
        sa.Column("coverage_bps", sa.Integer(), nullable=False),
        sa.Column("position_first", sa.Integer(), nullable=True),
        sa.Column("position_last", sa.Integer(), nullable=True),
        sa.Column("position_best", sa.Integer(), nullable=True),
        sa.Column("position_worst", sa.Integer(), nullable=True),
        sa.Column("position_change", sa.Integer(), nullable=True),
        sa.Column("source_rank_observation_ids", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "lookback_days IN (1, 7, 14, 30)", name="ck_rank_feature_supported_lookback"
        ),
        sa.CheckConstraint("coverage_bps BETWEEN 0 AND 10000", name="ck_rank_feature_coverage_bps"),
        sa.ForeignKeyConstraint(["snapshot_id"], ["listing_feature_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id",
            "lookback_days",
            "category_key",
            name="uq_category_rank_feature_surface",
        ),
    )
    op.create_index(
        "ix_category_rank_window_surface_status",
        "category_rank_window_features",
        ["category_key", "lookback_days", "status"],
    )

    op.execute(
        """
        CREATE FUNCTION reject_listing_feature_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'derived features are append-only; compute a new algorithm version instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table_name in (
        "listing_feature_snapshots",
        "listing_window_features",
        "category_rank_window_features",
    ):
        op.execute(
            f"""
            CREATE TRIGGER {table_name}_immutable
            BEFORE UPDATE OR DELETE ON {table_name}
            FOR EACH ROW EXECUTE FUNCTION reject_listing_feature_mutation();
            """
        )


def downgrade() -> None:
    for table_name in (
        "category_rank_window_features",
        "listing_window_features",
        "listing_feature_snapshots",
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {table_name}_immutable ON {table_name}")
    op.execute("DROP FUNCTION IF EXISTS reject_listing_feature_mutation")
    op.drop_index(
        "ix_category_rank_window_surface_status",
        table_name="category_rank_window_features",
    )
    op.drop_table("category_rank_window_features")
    op.drop_index("ix_listing_window_status_lookback", table_name="listing_window_features")
    op.drop_table("listing_window_features")
    op.drop_index("ix_listing_feature_listing_date", table_name="listing_feature_snapshots")
    op.drop_index(
        "ix_listing_feature_source_date_maturity",
        table_name="listing_feature_snapshots",
    )
    op.drop_table("listing_feature_snapshots")
