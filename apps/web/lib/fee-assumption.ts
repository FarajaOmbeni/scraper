import type { BuyingScenario, LandedCostScenario, Opportunity } from "@/lib/research";

/**
 * Seller-editable marketplace fee assumption.
 *
 * Used only when a recommendation has no verified fee schedule attached. The result is an
 * estimate under the seller's own assumption and must always be labelled as such; it never
 * replaces verified fee evidence and is never written back to the immutable score.
 */
export const DEFAULT_FEE_ASSUMPTION_BPS = 1_500;
export const MAX_FEE_ASSUMPTION_BPS = 9_000;
export const FEE_ASSUMPTION_ALGORITHM = "fee-assumption-v1";

// Same risk allowances SCORE-001 applies to verified scenarios.
export const ASSUMED_RETURN_ALLOWANCE_BPS = 500;
export const ASSUMED_CANCELLATION_ALLOWANCE_BPS = 200;

const BASIS_POINTS = 10_000;

function roundedShare(amountMinor: number, rateBps: number): number {
  return Math.round((amountMinor * rateBps) / BASIS_POINTS);
}

function ceilingShare(amountMinor: number, rateBps: number): number {
  return Math.ceil((amountMinor * rateBps) / BASIS_POINTS);
}

export function isValidFeeAssumptionBps(value: number): boolean {
  return Number.isInteger(value) && value >= 0 && value <= MAX_FEE_ASSUMPTION_BPS;
}

/** Parses a percentage typed by the seller ("15", "12.5") into basis points. */
export function parseFeePercent(value: string): number | null {
  if (value.trim() === "") return null;
  const percent = Number(value);
  if (!Number.isFinite(percent)) return null;
  const bps = Math.round(percent * 100);
  return isValidFeeAssumptionBps(bps) ? bps : null;
}

export function formatFeePercent(bps: number): string {
  return `${Number((bps / 100).toFixed(2))}%`;
}

function assumedFee(priceMinor: number, feeBps: number, categoryKey: string) {
  const amountMinor = roundedShare(priceMinor, feeBps);
  return {
    amountMinor,
    applied: [
      {
        charge_type: "assumed_marketplace_fee",
        calculation_type: "percentage",
        amount_minor: amountMinor,
        rate_bps: feeBps,
        category_key: categoryKey,
      },
    ],
  };
}

/** Mirrors calculate_tenant_buying_scenario using the seller's fee assumption. */
export function estimateBuyingScenario(
  opportunity: Opportunity,
  targetMarginBps: number,
  feeBps: number,
): BuyingScenario {
  const price = opportunity.market_price_minor;
  const fee = assumedFee(price, feeBps, opportunity.category_key);
  const returnAllowance = roundedShare(price, ASSUMED_RETURN_ALLOWANCE_BPS);
  const cancellationAllowance = roundedShare(price, ASSUMED_CANCELLATION_ALLOWANCE_BPS);
  // Profit uses a ceiling so the protected margin is never understated.
  const requiredProfit = ceilingShare(price, targetMarginBps);
  const availableCost = price - fee.amountMinor - returnAllowance - cancellationAllowance - requiredProfit;
  return {
    opportunity_score_id: opportunity.opportunity_score_id,
    algorithm_version: FEE_ASSUMPTION_ALGORITHM,
    listing_price_minor: price,
    currency: opportunity.currency,
    target_margin_bps: targetMarginBps,
    required_profit_minor: requiredProfit,
    marketplace_fee_minor: fee.amountMinor,
    return_allowance_minor: returnAllowance,
    cancellation_allowance_minor: cancellationAllowance,
    maximum_landed_cost_minor: Math.max(0, availableCost),
    feasible: availableCost >= 0,
    applied_fees: fee.applied,
    fee_rule_ids: [],
  };
}

/** Mirrors compare_tenant_landed_cost using the seller's fee assumption. */
export function estimateLandedCostScenarios(
  opportunity: Opportunity,
  landedCostMinor: number,
  targetMarginBps: number,
  feeBps: number,
): LandedCostScenario[] {
  const cases = [
    { key: "range_low", label: "14-day low", price: opportunity.price_min_minor },
    { key: "observed", label: "Observed price", price: opportunity.market_price_minor },
    { key: "range_high", label: "14-day high", price: opportunity.price_max_minor },
  ] as const;
  return cases.map(({ key, label, price }) => {
    const priceMinor = price ?? opportunity.market_price_minor;
    const fee = assumedFee(priceMinor, feeBps, opportunity.category_key);
    const returnAllowance = roundedShare(priceMinor, ASSUMED_RETURN_ALLOWANCE_BPS);
    const cancellationAllowance = roundedShare(priceMinor, ASSUMED_CANCELLATION_ALLOWANCE_BPS);
    const totalCost = landedCostMinor + fee.amountMinor + returnAllowance + cancellationAllowance;
    const profit = priceMinor - totalCost;
    return {
      scenario_key: key,
      scenario_label: label,
      listing_price_minor: priceMinor,
      currency: opportunity.currency,
      landed_cost_minor: landedCostMinor,
      target_margin_bps: targetMarginBps,
      fee_data_available: true,
      marketplace_fee_minor: fee.amountMinor,
      return_allowance_minor: returnAllowance,
      cancellation_allowance_minor: cancellationAllowance,
      total_cost_minor: totalCost,
      profit_minor: profit,
      margin_bps: Math.round((profit * BASIS_POINTS) / priceMinor),
      meets_target: profit * BASIS_POINTS >= priceMinor * targetMarginBps,
      applied_fees: fee.applied,
    };
  });
}

function storageKey(workspaceId: string): string {
  return `sokoscope:fee-assumption-bps:${workspaceId}`;
}

export function loadFeeAssumption(workspaceId: string): number {
  try {
    const stored = window.localStorage.getItem(storageKey(workspaceId));
    const value = stored === null ? NaN : Number(stored);
    return isValidFeeAssumptionBps(value) ? value : DEFAULT_FEE_ASSUMPTION_BPS;
  } catch {
    return DEFAULT_FEE_ASSUMPTION_BPS;
  }
}

export function storeFeeAssumption(workspaceId: string, feeBps: number): void {
  try {
    window.localStorage.setItem(storageKey(workspaceId), String(feeBps));
  } catch {
    // Storage can be unavailable (private mode); the value still applies for this session.
  }
}
