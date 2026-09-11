"""Cast stock status to the text type declared by the research RPCs.

Revision ID: 20260911_0020
Revises: 20260909_0019
Create Date: 2026-09-11
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260911_0020"
down_revision: str | None = "20260909_0019"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # CREATE OR REPLACE keeps the existing signatures, ownership and grants. Pulling each
    # definition from PostgreSQL avoids duplicating the sizeable, security-sensitive RPC bodies.
    op.execute(
        """
        DO $migration$
        DECLARE
            function_definition text;
        BEGIN
            function_definition := pg_get_functiondef(
                'public.list_tenant_opportunities(uuid,integer)'::regprocedure
            );
            IF position('latest.stock_status,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'list_tenant_opportunities stock-status expression not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'latest.stock_status,',
                'latest.stock_status::text,'
            );

            function_definition := pg_get_functiondef(
                'public.list_tenant_saved_opportunities(uuid,integer)'::regprocedure
            );
            IF position('latest.stock_status,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'list_tenant_saved_opportunities stock-status expression not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'latest.stock_status,',
                'latest.stock_status::text,'
            );

            function_definition := pg_get_functiondef(
                'public.get_tenant_opportunity_history(uuid,uuid)'::regprocedure
            );
            IF position('daily.stock_status,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'get_tenant_opportunity_history stock-status expression not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'daily.stock_status,',
                'daily.stock_status::text,'
            );
        END
        $migration$;

        NOTIFY pgrst, 'reload schema';
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DO $migration$
        DECLARE
            function_definition text;
        BEGIN
            function_definition := pg_get_functiondef(
                'public.list_tenant_opportunities(uuid,integer)'::regprocedure
            );
            IF position('latest.stock_status::text,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'list_tenant_opportunities text cast not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'latest.stock_status::text,',
                'latest.stock_status,'
            );

            function_definition := pg_get_functiondef(
                'public.list_tenant_saved_opportunities(uuid,integer)'::regprocedure
            );
            IF position('latest.stock_status::text,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'list_tenant_saved_opportunities text cast not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'latest.stock_status::text,',
                'latest.stock_status,'
            );

            function_definition := pg_get_functiondef(
                'public.get_tenant_opportunity_history(uuid,uuid)'::regprocedure
            );
            IF position('daily.stock_status::text,' IN function_definition) = 0 THEN
                RAISE EXCEPTION 'get_tenant_opportunity_history text cast not found';
            END IF;
            EXECUTE replace(
                function_definition,
                'daily.stock_status::text,',
                'daily.stock_status,'
            );
        END
        $migration$;

        NOTIFY pgrst, 'reload schema';
        """
    )
