export type ScoreExplanation = {
  component?: string;
  reason?: string;
  message?: string;
  summary?: string;
  value?: number | string | null;
};

export type ScoreWarning = {
  code?: string;
  message?: string;
};

export type SourcingStatus = "SAVED" | "EVALUATING" | "SOURCING" | "PURCHASED" | "DISMISSED";

export type SavedOpportunityWorkflow = {
  id: string;
  opportunity_score_id: string;
  status: SourcingStatus;
  landed_cost_minor: number | null;
  notes: string | null;
  updated_at: string;
};

export type ListingProjectStatus = "STARTED" | "IMAGING" | "DRAFTING" | "READY" | "EXPORTED";

export type ListingProject = {
  listing_project_id: string;
  tenant_id: string;
  saved_opportunity_id: string;
  opportunity_score_id: string;
  status: ListingProjectStatus;
  created_at: string;
  updated_at: string;
};

export type ListingImageAsset = {
  id: string;
  listing_project_id: string;
  opportunity_score_id: string;
  source_image_asset_id: string | null;
  asset_role: "ORIGINAL" | "PROCESSED";
  original_filename: string;
  content_type: string;
  size_bytes: number;
  content_sha256: string;
  width_pixels: number | null;
  height_pixels: number | null;
  processing_profile: string | null;
  processing_metadata: Record<string, unknown> | null;
  status: "PENDING_UPLOAD" | "UPLOADED";
  created_at: string;
  uploaded_at: string | null;
};

export type ListingDraftRecord = {
  listing_draft_id: string;
  listing_project_id: string;
  opportunity_score_id: string;
  draft_number: number;
  schema_version: string;
  template_version: string;
  category_key: string;
  generated_content: import("@/lib/listing-draft").ListingDraftContent;
  created_at: string;
};

export type Opportunity = {
  opportunity_score_id: string;
  listing_id: string;
  source_listing_id: string;
  title: string;
  canonical_url: string;
  score_date: string;
  category_key: string;
  category_name: string;
  category_sample_size: number;
  weighted_score_bps: number;
  demand_score_bps: number | null;
  margin_headroom_score_bps: number | null;
  competition_score_bps: number | null;
  freshness_score_bps: number;
  confidence_score_bps: number;
  confidence_grade: string;
  market_price_minor: number;
  currency: string;
  maximum_landed_cost_minor: number | null;
  target_margin_bps: number;
  price_min_minor: number | null;
  price_max_minor: number | null;
  price_change_bps: number | null;
  review_growth_delta: number | null;
  coverage_bps: number | null;
  latest_observed_at: string;
  latest_review_count: number | null;
  latest_rating: number | null;
  latest_stock_status: string | null;
  explanations: ScoreExplanation[];
  warnings: ScoreWarning[];
  saved: boolean;
  sourcing_status: SourcingStatus | null;
};

export type HistoryPoint = {
  observation_date: string;
  observed_at: string;
  price_minor: number;
  currency: string;
  review_count: number | null;
  rating: number | null;
  stock_status: string | null;
  category_position: number | null;
  extraction_confidence: number;
};

export type AppliedScenarioFee = {
  charge_type: string;
  calculation_type: string;
  amount_minor: number;
  rate_bps: number | null;
  category_key: string;
};

export type BuyingScenario = {
  opportunity_score_id: string;
  algorithm_version: string;
  listing_price_minor: number;
  currency: string;
  target_margin_bps: number;
  required_profit_minor: number;
  marketplace_fee_minor: number;
  return_allowance_minor: number;
  cancellation_allowance_minor: number;
  maximum_landed_cost_minor: number;
  feasible: boolean;
  applied_fees: AppliedScenarioFee[];
  fee_rule_ids: string[];
};

export type LandedCostScenario = {
  scenario_key: "range_low" | "observed" | "range_high";
  scenario_label: string;
  listing_price_minor: number;
  currency: string;
  landed_cost_minor: number;
  target_margin_bps: number;
  fee_data_available: boolean;
  marketplace_fee_minor: number | null;
  return_allowance_minor: number | null;
  cancellation_allowance_minor: number | null;
  total_cost_minor: number | null;
  profit_minor: number | null;
  margin_bps: number | null;
  meets_target: boolean | null;
  applied_fees: AppliedScenarioFee[];
};

export function formatMoney(valueMinor: number | null, currency: string): string {
  if (valueMinor === null) {
    return "Not available";
  }
  return new Intl.NumberFormat("en-KE", {
    style: "currency",
    currency,
    maximumFractionDigits: 0,
  }).format(valueMinor / 100);
}

export function formatScore(valueBps: number | null): string {
  return valueBps === null ? "—" : `${Math.round(valueBps / 100)}%`;
}

export function sentenceCase(value: string | null): string {
  if (!value) {
    return "Unknown";
  }
  const spaced = value.toLowerCase().replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function feeLabel(value: string): string {
  const labels: Record<string, string> = {
    commission: "Commission",
    shipping_contribution: "Shipping contribution",
    order_processing: "Order processing",
    packaging: "Packaging",
  };
  return labels[value.toLowerCase()] ?? sentenceCase(value);
}

export function sourcingStatusLabel(value: SourcingStatus): string {
  const labels: Record<SourcingStatus, string> = {
    SAVED: "Saved",
    EVALUATING: "Evaluating",
    SOURCING: "Supplier outreach",
    PURCHASED: "Purchased",
    DISMISSED: "Dismissed",
  };
  return labels[value];
}

export function relativeFreshness(timestamp: string, now = Date.now()): string {
  const elapsedHours = Math.max(0, (now - new Date(timestamp).getTime()) / 3_600_000);
  if (elapsedHours < 1) {
    return "Observed this hour";
  }
  if (elapsedHours < 24) {
    return `Observed ${Math.floor(elapsedHours)}h ago`;
  }
  const days = Math.floor(elapsedHours / 24);
  return `Observed ${days}d ago`;
}

export function explanationText(explanation: ScoreExplanation): string {
  return (
    explanation.summary ??
    explanation.message ??
    explanation.reason ??
    "This signal contributed to the score."
  );
}
