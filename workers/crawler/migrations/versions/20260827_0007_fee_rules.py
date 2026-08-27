"""Add immutable, effective-dated marketplace fee rules.

Revision ID: 20260827_0007
Revises: 20260827_0006
Create Date: 2026-08-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260827_0007"
down_revision: str | None = "20260827_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fee_import_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("marketplace", sa.String(length=32), nullable=False),
        sa.Column("country_code", sa.String(length=2), nullable=False),
        sa.Column("source_reference", sa.Text(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("imported_by", sa.String(length=255), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("row_count > 0", name="ck_fee_import_nonempty"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "marketplace",
            "country_code",
            "source_sha256",
            name="uq_fee_import_source_document",
        ),
    )
    op.create_index(
        "ix_fee_import_market_time",
        "fee_import_batches",
        ["marketplace", "country_code", "imported_at"],
    )

    op.create_table(
        "fee_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("import_batch_id", sa.Uuid(), nullable=False),
        sa.Column("marketplace", sa.String(length=32), nullable=False),
        sa.Column("country_code", sa.String(length=2), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("category_name", sa.String(length=255), nullable=False),
        sa.Column("charge_type", sa.String(length=21), nullable=False),
        sa.Column("calculation_type", sa.String(length=10), nullable=False),
        sa.Column("rate_bps", sa.Integer(), nullable=True),
        sa.Column("amount_minor", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("minimum_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("maximum_price_minor", sa.BigInteger(), nullable=True),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("minimum_price_minor >= 0", name="ck_fee_rule_minimum_price"),
        sa.CheckConstraint(
            "maximum_price_minor IS NULL OR maximum_price_minor > minimum_price_minor",
            name="ck_fee_rule_price_range",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from",
            name="ck_fee_rule_effective_range",
        ),
        sa.CheckConstraint(
            "(calculation_type = 'PERCENTAGE' AND rate_bps IS NOT NULL "
            "AND rate_bps BETWEEN 0 AND 10000 AND amount_minor IS NULL AND currency IS NULL) "
            "OR (calculation_type = 'FIXED' AND rate_bps IS NULL "
            "AND amount_minor IS NOT NULL AND amount_minor >= 0 AND currency IS NOT NULL)",
            name="ck_fee_rule_calculation_value",
        ),
        sa.ForeignKeyConstraint(["import_batch_id"], ["fee_import_batches.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "import_batch_id",
            "category_key",
            "charge_type",
            "minimum_price_minor",
            "effective_from",
            name="uq_fee_rule_batch_scope",
        ),
    )
    op.create_index(
        "ix_fee_rule_effective_lookup",
        "fee_rules",
        [
            "marketplace",
            "country_code",
            "category_key",
            "charge_type",
            "effective_from",
            "effective_to",
        ],
    )

    op.execute(
        """
        CREATE FUNCTION reject_fee_schedule_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'fee schedules are immutable; import a new effective version';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER fee_import_batches_immutable
        BEFORE UPDATE OR DELETE ON fee_import_batches
        FOR EACH ROW EXECUTE FUNCTION reject_fee_schedule_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER fee_rules_immutable
        BEFORE UPDATE OR DELETE ON fee_rules
        FOR EACH ROW EXECUTE FUNCTION reject_fee_schedule_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS fee_rules_immutable ON fee_rules")
    op.execute("DROP TRIGGER IF EXISTS fee_import_batches_immutable ON fee_import_batches")
    op.execute("DROP FUNCTION IF EXISTS reject_fee_schedule_mutation")
    op.drop_index("ix_fee_rule_effective_lookup", table_name="fee_rules")
    op.drop_table("fee_rules")
    op.drop_index("ix_fee_import_market_time", table_name="fee_import_batches")
    op.drop_table("fee_import_batches")
