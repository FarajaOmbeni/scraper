"""Add tenant-scoped original image uploads for listing projects.

Revision ID: 20260909_0018
Revises: 20260909_0017
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260909_0018"
down_revision: str | None = "20260909_0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_listing_project_image_identity",
        "listing_projects",
        ["tenant_id", "id", "opportunity_score_id"],
    )
    op.create_table(
        "listing_image_assets",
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
        sa.Column(
            "asset_role",
            sa.String(length=16),
            server_default=sa.text("'ORIGINAL'"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default=sa.text("'PENDING_UPLOAD'"),
            nullable=False,
        ),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=32), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("etag", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "asset_role IN ('ORIGINAL')",
            name="ck_listing_image_asset_role",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING_UPLOAD', 'UPLOADED')",
            name="ck_listing_image_status",
        ),
        sa.CheckConstraint(
            "content_type IN ('image/jpeg', 'image/png', 'image/webp')",
            name="ck_listing_image_content_type",
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760",
            name="ck_listing_image_size",
        ),
        sa.CheckConstraint(
            "length(content_sha256) = 64",
            name="ck_listing_image_sha256",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "listing_project_id", "opportunity_score_id"],
            [
                "listing_projects.tenant_id",
                "listing_projects.id",
                "listing_projects.opportunity_score_id",
            ],
            name="fk_listing_image_project_identity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("object_key", name="uq_listing_image_object_key"),
        sa.UniqueConstraint(
            "listing_project_id",
            "content_sha256",
            "asset_role",
            name="uq_listing_image_project_content_role",
        ),
    )
    op.create_index(
        "ix_listing_image_project_status",
        "listing_image_assets",
        ["listing_project_id", "status", "created_at"],
    )
    op.execute("ALTER TABLE public.listing_image_assets ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY listing_image_assets_select_member ON public.listing_image_assets
        FOR SELECT USING (public.app_is_tenant_member(tenant_id));
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.protect_listing_image_identity()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
               OR OLD.listing_project_id IS DISTINCT FROM NEW.listing_project_id
               OR OLD.opportunity_score_id IS DISTINCT FROM NEW.opportunity_score_id
               OR OLD.created_by IS DISTINCT FROM NEW.created_by
               OR OLD.asset_role IS DISTINCT FROM NEW.asset_role
               OR OLD.object_key IS DISTINCT FROM NEW.object_key
               OR OLD.original_filename IS DISTINCT FROM NEW.original_filename
               OR OLD.content_type IS DISTINCT FROM NEW.content_type
               OR OLD.size_bytes IS DISTINCT FROM NEW.size_bytes
               OR OLD.content_sha256 IS DISTINCT FROM NEW.content_sha256 THEN
                RAISE EXCEPTION 'listing image identity cannot be reassigned';
            END IF;
            RETURN NEW;
        END;
        $$;

        CREATE TRIGGER listing_image_assets_protect_identity
        BEFORE UPDATE ON public.listing_image_assets
        FOR EACH ROW EXECUTE FUNCTION public.protect_listing_image_identity();
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.begin_tenant_image_upload(
            selected_listing_project_id uuid,
            selected_original_filename text,
            selected_content_type text,
            selected_size_bytes bigint,
            selected_content_sha256 text
        )
        RETURNS TABLE (
            image_asset_id uuid,
            listing_project_id uuid,
            opportunity_score_id uuid,
            object_key text,
            original_filename text,
            content_type text,
            size_bytes bigint,
            content_sha256 text,
            status text,
            created_at timestamptz,
            uploaded_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            authenticated_user_id uuid;
            project_record public.listing_projects%ROWTYPE;
            image_record public.listing_image_assets%ROWTYPE;
            asset_id uuid;
            file_extension text;
        BEGIN
            authenticated_user_id := public.app_request_user_id();
            IF authenticated_user_id IS NULL THEN
                RAISE EXCEPTION 'authentication required' USING ERRCODE = '42501';
            END IF;
            IF selected_original_filename IS NULL
               OR length(selected_original_filename) < 1
               OR length(selected_original_filename) > 255
               OR position('/' in selected_original_filename) > 0
               OR position(chr(92) in selected_original_filename) > 0 THEN
                RAISE EXCEPTION 'invalid original filename' USING ERRCODE = '22023';
            END IF;
            IF selected_content_type NOT IN ('image/jpeg', 'image/png', 'image/webp') THEN
                RAISE EXCEPTION 'unsupported image type' USING ERRCODE = '22023';
            END IF;
            IF selected_size_bytes IS NULL
               OR selected_size_bytes < 1
               OR selected_size_bytes > 10485760 THEN
                RAISE EXCEPTION 'image must be between 1 byte and 10 MB' USING ERRCODE = '22023';
            END IF;
            IF selected_content_sha256 IS NULL
               OR selected_content_sha256 !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'invalid image digest' USING ERRCODE = '22023';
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

            asset_id := gen_random_uuid();
            file_extension := CASE selected_content_type
                WHEN 'image/jpeg' THEN 'jpg'
                WHEN 'image/png' THEN 'png'
                ELSE 'webp'
            END;

            INSERT INTO public.listing_image_assets (
                id,
                tenant_id,
                listing_project_id,
                opportunity_score_id,
                created_by,
                asset_role,
                status,
                object_key,
                original_filename,
                content_type,
                size_bytes,
                content_sha256
            )
            VALUES (
                asset_id,
                project_record.tenant_id,
                project_record.id,
                project_record.opportunity_score_id,
                authenticated_user_id,
                'ORIGINAL',
                'PENDING_UPLOAD',
                'seller-images/' || project_record.tenant_id::text || '/'
                    || project_record.id::text || '/originals/' || asset_id::text || '.'
                    || file_extension,
                selected_original_filename,
                selected_content_type,
                selected_size_bytes,
                selected_content_sha256
            )
            ON CONFLICT ON CONSTRAINT uq_listing_image_project_content_role DO NOTHING
            RETURNING * INTO image_record;

            IF image_record.id IS NULL THEN
                SELECT image.*
                INTO image_record
                FROM public.listing_image_assets AS image
                WHERE image.listing_project_id = project_record.id
                  AND image.content_sha256 = selected_content_sha256
                  AND image.asset_role = 'ORIGINAL';
            END IF;

            UPDATE public.listing_projects AS project
            SET status = CASE
                WHEN project.status = 'STARTED' THEN 'IMAGING'
                ELSE project.status
            END
            WHERE project.id = project_record.id;

            RETURN QUERY SELECT
                image_record.id,
                image_record.listing_project_id,
                image_record.opportunity_score_id,
                image_record.object_key,
                image_record.original_filename,
                image_record.content_type,
                image_record.size_bytes,
                image_record.content_sha256,
                image_record.status::text,
                image_record.created_at,
                image_record.uploaded_at;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.complete_tenant_image_upload(
            selected_image_asset_id uuid,
            selected_etag text
        )
        RETURNS TABLE (
            image_asset_id uuid,
            listing_project_id uuid,
            opportunity_score_id uuid,
            object_key text,
            original_filename text,
            content_type text,
            size_bytes bigint,
            content_sha256 text,
            status text,
            created_at timestamptz,
            uploaded_at timestamptz
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            image_record public.listing_image_assets%ROWTYPE;
        BEGIN
            IF public.app_request_user_id() IS NULL THEN
                RAISE EXCEPTION 'authentication required' USING ERRCODE = '42501';
            END IF;
            IF selected_etag IS NULL OR length(selected_etag) > 255 THEN
                RAISE EXCEPTION 'invalid object etag' USING ERRCODE = '22023';
            END IF;

            UPDATE public.listing_image_assets AS image
            SET status = 'UPLOADED',
                etag = selected_etag,
                uploaded_at = COALESCE(image.uploaded_at, CURRENT_TIMESTAMP)
            WHERE image.id = selected_image_asset_id
              AND public.app_is_tenant_member(image.tenant_id)
            RETURNING * INTO image_record;

            IF image_record.id IS NULL THEN
                RAISE EXCEPTION 'image upload is unavailable for this tenant'
                    USING ERRCODE = '42501';
            END IF;

            RETURN QUERY SELECT
                image_record.id,
                image_record.listing_project_id,
                image_record.opportunity_score_id,
                image_record.object_key,
                image_record.original_filename,
                image_record.content_type,
                image_record.size_bytes,
                image_record.content_sha256,
                image_record.status::text,
                image_record.created_at,
                image_record.uploaded_at;
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.begin_tenant_image_upload(uuid, text, text, bigint, text)
            FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.complete_tenant_image_upload(uuid, text) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.listing_image_assets FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT SELECT ON public.listing_image_assets TO authenticated;
                GRANT EXECUTE ON FUNCTION public.begin_tenant_image_upload(
                    uuid, text, text, bigint, text
                ) TO authenticated;
                GRANT EXECUTE ON FUNCTION public.complete_tenant_image_upload(uuid, text)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.complete_tenant_image_upload(uuid, text)")
    op.execute(
        "DROP FUNCTION IF EXISTS public.begin_tenant_image_upload(uuid, text, text, bigint, text)"
    )
    op.execute("DROP FUNCTION IF EXISTS public.protect_listing_image_identity()")
    op.drop_index("ix_listing_image_project_status", table_name="listing_image_assets")
    op.drop_table("listing_image_assets")
    op.drop_constraint(
        "uq_listing_project_image_identity",
        "listing_projects",
        type_="unique",
    )
