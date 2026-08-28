"""Add a bounded category-derived monitoring lane.

Revision ID: 20260828_0010
Revises: 20260828_0009
Create Date: 2026-08-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260828_0010"
down_revision: str | None = "20260828_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "crawler_controls",
        sa.Column("category_percent", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_crawler_category_percent",
        "crawler_controls",
        "category_percent BETWEEN 0 AND 100",
    )
    op.create_check_constraint(
        "ck_crawler_lane_percent_total",
        "crawler_controls",
        "exploration_percent + category_percent <= 100",
    )
    op.alter_column("crawler_controls", "category_percent", server_default=None)

    op.add_column(
        "monitoring_targets",
        sa.Column("category_source_listing_id", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_keys", sa.JSON(), server_default=sa.text("'[]'::json"), nullable=False),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_first_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_last_seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_seen_days", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_best_position", sa.Integer(), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_latest_position", sa.Integer(), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_position_change", sa.Integer(), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("category_priority_score", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_monitoring_category_seen_days_nonnegative",
        "monitoring_targets",
        "category_seen_days >= 0",
    )
    op.create_check_constraint(
        "ck_monitoring_category_best_position",
        "monitoring_targets",
        "category_best_position IS NULL OR category_best_position BETWEEN 1 AND 100",
    )
    op.create_check_constraint(
        "ck_monitoring_category_latest_position",
        "monitoring_targets",
        "category_latest_position IS NULL OR category_latest_position BETWEEN 1 AND 100",
    )
    op.create_index(
        "ix_monitoring_target_category_priority",
        "monitoring_targets",
        ["source", "status", "lane", "category_priority_score"],
    )
    op.alter_column("monitoring_targets", "category_keys", server_default=None)
    op.alter_column("monitoring_targets", "category_seen_days", server_default=None)


def downgrade() -> None:
    op.drop_index(
        "ix_monitoring_target_category_priority",
        table_name="monitoring_targets",
    )
    op.drop_constraint(
        "ck_monitoring_category_latest_position", "monitoring_targets", type_="check"
    )
    op.drop_constraint("ck_monitoring_category_best_position", "monitoring_targets", type_="check")
    op.drop_constraint(
        "ck_monitoring_category_seen_days_nonnegative", "monitoring_targets", type_="check"
    )
    for column_name in (
        "category_priority_score",
        "category_position_change",
        "category_latest_position",
        "category_best_position",
        "category_seen_days",
        "category_last_seen_at",
        "category_first_seen_at",
        "category_keys",
        "category_source_listing_id",
    ):
        op.drop_column("monitoring_targets", column_name)
    op.drop_constraint("ck_crawler_lane_percent_total", "crawler_controls", type_="check")
    op.drop_constraint("ck_crawler_category_percent", "crawler_controls", type_="check")
    op.drop_column("crawler_controls", "category_percent")
