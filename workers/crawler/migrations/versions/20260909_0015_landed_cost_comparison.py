"""Add tenant-scoped landed-cost price comparisons.

Revision ID: 20260909_0015
Revises: 20260908_0014
Create Date: 2026-09-09
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260909_0015"
down_revision: str | None = "20260908_0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.compare_tenant_landed_cost(
            selected_tenant_id uuid,
            selected_score_id uuid,
            selected_landed_cost_minor bigint,
            selected_target_margin_bps integer
        )
        RETURNS TABLE (
            scenario_key text,
            scenario_label text,
            listing_price_minor bigint,
            currency text,
            landed_cost_minor bigint,
            target_margin_bps integer,
            fee_data_available boolean,
            marketplace_fee_minor bigint,
            return_allowance_minor bigint,
            cancellation_allowance_minor bigint,
            total_cost_minor bigint,
            profit_minor bigint,
            margin_bps integer,
            meets_target boolean,
            applied_fees jsonb
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            selected_score record;
            stored_inputs jsonb;
            price_case record;
            tier_compatible boolean;
            scenario_marketplace_fee bigint;
            scenario_return_allowance bigint;
            scenario_cancellation_allowance bigint;
            scenario_total_cost bigint;
            scenario_profit bigint;
            scenario_margin integer;
            scenario_fees jsonb;
        BEGIN
            IF NOT public.app_is_tenant_member(selected_tenant_id) THEN
                RAISE EXCEPTION 'tenant membership required' USING ERRCODE = '42501';
            END IF;
            IF selected_landed_cost_minor IS NULL
               OR selected_landed_cost_minor < 0
               OR selected_landed_cost_minor > 10000000000 THEN
                RAISE EXCEPTION 'landed cost must be between 0 and 10000000000 minor units'
                    USING ERRCODE = '22023';
            END IF;
            IF selected_target_margin_bps IS NULL
               OR selected_target_margin_bps < 0
               OR selected_target_margin_bps >= 10000 THEN
                RAISE EXCEPTION 'target margin must be between 0 and 9999 basis points'
                    USING ERRCODE = '22023';
            END IF;

            SELECT
                score.*,
                window_14.price_min_minor AS range_min_minor,
                window_14.price_max_minor AS range_max_minor
            INTO selected_score
            FROM public.opportunity_scores AS score
            LEFT JOIN public.listing_window_features AS window_14
              ON window_14.snapshot_id = score.feature_snapshot_id
             AND window_14.lookback_days = 14
            WHERE score.id = selected_score_id
              AND score.publishable
              AND EXISTS (
                  SELECT 1
                  FROM public.tenant_category_preferences AS preference
                  WHERE preference.tenant_id = selected_tenant_id
                    AND preference.category_key = score.category_key
              );

            IF NOT FOUND THEN
                RAISE EXCEPTION 'recommendation is unavailable for this tenant'
                    USING ERRCODE = '42501';
            END IF;

            stored_inputs := selected_score.component_inputs::jsonb;
            IF jsonb_typeof(stored_inputs -> 'applied_fees') IS DISTINCT FROM 'array' THEN
                RAISE EXCEPTION 'verified fee data is unavailable for this recommendation'
                    USING ERRCODE = 'P0002';
            END IF;
            IF jsonb_array_length(stored_inputs -> 'applied_fees') = 0 THEN
                RAISE EXCEPTION 'verified fee data is unavailable for this recommendation'
                    USING ERRCODE = 'P0002';
            END IF;

            FOR price_case IN
                SELECT *
                FROM (VALUES
                    (
                        'range_low'::text,
                        '14-day low'::text,
                        coalesce(
                            selected_score.range_min_minor,
                            selected_score.market_price_minor
                        )::bigint,
                        1
                    ),
                    (
                        'observed'::text,
                        'Observed price'::text,
                        selected_score.market_price_minor::bigint,
                        2
                    ),
                    (
                        'range_high'::text,
                        '14-day high'::text,
                        coalesce(
                            selected_score.range_max_minor,
                            selected_score.market_price_minor
                        )::bigint,
                        3
                    )
                ) AS scenario_values(key, label, price_minor, display_order)
                ORDER BY display_order
            LOOP
                SELECT coalesce(
                    bool_and(
                        (fee.value ->> 'minimum_price_minor')::bigint
                            <= price_case.price_minor
                        AND (
                            (fee.value ->> 'maximum_price_minor') IS NULL
                            OR price_case.price_minor
                                < (fee.value ->> 'maximum_price_minor')::bigint
                        )
                    ),
                    false
                )
                INTO tier_compatible
                FROM jsonb_array_elements(stored_inputs -> 'applied_fees') AS fee(value);

                IF NOT tier_compatible THEN
                    RETURN QUERY SELECT
                        price_case.key,
                        price_case.label,
                        price_case.price_minor,
                        selected_score.currency::text,
                        selected_landed_cost_minor,
                        selected_target_margin_bps,
                        false,
                        NULL::bigint,
                        NULL::bigint,
                        NULL::bigint,
                        NULL::bigint,
                        NULL::bigint,
                        NULL::integer,
                        NULL::boolean,
                        '[]'::jsonb;
                    CONTINUE;
                END IF;

                SELECT
                    sum(
                        CASE lower(fee.value ->> 'calculation_type')
                            WHEN 'percentage' THEN round(
                                price_case.price_minor::numeric
                                * (fee.value ->> 'rate_bps')::integer
                                / 10000
                            )::bigint
                            ELSE (fee.value ->> 'amount_minor')::bigint
                        END
                    ),
                    jsonb_agg(
                        jsonb_build_object(
                            'charge_type', fee.value ->> 'charge_type',
                            'calculation_type', fee.value ->> 'calculation_type',
                            'amount_minor', CASE lower(fee.value ->> 'calculation_type')
                                WHEN 'percentage' THEN round(
                                    price_case.price_minor::numeric
                                    * (fee.value ->> 'rate_bps')::integer
                                    / 10000
                                )::bigint
                                ELSE (fee.value ->> 'amount_minor')::bigint
                            END,
                            'rate_bps', (fee.value ->> 'rate_bps')::integer,
                            'category_key', fee.value ->> 'category_key'
                        )
                        ORDER BY fee.ordinality
                    )
                INTO scenario_marketplace_fee, scenario_fees
                FROM jsonb_array_elements(stored_inputs -> 'applied_fees')
                    WITH ORDINALITY AS fee(value, ordinality);

                scenario_return_allowance := round(
                    price_case.price_minor::numeric
                    * selected_score.return_allowance_bps
                    / 10000
                )::bigint;
                scenario_cancellation_allowance := round(
                    price_case.price_minor::numeric
                    * selected_score.cancellation_allowance_bps
                    / 10000
                )::bigint;
                scenario_total_cost := selected_landed_cost_minor
                    + scenario_marketplace_fee
                    + scenario_return_allowance
                    + scenario_cancellation_allowance;
                scenario_profit := price_case.price_minor - scenario_total_cost;
                scenario_margin := round(
                    scenario_profit::numeric * 10000 / price_case.price_minor
                )::integer;

                RETURN QUERY SELECT
                    price_case.key,
                    price_case.label,
                    price_case.price_minor,
                    selected_score.currency::text,
                    selected_landed_cost_minor,
                    selected_target_margin_bps,
                    true,
                    scenario_marketplace_fee,
                    scenario_return_allowance,
                    scenario_cancellation_allowance,
                    scenario_total_cost,
                    scenario_profit,
                    scenario_margin,
                    scenario_profit * 10000
                        >= price_case.price_minor * selected_target_margin_bps,
                    scenario_fees;
            END LOOP;
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.compare_tenant_landed_cost(
            uuid, uuid, bigint, integer
        ) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                GRANT EXECUTE ON FUNCTION public.compare_tenant_landed_cost(
                    uuid, uuid, bigint, integer
                ) TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS public.compare_tenant_landed_cost(uuid, uuid, bigint, integer)"
    )
