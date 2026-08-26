"""Add versioned crawl health reports.

Revision ID: 20260827_0003
Revises: 20260827_0002
Create Date: 2026-08-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260827_0003"
down_revision: str | None = "20260827_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crawl_health_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("crawl_run_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_run_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("run_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["baseline_run_id"], ["crawl_runs.id"]),
        sa.ForeignKeyConstraint(["crawl_run_id"], ["crawl_runs.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("crawl_run_id"),
    )
    op.create_index("ix_crawl_health_source_time", "crawl_health_reports", ["source", "created_at"])
    op.create_index("ix_crawl_health_status_time", "crawl_health_reports", ["status", "created_at"])
    op.execute(
        """
        CREATE FUNCTION reject_crawl_health_report_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'crawl health reports are append-only; insert a new report instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER crawl_health_reports_immutable
        BEFORE UPDATE OR DELETE ON crawl_health_reports
        FOR EACH ROW EXECUTE FUNCTION reject_crawl_health_report_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS crawl_health_reports_immutable ON crawl_health_reports")
    op.execute("DROP FUNCTION IF EXISTS reject_crawl_health_report_mutation")
    op.drop_index("ix_crawl_health_status_time", table_name="crawl_health_reports")
    op.drop_index("ix_crawl_health_source_time", table_name="crawl_health_reports")
    op.drop_table("crawl_health_reports")
