"""Collect popularity-ordered category pages 1-3 with listing-card signals.

Revision ID: 20261110_0022
Revises: 20261110_0021
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261110_0022"
down_revision: str | None = "20261110_0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CARD_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[object]], ...] = (
    ("absolute_position", sa.Integer()),
    ("title", sa.Text()),
    ("brand", sa.String(length=255)),
    ("price_minor", sa.BigInteger()),
    ("previous_price_minor", sa.BigInteger()),
    ("discount_percent", sa.SmallInteger()),
    ("rating", sa.Numeric(3, 2)),
    ("review_count", sa.Integer()),
    ("is_official_store", sa.Boolean()),
    ("low_stock", sa.Boolean()),
    ("has_multiple_offers", sa.Boolean()),
    ("tags", sa.Text()),
)


def upgrade() -> None:
    # Pages 2 and 3 of the same reviewed category are now collected in Jumia's default order.
    op.drop_constraint("ck_category_rank_first_page_only", "category_rank_snapshots", type_="check")
    op.create_check_constraint(
        "ck_category_rank_page_range", "category_rank_snapshots", "page_number BETWEEN 1 AND 3"
    )
    op.add_column("category_rank_snapshots", sa.Column("market_key", sa.String(length=64)))

    for name, column_type in CARD_COLUMNS:
        op.add_column("category_rank_observations", sa.Column(name, column_type))
    op.create_check_constraint(
        "ck_category_rank_absolute_position",
        "category_rank_observations",
        "absolute_position IS NULL OR absolute_position BETWEEN 1 AND 300",
    )
    op.create_check_constraint(
        "ck_category_rank_card_price",
        "category_rank_observations",
        "(price_minor IS NULL OR price_minor > 0) "
        "AND (previous_price_minor IS NULL OR previous_price_minor > 0)",
    )
    op.create_check_constraint(
        "ck_category_rank_card_rating",
        "category_rank_observations",
        "(rating IS NULL OR rating BETWEEN 0 AND 5) "
        "AND (review_count IS NULL OR review_count >= 0) "
        "AND (discount_percent IS NULL OR discount_percent BETWEEN 0 AND 99)",
    )


def downgrade() -> None:
    for name in (
        "ck_category_rank_card_rating",
        "ck_category_rank_card_price",
        "ck_category_rank_absolute_position",
    ):
        op.drop_constraint(name, "category_rank_observations", type_="check")
    for name, _ in reversed(CARD_COLUMNS):
        op.drop_column("category_rank_observations", name)
    op.drop_column("category_rank_snapshots", "market_key")
    op.drop_constraint("ck_category_rank_page_range", "category_rank_snapshots", type_="check")
    # Snapshots beyond page 1 cannot exist under the earlier contract; downgrading requires
    # removing them first, which the append-only triggers deliberately prevent.
    op.create_check_constraint(
        "ck_category_rank_first_page_only", "category_rank_snapshots", "page_number = 1"
    )
