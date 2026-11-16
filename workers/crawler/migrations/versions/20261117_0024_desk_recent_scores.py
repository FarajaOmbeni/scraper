"""Show each listing's most recent publishable score from the last three score dates.

Revision ID: 20261117_0024
Revises: 20261112_0023
Create Date: 2026-11-17

The research desk previously returned only listings scored on the single latest score date. Scores
exist only for listings observed that day, so one missed or partial crawl shrank the desk (after
the 2026-11-14 outage it fell from 174 to 62 listings). The desk now returns each listing's newest
publishable score from the latest score date and the two dates before it. Every row keeps its own
score_date, which the dashboard displays.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20261117_0024"
down_revision: str | None = "20261112_0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RECENT_SCORE_DAYS = 3

LATEST_ONLY = "AND candidate.score_date = latest_score_date.value"
RECENT_WINDOW = f"AND candidate.score_date >= latest_score_date.value - {RECENT_SCORE_DAYS - 1}"
CREATED_ORDER = "ORDER BY candidate.listing_id, candidate.created_at DESC,"
DATE_ORDER = "ORDER BY candidate.listing_id, candidate.score_date DESC, candidate.created_at DESC,"


def _patch(replacements: Sequence[tuple[str, str]]) -> None:
    # Same approach as 20260911_0020: CREATE OR REPLACE from the live definition keeps the
    # signature, ownership and grants, and fails loudly if the expected text is missing.
    checks = "\n".join(
        f"""
            IF position({old!r} IN function_definition) = 0 THEN
                RAISE EXCEPTION 'list_tenant_opportunities: expected text not found: %', {old!r};
            END IF;
            function_definition := replace(function_definition, {old!r}, {new!r});"""
        for old, new in replacements
    )
    op.execute(
        f"""
        DO $migration$
        DECLARE
            function_definition text;
        BEGIN
            function_definition := pg_get_functiondef(
                'public.list_tenant_opportunities(uuid,integer)'::regprocedure
            );
            {checks}
            EXECUTE function_definition;
        END
        $migration$;

        NOTIFY pgrst, 'reload schema';
        """
    )


def upgrade() -> None:
    _patch([(LATEST_ONLY, RECENT_WINDOW), (CREATED_ORDER, DATE_ORDER)])


def downgrade() -> None:
    _patch([(RECENT_WINDOW, LATEST_ONLY), (DATE_ORDER, CREATED_ORDER)])
