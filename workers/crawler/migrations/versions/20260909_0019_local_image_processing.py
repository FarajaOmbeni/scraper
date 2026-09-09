"""Add locally processed 1500px white-canvas image derivatives.

Revision ID: 20260909_0019
Revises: 20260909_0018
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260909_0019"
down_revision: str | None = "20260909_0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("listing_image_assets", sa.Column("source_image_asset_id", sa.Uuid()))
    op.add_column("listing_image_assets", sa.Column("width_pixels", sa.Integer()))
    op.add_column("listing_image_assets", sa.Column("height_pixels", sa.Integer()))
    op.add_column(
        "listing_image_assets",
        sa.Column("processing_profile", sa.String(length=32)),
    )
    op.add_column("listing_image_assets", sa.Column("processing_metadata", sa.JSON()))
    op.create_unique_constraint(
        "uq_listing_image_tenant_identity",
        "listing_image_assets",
        ["tenant_id", "id"],
    )
    op.create_foreign_key(
        "fk_listing_image_source_identity",
        "listing_image_assets",
        "listing_image_assets",
        ["tenant_id", "source_image_asset_id"],
        ["tenant_id", "id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "ck_listing_image_asset_role",
        "listing_image_assets",
        type_="check",
    )
    op.create_check_constraint(
        "ck_listing_image_asset_role",
        "listing_image_assets",
        "asset_role IN ('ORIGINAL', 'PROCESSED')",
    )
    op.create_check_constraint(
        "ck_listing_image_processing_shape",
        "listing_image_assets",
        "(asset_role = 'ORIGINAL' AND source_image_asset_id IS NULL "
        "AND width_pixels IS NULL AND height_pixels IS NULL "
        "AND processing_profile IS NULL AND processing_metadata IS NULL) OR "
        "(asset_role = 'PROCESSED' AND source_image_asset_id IS NOT NULL "
        "AND width_pixels = 1500 AND height_pixels = 1500 "
        "AND processing_profile = 'WHITE_CANVAS_V1' "
        "AND processing_metadata IS NOT NULL)",
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.protect_listing_image_identity()
        RETURNS trigger
        LANGUAGE plpgsql
        SET search_path = ''
        AS $$
        BEGIN
            IF OLD.tenant_id IS DISTINCT FROM NEW.tenant_id
               OR OLD.listing_project_id IS DISTINCT FROM NEW.listing_project_id
               OR OLD.opportunity_score_id IS DISTINCT FROM NEW.opportunity_score_id
               OR OLD.created_by IS DISTINCT FROM NEW.created_by
               OR OLD.source_image_asset_id IS DISTINCT FROM NEW.source_image_asset_id
               OR OLD.asset_role IS DISTINCT FROM NEW.asset_role
               OR OLD.object_key IS DISTINCT FROM NEW.object_key
               OR OLD.original_filename IS DISTINCT FROM NEW.original_filename
               OR OLD.content_type IS DISTINCT FROM NEW.content_type
               OR OLD.size_bytes IS DISTINCT FROM NEW.size_bytes
               OR OLD.content_sha256 IS DISTINCT FROM NEW.content_sha256
               OR OLD.width_pixels IS DISTINCT FROM NEW.width_pixels
               OR OLD.height_pixels IS DISTINCT FROM NEW.height_pixels
               OR OLD.processing_profile IS DISTINCT FROM NEW.processing_profile
               OR OLD.processing_metadata IS DISTINCT FROM NEW.processing_metadata THEN
                RAISE EXCEPTION 'listing image identity cannot be reassigned';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.begin_tenant_processed_image_upload(
            selected_source_image_asset_id uuid,
            selected_size_bytes bigint,
            selected_content_sha256 text,
            selected_processing_metadata jsonb
        )
        RETURNS TABLE (
            image_asset_id uuid,
            listing_project_id uuid,
            opportunity_score_id uuid,
            source_image_asset_id uuid,
            asset_role text,
            object_key text,
            original_filename text,
            content_type text,
            size_bytes bigint,
            content_sha256 text,
            width_pixels integer,
            height_pixels integer,
            processing_profile text,
            processing_metadata jsonb,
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
            source_record public.listing_image_assets%ROWTYPE;
            image_record public.listing_image_assets%ROWTYPE;
            asset_id uuid;
        BEGIN
            authenticated_user_id := public.app_request_user_id();
            IF authenticated_user_id IS NULL THEN
                RAISE EXCEPTION 'authentication required' USING ERRCODE = '42501';
            END IF;
            IF selected_size_bytes IS NULL
               OR selected_size_bytes < 1
               OR selected_size_bytes > 10485760 THEN
                RAISE EXCEPTION 'processed image must be between 1 byte and 10 MB'
                    USING ERRCODE = '22023';
            END IF;
            IF selected_content_sha256 IS NULL
               OR selected_content_sha256 !~ '^[0-9a-f]{64}$' THEN
                RAISE EXCEPTION 'invalid processed image digest' USING ERRCODE = '22023';
            END IF;
            IF selected_processing_metadata IS NULL
               OR jsonb_typeof(selected_processing_metadata) != 'object'
               OR selected_processing_metadata->>'profile' != 'WHITE_CANVAS_V1'
               OR octet_length(selected_processing_metadata::text) > 4096 THEN
                RAISE EXCEPTION 'invalid processing metadata' USING ERRCODE = '22023';
            END IF;

            SELECT image.*
            INTO source_record
            FROM public.listing_image_assets AS image
            WHERE image.id = selected_source_image_asset_id
              AND image.asset_role = 'ORIGINAL'
              AND image.status = 'UPLOADED'
              AND public.app_is_tenant_member(image.tenant_id);

            IF NOT FOUND THEN
                RAISE EXCEPTION 'uploaded original is unavailable for this tenant'
                    USING ERRCODE = '42501';
            END IF;

            asset_id := gen_random_uuid();
            INSERT INTO public.listing_image_assets (
                id,
                tenant_id,
                listing_project_id,
                opportunity_score_id,
                created_by,
                source_image_asset_id,
                asset_role,
                status,
                object_key,
                original_filename,
                content_type,
                size_bytes,
                content_sha256,
                width_pixels,
                height_pixels,
                processing_profile,
                processing_metadata
            )
            VALUES (
                asset_id,
                source_record.tenant_id,
                source_record.listing_project_id,
                source_record.opportunity_score_id,
                authenticated_user_id,
                source_record.id,
                'PROCESSED',
                'PENDING_UPLOAD',
                'seller-images/' || source_record.tenant_id::text || '/'
                    || source_record.listing_project_id::text || '/processed/'
                    || asset_id::text || '.jpg',
                left(regexp_replace(source_record.original_filename, '[.][^.]+$', ''), 235)
                    || '-white-1500.jpg',
                'image/jpeg',
                selected_size_bytes,
                selected_content_sha256,
                1500,
                1500,
                'WHITE_CANVAS_V1',
                selected_processing_metadata
            )
            ON CONFLICT ON CONSTRAINT uq_listing_image_project_content_role DO NOTHING
            RETURNING * INTO image_record;

            IF image_record.id IS NULL THEN
                SELECT image.*
                INTO image_record
                FROM public.listing_image_assets AS image
                WHERE image.listing_project_id = source_record.listing_project_id
                  AND image.content_sha256 = selected_content_sha256
                  AND image.asset_role = 'PROCESSED'
                  AND image.source_image_asset_id = source_record.id;
            END IF;

            IF image_record.id IS NULL THEN
                RAISE EXCEPTION 'an identical derivative belongs to another source original'
                    USING ERRCODE = '23505';
            END IF;

            RETURN QUERY SELECT
                image_record.id,
                image_record.listing_project_id,
                image_record.opportunity_score_id,
                image_record.source_image_asset_id,
                image_record.asset_role::text,
                image_record.object_key,
                image_record.original_filename,
                image_record.content_type,
                image_record.size_bytes,
                image_record.content_sha256,
                image_record.width_pixels,
                image_record.height_pixels,
                image_record.processing_profile,
                image_record.processing_metadata::jsonb,
                image_record.status::text,
                image_record.created_at,
                image_record.uploaded_at;
        END;
        $$;

        REVOKE ALL ON FUNCTION public.begin_tenant_processed_image_upload(
            uuid, bigint, text, jsonb
        ) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT EXECUTE ON FUNCTION public.begin_tenant_processed_image_upload(
                    uuid, bigint, text, jsonb
                ) TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS public.begin_tenant_processed_image_upload(uuid, bigint, text, jsonb)"
    )
    op.execute("DELETE FROM public.listing_image_assets WHERE asset_role = 'PROCESSED'")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.protect_listing_image_identity()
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
        """
    )
    op.drop_constraint(
        "ck_listing_image_processing_shape",
        "listing_image_assets",
        type_="check",
    )
    op.drop_constraint(
        "ck_listing_image_asset_role",
        "listing_image_assets",
        type_="check",
    )
    op.create_check_constraint(
        "ck_listing_image_asset_role",
        "listing_image_assets",
        "asset_role IN ('ORIGINAL')",
    )
    op.drop_constraint(
        "fk_listing_image_source_identity",
        "listing_image_assets",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_listing_image_tenant_identity",
        "listing_image_assets",
        type_="unique",
    )
    op.drop_column("listing_image_assets", "processing_metadata")
    op.drop_column("listing_image_assets", "processing_profile")
    op.drop_column("listing_image_assets", "height_pixels")
    op.drop_column("listing_image_assets", "width_pixels")
    op.drop_column("listing_image_assets", "source_image_asset_id")
