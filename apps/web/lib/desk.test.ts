import { describe, expect, it } from "vitest";

import {
  DEFAULT_DESK_FILTERS,
  applyDeskFilters,
  ceilingAtMargin,
  countActiveFilters,
  deskFiltersToSearch,
  opportunityRef,
  parseDeskFilters,
  scorePoints,
} from "./desk";
import { marketplaceForUrl } from "./marketplaces";
import type { Opportunity } from "./research";

function opportunity(overrides: Partial<Opportunity>): Opportunity {
  return {
    opportunity_score_id: "4f3bc0ab-79e7-4c52-a093-9dbe7285c24b",
    listing_id: "l1",
    source_listing_id: "AB1",
    title: "Sonar 2L Electric Kettle",
    canonical_url: "https://www.jumia.co.ke/sonar-kettle.html",
    score_date: "2026-11-09",
    category_key: "home-office",
    category_name: "Home & office",
    category_sample_size: 78,
    weighted_score_bps: 7_890,
    demand_score_bps: 8_400,
    margin_headroom_score_bps: null,
    competition_score_bps: 6_600,
    freshness_score_bps: 10_000,
    confidence_score_bps: 8_000,
    confidence_grade: "HIGH",
    market_price_minor: 100_000,
    currency: "KES",
    maximum_landed_cost_minor: null,
    target_margin_bps: 2_000,
    price_min_minor: 90_000,
    price_max_minor: 110_000,
    price_change_bps: 0,
    review_growth_delta: 40,
    coverage_bps: 10_000,
    latest_observed_at: "2026-11-09T10:00:00Z",
    latest_review_count: 1_000,
    latest_rating: 4.1,
    latest_stock_status: "instock",
    explanations: [],
    warnings: [],
    saved: false,
    sourcing_status: null,
    ...overrides,
  };
}

describe("desk filter URLs", () => {
  it("round-trips non-default filters and omits defaults", () => {
    const filters = {
      ...DEFAULT_DESK_FILTERS,
      market: "home-office",
      q: "kettle",
      minScore: 60,
      confidence: "high" as const,
      priceMax: 5_000,
      moving: true,
      sort: "ceiling" as const,
      dir: "asc" as const,
    };
    const search = deskFiltersToSearch(filters);
    expect(parseDeskFilters(new URLSearchParams(search))).toEqual(filters);
    expect(deskFiltersToSearch(DEFAULT_DESK_FILTERS)).toBe("");
    expect(countActiveFilters(filters)).toBe(5);
  });

  it("ignores invalid values", () => {
    const parsed = parseDeskFilters(new URLSearchParams("sort=bogus&min=-4&confidence=x&pmin=abc"));
    expect(parsed).toEqual(DEFAULT_DESK_FILTERS);
  });
});

describe("applyDeskFilters", () => {
  const items = [
    opportunity({ opportunity_score_id: "a", weighted_score_bps: 9_000, market_price_minor: 50_000 }),
    opportunity({
      opportunity_score_id: "b",
      weighted_score_bps: 6_000,
      category_key: "phones-tablets",
      confidence_grade: "MEDIUM",
      review_growth_delta: null,
      market_price_minor: 2_000_000,
    }),
    opportunity({ opportunity_score_id: "c", weighted_score_bps: 7_000, confidence_grade: "LOW", title: "Blender" }),
  ];

  it("filters by market, confidence, score, price, search and movement", () => {
    const ids = (filters: Partial<typeof DEFAULT_DESK_FILTERS>) =>
      applyDeskFilters(items, { ...DEFAULT_DESK_FILTERS, ...filters }, 2_000, 1_500)
        .map((row) => row.opportunity.opportunity_score_id);
    expect(ids({})).toEqual(["a", "c", "b"]);
    expect(ids({ market: "phones-tablets" })).toEqual(["b"]);
    expect(ids({ confidence: "medium" })).toEqual(["a", "b"]);
    expect(ids({ minScore: 70 })).toEqual(["a", "c"]);
    expect(ids({ priceMax: 1_000 })).toEqual(["a", "c"]);
    expect(ids({ q: "blend" })).toEqual(["c"]);
    expect(ids({ moving: true })).toEqual(["a", "c"]);
  });

  it("sorts missing values last in both directions", () => {
    const order = (dir: "asc" | "desc") =>
      applyDeskFilters(items, { ...DEFAULT_DESK_FILTERS, sort: "reviews", dir }, 2_000, 1_500)
        .map((row) => row.opportunity.opportunity_score_id);
    expect(order("desc").at(-1)).toBe("b");
    expect(order("asc").at(-1)).toBe("b");
  });
});

describe("ceilingAtMargin", () => {
  it("estimates from the fee assumption when verified fees are missing", () => {
    const result = ceilingAtMargin(opportunity({}), 2_000, 1_500);
    // 1,000.00 − 15% fee − 5% returns − 2% cancellations − 20% profit = 580.00
    expect(result).toEqual({ valueMinor: 58_000, basis: "estimated", feasible: true });
  });

  it("re-bases a verified ceiling to another margin", () => {
    const verified = opportunity({ maximum_landed_cost_minor: 60_000, target_margin_bps: 2_000 });
    expect(ceilingAtMargin(verified, 2_000, 1_500).valueMinor).toBe(60_000);
    expect(ceilingAtMargin(verified, 3_000, 1_500)).toEqual({
      valueMinor: 50_000,
      basis: "verified",
      feasible: true,
    });
    expect(ceilingAtMargin(verified, 9_000, 1_500).feasible).toBe(false);
  });

  it("does not re-base a clamped zero ceiling upward", () => {
    const clamped = opportunity({ maximum_landed_cost_minor: 0, target_margin_bps: 2_000 });
    expect(ceilingAtMargin(clamped, 1_000, 1_500).valueMinor).toBeNull();
  });
});

describe("formatting helpers", () => {
  it("floors scores and builds stable references", () => {
    expect(scorePoints(7_890)).toBe(78);
    expect(scorePoints(null)).toBeNull();
    expect(opportunityRef("4f3bc0ab-79e7-4c52-a093-9dbe7285c24b")).toBe("SSK-4F3BC0");
  });

  it("resolves marketplaces from listing URLs", () => {
    expect(marketplaceForUrl("https://www.jumia.co.ke/x.html").name).toBe("Jumia Kenya");
    expect(marketplaceForUrl("not a url").key).toBe("unknown");
  });
});
