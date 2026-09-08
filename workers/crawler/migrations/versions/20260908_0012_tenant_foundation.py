"""Add Supabase Auth tenant records and row-level isolation.

Revision ID: 20260908_0012
Revises: 20260907_0011
Create Date: 2026-09-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260908_0012"
down_revision: str | None = "20260907_0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "app_tenants",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("slug = lower(slug)", name="ck_app_tenant_slug_lowercase"),
        sa.CheckConstraint("length(trim(name)) > 0", name="ck_app_tenant_name_nonempty"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "tenant_members",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=6), nullable=False),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('OWNER', 'MEMBER')", name="ck_tenant_member_role"),
        sa.ForeignKeyConstraint(["tenant_id"], ["app_tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_member_identity"),
    )
    op.create_index("ix_tenant_member_user", "tenant_members", ["user_id", "tenant_id"])
    op.create_table(
        "tenant_category_preferences",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("category_name", sa.String(length=255), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(category_key)) > 0", name="ck_tenant_category_key_nonempty"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["app_tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "category_key", name="uq_tenant_category_preference"),
    )
    op.create_index(
        "ix_tenant_category_preference_tenant",
        "tenant_category_preferences",
        ["tenant_id", "created_at"],
    )
    op.create_table(
        "saved_opportunities",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_score_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("landed_cost_minor", sa.BigInteger(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
            "landed_cost_minor IS NULL OR landed_cost_minor >= 0",
            name="ck_saved_opportunity_landed_cost_nonnegative",
        ),
        sa.CheckConstraint(
            "status IN ('SAVED', 'EVALUATING', 'SOURCING', 'PURCHASED', 'DISMISSED')",
            name="ck_saved_opportunity_status",
        ),
        sa.ForeignKeyConstraint(["opportunity_score_id"], ["opportunity_scores.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["app_tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "opportunity_score_id", name="uq_tenant_saved_opportunity"
        ),
    )
    op.create_index(
        "ix_saved_opportunity_tenant_status",
        "saved_opportunities",
        ["tenant_id", "status", "updated_at"],
    )

    # Supabase provides auth.users. The conditional constraint keeps local vanilla PostgreSQL
    # usable while adding referential cleanup on the hosted database.
    op.execute(
        """
        DO $$
        BEGIN
            IF to_regclass('auth.users') IS NOT NULL THEN
                ALTER TABLE public.tenant_members
                    ADD CONSTRAINT fk_tenant_member_auth_user
                    FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;
            END IF;
        END;
        $$;
        """
    )

    op.execute(
        """
        CREATE FUNCTION public.app_request_user_id()
        RETURNS uuid
        LANGUAGE sql
        STABLE
        SET search_path = ''
        AS $$
            WITH request_claim AS (
                SELECT COALESCE(
                    NULLIF(current_setting('request.jwt.claim.sub', true), ''),
                    NULLIF(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub'
                ) AS subject
            )
            SELECT CASE
                WHEN subject ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
                THEN subject::uuid
                ELSE NULL
            END
            FROM request_claim;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.app_is_tenant_member(candidate_tenant_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.tenant_members
                WHERE tenant_id = candidate_tenant_id
                  AND user_id = public.app_request_user_id()
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.app_is_tenant_owner(candidate_tenant_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.tenant_members
                WHERE tenant_id = candidate_tenant_id
                  AND user_id = public.app_request_user_id()
                  AND role = 'OWNER'
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.app_is_publishable_opportunity(candidate_score_id uuid)
        RETURNS boolean
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
            SELECT EXISTS (
                SELECT 1
                FROM public.opportunity_scores
                WHERE id = candidate_score_id
                  AND publishable
            );
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.create_personal_tenant(tenant_name text, tenant_slug text)
        RETURNS uuid
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            authenticated_user_id uuid := public.app_request_user_id();
            normalized_name text := trim(tenant_name);
            normalized_slug text := lower(trim(tenant_slug));
            created_tenant_id uuid;
        BEGIN
            IF authenticated_user_id IS NULL THEN
                RAISE EXCEPTION 'authentication required' USING ERRCODE = '42501';
            END IF;
            IF length(normalized_name) NOT BETWEEN 1 AND 120 THEN
                RAISE EXCEPTION 'tenant name must contain 1 to 120 characters'
                    USING ERRCODE = '22023';
            END IF;
            IF normalized_slug !~ '^[a-z0-9]+(-[a-z0-9]+)*$'
               OR length(normalized_slug) > 80 THEN
                RAISE EXCEPTION 'tenant slug must use lowercase letters, numbers and hyphens'
                    USING ERRCODE = '22023';
            END IF;

            INSERT INTO public.app_tenants (name, slug)
            VALUES (normalized_name, normalized_slug)
            RETURNING id INTO created_tenant_id;

            INSERT INTO public.tenant_members (tenant_id, user_id, role)
            VALUES (created_tenant_id, authenticated_user_id, 'OWNER');

            RETURN created_tenant_id;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.reject_tenant_record_reassignment()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
               OR OLD.created_by IS DISTINCT FROM NEW.created_by THEN
                RAISE EXCEPTION 'tenant ownership fields cannot be reassigned';
            END IF;
            IF TG_TABLE_NAME = 'saved_opportunities'
               AND to_jsonb(OLD) ->> 'opportunity_score_id'
                   IS DISTINCT FROM to_jsonb(NEW) ->> 'opportunity_score_id' THEN
                RAISE EXCEPTION 'saved recommendation identity cannot be reassigned';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    for table_name in ("tenant_category_preferences", "saved_opportunities"):
        op.execute(
            f"""
            CREATE TRIGGER {table_name}_reject_reassignment
            BEFORE UPDATE ON public.{table_name}
            FOR EACH ROW EXECUTE FUNCTION public.reject_tenant_record_reassignment();
            """
        )
    op.execute(
        """
        CREATE FUNCTION public.touch_saved_opportunity_updated_at()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            NEW.updated_at := CURRENT_TIMESTAMP;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER saved_opportunities_touch_updated_at
        BEFORE UPDATE ON public.saved_opportunities
        FOR EACH ROW EXECUTE FUNCTION public.touch_saved_opportunity_updated_at();
        """
    )

    for table_name in (
        "app_tenants",
        "tenant_members",
        "tenant_category_preferences",
        "saved_opportunities",
    ):
        op.execute(f"ALTER TABLE public.{table_name} ENABLE ROW LEVEL SECURITY")

    op.execute(
        """
        CREATE POLICY app_tenants_select_member ON public.app_tenants
        FOR SELECT USING (public.app_is_tenant_member(id));
        CREATE POLICY app_tenants_update_owner ON public.app_tenants
        FOR UPDATE
        USING (public.app_is_tenant_owner(id))
        WITH CHECK (public.app_is_tenant_owner(id));

        CREATE POLICY tenant_members_select_member ON public.tenant_members
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));

        CREATE POLICY tenant_categories_select_member ON public.tenant_category_preferences
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));
        CREATE POLICY tenant_categories_insert_member ON public.tenant_category_preferences
        FOR INSERT WITH CHECK (
            public.app_is_tenant_member(tenant_id)
            AND created_by = public.app_request_user_id()
        );
        CREATE POLICY tenant_categories_update_member ON public.tenant_category_preferences
        FOR UPDATE
        USING (public.app_is_tenant_member(tenant_id))
        WITH CHECK (public.app_is_tenant_member(tenant_id));
        CREATE POLICY tenant_categories_delete_member ON public.tenant_category_preferences
        FOR DELETE USING (public.app_is_tenant_member(tenant_id));

        CREATE POLICY saved_opportunities_select_member ON public.saved_opportunities
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));
        CREATE POLICY saved_opportunities_insert_member ON public.saved_opportunities
        FOR INSERT WITH CHECK (
            public.app_is_tenant_member(tenant_id)
            AND created_by = public.app_request_user_id()
            AND public.app_is_publishable_opportunity(opportunity_score_id)
        );
        CREATE POLICY saved_opportunities_update_member ON public.saved_opportunities
        FOR UPDATE
        USING (public.app_is_tenant_member(tenant_id))
        WITH CHECK (public.app_is_tenant_member(tenant_id));
        CREATE POLICY saved_opportunities_delete_member ON public.saved_opportunities
        FOR DELETE USING (public.app_is_tenant_member(tenant_id));
        """
    )

    op.execute(
        """
        REVOKE ALL ON FUNCTION public.create_personal_tenant(text, text) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.app_is_tenant_member(uuid) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.app_is_tenant_owner(uuid) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.app_is_publishable_opportunity(uuid) FROM PUBLIC;
        """
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.app_tenants, public.tenant_members,
                    public.tenant_category_preferences, public.saved_opportunities FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT SELECT, UPDATE ON public.app_tenants TO authenticated;
                GRANT SELECT ON public.tenant_members TO authenticated;
                GRANT SELECT, INSERT, UPDATE, DELETE
                    ON public.tenant_category_preferences, public.saved_opportunities
                    TO authenticated;
                GRANT EXECUTE ON FUNCTION public.create_personal_tenant(text, text)
                    TO authenticated;
                GRANT EXECUTE ON FUNCTION public.app_is_tenant_member(uuid) TO authenticated;
                GRANT EXECUTE ON FUNCTION public.app_is_tenant_owner(uuid) TO authenticated;
                GRANT EXECUTE ON FUNCTION public.app_is_publishable_opportunity(uuid)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    for table_name in (
        "saved_opportunities",
        "tenant_category_preferences",
        "tenant_members",
        "app_tenants",
    ):
        op.execute(f"ALTER TABLE public.{table_name} DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_saved_opportunity_tenant_status", table_name="saved_opportunities")
    op.drop_table("saved_opportunities")
    op.drop_index(
        "ix_tenant_category_preference_tenant",
        table_name="tenant_category_preferences",
    )
    op.drop_table("tenant_category_preferences")
    op.drop_index("ix_tenant_member_user", table_name="tenant_members")
    op.drop_table("tenant_members")
    op.drop_table("app_tenants")
    op.execute("DROP FUNCTION IF EXISTS public.create_personal_tenant(text, text)")
    op.execute("DROP FUNCTION IF EXISTS public.app_is_publishable_opportunity(uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.app_is_tenant_owner(uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.app_is_tenant_member(uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.touch_saved_opportunity_updated_at()")
    op.execute("DROP FUNCTION IF EXISTS public.reject_tenant_record_reassignment()")
    op.execute("DROP FUNCTION IF EXISTS public.app_request_user_id()")
