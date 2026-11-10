import { describe, expect, it } from "vitest";

import {
  DEFAULT_FEE_ASSUMPTION_BPS,
  estimateBuyingScenario,
  estimateLandedCostScenarios,
  formatFeePercent,
  parseFeePercent,
} from "./fee-assumption";
import type { Opportunity } from "./research";

const OPPORTUNITY = {
  opportunity_score_id: "score-1",
  category_key: "home-office",
  currency: "KES",
  market_price_minor: 1_899_900,
  price_min_minor: 1_780_000,
  price_max_minor: 1_999_900,
} as Opportunity;

describe("parseFeePercent", () => {
  it("accepts whole and fractional percentages", () => {
    expect(parseFeePercent("15")).toBe(1_500);
    expect(parseFeePercent("12.5")).toBe(1_250);
    expect(parseFeePercent("0")).toBe(0);
  });

  it("rejects empty, non-numeric and out-of-range values", () => {
    expect(parseFeePercent("")).toBeNull();
    expect(parseFeePercent("abc")).toBeNull();
    expect(parseFeePercent("-1")).toBeNull();
    expect(parseFeePercent("95")).toBeNull();
  });

  it("formats basis points without trailing zeros", () => {
    expect(formatFeePercent(1_500)).toBe("15%");
    expect(formatFeePercent(1_250)).toBe("12.5%");
  });
});

describe("estimateBuyingScenario", () => {
  it("deducts the assumed fee, risk allowances and target profit from the observed price", () => {
    const scenario = estimateBuyingScenario(OPPORTUNITY, 2_000, DEFAULT_FEE_ASSUMPTION_BPS);
    expect(scenario.marketplace_fee_minor).toBe(284_985);
    expect(scenario.return_allowance_minor).toBe(94_995);
    expect(scenario.cancellation_allowance_minor).toBe(37_998);
    expect(scenario.required_profit_minor).toBe(379_980);
    expect(scenario.maximum_landed_cost_minor).toBe(1_101_942);
    expect(scenario.feasible).toBe(true);
    expect(scenario.fee_rule_ids).toEqual([]);
  });

  it("reports an infeasible margin instead of a negative ceiling", () => {
    const scenario = estimateBuyingScenario(OPPORTUNITY, 9_000, DEFAULT_FEE_ASSUMPTION_BPS);
    expect(scenario.feasible).toBe(false);
    expect(scenario.maximum_landed_cost_minor).toBe(0);
  });
});

describe("estimateLandedCostScenarios", () => {
  it("projects profit at the 14-day low, observed price and 14-day high", () => {
    const [low, observed, high] = estimateLandedCostScenarios(
      OPPORTUNITY,
      1_000_000,
      2_000,
      DEFAULT_FEE_ASSUMPTION_BPS,
    );
    expect(low.listing_price_minor).toBe(1_780_000);
    expect(observed.profit_minor).toBe(1_899_900 - 1_000_000 - 284_985 - 94_995 - 37_998);
    expect(observed.meets_target).toBe(true);
    expect(high.listing_price_minor).toBe(1_999_900);
  });

  it("falls back to the observed price when the range is unavailable", () => {
    const scenarios = estimateLandedCostScenarios(
      { ...OPPORTUNITY, price_min_minor: null, price_max_minor: null },
      500_000,
      2_000,
      DEFAULT_FEE_ASSUMPTION_BPS,
    );
    expect(scenarios.map((item) => item.listing_price_minor)).toEqual([
      1_899_900, 1_899_900, 1_899_900,
    ]);
  });
});
