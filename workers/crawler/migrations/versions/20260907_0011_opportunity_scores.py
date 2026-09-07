"""Add immutable, explainable opportunity scores.

Revision ID: 20260907_0011
Revises: 20260828_0010
Create Date: 2026-09-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260907_0011"
down_revision: str | None = "20260828_0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "opportunity_scores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("feature_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("source_listing_id", sa.String(length=255), nullable=False),
        sa.Column("score_date", sa.Date(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("category_name", sa.String(length=255), nullable=False),
        sa.Column("category_sample_size", sa.Integer(), nullable=False),
        sa.Column("maturity", sa.String(length=24), nullable=False),
        sa.Column("publishable", sa.Boolean(), nullable=False),
        sa.Column("weighted_score_bps", sa.Integer(), nullable=True),
        sa.Column("demand_score_bps", sa.Integer(), nullable=True),
        sa.Column("margin_headroom_score_bps", sa.Integer(), nullable=True),
        sa.Column("competition_score_bps", sa.Integer(), nullable=True),
        sa.Column("freshness_score_bps", sa.Integer(), nullable=False),
        sa.Column("confidence_score_bps", sa.Integer(), nullable=False),
        sa.Column("confidence_grade", sa.String(length=20), nullable=False),
        sa.Column("market_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("maximum_landed_cost_minor", sa.BigInteger(), nullable=True),
        sa.Column("target_margin_bps", sa.Integer(), nullable=False),
        sa.Column("return_allowance_bps", sa.Integer(), nullable=False),
        sa.Column("cancellation_allowance_bps", sa.Integer(), nullable=False),
        sa.Column("component_inputs", sa.JSON(), nullable=False),
        sa.Column("explanations", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("source_observation_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "weighted_score_bps IS NULL OR weighted_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_weighted_score_bps",
        ),
        sa.CheckConstraint(
            "demand_score_bps IS NULL OR demand_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_demand_score_bps",
        ),
        sa.CheckConstraint(
            "margin_headroom_score_bps IS NULL OR margin_headroom_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_margin_score_bps",
        ),
        sa.CheckConstraint(
            "competition_score_bps IS NULL OR competition_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_competition_score_bps",
        ),
        sa.CheckConstraint(
            "freshness_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_freshness_score_bps",
        ),
        sa.CheckConstraint(
            "confidence_score_bps BETWEEN 0 AND 10000",
            name="ck_opportunity_confidence_score_bps",
        ),
        sa.CheckConstraint("category_sample_size > 0", name="ck_opportunity_category_sample"),
        sa.CheckConstraint(
            "maximum_landed_cost_minor IS NULL OR maximum_landed_cost_minor >= 0",
            name="ck_opportunity_maximum_cost_nonnegative",
        ),
        sa.ForeignKeyConstraint(["listing_id"], ["marketplace_listings.id"]),
        sa.ForeignKeyConstraint(["feature_snapshot_id"], ["listing_feature_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "listing_id",
            "score_date",
            "algorithm_version",
            name="uq_opportunity_score_version_window",
        ),
    )
    op.create_index(
        "ix_opportunity_source_date_score",
        "opportunity_scores",
        ["source", "score_date", "publishable", "weighted_score_bps"],
    )
    op.create_index(
        "ix_opportunity_category_date",
        "opportunity_scores",
        ["category_key", "score_date"],
    )
    op.execute(
        """
        CREATE TRIGGER opportunity_scores_immutable
        BEFORE UPDATE OR DELETE ON opportunity_scores
        FOR EACH ROW EXECUTE FUNCTION reject_listing_feature_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS opportunity_scores_immutable ON opportunity_scores")
    op.drop_index("ix_opportunity_category_date", table_name="opportunity_scores")
    op.drop_index("ix_opportunity_source_date_score", table_name="opportunity_scores")
    op.drop_table("opportunity_scores")
