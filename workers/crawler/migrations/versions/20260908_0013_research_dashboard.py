"""Expose tenant-scoped opportunity shortlist and product history RPCs.

Revision ID: 20260908_0013
Revises: 20260908_0012
Create Date: 2026-09-08
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260908_0013"
down_revision: str | None = "20260908_0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.list_tenant_opportunities(
            selected_tenant_id uuid,
            result_limit integer DEFAULT 40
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
            saved boolean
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
            WITH latest_score_date AS (
                SELECT max(candidate.score_date) AS value
                FROM public.opportunity_scores AS candidate
                WHERE candidate.publishable
                  AND EXISTS (
                      SELECT 1
                      FROM public.tenant_category_preferences AS preference
                      WHERE preference.tenant_id = selected_tenant_id
                        AND preference.category_key = candidate.category_key
                  )
            ),
            selected_scores AS (
                SELECT DISTINCT ON (candidate.listing_id) candidate.*
                FROM public.opportunity_scores AS candidate
                CROSS JOIN latest_score_date
                WHERE candidate.publishable
                  AND candidate.score_date = latest_score_date.value
                  AND EXISTS (
                      SELECT 1
                      FROM public.tenant_category_preferences AS preference
                      WHERE preference.tenant_id = selected_tenant_id
                        AND preference.category_key = candidate.category_key
                  )
                ORDER BY candidate.listing_id, candidate.created_at DESC,
                    candidate.algorithm_version DESC
            )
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
                EXISTS (
                    SELECT 1
                    FROM public.saved_opportunities AS saved_item
                    WHERE saved_item.tenant_id = selected_tenant_id
                      AND saved_item.opportunity_score_id = score.id
                )
            FROM selected_scores AS score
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
            ORDER BY score.weighted_score_bps DESC NULLS LAST,
                score.confidence_score_bps DESC,
                score.source_listing_id
            LIMIT least(greatest(coalesce(result_limit, 40), 1), 100);
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION public.get_tenant_opportunity_history(
            selected_tenant_id uuid,
            selected_score_id uuid
        )
        RETURNS TABLE (
            observation_date date,
            observed_at timestamptz,
            price_minor bigint,
            currency text,
            review_count integer,
            rating numeric,
            stock_status text,
            category_position integer,
            extraction_confidence numeric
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
            WITH allowed_score AS (
                SELECT score.listing_id, score.score_date, score.category_key
                FROM public.opportunity_scores AS score
                WHERE score.id = selected_score_id
                  AND score.publishable
                  AND EXISTS (
                      SELECT 1
                      FROM public.tenant_category_preferences AS preference
                      WHERE preference.tenant_id = selected_tenant_id
                        AND preference.category_key = score.category_key
                  )
            ),
            daily_observation AS (
                SELECT DISTINCT ON (observation.observation_date)
                    observation.observation_date,
                    observation.observed_at,
                    observation.price_minor,
                    observation.currency,
                    observation.review_count,
                    observation.rating,
                    observation.stock_status,
                    observation.extraction_confidence,
                    allowed_score.category_key
                FROM public.listing_observations AS observation
                JOIN allowed_score ON allowed_score.listing_id = observation.listing_id
                WHERE observation.observation_date BETWEEN allowed_score.score_date - 29
                    AND allowed_score.score_date
                ORDER BY observation.observation_date, observation.observed_at DESC
            )
            SELECT
                daily.observation_date,
                daily.observed_at,
                daily.price_minor,
                daily.currency::text,
                daily.review_count,
                daily.rating,
                daily.stock_status,
                rank_point.position_on_page,
                daily.extraction_confidence
            FROM daily_observation AS daily
            LEFT JOIN LATERAL (
                SELECT rank_observation.position_on_page
                FROM public.category_rank_snapshots AS rank_snapshot
                JOIN public.category_rank_observations AS rank_observation
                  ON rank_observation.snapshot_id = rank_snapshot.id
                JOIN allowed_score
                  ON allowed_score.category_key = rank_snapshot.category_key
                 AND allowed_score.listing_id = rank_observation.listing_id
                WHERE rank_snapshot.observation_date = daily.observation_date
                ORDER BY rank_snapshot.observed_at DESC
                LIMIT 1
            ) AS rank_point ON true
            ORDER BY daily.observation_date;
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.list_tenant_opportunities(uuid, integer) FROM PUBLIC;
        REVOKE ALL ON FUNCTION public.get_tenant_opportunity_history(uuid, uuid) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.marketplace_listings, public.listing_observations,
                    public.listing_feature_snapshots, public.listing_window_features,
                    public.category_rank_snapshots, public.category_rank_observations,
                    public.opportunity_scores FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON public.marketplace_listings, public.listing_observations,
                    public.listing_feature_snapshots, public.listing_window_features,
                    public.category_rank_snapshots, public.category_rank_observations,
                    public.opportunity_scores FROM authenticated;
                GRANT EXECUTE ON FUNCTION public.list_tenant_opportunities(uuid, integer)
                    TO authenticated;
                GRANT EXECUTE ON FUNCTION public.get_tenant_opportunity_history(uuid, uuid)
                    TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS public.get_tenant_opportunity_history(uuid, uuid)")
    op.execute("DROP FUNCTION IF EXISTS public.list_tenant_opportunities(uuid, integer)")
