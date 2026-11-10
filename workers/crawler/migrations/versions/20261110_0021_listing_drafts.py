"""Add tenant-scoped deterministic listing drafts.

Revision ID: 20261110_0021
Revises: 20260911_0020
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261110_0021"
down_revision: str | None = "20260911_0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.app_is_valid_listing_draft_v1(candidate jsonb)
        RETURNS boolean
        LANGUAGE plpgsql
        IMMUTABLE
        STRICT
        SET search_path = ''
        AS $$
        DECLARE
            feature jsonb;
            package_item jsonb;
        BEGIN
            IF jsonb_typeof(candidate) != 'object' THEN
                RETURN false;
            END IF;
            IF NOT (candidate ?& ARRAY[
                   'brand', 'categoryKey', 'condition', 'currency', 'description',
                   'keyFeatures', 'listingPriceMinor', 'model', 'packageContents',
                   'schemaVersion', 'sellerSku', 'source', 'templateVersion', 'title'
               ]::text[])
               OR (SELECT count(*) FROM jsonb_object_keys(candidate)) != 14 THEN
                RETURN false;
            END IF;
            IF candidate->>'schemaVersion' IS DISTINCT FROM 'listing-draft-v1'
               OR candidate->>'templateVersion' IS DISTINCT FROM 'deterministic-category-v1'
               OR candidate->>'condition' IS DISTINCT FROM 'new'
               OR jsonb_typeof(candidate->'categoryKey') != 'string'
               OR candidate->>'categoryKey' NOT IN (
                   'phones-tablets', 'electronics', 'health-beauty', 'home-office',
                   'category-fashion-by-jumia'
               )
               OR jsonb_typeof(candidate->'title') != 'string'
               OR length(btrim(candidate->>'title')) < 5
               OR length(candidate->>'title') > 255
               OR jsonb_typeof(candidate->'sellerSku') != 'string'
               OR candidate->>'sellerSku' !~ '^[A-Za-z0-9._-]{3,64}$'
               OR jsonb_typeof(candidate->'description') != 'string'
               OR length(btrim(candidate->>'description')) < 20
               OR length(candidate->>'description') > 2000
               OR jsonb_typeof(candidate->'currency') != 'string'
               OR candidate->>'currency' !~ '^[A-Z]{3}$'
               OR jsonb_typeof(candidate->'listingPriceMinor') != 'number'
               OR candidate->>'listingPriceMinor' !~ '^[0-9]+$'
               OR (candidate->>'listingPriceMinor')::numeric < 1
               OR (candidate->>'listingPriceMinor')::numeric > 9223372036854775807 THEN
                RETURN false;
            END IF;
            IF NOT (
                candidate->'brand' = 'null'::jsonb
                OR (
                    jsonb_typeof(candidate->'brand') = 'string'
                    AND length(btrim(candidate->>'brand')) BETWEEN 1 AND 80
                )
            ) OR NOT (
                candidate->'model' = 'null'::jsonb
                OR (
                    jsonb_typeof(candidate->'model') = 'string'
                    AND length(btrim(candidate->>'model')) BETWEEN 1 AND 80
                )
            ) THEN
                RETURN false;
            END IF;
            IF jsonb_typeof(candidate->'keyFeatures') != 'array'
               OR jsonb_array_length(candidate->'keyFeatures') != 3 THEN
                RETURN false;
            END IF;
            FOR feature IN SELECT value FROM jsonb_array_elements(candidate->'keyFeatures') LOOP
                IF jsonb_typeof(feature) != 'object'
                   OR NOT (feature ?& ARRAY['label', 'value']::text[])
                   OR (SELECT count(*) FROM jsonb_object_keys(feature)) != 2
                   OR jsonb_typeof(feature->'label') != 'string'
                   OR length(btrim(feature->>'label')) NOT BETWEEN 1 AND 80
                   OR jsonb_typeof(feature->'value') != 'string'
                   OR length(btrim(feature->>'value')) NOT BETWEEN 2 AND 240 THEN
                    RETURN false;
                END IF;
            END LOOP;
            IF jsonb_typeof(candidate->'packageContents') != 'array'
               OR jsonb_array_length(candidate->'packageContents') NOT BETWEEN 1 AND 10 THEN
                RETURN false;
            END IF;
            FOR package_item IN
                SELECT value FROM jsonb_array_elements(candidate->'packageContents')
            LOOP
                IF jsonb_typeof(package_item) != 'string'
                   OR length(btrim(package_item #>> '{}')) NOT BETWEEN 1 AND 120 THEN
                    RETURN false;
                END IF;
            END LOOP;
            IF jsonb_typeof(candidate->'source') != 'object'
               OR NOT (
                   (candidate->'source')
                   ?& ARRAY['opportunityScoreId', 'sourceListingId']::text[]
               )
               OR (SELECT count(*) FROM jsonb_object_keys(candidate->'source')) != 2
               OR jsonb_typeof(candidate->'source'->'opportunityScoreId') != 'string'
               OR candidate->'source'->>'opportunityScoreId'
                  !~* '^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
               OR jsonb_typeof(candidate->'source'->'sourceListingId') != 'string'
               OR length(btrim(candidate->'source'->>'sourceListingId')) NOT BETWEEN 1 AND 255 THEN
                RETURN false;
            END IF;
            RETURN true;
        EXCEPTION
            WHEN invalid_text_representation OR numeric_value_out_of_range THEN
                RETURN false;
        END;
        $$;
        """
    )
    op.create_table(
        "listing_drafts",
        sa.Column(
            "id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("listing_project_id", sa.Uuid(), nullable=False),
        sa.Column("opportunity_score_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("draft_number", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("schema_version", sa.String(length=32), nullable=False),
        sa.Column("template_version", sa.String(length=32), nullable=False),
        sa.Column("category_key", sa.String(length=255), nullable=False),
        sa.Column("generated_content", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("draft_number = 1", name="ck_listing_draft_initial_number"),
        sa.CheckConstraint(
            "schema_version = 'listing-draft-v1'",
            name="ck_listing_draft_schema_version",
        ),
        sa.CheckConstraint(
            "template_version = 'deterministic-category-v1'",
            name="ck_listing_draft_template_version",
        ),
        sa.CheckConstraint(
            "public.app_is_valid_listing_draft_v1(generated_content::jsonb)",
            name="ck_listing_draft_content_schema",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "listing_project_id", "opportunity_score_id"],
            [
                "listing_projects.tenant_id",
                "listing_projects.id",
                "listing_projects.opportunity_score_id",
            ],
            name="fk_listing_draft_project_identity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "listing_project_id",
            "draft_number",
            name="uq_listing_project_draft_number",
        ),
    )
    op.create_index(
        "ix_listing_draft_tenant_created",
        "listing_drafts",
        ["tenant_id", "created_at"],
    )
    op.execute("ALTER TABLE public.listing_drafts ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY listing_drafts_select_member ON public.listing_drafts
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));

        CREATE FUNCTION public.reject_listing_draft_update()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            RAISE EXCEPTION 'generated listing drafts are immutable';
        END;
        $$;

        CREATE TRIGGER listing_drafts_immutable
        BEFORE UPDATE ON public.listing_drafts
        FOR EACH ROW EXECUTE FUNCTION public.reject_listing_draft_update();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.create_tenant_listing_draft(
            selected_listing_project_id uuid,
            selected_content jsonb
        )
        RETURNS TABLE (
            listing_draft_id uuid,
            listing_project_id uuid,
            opportunity_score_id uuid,
            draft_number integer,
            schema_version text,
            template_version text,
            category_key text,
            generated_content jsonb,
            created_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            authenticated_user_id uuid;
            project_record public.listing_projects%ROWTYPE;
            score_record public.opportunity_scores%ROWTYPE;
            draft_record public.listing_drafts%ROWTYPE;
        BEGIN
            authenticated_user_id := public.app_request_user_id();
            IF authenticated_user_id IS NULL THEN
                RAISE EXCEPTION 'authentication required' USING ERRCODE = '42501';
            END IF;
            IF selected_content IS NULL
               OR NOT public.app_is_valid_listing_draft_v1(selected_content) THEN
                RAISE EXCEPTION 'listing draft does not match listing-draft-v1'
                    USING ERRCODE = '22023';
            END IF;

            SELECT project.*
            INTO project_record
            FROM public.listing_projects AS project
            WHERE project.id = selected_listing_project_id
              AND public.app_is_tenant_member(project.tenant_id);

            IF NOT FOUND THEN
                RAISE EXCEPTION 'listing workspace is unavailable for this tenant'
                    USING ERRCODE = '42501';
            END IF;

            SELECT score.*
            INTO score_record
            FROM public.opportunity_scores AS score
            WHERE score.id = project_record.opportunity_score_id;

            IF selected_content->>'categoryKey' != score_record.category_key
               OR selected_content->'source'->>'opportunityScoreId'
                  != project_record.opportunity_score_id::text
               OR selected_content->'source'->>'sourceListingId'
                  != score_record.source_listing_id THEN
                RAISE EXCEPTION 'listing draft identity does not match its recommendation'
                    USING ERRCODE = '22023';
            END IF;
            IF NOT EXISTS (
                SELECT 1
                FROM public.listing_image_assets AS image
                WHERE image.listing_project_id = project_record.id
                  AND image.asset_role = 'PROCESSED'
                  AND image.status = 'UPLOADED'
                  -- IMAGE_QUALITY_V1 stores an upper-case status; REJECT derivatives
                  -- cannot be retained, but the gate still refuses them explicitly.
                  AND image.processing_metadata->'quality'->>'status' IN ('PASS', 'WARNING')
            ) THEN
                RAISE EXCEPTION 'approve a quality-checked listing image before drafting'
                    USING ERRCODE = '22023';
            END IF;

            INSERT INTO public.listing_drafts (
                tenant_id,
                listing_project_id,
                opportunity_score_id,
                created_by,
                draft_number,
                schema_version,
                template_version,
                category_key,
                generated_content
            ) VALUES (
                project_record.tenant_id,
                project_record.id,
                project_record.opportunity_score_id,
                authenticated_user_id,
                1,
                selected_content->>'schemaVersion',
                selected_content->>'templateVersion',
                selected_content->>'categoryKey',
                selected_content
            )
            ON CONFLICT ON CONSTRAINT uq_listing_project_draft_number DO NOTHING
            RETURNING * INTO draft_record;

            IF draft_record.id IS NULL THEN
                SELECT draft.*
                INTO draft_record
                FROM public.listing_drafts AS draft
                WHERE draft.listing_project_id = project_record.id
                  AND draft.draft_number = 1;
                IF draft_record.generated_content::jsonb != selected_content THEN
                    RAISE EXCEPTION 'an initial draft already exists for this listing workspace'
                        USING ERRCODE = '23505';
                END IF;
            END IF;

            UPDATE public.listing_projects AS project
            SET status = CASE
                WHEN project.status IN ('STARTED', 'IMAGING') THEN 'DRAFTING'
                ELSE project.status
            END
            WHERE project.id = project_record.id;

            RETURN QUERY SELECT
                draft_record.id,
                draft_record.listing_project_id,
                draft_record.opportunity_score_id,
                draft_record.draft_number,
                draft_record.schema_version::text,
                draft_record.template_version::text,
                draft_record.category_key::text,
                draft_record.generated_content::jsonb,
                draft_record.created_at;
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.app_is_valid_listing_draft_v1(jsonb) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.create_tenant_listing_draft(uuid, jsonb) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.listing_drafts FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT SELECT ON public.listing_drafts TO authenticated;
                GRANT EXECUTE ON FUNCTION public.create_tenant_listing_draft(uuid, jsonb)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.create_tenant_listing_draft(uuid, jsonb)")
    op.drop_index("ix_listing_draft_tenant_created", table_name="listing_drafts")
    # Dropping the table removes its immutability trigger, which must happen before the
    # trigger function and the validator used by its CHECK constraint can be dropped.
    op.drop_table("listing_drafts")
    op.execute("DROP FUNCTION IF EXISTS public.reject_listing_draft_update()")
    op.execute("DROP FUNCTION IF EXISTS public.app_is_valid_listing_draft_v1(jsonb)")
