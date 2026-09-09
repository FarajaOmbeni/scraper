"""Add tenant-scoped target-margin buying scenarios.

Revision ID: 20260908_0014
Revises: 20260908_0013
Create Date: 2026-09-08
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260908_0014"
down_revision: str | None = "20260908_0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION public.calculate_tenant_buying_scenario(
            selected_tenant_id uuid,
            selected_score_id uuid,
            selected_target_margin_bps integer
        )
        RETURNS TABLE (
            opportunity_score_id uuid,
            algorithm_version text,
            listing_price_minor bigint,
            currency text,
            target_margin_bps integer,
            required_profit_minor bigint,
            marketplace_fee_minor bigint,
            return_allowance_minor bigint,
            cancellation_allowance_minor bigint,
            maximum_landed_cost_minor bigint,
            feasible boolean,
            applied_fees jsonb,
            fee_rule_ids jsonb
        )
        LANGUAGE plpgsql
        STABLE
        SECURITY DEFINER
        SET search_path = ''
        AS $$
        DECLARE
            selected_score record;
            stored_inputs jsonb;
            stored_marketplace_fee bigint;
            stored_return_allowance bigint;
            stored_cancellation_allowance bigint;
            scenario_required_profit bigint;
            scenario_available_cost bigint;
            scenario_applied_fees jsonb;
        BEGIN
            IF NOT public.app_is_tenant_member(selected_tenant_id) THEN
                RAISE EXCEPTION 'tenant membership required' USING ERRCODE = '42501';
            END IF;
            IF selected_target_margin_bps IS NULL
               OR selected_target_margin_bps < 0
               OR selected_target_margin_bps >= 10000 THEN
                RAISE EXCEPTION 'target margin must be between 0 and 9999 basis points'
                    USING ERRCODE = '22023';
            END IF;

            SELECT score.*
            INTO selected_score
            FROM public.opportunity_scores AS score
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
            stored_marketplace_fee := NULLIF(
                stored_inputs ->> 'marketplace_fee_minor', ''
            )::bigint;
            stored_return_allowance := NULLIF(
                stored_inputs ->> 'return_allowance_minor', ''
            )::bigint;
            stored_cancellation_allowance := NULLIF(
                stored_inputs ->> 'cancellation_allowance_minor', ''
            )::bigint;

            IF stored_marketplace_fee IS NULL
               OR stored_return_allowance IS NULL
               OR stored_cancellation_allowance IS NULL
               OR jsonb_typeof(stored_inputs -> 'applied_fees') IS DISTINCT FROM 'array' THEN
                RAISE EXCEPTION 'verified fee data is unavailable for this recommendation'
                    USING ERRCODE = 'P0002';
            END IF;

            -- Positive amounts use the same ceiling rule as pricing.maximum_buying_cost.
            scenario_required_profit := (
                selected_score.market_price_minor * selected_target_margin_bps + 9999
            ) / 10000;
            scenario_available_cost := selected_score.market_price_minor
                - stored_marketplace_fee
                - stored_return_allowance
                - stored_cancellation_allowance
                - scenario_required_profit;

            SELECT coalesce(
                jsonb_agg(
                    jsonb_build_object(
                        'charge_type', fee.value ->> 'charge_type',
                        'calculation_type', fee.value ->> 'calculation_type',
                        'amount_minor', (fee.value ->> 'amount_minor')::bigint,
                        'rate_bps', (fee.value ->> 'rate_bps')::integer,
                        'category_key', fee.value ->> 'category_key'
                    )
                    ORDER BY fee.ordinality
                ),
                '[]'::jsonb
            )
            INTO scenario_applied_fees
            FROM jsonb_array_elements(stored_inputs -> 'applied_fees')
                WITH ORDINALITY AS fee(value, ordinality);

            RETURN QUERY SELECT
                selected_score.id,
                selected_score.algorithm_version::text,
                selected_score.market_price_minor,
                selected_score.currency::text,
                selected_target_margin_bps,
                scenario_required_profit,
                stored_marketplace_fee,
                stored_return_allowance,
                stored_cancellation_allowance,
                greatest(0::bigint, scenario_available_cost),
                scenario_available_cost >= 0,
                scenario_applied_fees,
                coalesce(stored_inputs -> 'fee_rule_ids', '[]'::jsonb);
        END;
        $$;
        """
    )
    op.execute(
        """
        REVOKE ALL ON FUNCTION public.calculate_tenant_buying_scenario(
            uuid, uuid, integer
        ) FROM PUBLIC;

        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
                REVOKE ALL ON public.fee_import_batches, public.fee_rules FROM anon;
            END IF;
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
                REVOKE ALL ON public.fee_import_batches, public.fee_rules FROM authenticated;
                GRANT EXECUTE ON FUNCTION public.calculate_tenant_buying_scenario(
                    uuid, uuid, integer
                ) TO authenticated;
            END IF;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS public.calculate_tenant_buying_scenario(uuid, uuid, integer)"
    )
