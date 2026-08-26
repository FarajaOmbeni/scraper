"""Create crawl runs, listings and append-only observations.

Revision ID: 20260826_0001
Revises:
Create Date: 2026-08-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260826_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crawl_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("run_type", sa.String(length=32), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=9), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crawl_runs_source", "crawl_runs", ["source"])

    op.create_table(
        "marketplace_listings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_listing_id", sa.String(length=255), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lifecycle_state", sa.String(length=12), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source", "source_listing_id", name="uq_listing_source_identity"),
    )
    op.create_index(
        "ix_listing_source_last_seen", "marketplace_listings", ["source", "last_seen_at"]
    )

    op.create_table(
        "listing_observations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("observation_date", sa.Date(), nullable=False),
        sa.Column("observation_key", sa.String(length=64), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("crawl_run_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("brand", sa.String(length=255), nullable=True),
        sa.Column("category_path", sa.JSON(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("previous_price_minor", sa.BigInteger(), nullable=True),
        sa.Column("discount_percent", sa.Numeric(precision=7, scale=3), nullable=True),
        sa.Column("rating", sa.Numeric(precision=3, scale=2), nullable=True),
        sa.Column("review_count", sa.Integer(), nullable=True),
        sa.Column("stock_status", sa.String(length=64), nullable=True),
        sa.Column("exposed_stock_quantity", sa.Integer(), nullable=True),
        sa.Column("response_sha256", sa.String(length=64), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("extraction_confidence", sa.Numeric(precision=4, scale=3), nullable=False),
        sa.Column("source_payload", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"]),
        sa.ForeignKeyConstraint(["listing_id"], ["marketplace_listings.id"]),
        sa.PrimaryKeyConstraint("id", "observation_date"),
        sa.UniqueConstraint(
            "observation_key", "observation_date", name="uq_observation_idempotency_window"
        ),
        postgresql_partition_by="RANGE (observation_date)",
    )
    op.create_index(
        "ix_observation_listing_time", "listing_observations", ["listing_id", "observed_at"]
    )
    op.create_index(
        "ix_observation_source_date", "listing_observations", ["source", "observation_date"]
    )
    op.execute(
        "CREATE TABLE listing_observations_default PARTITION OF listing_observations DEFAULT"
    )

    op.execute(
        """
        CREATE FUNCTION reject_listing_observation_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'listing observations are append-only; insert a correction instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER listing_observations_immutable
        BEFORE UPDATE OR DELETE ON listing_observations
        FOR EACH ROW EXECUTE FUNCTION reject_listing_observation_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS listing_observations_immutable ON listing_observations")
    op.execute("DROP FUNCTION IF EXISTS reject_listing_observation_mutation")
    op.drop_table("listing_observations")
    op.drop_index("ix_listing_source_last_seen", table_name="marketplace_listings")
    op.drop_table("marketplace_listings")
    op.drop_index("ix_crawl_runs_source", table_name="crawl_runs")
    op.drop_table("crawl_runs")
