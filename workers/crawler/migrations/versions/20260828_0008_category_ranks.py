"""Add immutable visible category-position snapshots.

Revision ID: 20260828_0008
Revises: 20260827_0007
Create Date: 2026-08-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0008"
down_revision: str | None = "20260827_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "category_rank_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("observation_key", sa.String(length=64), nullable=False),
        sa.Column("crawl_run_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("category_name", sa.String(length=255), nullable=False),
        sa.Column("category_url", sa.Text(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("rank_type", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("response_sha256", sa.String(length=64), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.CheckConstraint("page_number = 1", name="ck_category_rank_first_page_only"),
        sa.CheckConstraint(
            "item_count BETWEEN 1 AND 100",
            name="ck_category_rank_item_count",
        ),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "observation_key",
            "observation_date",
            name="uq_category_rank_snapshot_window",
        ),
    )
    op.create_index(
        "ix_category_rank_source_category_time",
        "category_rank_snapshots",
        ["source", "category_key", "observed_at"],
    )

    op.create_table(
        "category_rank_observations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_listing_id", sa.String(length=255), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("position_on_page", sa.Integer(), nullable=False),
        sa.Column("tracking_position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "position_on_page BETWEEN 1 AND 100",
            name="ck_category_rank_position",
        ),
        sa.CheckConstraint(
            "tracking_position = position_on_page",
            name="ck_category_rank_tracking_position",
        ),
        sa.ForeignKeyConstraint(["listing_id"], ["marketplace_listings.id"]),
        sa.ForeignKeyConstraint(["snapshot_id"], ["category_rank_snapshots.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "snapshot_id",
            "source_listing_id",
            name="uq_category_rank_snapshot_listing",
        ),
        sa.UniqueConstraint(
            "snapshot_id",
            "position_on_page",
            name="uq_category_rank_snapshot_position",
        ),
    )
    op.create_index(
        "ix_category_rank_listing_time",
        "category_rank_observations",
        ["source", "source_listing_id", "snapshot_id"],
    )

    op.execute(
        """
        CREATE FUNCTION reject_category_rank_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION
                'category rank observations are append-only; collect a new snapshot instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER category_rank_snapshots_immutable
        BEFORE UPDATE OR DELETE ON category_rank_snapshots
        FOR EACH ROW EXECUTE FUNCTION reject_category_rank_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER category_rank_observations_immutable
        BEFORE UPDATE OR DELETE ON category_rank_observations
        FOR EACH ROW EXECUTE FUNCTION reject_category_rank_mutation();
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS category_rank_observations_immutable ON category_rank_observations"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS category_rank_snapshots_immutable ON category_rank_snapshots"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_category_rank_mutation")
    op.drop_index("ix_category_rank_listing_time", table_name="category_rank_observations")
    op.drop_table("category_rank_observations")
    op.drop_index(
        "ix_category_rank_source_category_time",
        table_name="category_rank_snapshots",
    )
    op.drop_table("category_rank_snapshots")
