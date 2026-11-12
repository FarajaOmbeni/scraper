"""Allow monitoring-lane category positions from pages 2 and 3.

Revision ID: 20261112_0023
Revises: 20261110_0022
Create Date: 2026-11-12

Category collection now records absolute positions up to 300 (pages 1-3 of 40 cards; the
observation table allows 1-300). The monitoring lane still capped best and latest positions at
100, so the first full daily reconciliation failed on a product at position 118.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261112_0023"
down_revision: str | None = "20261110_0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("ck_monitoring_category_best_position", "category_best_position"),
    ("ck_monitoring_category_latest_position", "category_latest_position"),
)


def _replace(limit: int) -> None:
    for name, column in COLUMNS:
        op.drop_constraint(name, "monitoring_targets", type_="check")
        op.create_check_constraint(
            name,
            "monitoring_targets",
            f"{column} IS NULL OR {column} BETWEEN 1 AND {limit}",
        )


def upgrade() -> None:
    _replace(300)


def downgrade() -> None:
    # Fails if any target already holds a position above 100, which is the intended guard.
    _replace(100)
