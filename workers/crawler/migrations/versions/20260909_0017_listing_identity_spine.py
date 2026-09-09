"""Add the immutable recommendation-to-listing identity spine.

Revision ID: 20260909_0017
Revises: 20260909_0016
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260909_0017"
down_revision: str | None = "20260909_0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_saved_opportunity_identity_chain",
        "saved_opportunities",
        ["tenant_id", "id", "opportunity_score_id"],
    )
    op.create_table(
        "listing_projects",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("saved_opportunity_id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_score_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=10),
            server_default=sa.text("'STARTED'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('STARTED', 'IMAGING', 'DRAFTING', 'READY', 'EXPORTED')",
            name="ck_listing_project_status",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "saved_opportunity_id", "opportunity_score_id"],
            [
                "saved_opportunities.tenant_id",
                "saved_opportunities.id",
                "saved_opportunities.opportunity_score_id",
            ],
            name="fk_listing_project_saved_identity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "saved_opportunity_id",
            name="uq_tenant_saved_listing_project",
        ),
    )
    op.create_index(
        "ix_listing_project_tenant_status",
        "listing_projects",
        ["tenant_id", "status", "updated_at"],
    )
    op.execute("ALTER TABLE public.listing_projects ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY listing_projects_select_member ON public.listing_projects
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.protect_listing_project_identity()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
               OR OLD.saved_opportunity_id IS DISTINCT FROM NEW.saved_opportunity_id
               OR OLD.opportunity_score_id IS DISTINCT FROM NEW.opportunity_score_id
               OR OLD.created_by IS DISTINCT FROM NEW.created_by THEN
                RAISE EXCEPTION 'listing project identity cannot be reassigned';
            END IF;
            NEW.updated_at := CURRENT_TIMESTAMP;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER listing_projects_protect_identity
        BEFORE UPDATE ON public.listing_projects
        FOR EACH ROW EXECUTE FUNCTION public.protect_listing_project_identity();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.start_tenant_listing_project(
            selected_tenant_id uuid,
            selected_saved_opportunity_id uuid
        )
        RETURNS TABLE (
            listing_project_id uuid,
            tenant_id uuid,
            saved_opportunity_id uuid,
            opportunity_score_id uuid,
            status text,
            created_at timestamptz,
            updated_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            authenticated_user_id uuid;
            saved_score_id uuid;
            saved_status text;
            project_record public.listing_projects%ROWTYPE;
        BEGIN
            authenticated_user_id := public.app_request_user_id();
            IF authenticated_user_id IS NULL
               OR NOT public.app_is_tenant_member(selected_tenant_id) THEN
                RAISE EXCEPTION 'tenant membership required' USING ERRCODE = '42501';
            END IF;

            SELECT saved_item.opportunity_score_id, saved_item.status
            INTO saved_score_id, saved_status
            FROM public.saved_opportunities AS saved_item
            WHERE saved_item.id = selected_saved_opportunity_id
              AND saved_item.tenant_id = selected_tenant_id;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'saved recommendation is unavailable for this tenant'
                    USING ERRCODE = '42501';
            END IF;
            IF saved_status = 'DISMISSED' THEN
                RAISE EXCEPTION 'restore the recommendation before starting a listing project'
                    USING ERRCODE = '22023';
            END IF;

            INSERT INTO public.listing_projects (
                tenant_id,
                saved_opportunity_id,
                opportunity_score_id,
                created_by,
                status
            )
            VALUES (
                selected_tenant_id,
                selected_saved_opportunity_id,
                saved_score_id,
                authenticated_user_id,
                'STARTED'
            )
            ON CONFLICT ON CONSTRAINT uq_tenant_saved_listing_project DO NOTHING
            RETURNING * INTO project_record;

            IF project_record.id IS NULL THEN
                SELECT project.*
                INTO project_record
                FROM public.listing_projects AS project
                WHERE project.tenant_id = selected_tenant_id
                  AND project.saved_opportunity_id = selected_saved_opportunity_id;
            END IF;

            RETURN QUERY SELECT
                project_record.id,
                project_record.tenant_id,
                project_record.saved_opportunity_id,
                project_record.opportunity_score_id,
                project_record.status::text,
                project_record.created_at,
                project_record.updated_at;
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.start_tenant_listing_project(uuid, uuid) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.listing_projects FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT SELECT ON public.listing_projects TO authenticated;
                GRANT EXECUTE ON FUNCTION public.start_tenant_listing_project(uuid, uuid)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.start_tenant_listing_project(uuid, uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.protect_listing_project_identity()")
    op.drop_index("ix_listing_project_tenant_status", table_name="listing_projects")
    op.drop_table("listing_projects")
    op.drop_constraint(
        "uq_saved_opportunity_identity_chain",
        "saved_opportunities",
        type_="unique",
    )
