"""Track target fetch outcomes and retirement reasons.

Revision ID: 20260827_0005
Revises: 20260827_0004
Create Date: 2026-08-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260827_0005"
down_revision: str | None = "20260827_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("raw_artifacts", sa.Column("requested_url", sa.Text(), nullable=True))
    # Migration-only backfill: temporarily remove the database append-only trigger, restore it in
    # the same transactional DDL migration, and leave application writes protected at all times
    # outside this transaction.
    op.execute("DROP TRIGGER raw_artifacts_immutable ON raw_artifacts")
    op.execute("UPDATE raw_artifacts SET requested_url = response_url")
    op.execute(
        """
        CREATE TRIGGER raw_artifacts_immutable
        BEFORE UPDATE OR DELETE ON raw_artifacts
        FOR EACH ROW EXECUTE FUNCTION reject_raw_artifact_mutation()
        """
    )
    op.alter_column("raw_artifacts", "requested_url", nullable=False)

    op.add_column(
        "monitoring_targets",
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "monitoring_targets",
        sa.Column("retirement_reason", sa.String(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_monitoring_target_failures_nonnegative",
        "monitoring_targets",
        "consecutive_failures >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_monitoring_target_failures_nonnegative",
        "monitoring_targets",
        type_="check",
    )
    op.drop_column("monitoring_targets", "retirement_reason")
    op.drop_column("monitoring_targets", "last_failure_at")
    op.drop_column("monitoring_targets", "last_success_at")
    op.drop_column("monitoring_targets", "last_checked_at")
    op.drop_column("monitoring_targets", "consecutive_failures")
    op.drop_column("raw_artifacts", "requested_url")
