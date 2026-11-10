import { estimateBuyingScenario } from "./fee-assumption";
import type { Opportunity } from "./research";

export const DEFAULT_TARGET_MARGIN_BPS = 2_000;
export const MAX_TARGET_MARGIN_BPS = 9_900;

export type DeskSort = "score" | "price" | "reviews" | "ceiling" | "fresh";
export type ConfidenceFilter = "any" | "medium" | "high";

export type DeskFilters = {
  market: string; // "all", "tracked" or a category key
  q: string;
  minScore: number; // whole points 0–100
  confidence: ConfidenceFilter;
  priceMin: number | null; // major units
  priceMax: number | null;
  moving: boolean;
  sort: DeskSort;
  dir: "asc" | "desc";
};

export const DEFAULT_DESK_FILTERS: DeskFilters = {
  market: "all",
  q: "",
  minScore: 0,
  confidence: "any",
  priceMin: null,
  priceMax: null,
  moving: false,
  sort: "score",
  dir: "desc",
};

const SORTS: readonly DeskSort[] = ["score", "price", "reviews", "ceiling", "fresh"];

function positiveNumber(value: string | null): number | null {
  if (value === null || value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

export function parseDeskFilters(params: URLSearchParams): DeskFilters {
  const sort = params.get("sort") as DeskSort | null;
  const confidence = params.get("confidence");
  const minScore = positiveNumber(params.get("min"));
  return {
    market: params.get("market") || DEFAULT_DESK_FILTERS.market,
    q: params.get("q") ?? "",
    minScore: minScore === null ? 0 : Math.min(100, Math.floor(minScore)),
    confidence: confidence === "medium" || confidence === "high" ? confidence : "any",
    priceMin: positiveNumber(params.get("pmin")),
    priceMax: positiveNumber(params.get("pmax")),
    moving: params.get("moving") === "1",
    sort: sort && SORTS.includes(sort) ? sort : DEFAULT_DESK_FILTERS.sort,
    dir: params.get("dir") === "asc" ? "asc" : "desc",
  };
}

/** Serializes only non-default values so URLs stay short and bookmarkable. */
export function deskFiltersToSearch(filters: DeskFilters): string {
  const params = new URLSearchParams();
  if (filters.market !== "all") params.set("market", filters.market);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (filters.minScore > 0) params.set("min", String(filters.minScore));
  if (filters.confidence !== "any") params.set("confidence", filters.confidence);
  if (filters.priceMin !== null) params.set("pmin", String(filters.priceMin));
  if (filters.priceMax !== null) params.set("pmax", String(filters.priceMax));
  if (filters.moving) params.set("moving", "1");
  if (filters.sort !== "score") params.set("sort", filters.sort);
  if (filters.dir !== "desc") params.set("dir", filters.dir);
  const search = params.toString();
  return search ? `?${search}` : "";
}

export function countActiveFilters(filters: DeskFilters): number {
  return [
    filters.q.trim() !== "",
    filters.minScore > 0,
    filters.confidence !== "any",
    filters.priceMin !== null,
    filters.priceMax !== null,
    filters.moving,
  ].filter(Boolean).length;
}

/** Whole-number score that never overstates the stored basis-point value. */
export function scorePoints(valueBps: number | null): number | null {
  return valueBps === null ? null : Math.floor(valueBps / 100);
}

/** Short, stable, human-readable recommendation reference, e.g. SSK-4F3BC0. */
export function opportunityRef(scoreId: string): string {
  return `SSK-${scoreId.replace(/-/g, "").slice(0, 6).toUpperCase()}`;
}

export type ConfidenceLevel = "high" | "medium" | "low" | "insufficient";

export function confidenceLevel(grade: string | null | undefined): ConfidenceLevel {
  const value = (grade ?? "").toLowerCase();
  if (value === "high" || value === "medium" || value === "low") return value;
  return "insufficient";
}

export type CeilingEstimate = {
  valueMinor: number | null;
  basis: "verified" | "estimated";
  feasible: boolean | null;
};

/**
 * Maximum landed cost at an arbitrary target margin.
 *
 * Verified recommendations store the ceiling at their own target margin. Fees and risk allowances
 * depend only on the price, so moving to another margin only changes the profit deduction:
 * ceiling(m1) = ceiling(m0) + ceil(price·m0) − ceil(price·m1). A stored ceiling of zero may have
 * been clamped, so it cannot be re-based upward. Without verified fees, the seller's fee
 * assumption produces a labelled estimate.
 */
export function ceilingAtMargin(
  opportunity: Opportunity,
  targetMarginBps: number,
  feeAssumptionBps: number,
): CeilingEstimate {
  const price = opportunity.market_price_minor;
  const stored = opportunity.maximum_landed_cost_minor;
  if (stored === null) {
    const estimate = estimateBuyingScenario(opportunity, targetMarginBps, feeAssumptionBps);
    return {
      valueMinor: estimate.maximum_landed_cost_minor,
      basis: "estimated",
      feasible: estimate.feasible,
    };
  }
  const profit = (marginBps: number) => Math.ceil((price * marginBps) / 10_000);
  const rebased = stored + profit(opportunity.target_margin_bps) - profit(targetMarginBps);
  if (stored === 0 && targetMarginBps < opportunity.target_margin_bps) {
    return { valueMinor: null, basis: "verified", feasible: null };
  }
  return { valueMinor: Math.max(0, rebased), basis: "verified", feasible: rebased >= 0 };
}

export type DeskRow = {
  opportunity: Opportunity;
  ceiling: CeilingEstimate;
};

export function applyDeskFilters(
  opportunities: readonly Opportunity[],
  filters: DeskFilters,
  targetMarginBps: number,
  feeAssumptionBps: number,
): DeskRow[] {
  const query = filters.q.trim().toLowerCase();
  const rows = opportunities
    .filter((item) => {
      if (filters.market !== "all" && filters.market !== "tracked"
        && item.category_key !== filters.market) {
        return false;
      }
      if (query && !item.title.toLowerCase().includes(query)) return false;
      if ((scorePoints(item.weighted_score_bps) ?? 0) < filters.minScore) return false;
      const level = confidenceLevel(item.confidence_grade);
      if (filters.confidence === "high" && level !== "high") return false;
      if (filters.confidence === "medium" && level !== "high" && level !== "medium") return false;
      const priceMajor = item.market_price_minor / 100;
      if (filters.priceMin !== null && priceMajor < filters.priceMin) return false;
      if (filters.priceMax !== null && priceMajor > filters.priceMax) return false;
      if (filters.moving && !((item.review_growth_delta ?? 0) > 0)) return false;
      return true;
    })
    .map((opportunity) => ({
      opportunity,
      ceiling: ceilingAtMargin(opportunity, targetMarginBps, feeAssumptionBps),
    }));

  const value = (row: DeskRow): number | null => {
    switch (filters.sort) {
      case "price":
        return row.opportunity.market_price_minor;
      case "reviews":
        return row.opportunity.review_growth_delta;
      case "ceiling":
        return row.ceiling.valueMinor;
      case "fresh":
        return new Date(row.opportunity.latest_observed_at).getTime();
      default:
        return row.opportunity.weighted_score_bps;
    }
  };
  const direction = filters.dir === "asc" ? 1 : -1;
  // Missing values always sort last, whichever direction is chosen.
  return rows.sort((left, right) => {
    const a = value(left);
    const b = value(right);
    if (a === null && b === null) return 0;
    if (a === null) return 1;
    if (b === null) return -1;
    if (a !== b) return (a - b) * direction;
    return right.opportunity.weighted_score_bps - left.opportunity.weighted_score_bps;
  });
}

const DESK_ORDER_KEY = "sokoscope:desk-order";
const ACTIVE_OPPORTUNITY_KEY = "sokoscope:active-opportunity";

/** Remembers the visible shortlist order so the evidence file can step through it. */
export function rememberDeskOrder(scoreIds: readonly string[], search: string): void {
  try {
    window.sessionStorage.setItem(DESK_ORDER_KEY, JSON.stringify({ ids: scoreIds, search }));
  } catch {
    // Session storage is optional.
  }
}

export function recallDeskOrder(): { ids: string[]; search: string } {
  try {
    const raw = window.sessionStorage.getItem(DESK_ORDER_KEY);
    const parsed = raw ? (JSON.parse(raw) as { ids?: unknown; search?: unknown }) : null;
    if (parsed && Array.isArray(parsed.ids)) {
      return {
        ids: parsed.ids.filter((id): id is string => typeof id === "string"),
        search: typeof parsed.search === "string" ? parsed.search : "",
      };
    }
  } catch {
    // Fall through to the empty order.
  }
  return { ids: [], search: "" };
}

export function rememberActiveOpportunity(scoreId: string): void {
  try {
    window.sessionStorage.setItem(ACTIVE_OPPORTUNITY_KEY, scoreId);
  } catch {
    // Optional.
  }
}

export function recallActiveOpportunity(): string | null {
  try {
    return window.sessionStorage.getItem(ACTIVE_OPPORTUNITY_KEY);
  } catch {
    return null;
  }
}

function targetMarginKey(workspaceId: string): string {
  return `sokoscope:target-margin-bps:${workspaceId}`;
}

export function loadTargetMargin(workspaceId: string): number {
  try {
    const value = Number(window.localStorage.getItem(targetMarginKey(workspaceId)));
    return Number.isInteger(value) && value > 0 && value <= MAX_TARGET_MARGIN_BPS
      ? value
      : DEFAULT_TARGET_MARGIN_BPS;
  } catch {
    return DEFAULT_TARGET_MARGIN_BPS;
  }
}

export function storeTargetMargin(workspaceId: string, marginBps: number): void {
  try {
    window.localStorage.setItem(targetMarginKey(workspaceId), String(marginBps));
  } catch {
    // Optional.
  }
}
