"""Expose tenant-scoped saved recommendations and sourcing status.

Revision ID: 20260909_0016
Revises: 20260909_0015
Create Date: 2026-09-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260909_0016"
down_revision: str | None = "20260909_0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.list_tenant_saved_opportunities(
            selected_tenant_id uuid,
            result_limit integer DEFAULT 100
        )
        RETURNS TABLE (
            opportunity_score_id uuid,
            listing_id uuid,
            source_listing_id text,
            title text,
            canonical_url text,
            score_date date,
            category_key text,
            category_name text,
            category_sample_size integer,
            weighted_score_bps integer,
            demand_score_bps integer,
            margin_headroom_score_bps integer,
            competition_score_bps integer,
            freshness_score_bps integer,
            confidence_score_bps integer,
            confidence_grade text,
            market_price_minor bigint,
            currency text,
            maximum_landed_cost_minor bigint,
            target_margin_bps integer,
            price_min_minor bigint,
            price_max_minor bigint,
            price_change_bps integer,
            review_growth_delta integer,
            coverage_bps integer,
            latest_observed_at timestamptz,
            latest_review_count integer,
            latest_rating numeric,
            latest_stock_status text,
            explanations jsonb,
            warnings jsonb,
            saved boolean,
            sourcing_status text
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        BEGIN
            IF NOT public.app_is_tenant_member(selected_tenant_id) THEN
                RAISE EXCEPTION 'tenant membership required' USING ERRCODE = '42501';
            END IF;

            RETURN QUERY
            SELECT
                score.id,
                score.listing_id,
                score.source_listing_id::text,
                latest.title,
                latest.canonical_url,
                score.score_date,
                score.category_key::text,
                score.category_name::text,
                score.category_sample_size,
                score.weighted_score_bps,
                score.demand_score_bps,
                score.margin_headroom_score_bps,
                score.competition_score_bps,
                score.freshness_score_bps,
                score.confidence_score_bps,
                score.confidence_grade::text,
                score.market_price_minor,
                score.currency::text,
                score.maximum_landed_cost_minor,
                score.target_margin_bps,
                window_14.price_min_minor,
                window_14.price_max_minor,
                window_14.price_change_bps,
                window_14.review_growth_delta,
                window_14.coverage_bps,
                latest.observed_at,
                latest.review_count,
                latest.rating,
                latest.stock_status,
                score.explanations::jsonb,
                score.warnings::jsonb,
                true,
                saved_item.status::text
            FROM public.saved_opportunities AS saved_item
            JOIN public.opportunity_scores AS score
              ON score.id = saved_item.opportunity_score_id
            JOIN LATERAL (
                SELECT
                    observation.title,
                    observation.canonical_url,
                    observation.observed_at,
                    observation.review_count,
                    observation.rating,
                    observation.stock_status
                FROM public.listing_observations AS observation
                WHERE observation.listing_id = score.listing_id
                  AND observation.observation_date <= score.score_date
                ORDER BY observation.observed_at DESC
                LIMIT 1
            ) AS latest ON true
            LEFT JOIN public.listing_window_features AS window_14
              ON window_14.snapshot_id = score.feature_snapshot_id
             AND window_14.lookback_days = 14
            WHERE saved_item.tenant_id = selected_tenant_id
            ORDER BY saved_item.updated_at DESC, saved_item.id
            LIMIT least(greatest(coalesce(result_limit, 100), 1), 100);
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.list_tenant_saved_opportunities(uuid, integer)
            FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT EXECUTE ON FUNCTION public.list_tenant_saved_opportunities(uuid, integer)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.list_tenant_saved_opportunities(uuid, integer)")
