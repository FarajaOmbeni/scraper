"""Add autonomous monitoring targets and crawler control state.

Revision ID: 20260827_0004
Revises: 20260827_0003
Create Date: 2026-08-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260827_0004"
down_revision: str | None = "20260827_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "crawler_controls",
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("discovery_shard_offset", sa.Integer(), nullable=False),
        sa.Column("target_capacity", sa.Integer(), nullable=False),
        sa.Column("exploration_percent", sa.Integer(), nullable=False),
        sa.Column("auto_rotate_days", sa.Integer(), nullable=False),
        sa.Column("last_rotation_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "auto_rotate_days BETWEEN 0 AND 365",
            name="ck_crawler_auto_rotate_days",
        ),
        sa.CheckConstraint(
            "exploration_percent BETWEEN 0 AND 100",
            name="ck_crawler_exploration_percent",
        ),
        sa.CheckConstraint(
            "discovery_shard_offset >= 0",
            name="ck_crawler_shard_offset_nonnegative",
        ),
        sa.CheckConstraint(
            "target_capacity > 0",
            name="ck_crawler_target_capacity_positive",
        ),
        sa.PrimaryKeyConstraint("source"),
    )
    op.create_table(
        "monitoring_targets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("source_sitemap", sa.Text(), nullable=True),
        sa.Column("lane", sa.String(length=11), nullable=False),
        sa.Column("status", sa.String(length=7), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_planned_date", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["source"], ["crawler_controls.source"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source",
            "canonical_url",
            name="uq_monitoring_target_source_url",
        ),
    )
    op.create_index(
        "ix_monitoring_target_due",
        "monitoring_targets",
        ["source", "status", "last_planned_date"],
    )
    op.create_index(
        "ix_monitoring_target_lane",
        "monitoring_targets",
        ["source", "status", "lane"],
    )


def downgrade() -> None:
    op.drop_index("ix_monitoring_target_lane", table_name="monitoring_targets")
    op.drop_index("ix_monitoring_target_due", table_name="monitoring_targets")
    op.drop_table("monitoring_targets")
    op.drop_table("crawler_controls")
