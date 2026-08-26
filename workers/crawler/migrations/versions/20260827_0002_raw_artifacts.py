"""Add compressed raw artifact metadata and parser-failure quarantine.

Revision ID: 20260827_0002
Revises: 20260826_0001
Create Date: 2026-08-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260827_0002"
down_revision: str | None = "20260826_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "raw_artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("crawl_run_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("response_url", sa.Text(), nullable=False),
        sa.Column("url_sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_backend", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(length=255), nullable=False),
        sa.Column("content_encoding", sa.String(length=32), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("response_headers", sa.JSON(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("uncompressed_size", sa.BigInteger(), nullable=False),
        sa.Column("compressed_size", sa.BigInteger(), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("retention_class", sa.String(length=8), nullable=False),
        sa.Column("retention_reason", sa.String(length=19), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "crawl_run_id",
            "url_sha256",
            "content_sha256",
            name="uq_raw_artifact_run_url_content",
        ),
    )
    op.create_index("ix_raw_artifact_content_hash", "raw_artifacts", ["content_sha256"])
    op.create_index(
        "ix_raw_artifact_reason_created",
        "raw_artifacts",
        ["retention_reason", "created_at"],
    )

    op.add_column("listing_observations", sa.Column("raw_artifact_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_listing_observation_raw_artifact",
        "listing_observations",
        "raw_artifacts",
        ["raw_artifact_id"],
        ["id"],
    )

    op.create_table(
        "parser_failures",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("raw_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("error_type", sa.String(length=255), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["raw_artifact_id"], ["raw_artifacts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("raw_artifact_id"),
    )
    op.create_index("ix_parser_failure_status_time", "parser_failures", ["status", "occurred_at"])

    op.execute(
        """
        CREATE FUNCTION reject_raw_artifact_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'raw artifact metadata is append-only; insert a new artifact instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER raw_artifacts_immutable
        BEFORE UPDATE OR DELETE ON raw_artifacts
        FOR EACH ROW EXECUTE FUNCTION reject_raw_artifact_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS raw_artifacts_immutable ON raw_artifacts")
    op.execute("DROP FUNCTION IF EXISTS reject_raw_artifact_mutation")
    op.drop_index("ix_parser_failure_status_time", table_name="parser_failures")
    op.drop_table("parser_failures")
    op.drop_constraint(
        "fk_listing_observation_raw_artifact",
        "listing_observations",
        type_="foreignkey",
    )
    op.drop_column("listing_observations", "raw_artifact_id")
    op.drop_index("ix_raw_artifact_reason_created", table_name="raw_artifacts")
    op.drop_index("ix_raw_artifact_content_hash", table_name="raw_artifacts")
    op.drop_table("raw_artifacts")
