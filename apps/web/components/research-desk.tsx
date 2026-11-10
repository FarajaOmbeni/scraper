"use client";

import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { ImageQualityPanel } from "@/components/image-quality-panel";
import { isDraftReadyImage } from "@/lib/image-quality";
import { RESEARCH_CATEGORIES } from "@/lib/categories";
import { ListingDraftPanel } from "@/components/listing-draft-panel";
import {
  LISTING_IMAGE_SIZE,
  processListingImage,
  type ProcessedListingImage,
} from "@/lib/image-processing";
import {
  explanationText,
  feeLabel,
  formatMoney,
  formatScore,
  relativeFreshness,
  sentenceCase,
  sourcingStatusLabel,
  type BuyingScenario,
  type HistoryPoint,
  type LandedCostScenario,
  type ListingImageAsset,
  type ListingProject,
  type Opportunity,
  type SavedOpportunityWorkflow,
  type SourcingStatus,
} from "@/lib/research";
import {
  DEFAULT_FEE_ASSUMPTION_BPS,
  MAX_FEE_ASSUMPTION_BPS,
  estimateBuyingScenario,
  estimateLandedCostScenarios,
  formatFeePercent,
  loadFeeAssumption,
  parseFeePercent,
  storeFeeAssumption,
} from "@/lib/fee-assumption";
import { getSupabaseBrowserClient } from "@/lib/supabase";

type Workspace = {
  id: string;
  name: string;
  slug: string;
  role: "OWNER" | "MEMBER";
};

type Preference = {
  category_key: string;
  category_name: string;
};

type ResearchDeskProps = {
  workspace: Workspace;
  preferences: Preference[];
  session: Session;
};

type LoadState = "loading" | "ready" | "error";

const SOURCING_STEPS: Array<{ status: Exclude<SourcingStatus, "DISMISSED">; label: string }> = [
  { status: "SAVED", label: "Saved" },
  { status: "EVALUATING", label: "Evaluating" },
  { status: "SOURCING", label: "Supplier outreach" },
  { status: "PURCHASED", label: "Purchased" },
];

async function loadResearchData(client: SupabaseClient, tenantId: string) {
  const [opportunityResult, savedResult] = await Promise.all([
    client.rpc("list_tenant_opportunities", {
      selected_tenant_id: tenantId,
      result_limit: 60,
    }),
    client.rpc("list_tenant_saved_opportunities", {
      selected_tenant_id: tenantId,
      result_limit: 100,
    }),
  ]);
  if (opportunityResult.error) {
    throw new Error(`Opportunity shortlist: ${opportunityResult.error.message}`);
  }
  if (savedResult.error) {
    throw new Error(`Tracked opportunities: ${savedResult.error.message}`);
  }

  const tracked = (savedResult.data ?? []) as Opportunity[];
  const savedStatuses = new Map(
    tracked.map((item) => [item.opportunity_score_id, item.sourcing_status as SourcingStatus]),
  );
  return {
    opportunities: ((opportunityResult.data ?? []) as Opportunity[]).map((item) => ({
      ...item,
      saved: savedStatuses.has(item.opportunity_score_id),
      sourcing_status: savedStatuses.get(item.opportunity_score_id) ?? null,
    })),
    tracked,
  };
}

function ScoreRing({ value }: { value: number }) {
  const percent = Math.round(value / 100);
  return (
    <span className="score-ring" style={{ "--score": `${percent * 3.6}deg` } as React.CSSProperties}>
      <strong>{percent}</strong>
      <small>/ 100</small>
    </span>
  );
}

function HistoryPlot({ points, currency }: { points: HistoryPoint[]; currency: string }) {
  const prices = points.map((point) => point.price_minor);
  const minimum = Math.min(...prices);
  const maximum = Math.max(...prices);
  const range = Math.max(maximum - minimum, 1);
  const path = points
    .map((point, index) => {
      const x = points.length === 1 ? 50 : (index / (points.length - 1)) * 100;
      const y = 82 - ((point.price_minor - minimum) / range) * 64;
      return `${index === 0 ? "M" : "L"} ${x.toFixed(2)} ${y.toFixed(2)}`;
    })
    .join(" ");

  if (points.length === 0) {
    return <p className="history-missing">No daily observations were returned for this window.</p>;
  }

  return (
    <div className="history-plot">
      <div className="plot-labels">
        <span>{formatMoney(maximum, currency)}</span>
        <span>{formatMoney(minimum, currency)}</span>
      </div>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-label="Daily price history">
        <line x1="0" y1="18" x2="100" y2="18" />
        <line x1="0" y1="50" x2="100" y2="50" />
        <line x1="0" y1="82" x2="100" y2="82" />
        <path d={path} />
        {points.map((point, index) => {
          const x = points.length === 1 ? 50 : (index / (points.length - 1)) * 100;
          const y = 82 - ((point.price_minor - minimum) / range) * 64;
          return <circle key={point.observed_at} cx={x} cy={y} r="1.5" />;
        })}
      </svg>
      <div className="plot-dates">
        <span>{points[0]?.observation_date}</span>
        <span>{points.at(-1)?.observation_date}</span>
      </div>
    </div>
  );
}

function LandedCostComparison({
  opportunity,
  tenantId,
  buyingScenario,
  feeAssumptionBps,
  landedCost,
  onLandedCostChange,
}: {
  opportunity: Opportunity;
  tenantId: string;
  buyingScenario: BuyingScenario;
  /** Seller fee assumption in basis points, or null when verified fees apply. */
  feeAssumptionBps: number | null;
  landedCost: string;
  onLandedCostChange: (value: string) => void;
}) {
  const [comparisons, setComparisons] = useState<LandedCostScenario[]>([]);
  const [comparisonState, setComparisonState] = useState<"idle" | "loading" | "ready" | "error">(
    "idle",
  );
  const [comparisonError, setComparisonError] = useState<string>();

  async function compare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const majorUnits = Number(landedCost);
    if (!Number.isFinite(majorUnits) || majorUnits < 0 || majorUnits > 100_000_000) {
      setComparisonError("Enter a landed cost from 0 to 100,000,000.");
      setComparisonState("error");
      return;
    }

    const landedCostMinor = Math.round(majorUnits * 100);
    setComparisonError(undefined);
    if (feeAssumptionBps !== null) {
      setComparisons(
        estimateLandedCostScenarios(
          opportunity,
          landedCostMinor,
          buyingScenario.target_margin_bps,
          feeAssumptionBps,
        ),
      );
      setComparisonState("ready");
      return;
    }
    setComparisonState("loading");
    const result = await getSupabaseBrowserClient().rpc("compare_tenant_landed_cost", {
      selected_tenant_id: tenantId,
      selected_score_id: opportunity.opportunity_score_id,
      selected_landed_cost_minor: landedCostMinor,
      selected_target_margin_bps: buyingScenario.target_margin_bps,
    });
    if (result.error || !result.data?.length) {
      setComparisonError(result.error?.message ?? "Price comparisons are unavailable.");
      setComparisonState("error");
      return;
    }
    setComparisons(result.data as LandedCostScenario[]);
    setComparisonState("ready");
  }

  function changeLandedCost(value: string) {
    onLandedCostChange(value);
    setComparisons([]);
    setComparisonError(undefined);
    setComparisonState("idle");
  }

  const enteredCostMinor = landedCost === "" ? null : Math.round(Number(landedCost) * 100);
  const ceilingDifference =
    enteredCostMinor === null || !Number.isFinite(enteredCostMinor)
      ? null
      : buyingScenario.maximum_landed_cost_minor - enteredCostMinor;

  return (
    <div className="landed-comparison">
      <div className="landed-comparison-heading">
        <div>
          <span>Supplier quote check</span>
          <strong>Test your actual landed cost</strong>
        </div>
        <small>Save changes in tracker</small>
      </div>
      <p>
        Include unit cost, freight and duty. We will project profit at the 14-day low, observed
        price and 14-day high using{" "}
        {feeAssumptionBps === null
          ? "the verified deductions attached to this recommendation."
          : `your ${formatFeePercent(feeAssumptionBps)} fee assumption plus the standard return and cancellation allowances.`}
      </p>
      <form className="landed-form" onSubmit={compare}>
        <label htmlFor={`landed-cost-${opportunity.opportunity_score_id}`}>Landed cost per unit</label>
        <div>
          <span>{opportunity.currency}</span>
          <input
            id={`landed-cost-${opportunity.opportunity_score_id}`}
            type="number"
            inputMode="decimal"
            min="0"
            max="100000000"
            step="0.01"
            placeholder="12,500"
            value={landedCost}
            onChange={(event) => changeLandedCost(event.target.value)}
            required
          />
          <button type="submit" disabled={comparisonState === "loading"}>
            {comparisonState === "loading" ? "Comparing…" : "Compare prices"}
          </button>
        </div>
      </form>

      {ceilingDifference !== null && landedCost !== "" ? (
        <p className={`quote-position ${ceilingDifference >= 0 ? "within" : "over"}`}>
          {ceilingDifference >= 0
            ? `${formatMoney(ceilingDifference, opportunity.currency)} below the current buying ceiling.`
            : `${formatMoney(Math.abs(ceilingDifference), opportunity.currency)} over the current buying ceiling.`}
        </p>
      ) : null}
      {comparisonState === "error" ? (
        <div className="comparison-error" role="alert">{comparisonError}</div>
      ) : null}
      {comparisonState === "ready" ? (
        <div className="price-scenario-grid" aria-live="polite">
          {comparisons.map((comparison) => (
            <article
              className={`price-scenario-card ${comparison.scenario_key === "observed" ? "observed" : ""}`}
              key={comparison.scenario_key}
            >
              <header>
                <span>{comparison.scenario_label}</span>
                {comparison.scenario_key === "observed" ? <small>Current anchor</small> : null}
                <strong>{formatMoney(comparison.listing_price_minor, comparison.currency)}</strong>
              </header>
              {comparison.fee_data_available ? (
                <>
                  <dl>
                    <div><dt>Marketplace fees</dt><dd>{formatMoney(comparison.marketplace_fee_minor, comparison.currency)}</dd></div>
                    <div><dt>Risk allowances</dt><dd>{formatMoney((comparison.return_allowance_minor ?? 0) + (comparison.cancellation_allowance_minor ?? 0), comparison.currency)}</dd></div>
                    <div><dt>Projected profit</dt><dd>{formatMoney(comparison.profit_minor, comparison.currency)}</dd></div>
                    <div><dt>Projected margin</dt><dd>{formatScore(comparison.margin_bps)}</dd></div>
                  </dl>
                  <p className={`target-result ${comparison.meets_target ? "pass" : "miss"}`}>
                    {comparison.meets_target
                      ? `Meets the ${formatScore(comparison.target_margin_bps)} target`
                      : `Misses the ${formatScore(comparison.target_margin_bps)} target`}
                  </p>
                </>
              ) : (
                <p className="tier-unavailable">
                  This price crosses a fee tier. Comparison withheld until that tier is verified.
                </p>
              )}
            </article>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function BuyingScenarioPanel({
  opportunity,
  tenantId,
  landedCost,
  onLandedCostChange,
  feeAssumptionBps,
  onFeeAssumptionChange,
}: {
  opportunity: Opportunity;
  tenantId: string;
  landedCost: string;
  onLandedCostChange: (value: string) => void;
  feeAssumptionBps: number;
  onFeeAssumptionChange: (feeBps: number) => void;
}) {
  const startingMargin = Math.round(opportunity.target_margin_bps / 100);
  // Verified fee evidence always wins; the seller's assumption only fills the gap.
  const verified = opportunity.maximum_landed_cost_minor !== null;
  const [targetMargin, setTargetMargin] = useState(String(startingMargin));
  const [appliedMarginBps, setAppliedMarginBps] = useState(opportunity.target_margin_bps);
  const [feeDraft, setFeeDraft] = useState(String(feeAssumptionBps / 100));
  const [verifiedScenario, setVerifiedScenario] = useState<BuyingScenario>();
  const [scenarioState, setScenarioState] = useState<"loading" | "ready" | "error">(
    verified ? "loading" : "ready",
  );
  const [scenarioError, setScenarioError] = useState<string>();
  const scenario = verified
    ? verifiedScenario
    : estimateBuyingScenario(opportunity, appliedMarginBps, feeAssumptionBps);
  const feeDraftValid = parseFeePercent(feeDraft) !== null;

  function changeFeeDraft(value: string) {
    setFeeDraft(value);
    const parsed = parseFeePercent(value);
    if (parsed !== null) onFeeAssumptionChange(parsed);
  }

  useEffect(() => {
    if (!verified) return;
    let active = true;
    void getSupabaseBrowserClient()
      .rpc("calculate_tenant_buying_scenario", {
        selected_tenant_id: tenantId,
        selected_score_id: opportunity.opportunity_score_id,
        selected_target_margin_bps: opportunity.target_margin_bps,
      })
      .then((result) => {
        if (!active) return;
        if (result.error || !result.data?.[0]) {
          setScenarioError(result.error?.message ?? "The pricing scenario is unavailable.");
          setScenarioState("error");
          return;
        }
        setVerifiedScenario(result.data[0] as BuyingScenario);
        setScenarioState("ready");
      });
    return () => {
      active = false;
    };
  }, [opportunity.opportunity_score_id, opportunity.target_margin_bps, verified, tenantId]);

  async function calculate(percent: number) {
    if (!Number.isInteger(percent) || percent < 0 || percent >= 100) {
      setScenarioError("Enter a whole-number margin between 0 and 99 percent.");
      setScenarioState("error");
      return;
    }
    setTargetMargin(String(percent));
    setAppliedMarginBps(percent * 100);
    setScenarioError(undefined);
    if (!verified) {
      setScenarioState("ready");
      return;
    }
    setScenarioState("loading");
    const result = await getSupabaseBrowserClient().rpc("calculate_tenant_buying_scenario", {
      selected_tenant_id: tenantId,
      selected_score_id: opportunity.opportunity_score_id,
      selected_target_margin_bps: percent * 100,
    });
    if (result.error || !result.data?.[0]) {
      setScenarioError(result.error?.message ?? "The pricing scenario is unavailable.");
      setScenarioState("error");
      return;
    }
    setVerifiedScenario(result.data[0] as BuyingScenario);
    setScenarioState("ready");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void calculate(Number(targetMargin));
  }

  const allocation = scenario
    ? [
        ["Maximum landed cost", scenario.maximum_landed_cost_minor, "landed"],
        ["Marketplace fees", scenario.marketplace_fee_minor, "fees"],
        ["Return allowance", scenario.return_allowance_minor, "returns"],
        ["Cancellation allowance", scenario.cancellation_allowance_minor, "cancellations"],
        ["Target profit", scenario.required_profit_minor, "profit"],
      ] as const
    : [];

  return (
    <section className="scenario-section" aria-labelledby="scenario-title">
      <div className="detail-section-heading">
        <div>
          <p className="kicker">Buying ceiling</p>
          <h3 id="scenario-title">Set your target margin</h3>
        </div>
        <span>{verified ? "Verified fees" : "Your fee assumption"}</span>
      </div>
      <p className="scenario-intro">
        Start from {formatMoney(opportunity.market_price_minor, opportunity.currency)}, then choose
        the profit buffer you want to protect.{" "}
        {verified
          ? "The fee and risk deductions stay tied to this exact recommendation."
          : "No verified Jumia fee schedule is attached yet, so the marketplace fee uses your own assumption. Set it to the commission you actually pay in this category."}
      </p>

      {!verified ? (
        <div className="custom-margin fee-assumption">
          <label htmlFor={`fee-assumption-${opportunity.opportunity_score_id}`}>
            Jumia fee assumption
          </label>
          <div>
            <input
              id={`fee-assumption-${opportunity.opportunity_score_id}`}
              type="number"
              inputMode="decimal"
              min="0"
              max={MAX_FEE_ASSUMPTION_BPS / 100}
              step="0.1"
              value={feeDraft}
              onChange={(event) => changeFeeDraft(event.target.value)}
              aria-invalid={!feeDraftValid}
              aria-describedby={`fee-assumption-help-${opportunity.opportunity_score_id}`}
            />
            <span>%</span>
            <button
              type="button"
              disabled={feeAssumptionBps === DEFAULT_FEE_ASSUMPTION_BPS}
              onClick={() => changeFeeDraft(String(DEFAULT_FEE_ASSUMPTION_BPS / 100))}
            >
              Reset to {formatFeePercent(DEFAULT_FEE_ASSUMPTION_BPS)}
            </button>
          </div>
          <small id={`fee-assumption-help-${opportunity.opportunity_score_id}`}>
            {feeDraftValid
              ? `Applied as ${formatFeePercent(feeAssumptionBps)} of the selling price. Saved for this workspace on this device.`
              : `Enter a percentage from 0 to ${MAX_FEE_ASSUMPTION_BPS / 100}. Still using ${formatFeePercent(feeAssumptionBps)}.`}
          </small>
        </div>
      ) : null}

      <>
          <div className="margin-presets" aria-label="Suggested target margins">
            {[15, 20, 25, 30].map((percent) => (
              <button
                type="button"
                key={percent}
                className={Number(targetMargin) === percent ? "active" : ""}
                disabled={scenarioState === "loading"}
                onClick={() => void calculate(percent)}
              >
                {percent}%
              </button>
            ))}
          </div>
          <form className="custom-margin" onSubmit={submit}>
            <label htmlFor={`target-margin-${opportunity.opportunity_score_id}`}>Custom margin</label>
            <div>
              <input
                id={`target-margin-${opportunity.opportunity_score_id}`}
                type="number"
                inputMode="numeric"
                min="0"
                max="99"
                step="1"
                value={targetMargin}
                onChange={(event) => setTargetMargin(event.target.value)}
                aria-describedby="margin-help"
              />
              <span>%</span>
              <button type="submit" disabled={scenarioState === "loading"}>Calculate</button>
            </div>
            <small id="margin-help">Whole percentages from 0 to 99.</small>
          </form>

          {scenarioState === "loading" ? (
            <div className="scenario-loading" aria-live="polite">Recalculating the buying ceiling…</div>
          ) : null}
          {scenarioState === "error" ? (
            <div className="scenario-error" role="alert">
              <strong>Scenario could not be calculated</strong>
              <p>{scenarioError}</p>
            </div>
          ) : null}
          {scenarioState === "ready" && scenario ? (
            <div className="scenario-result" aria-live="polite">
              <div className="ceiling-result">
                <span>Keep your landed cost at or below</span>
                <strong>{formatMoney(scenario.maximum_landed_cost_minor, scenario.currency)}</strong>
                <p>
                  {scenario.feasible
                    ? `This protects a ${formatScore(scenario.target_margin_bps)} target margin at the observed selling price.`
                    : "The selected margin is not feasible at this selling price, even before inventory cost."}
                </p>
              </div>
              <div className="allocation-bar" aria-label="Observed price allocation">
                {allocation.map(([label, amount, className]) => (
                  <i
                    key={label}
                    className={className}
                    style={{ width: `${Math.max(0, amount / scenario.listing_price_minor) * 100}%` }}
                    title={`${label}: ${formatMoney(amount, scenario.currency)}`}
                  />
                ))}
              </div>
              <div className="allocation-list">
                {allocation.map(([label, amount, className]) => (
                  <div key={label}>
                    <i className={className} />
                    <span>{label}</span>
                    <strong>{formatMoney(amount, scenario.currency)}</strong>
                  </div>
                ))}
              </div>
              <details className="fee-details">
                <summary>Marketplace fee detail</summary>
                {scenario.applied_fees.map((fee) => (
                  <div key={fee.charge_type}>
                    <span>
                      {feeLabel(fee.charge_type)}
                      {fee.rate_bps === null ? "" : ` · ${formatFeePercent(fee.rate_bps)}`}
                    </span>
                    <strong>{formatMoney(fee.amount_minor, scenario.currency)}</strong>
                  </div>
                ))}
              </details>
              <LandedCostComparison
                key={`${scenario.target_margin_bps}-${verified ? "verified" : feeAssumptionBps}`}
                opportunity={opportunity}
                tenantId={tenantId}
                buyingScenario={scenario}
                feeAssumptionBps={verified ? null : feeAssumptionBps}
                landedCost={landedCost}
                onLandedCostChange={onLandedCostChange}
              />
              <small className="scenario-version">
                {verified
                  ? `Based on ${scenario.fee_rule_ids.length} verified fee rules · ${scenario.algorithm_version}`
                  : `Estimate using your ${formatFeePercent(feeAssumptionBps)} fee assumption, not a verified Jumia fee schedule · ${scenario.algorithm_version}`}
              </small>
            </div>
          ) : null}
      </>
    </section>
  );
}

type UploadStage =
  | "idle"
  | "fingerprinting"
  | "signing"
  | "uploading"
  | "verifying"
  | "done"
  | "error";

type UploadApiAsset = Omit<ListingImageAsset, "id"> & { image_asset_id: string };

const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_IMAGE_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

async function imageDigest(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

function imageAssetFromApi(asset: UploadApiAsset): ListingImageAsset {
  return {
    ...asset,
    id: asset.image_asset_id,
    source_image_asset_id: asset.source_image_asset_id ?? null,
    asset_role: asset.asset_role ?? "ORIGINAL",
    width_pixels: asset.width_pixels ?? null,
    height_pixels: asset.height_pixels ?? null,
    processing_profile: asset.processing_profile ?? null,
    processing_metadata: asset.processing_metadata ?? null,
  };
}

function ImageUploadPanel({
  listingProject,
  opportunity,
  session,
  onProjectImaging,
  onProjectDrafting,
}: {
  listingProject: ListingProject;
  opportunity: Opportunity;
  session: Session;
  onProjectImaging: () => void;
  onProjectDrafting: () => void;
}) {
  const [assets, setAssets] = useState<ListingImageAsset[]>([]);
  const [assetsState, setAssetsState] = useState<LoadState>("loading");
  const [file, setFile] = useState<File>();
  const [previewUrl, setPreviewUrl] = useState<string>();
  const [stage, setStage] = useState<UploadStage>("idle");
  const [message, setMessage] = useState<string>();
  const [processedImage, setProcessedImage] = useState<ProcessedListingImage>();
  const [processedPreviewUrl, setProcessedPreviewUrl] = useState<string>();
  const [processingSourceId, setProcessingSourceId] = useState<string>();
  const [processingStage, setProcessingStage] = useState<
    "idle" | "loading" | "processing" | "review" | "saving" | "done" | "error"
  >("idle");
  const [processingMessage, setProcessingMessage] = useState<string>();

  useEffect(() => {
    let active = true;
    void getSupabaseBrowserClient()
      .from("listing_image_assets")
      .select(
        "id,listing_project_id,opportunity_score_id,source_image_asset_id,asset_role,original_filename,content_type,size_bytes,content_sha256,width_pixels,height_pixels,processing_profile,processing_metadata,status,created_at,uploaded_at",
      )
      .eq("listing_project_id", listingProject.listing_project_id)
      .order("created_at", { ascending: true })
      .then((result) => {
        if (!active) return;
        if (result.error) {
          setMessage(result.error.message);
          setStage("error");
          setAssetsState("error");
          return;
        }
        setAssets((result.data ?? []) as ListingImageAsset[]);
        setAssetsState("ready");
      });
    return () => {
      active = false;
    };
  }, [listingProject.listing_project_id]);

  useEffect(
    () => () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    },
    [previewUrl],
  );

  useEffect(
    () => () => {
      if (processedPreviewUrl) URL.revokeObjectURL(processedPreviewUrl);
    },
    [processedPreviewUrl],
  );

  function chooseFile(selected: File | undefined) {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(undefined);
    setFile(undefined);
    setStage("idle");
    setMessage(undefined);
    if (!selected) return;
    if (!ACCEPTED_IMAGE_TYPES.has(selected.type)) {
      setStage("error");
      setMessage("Use a JPEG, PNG, or WebP image.");
      return;
    }
    if (selected.size < 1 || selected.size > MAX_IMAGE_BYTES) {
      setStage("error");
      setMessage("Choose an image between 1 byte and 10 MB.");
      return;
    }
    setFile(selected);
    setPreviewUrl(URL.createObjectURL(selected));
  }

  async function apiRequest<T>(body: object): Promise<T> {
    const response = await fetch("/api/images", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${session.access_token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
    const result = (await response.json().catch(() => ({}))) as T & { error?: string };
    if (!response.ok) {
      throw new Error(result.error ?? "Image storage is temporarily unavailable.");
    }
    return result;
  }

  async function uploadImage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || ["fingerprinting", "signing", "uploading", "verifying"].includes(stage)) {
      return;
    }
    try {
      setMessage(undefined);
      setStage("fingerprinting");
      const sha256 = await imageDigest(file);
      setStage("signing");
      const signed = await apiRequest<{
        asset: UploadApiAsset;
        alreadyUploaded: boolean;
        uploadUrl?: string;
      }>({
        action: "sign",
        listingProjectId: listingProject.listing_project_id,
        originalFilename: file.name,
        contentType: file.type,
        sizeBytes: file.size,
        sha256,
      });

      let completed = signed.asset;
      if (!signed.alreadyUploaded) {
        if (!signed.uploadUrl) throw new Error("The signed upload URL was not returned.");
        setStage("uploading");
        const upload = await fetch(signed.uploadUrl, {
          method: "PUT",
          headers: { "Content-Type": file.type },
          body: file,
        });
        if (!upload.ok) {
          throw new Error("R2 rejected the image. Try the upload again.");
        }
        setStage("verifying");
        const verified = await apiRequest<{ asset: UploadApiAsset }>({
          action: "complete",
          imageAssetId: signed.asset.image_asset_id,
        });
        completed = verified.asset;
      }

      const normalized = imageAssetFromApi(completed);
      setAssets((current) => [
        ...current.filter((asset) => asset.id !== normalized.id),
        normalized,
      ]);
      setStage("done");
      setMessage(
        signed.alreadyUploaded
          ? "This original was already retained."
          : "Original retained securely in R2.",
      );
      onProjectImaging();
    } catch (error) {
      setStage("error");
      setMessage(error instanceof Error ? error.message : "The image could not be uploaded.");
    }
  }

  async function prepareListingImage(asset: ListingImageAsset) {
    if (asset.asset_role !== "ORIGINAL" || asset.status !== "UPLOADED") return;
    if (processedPreviewUrl) URL.revokeObjectURL(processedPreviewUrl);
    setProcessedPreviewUrl(undefined);
    setProcessedImage(undefined);
    setProcessingSourceId(asset.id);
    setProcessingMessage(undefined);
    try {
      setProcessingStage("loading");
      const signed = await apiRequest<{ downloadUrl: string; contentType: string }>({
        action: "read",
        imageAssetId: asset.id,
      });
      const response = await fetch(signed.downloadUrl);
      if (!response.ok) {
        throw new Error("The private original could not be loaded from R2.");
      }
      setProcessingStage("processing");
      const result = await processListingImage(await response.blob());
      setProcessedImage(result);
      setProcessedPreviewUrl(URL.createObjectURL(result.blob));
      setProcessingStage("review");
      setProcessingMessage(result.metadata.quality.status === "REJECT"
        ? "Automated checks rejected this result. Discard it and use a clearer original."
        : result.metadata.quality.status === "WARNING"
          ? "Review the flagged item and the cutout edges before retaining this image."
          : "Automated checks passed. Review the cutout edges before retaining this image.");
    } catch (error) {
      setProcessingStage("error");
      setProcessingMessage(
        error instanceof Error ? error.message : "The listing image could not be prepared.",
      );
    }
  }

  async function retainProcessedImage() {
    if (!processedImage || !processingSourceId || processingStage === "saving"
      || processedImage.metadata.quality.status === "REJECT") return;
    try {
      setProcessingStage("saving");
      setProcessingMessage("Fingerprinting and retaining the approved derivative…");
      const sha256 = await imageDigest(processedImage.blob);
      const signed = await apiRequest<{
        asset: UploadApiAsset;
        alreadyUploaded: boolean;
        uploadUrl?: string;
      }>({
        action: "signProcessed",
        sourceImageAssetId: processingSourceId,
        sizeBytes: processedImage.blob.size,
        sha256,
        processingMetadata: processedImage.metadata,
      });
      let completed = signed.asset;
      if (!signed.alreadyUploaded) {
        if (!signed.uploadUrl) throw new Error("The derivative upload URL was not returned.");
        const upload = await fetch(signed.uploadUrl, {
          method: "PUT",
          headers: { "Content-Type": "image/jpeg" },
          body: processedImage.blob,
        });
        if (!upload.ok) throw new Error("R2 rejected the processed listing image.");
        const verified = await apiRequest<{ asset: UploadApiAsset }>({
          action: "complete",
          imageAssetId: signed.asset.image_asset_id,
        });
        completed = verified.asset;
      }
      const normalized = imageAssetFromApi(completed);
      setAssets((current) => [
        ...current.filter((asset) => asset.id !== normalized.id),
        normalized,
      ]);
      setProcessingStage("done");
      setProcessingMessage(
        signed.alreadyUploaded
          ? "This listing-ready derivative was already retained."
          : "Listing-ready 1500 × 1500 image retained in R2.",
      );
    } catch (error) {
      setProcessingStage("error");
      setProcessingMessage(
        error instanceof Error ? error.message : "The processed image could not be retained.",
      );
    }
  }

  function discardProcessedPreview() {
    if (processedPreviewUrl) URL.revokeObjectURL(processedPreviewUrl);
    setProcessedPreviewUrl(undefined);
    setProcessedImage(undefined);
    setProcessingSourceId(undefined);
    setProcessingStage("idle");
    setProcessingMessage(undefined);
  }

  const busy = ["fingerprinting", "signing", "uploading", "verifying"].includes(stage);
  const processingBusy = ["loading", "processing", "saving"].includes(processingStage);
  const originals = assets.filter((asset) => asset.asset_role === "ORIGINAL");
  const processedAssets = assets.filter((asset) => asset.asset_role === "PROCESSED");
  const hasQualityCheckedImage = processedAssets.some(isDraftReadyImage);
  const stageLabel: Record<UploadStage, string> = {
    idle: "Ready for an original",
    fingerprinting: "Fingerprinting locally…",
    signing: "Securing a private upload…",
    uploading: "Uploading original to R2…",
    verifying: "Verifying stored object…",
    done: "Original retained",
    error: "Upload needs attention",
  };

  return (
    <section
      className="image-upload-panel"
      aria-labelledby={`image-upload-${listingProject.listing_project_id}`}
    >
      <div className="image-upload-heading">
        <div>
          <p className="kicker">Original photography</p>
          <h5 id={`image-upload-${listingProject.listing_project_id}`}>
            Add the first product image.
          </h5>
        </div>
        <span>{originals.length} original · {processedAssets.length} ready</span>
      </div>
      <p className="image-upload-explainer">
        JPEG, PNG or WebP · 10 MB maximum. The original stays private and is preserved before any
        cleanup.
      </p>
      <form className="image-upload-form" onSubmit={(event) => void uploadImage(event)}>
        <label className={`image-dropzone ${file ? "selected" : ""}`}>
          <input
            type="file"
            accept="image/jpeg,image/png,image/webp"
            disabled={busy}
            onChange={(event) => chooseFile(event.target.files?.[0])}
          />
          {previewUrl ? (
            // This preview is a local object URL; private R2 originals are never made public.
            // eslint-disable-next-line @next/next/no-img-element
            <img src={previewUrl} alt="Preview of selected product original" />
          ) : (
            <span className="image-dropzone-mark" aria-hidden="true">+</span>
          )}
          <span>
            <strong>{file ? file.name : "Choose a product photo"}</strong>
            <small>
              {file
                ? `${(file.size / 1024 / 1024).toFixed(2)} MB · choose another`
                : "Tap to browse this device"}
            </small>
          </span>
        </label>
        <div className="image-upload-actions">
          <span className={`upload-stage ${stage}`} role="status" aria-live="polite">
            {stageLabel[stage]}
          </span>
          <button type="submit" disabled={!file || busy}>
            {busy ? "Working…" : "Retain original"}
          </button>
        </div>
      </form>
      {message ? (
        <p
          className={stage === "error" ? "workflow-error" : "workflow-message"}
          role={stage === "error" ? "alert" : "status"}
        >
          {message}
        </p>
      ) : null}
      {assetsState === "loading" ? (
        <p className="project-feedback">Reading retained originals…</p>
      ) : null}
      {originals.length > 0 ? (
        <ul className="image-asset-list" aria-label="Retained original images">
          {originals.map((asset) => (
            <li className="original-asset" key={asset.id}>
              <span aria-hidden="true">IMG</span>
              <div>
                <strong>{asset.original_filename}</strong>
                <small>
                  {(asset.size_bytes / 1024 / 1024).toFixed(2)} MB ·{" "}
                  {asset.status === "UPLOADED" ? "verified in R2" : "upload pending"}
                </small>
              </div>
              <i>{asset.content_sha256.slice(0, 8)}</i>
              <button
                type="button"
                disabled={asset.status !== "UPLOADED" || processingBusy}
                onClick={() => void prepareListingImage(asset)}
              >
                {processingBusy && processingSourceId === asset.id
                  ? "Preparing…"
                  : processedAssets.some((item) => item.source_image_asset_id === asset.id)
                    ? "Prepare again"
                    : "Prepare 1500²"}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {processingStage !== "idle" ? (
        <div className={`processing-workbench ${processingStage} ${processedImage ? `quality-${processedImage.metadata.quality.status.toLowerCase()}` : ""}`}>
          <div className="processing-workbench-heading">
            <div>
              <p className="kicker">Local image bench</p>
              <h6>
                {processingStage === "loading"
                  ? "Opening the private original…"
                  : processingStage === "processing"
                    ? "Separating subject from backdrop…"
                    : "Review the white-canvas result."}
              </h6>
            </div>
            <span>On this device</span>
          </div>
          {processingBusy && !processedPreviewUrl ? (
            <div className="processing-progress" role="status" aria-live="polite">
              <i aria-hidden="true" />
              <span>
                <strong>{processingStage === "loading" ? "Decrypting the route" : "Building 2.25 million pixels"}</strong>
                <small>Keep this sheet open while the browser works.</small>
              </span>
            </div>
          ) : null}
          {processedPreviewUrl && processedImage ? (
            <div className="processed-review">
              <div className="processed-preview-frame">
                {/* This is the local derivative awaiting explicit retention. */}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={processedPreviewUrl} alt="Processed product on a pure-white square canvas" />
                <span>{LISTING_IMAGE_SIZE} × {LISTING_IMAGE_SIZE}</span>
              </div>
              <div className="processing-facts">
                <div><span>Output</span><strong>JPEG · pure white</strong></div>
                <div><span>Backdrop removed</span><strong>{Math.round(processedImage.metadata.removedPixelBps / 100)}%</strong></div>
                <div><span>Privacy</span><strong>Processed locally</strong></div>
              </div>
              <ImageQualityPanel report={processedImage.metadata.quality} />
              <p>
                Edge cleanup works best against a plain, contrasting backdrop. Zoom in visually:
                fine cables, translucent pieces and similarly coloured backgrounds may need a new
                source photo.
              </p>
              <div className="processed-review-actions">
                <button
                  type="button"
                  disabled={processingStage === "saving"}
                  onClick={discardProcessedPreview}
                >
                  {processingStage === "done" ? "Close preview" : "Discard preview"}
                </button>
                <button
                  type="button"
                  disabled={processingStage === "saving" || processingStage === "done"
                    || processedImage.metadata.quality.status === "REJECT"}
                  onClick={() => void retainProcessedImage()}
                >
                  {processingStage === "saving"
                    ? "Retaining…"
                    : processingStage === "done"
                      ? "Retained"
                      : processedImage.metadata.quality.status === "REJECT"
                        ? "Blocked by quality checks"
                        : processedImage.metadata.quality.status === "WARNING"
                          ? "Approve warning & retain"
                          : "Approve & retain"}
                </button>
              </div>
            </div>
          ) : null}
          {processingMessage ? (
            <p
              className={processingStage === "error" ? "workflow-error" : "workflow-message"}
              role={processingStage === "error" ? "alert" : "status"}
            >
              {processingMessage}
            </p>
          ) : null}
        </div>
      ) : null}
      {processedAssets.length > 0 ? (
        <div className="processed-asset-register">
          <p className="kicker">Listing-ready register</p>
          <ul aria-label="Listing-ready processed images">
            {processedAssets.map((asset) => (
              <li key={asset.id}>
                <span aria-hidden="true">✓</span>
                <div><strong>{asset.original_filename}</strong><small>{asset.width_pixels} × {asset.height_pixels} · white canvas retained</small></div>
                <i>{asset.content_sha256.slice(0, 8)}</i>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ListingDraftPanel
        key={listingProject.listing_project_id}
        listingProject={listingProject}
        opportunity={opportunity}
        hasQualityCheckedImage={hasQualityCheckedImage}
        onProjectDrafting={onProjectDrafting}
      />
    </section>
  );
}

function OpportunityDetail({
  opportunity,
  workspace,
  session,
  onClose,
  onSavedChange,
  feeAssumptionBps,
  onFeeAssumptionChange,
}: {
  opportunity: Opportunity;
  workspace: Workspace;
  session: Session;
  onClose: () => void;
  onSavedChange: (scoreId: string, saved: boolean, status: SourcingStatus | null) => void;
  feeAssumptionBps: number;
  onFeeAssumptionChange: (feeBps: number) => void;
}) {
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [historyState, setHistoryState] = useState<LoadState>("loading");
  const [workflow, setWorkflow] = useState<SavedOpportunityWorkflow | null>();
  const [workflowState, setWorkflowState] = useState<LoadState>("loading");
  const [landedCostDraft, setLandedCostDraft] = useState("");
  const [notesDraft, setNotesDraft] = useState("");
  const [workflowMessage, setWorkflowMessage] = useState<string>();
  const [workflowError, setWorkflowError] = useState<string>();
  const [listingProject, setListingProject] = useState<ListingProject | null>();
  const [projectState, setProjectState] = useState<LoadState>("loading");
  const [projectBusy, setProjectBusy] = useState(false);
  const [projectError, setProjectError] = useState<string>();
  const [saveBusy, setSaveBusy] = useState(false);
  const [actionError, setActionError] = useState<string>();

  useEffect(() => {
    let active = true;
    const client = getSupabaseBrowserClient();
    void client
      .rpc("get_tenant_opportunity_history", {
        selected_tenant_id: workspace.id,
        selected_score_id: opportunity.opportunity_score_id,
      })
      .then((result) => {
        if (!active) return;
        if (result.error) {
          setActionError(result.error.message);
          setHistoryState("error");
          return;
        }
        setHistory((result.data ?? []) as HistoryPoint[]);
        setHistoryState("ready");
      });
    return () => {
      active = false;
    };
  }, [opportunity.opportunity_score_id, workspace.id]);

  useEffect(() => {
    let active = true;
    void getSupabaseBrowserClient()
      .from("listing_projects")
      .select(
        "id,tenant_id,saved_opportunity_id,opportunity_score_id,status,created_at,updated_at",
      )
      .eq("tenant_id", workspace.id)
      .eq("opportunity_score_id", opportunity.opportunity_score_id)
      .maybeSingle()
      .then((result) => {
        if (!active) return;
        if (result.error) {
          setProjectError(result.error.message);
          setProjectState("error");
          return;
        }
        const row = result.data;
        setListingProject(
          row
            ? ({
                ...row,
                listing_project_id: row.id,
              } as ListingProject)
            : null,
        );
        setProjectState("ready");
      });
    return () => {
      active = false;
    };
  }, [opportunity.opportunity_score_id, workspace.id]);

  useEffect(() => {
    let active = true;
    void getSupabaseBrowserClient()
      .from("saved_opportunities")
      .select("id,opportunity_score_id,status,landed_cost_minor,notes,updated_at")
      .eq("tenant_id", workspace.id)
      .eq("opportunity_score_id", opportunity.opportunity_score_id)
      .maybeSingle()
      .then((result) => {
        if (!active) return;
        if (result.error) {
          setWorkflowError(result.error.message);
          setWorkflowState("error");
          return;
        }
        const savedWorkflow = result.data as SavedOpportunityWorkflow | null;
        setWorkflow(savedWorkflow);
        setLandedCostDraft((current) =>
          current
          || (savedWorkflow?.landed_cost_minor === null
            || savedWorkflow?.landed_cost_minor === undefined
            ? ""
            : String(savedWorkflow.landed_cost_minor / 100)),
        );
        setNotesDraft(savedWorkflow?.notes ?? "");
        setWorkflowState("ready");
      });
    return () => {
      active = false;
    };
  }, [opportunity.opportunity_score_id, workspace.id]);

  useEffect(() => {
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose]);

  async function toggleSaved() {
    if (
      workflow
      && !window.confirm(
        `Remove this tracked opportunity? Its landed cost, notes, sourcing status${listingProject ? " and listing workspace" : ""} will be deleted.`,
      )
    ) {
      return;
    }
    setSaveBusy(true);
    setActionError(undefined);
    setWorkflowError(undefined);
    const client = getSupabaseBrowserClient();
    const result = workflow
      ? await client
          .from("saved_opportunities")
          .delete()
          .eq("id", workflow.id)
          .eq("tenant_id", workspace.id)
      : await client
          .from("saved_opportunities")
          .insert({
            tenant_id: workspace.id,
            opportunity_score_id: opportunity.opportunity_score_id,
            created_by: session.user.id,
            status: "SAVED",
          })
          .select("id,opportunity_score_id,status,landed_cost_minor,notes,updated_at")
          .single();
    if (result.error) {
      setActionError(result.error.message);
      setWorkflowError(result.error.message);
    } else {
      const savedWorkflow = workflow
        ? null
        : (result.data as SavedOpportunityWorkflow);
      setWorkflow(savedWorkflow);
      setWorkflowMessage(savedWorkflow ? "Tracker started." : undefined);
      if (!savedWorkflow) {
        setLandedCostDraft("");
        setNotesDraft("");
        setListingProject(null);
      }
      onSavedChange(
        opportunity.opportunity_score_id,
        savedWorkflow !== null,
        savedWorkflow?.status ?? null,
      );
    }
    setSaveBusy(false);
  }

  async function startListingProject() {
    if (!workflow || projectBusy) return;
    setProjectBusy(true);
    setProjectError(undefined);
    const result = await getSupabaseBrowserClient().rpc("start_tenant_listing_project", {
      selected_tenant_id: workspace.id,
      selected_saved_opportunity_id: workflow.id,
    });
    if (result.error || !result.data?.[0]) {
      setProjectError(result.error?.message ?? "The listing workspace could not be started.");
    } else {
      setListingProject(result.data[0] as ListingProject);
      setProjectState("ready");
    }
    setProjectBusy(false);
  }

  async function updateSourcingStatus(status: SourcingStatus) {
    if (!workflow || saveBusy) return;
    const previousWorkflow = workflow;
    setWorkflow({ ...workflow, status });
    setWorkflowMessage(undefined);
    setWorkflowError(undefined);
    setSaveBusy(true);
    const result = await getSupabaseBrowserClient()
      .from("saved_opportunities")
      .update({ status })
      .eq("id", workflow.id)
      .eq("tenant_id", workspace.id)
      .select("id,opportunity_score_id,status,landed_cost_minor,notes,updated_at")
      .single();
    if (result.error) {
      setWorkflow(previousWorkflow);
      setWorkflowError(result.error.message);
    } else {
      const updated = result.data as SavedOpportunityWorkflow;
      setWorkflow(updated);
      setWorkflowMessage(`Status updated to ${sourcingStatusLabel(updated.status)}.`);
      onSavedChange(opportunity.opportunity_score_id, true, updated.status);
    }
    setSaveBusy(false);
  }

  async function saveSourcingDetails(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workflow || saveBusy) return;
    const majorUnits = landedCostDraft === "" ? null : Number(landedCostDraft);
    if (
      majorUnits !== null
      && (!Number.isFinite(majorUnits) || majorUnits < 0 || majorUnits > 100_000_000)
    ) {
      setWorkflowError("Enter a landed cost from 0 to 100,000,000, or leave it blank.");
      return;
    }
    const normalizedNotes = notesDraft.trim();
    if (normalizedNotes.length > 1_000) {
      setWorkflowError("Keep sourcing notes to 1,000 characters or fewer.");
      return;
    }

    setSaveBusy(true);
    setWorkflowError(undefined);
    setWorkflowMessage(undefined);
    const result = await getSupabaseBrowserClient()
      .from("saved_opportunities")
      .update({
        landed_cost_minor: majorUnits === null ? null : Math.round(majorUnits * 100),
        notes: normalizedNotes || null,
      })
      .eq("id", workflow.id)
      .eq("tenant_id", workspace.id)
      .select("id,opportunity_score_id,status,landed_cost_minor,notes,updated_at")
      .single();
    if (result.error) {
      setWorkflowError(result.error.message);
    } else {
      const updated = result.data as SavedOpportunityWorkflow;
      setWorkflow(updated);
      setWorkflowMessage("Sourcing details saved.");
      onSavedChange(opportunity.opportunity_score_id, true, updated.status);
    }
    setSaveBusy(false);
  }

  const firstPoint = history[0];
  const lastPoint = history.at(-1);
  const reviewChange =
    firstPoint?.review_count != null && lastPoint?.review_count != null
      ? lastPoint.review_count - firstPoint.review_count
      : null;

  return (
    <div className="detail-scrim" role="presentation" onMouseDown={onClose}>
      <aside
        className="detail-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="detail-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="detail-topline">
          <span>{opportunity.category_name}</span>
          <button type="button" onClick={onClose} aria-label="Close product history">
            Close ×
          </button>
        </div>
        <div className="detail-title-row">
          <div>
            <p className="kicker">Evidence file / {opportunity.score_date}</p>
            <h2 id="detail-title">{opportunity.title}</h2>
          </div>
          <ScoreRing value={opportunity.weighted_score_bps} />
        </div>

        <section className="price-ledger" aria-label="Price and buying-cost summary">
          <div>
            <span>Observed market price</span>
            <strong>{formatMoney(opportunity.market_price_minor, opportunity.currency)}</strong>
          </div>
          <div>
            <span>14-day range</span>
            <strong>
              {opportunity.price_min_minor === null || opportunity.price_max_minor === null
                ? "Range unavailable"
                : `${formatMoney(opportunity.price_min_minor, opportunity.currency)} — ${formatMoney(opportunity.price_max_minor, opportunity.currency)}`}
            </strong>
          </div>
          <div className="acid-cell">
            <span>
              {opportunity.maximum_landed_cost_minor === null
                ? "Estimated maximum landed cost"
                : "Maximum landed cost"}
            </span>
            <strong>
              {formatMoney(
                opportunity.maximum_landed_cost_minor
                  ?? estimateBuyingScenario(
                    opportunity,
                    opportunity.target_margin_bps,
                    feeAssumptionBps,
                  ).maximum_landed_cost_minor,
                opportunity.currency,
              )}
            </strong>
            <small>
              At {formatScore(opportunity.target_margin_bps)} target margin
              {opportunity.maximum_landed_cost_minor === null
                ? ` · ${formatFeePercent(feeAssumptionBps)} fee assumption`
                : ""}
            </small>
          </div>
        </section>

        <BuyingScenarioPanel
          opportunity={opportunity}
          tenantId={workspace.id}
          landedCost={landedCostDraft}
          onLandedCostChange={setLandedCostDraft}
          feeAssumptionBps={feeAssumptionBps}
          onFeeAssumptionChange={onFeeAssumptionChange}
        />

        <section className="sourcing-section" aria-labelledby="sourcing-title">
          <div className="detail-section-heading">
            <div>
              <p className="kicker">Decision trail</p>
              <h3 id="sourcing-title">Sourcing tracker</h3>
            </div>
            <span>Exact score retained</span>
          </div>
          {workflowState === "loading" ? (
            <div className="workflow-loading" aria-live="polite">Reading sourcing status…</div>
          ) : null}
          {workflowState === "error" ? (
            <div className="comparison-error" role="alert">{workflowError}</div>
          ) : null}
          {workflowState === "ready" && !workflow ? (
            <div className="workflow-empty">
              <span aria-hidden="true">01</span>
              <div>
                <strong>Save this evidence file to start tracking.</strong>
                <p>
                  The tracker keeps this exact recommendation—not a later score—and gives your
                  team one place for the quote, notes and sourcing stage.
                </p>
                <button type="button" disabled={saveBusy} onClick={() => void toggleSaved()}>
                  {saveBusy ? "Starting tracker…" : "Save and start tracker"}
                </button>
                {workflowError ? <p className="workflow-error" role="alert">{workflowError}</p> : null}
              </div>
            </div>
          ) : null}
          {workflowState === "ready" && workflow ? (
            <div className="workflow-card">
              {workflow.status === "DISMISSED" ? (
                <div className="dismissed-state">
                  <div>
                    <span>Set aside</span>
                    <strong>This opportunity is dismissed.</strong>
                  </div>
                  <button type="button" disabled={saveBusy} onClick={() => void updateSourcingStatus("SAVED")}>
                    Return to saved
                  </button>
                </div>
              ) : (
                <ol className="status-track" aria-label="Sourcing progress">
                  {SOURCING_STEPS.map((step, index) => {
                    const currentIndex = SOURCING_STEPS.findIndex(
                      (item) => item.status === workflow.status,
                    );
                    return (
                      <li
                        key={step.status}
                        className={index < currentIndex ? "complete" : index === currentIndex ? "current" : ""}
                      >
                        <button
                          type="button"
                          disabled={saveBusy}
                          aria-current={index === currentIndex ? "step" : undefined}
                          onClick={() => void updateSourcingStatus(step.status)}
                        >
                          <span>{index < currentIndex ? "✓" : String(index + 1).padStart(2, "0")}</span>
                          <strong>{step.label}</strong>
                        </button>
                      </li>
                    );
                  })}
                </ol>
              )}
              <form className="sourcing-details" onSubmit={saveSourcingDetails}>
                <div className="sourcing-cost-field">
                  <label htmlFor={`saved-landed-cost-${opportunity.opportunity_score_id}`}>
                    Working landed cost
                  </label>
                  <div>
                    <span>{opportunity.currency}</span>
                    <input
                      id={`saved-landed-cost-${opportunity.opportunity_score_id}`}
                      type="number"
                      inputMode="decimal"
                      min="0"
                      max="100000000"
                      step="0.01"
                      placeholder="Not confirmed"
                      value={landedCostDraft}
                      onChange={(event) => setLandedCostDraft(event.target.value)}
                    />
                  </div>
                  <small>A quote tested above is copied here for review before saving.</small>
                </div>
                <div className="sourcing-notes-field">
                  <label htmlFor={`sourcing-notes-${opportunity.opportunity_score_id}`}>
                    Sourcing notes
                  </label>
                  <textarea
                    id={`sourcing-notes-${opportunity.opportunity_score_id}`}
                    maxLength={1_000}
                    rows={4}
                    placeholder="Supplier, lead time, minimum order, follow-up…"
                    value={notesDraft}
                    onChange={(event) => setNotesDraft(event.target.value)}
                  />
                  <small>{notesDraft.length} / 1,000</small>
                </div>
                <div className="workflow-form-actions">
                  <button type="submit" disabled={saveBusy}>
                    {saveBusy ? "Saving…" : "Save sourcing details"}
                  </button>
                  {workflow.status !== "DISMISSED" ? (
                    <button type="button" disabled={saveBusy} onClick={() => void updateSourcingStatus("DISMISSED")}>
                      Dismiss opportunity
                    </button>
                  ) : null}
                </div>
              </form>
              <footer>
                <span>Recommendation {workflow.opportunity_score_id.slice(0, 8)}… retained</span>
                <span>Updated {new Intl.DateTimeFormat("en-KE", { dateStyle: "medium", timeStyle: "short" }).format(new Date(workflow.updated_at))}</span>
              </footer>
              {workflowMessage ? <p className="workflow-message" role="status">{workflowMessage}</p> : null}
              {workflowError ? <p className="workflow-error" role="alert">{workflowError}</p> : null}
            </div>
          ) : null}
          {workflowState === "ready" && workflow ? (
            <div className={`listing-handoff ${listingProject ? "started" : ""}`}>
              <div className="identity-seal" aria-hidden="true">ID</div>
              <div className="listing-handoff-copy">
                <div>
                  <p className="kicker">Listing handoff</p>
                  <h4>{listingProject ? "Product identity locked." : "Carry this product forward."}</h4>
                </div>
                <p>
                  {listingProject
                    ? "Every image and listing draft created next will belong to this workspace and its original recommendation."
                    : "Start one listing workspace from this tracked decision. The recommendation—not the photo—will remain the product identity."}
                </p>
                <ol className="identity-chain" aria-label="Recommendation identity chain">
                  <li className="complete"><span>01</span><strong>Recommendation</strong><small>Locked</small></li>
                  <li className="complete"><span>02</span><strong>Sourcing</strong><small>Linked</small></li>
                  <li className={listingProject?.status === "DRAFTING" ? "complete" : listingProject ? "current" : ""}>
                    <span>03</span><strong>Images</strong><small>{listingProject?.status === "DRAFTING" ? "Ready" : listingProject ? "In progress" : "Next"}</small>
                  </li>
                  <li className={listingProject?.status === "DRAFTING" ? "current" : ""}>
                    <span>04</span><strong>Listing</strong><small>{listingProject?.status === "DRAFTING" ? "Drafting" : "Follows"}</small>
                  </li>
                </ol>
                {projectState === "loading" ? (
                  <p className="project-feedback" aria-live="polite">Checking for a listing workspace…</p>
                ) : null}
                {projectState === "ready" && !listingProject ? (
                  <button
                    className="start-listing-button"
                    type="button"
                    disabled={projectBusy || workflow.status === "DISMISSED"}
                    onClick={() => void startListingProject()}
                  >
                    {projectBusy
                      ? "Locking identity…"
                      : workflow.status === "DISMISSED"
                        ? "Restore before continuing"
                        : "Start listing workspace"}
                  </button>
                ) : null}
                {listingProject ? (
                  <>
                    <div className="project-identity">
                      <div><span>Workspace</span><strong>{listingProject.listing_project_id.slice(0, 8)}…</strong></div>
                      <div><span>Recommendation</span><strong>{listingProject.opportunity_score_id.slice(0, 8)}…</strong></div>
                      <div><span>Status</span><strong>{sentenceCase(listingProject.status)}</strong></div>
                    </div>
                    <ImageUploadPanel
                      listingProject={listingProject}
                      session={session}
                      opportunity={opportunity}
                      onProjectImaging={() =>
                        setListingProject((current) =>
                          current && current.status === "STARTED"
                            ? { ...current, status: "IMAGING" }
                            : current,
                        )
                      }
                      onProjectDrafting={() =>
                        setListingProject((current) =>
                          current && ["STARTED", "IMAGING"].includes(current.status)
                            ? { ...current, status: "DRAFTING" }
                            : current,
                        )
                      }
                    />
                  </>
                ) : null}
                {projectError ? <p className="workflow-error" role="alert">{projectError}</p> : null}
              </div>
            </div>
          ) : null}
        </section>

        <section className="history-section">
          <div className="detail-section-heading">
            <div>
              <p className="kicker">Product history</p>
              <h3>Daily price trail</h3>
            </div>
            <span>{history.length} observed days</span>
          </div>
          {historyState === "loading" ? (
            <div className="history-loading" aria-live="polite">Reading daily observations…</div>
          ) : (
            <HistoryPlot points={history} currency={opportunity.currency} />
          )}
          <div className="history-facts">
            <div><span>Review movement</span><strong>{reviewChange === null ? "—" : `${reviewChange >= 0 ? "+" : ""}${reviewChange}`}</strong></div>
            <div><span>Latest category position</span><strong>{lastPoint?.category_position ? `#${lastPoint.category_position}` : "—"}</strong></div>
            <div><span>Latest stock signal</span><strong>{sentenceCase(lastPoint?.stock_status ?? null)}</strong></div>
          </div>
        </section>

        <section className="score-breakdown">
          <div className="detail-section-heading">
            <div>
              <p className="kicker">Why it ranks</p>
              <h3>Signal breakdown</h3>
            </div>
            <span>{sentenceCase(opportunity.confidence_grade)} confidence</span>
          </div>
          <div className="component-grid">
            {[
              ["Demand", opportunity.demand_score_bps],
              ["Margin headroom", opportunity.margin_headroom_score_bps],
              ["Competition", opportunity.competition_score_bps],
              ["Freshness", opportunity.freshness_score_bps],
            ].map(([label, value]) => (
              <div key={String(label)}>
                <span>{label}</span>
                <strong>{formatScore(value as number | null)}</strong>
                <i style={{ width: value === null ? "0%" : `${Number(value) / 100}%` }} />
              </div>
            ))}
          </div>
          {opportunity.explanations.length > 0 ? (
            <ul className="explanation-list">
              {opportunity.explanations.slice(0, 4).map((explanation, index) => (
                <li key={`${explanation.component ?? "signal"}-${index}`}>
                  <span>{String(index + 1).padStart(2, "0")}</span>
                  <p>{explanationText(explanation)}</p>
                </li>
              ))}
            </ul>
          ) : null}
        </section>

        {opportunity.warnings.length > 0 ? (
          <div className="warning-note">
            <strong>Read before sourcing</strong>
            <p>{opportunity.warnings.map((warning) => warning.message).filter(Boolean).join(" ")}</p>
          </div>
        ) : null}
        {actionError ? <p className="form-error detail-error">{actionError}</p> : null}

        <div className="detail-actions">
          <a href={opportunity.canonical_url} target="_blank" rel="noreferrer">
            View source ↗
          </a>
          <button
            type="button"
            disabled={saveBusy || workflowState !== "ready"}
            onClick={() => void toggleSaved()}
          >
            {saveBusy ? "Updating…" : workflow ? "Remove from saved" : "Save opportunity"}
          </button>
        </div>
      </aside>
    </div>
  );
}

function PreparingState({ preferences }: { preferences: Preference[] }) {
  const categoryMap = new Map(RESEARCH_CATEGORIES.map((category) => [category.key, category]));
  return (
    <section className="preparing-state">
      <div className="preparing-visual" aria-hidden="true">
        <span>14</span>
        <i /><i /><i /><i /><i /><i /><i />
      </div>
      <div>
        <p className="kicker">Shortlist preparing</p>
        <h2>Good signals need a little history.</h2>
        <p>
          Collection is active. Products appear here automatically only after a complete 14-day
          evidence window and a verified fee rule make the recommendation safe to publish.
        </p>
        <div className="preparing-categories">
          {preferences.map((preference) => (
            <span key={preference.category_key}>
              <i className={categoryMap.get(preference.category_key)?.accent} />
              {preference.category_name}
            </span>
          ))}
        </div>
        <small>No action is required. Keep this page bookmarked and check back after the next daily run.</small>
      </div>
    </section>
  );
}

export function ResearchDesk({ workspace, preferences, session }: ResearchDeskProps) {
  const [items, setItems] = useState<Opportunity[]>([]);
  const [trackedItems, setTrackedItems] = useState<Opportunity[]>([]);
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [loadError, setLoadError] = useState<string>();
  const [activeCategory, setActiveCategory] = useState("all");
  const [selected, setSelected] = useState<Opportunity>();
  const [feeAssumptionBps, setFeeAssumptionBps] = useState(() => loadFeeAssumption(workspace.id));

  function changeFeeAssumption(feeBps: number) {
    setFeeAssumptionBps(feeBps);
    storeFeeAssumption(workspace.id, feeBps);
  }

  const refresh = useCallback(async () => {
    setLoadState("loading");
    setLoadError(undefined);
    try {
      const data = await loadResearchData(getSupabaseBrowserClient(), workspace.id);
      setItems(data.opportunities);
      setTrackedItems(data.tracked);
      setLoadState("ready");
    } catch (caught) {
      setLoadError(caught instanceof Error ? caught.message : "The shortlist could not be read.");
      setLoadState("error");
    }
  }, [workspace.id]);

  useEffect(() => {
    let active = true;
    void loadResearchData(getSupabaseBrowserClient(), workspace.id)
      .then((data) => {
        if (!active) return;
        setItems(data.opportunities);
        setTrackedItems(data.tracked);
        if (data.opportunities.length === 0 && data.tracked.length > 0) {
          setActiveCategory("tracked");
        }
        setLoadState("ready");
      })
      .catch((caught: unknown) => {
        if (!active) return;
        setLoadError(caught instanceof Error ? caught.message : "The shortlist could not be read.");
        setLoadState("error");
      });
    return () => {
      active = false;
    };
  }, [workspace.id]);

  const visibleItems = useMemo(
    () => {
      if (activeCategory === "tracked") return trackedItems;
      return activeCategory === "all"
        ? items
        : items.filter((item) => item.category_key === activeCategory);
    },
    [activeCategory, items, trackedItems],
  );
  const savedCount = trackedItems.length;

  function updateSaved(scoreId: string, saved: boolean, status: SourcingStatus | null) {
    setItems((current) =>
      current.map((item) =>
        item.opportunity_score_id === scoreId ? { ...item, saved, sourcing_status: status } : item,
      ),
    );
    setSelected((current) =>
      current?.opportunity_score_id === scoreId
        ? { ...current, saved, sourcing_status: status }
        : current,
    );
    setTrackedItems((current) => {
      if (!saved) return current.filter((item) => item.opportunity_score_id !== scoreId);
      const candidate =
        current.find((item) => item.opportunity_score_id === scoreId)
        ?? items.find((item) => item.opportunity_score_id === scoreId)
        ?? selected;
      if (!candidate) return current;
      const updated = { ...candidate, saved: true, sourcing_status: status };
      return [updated, ...current.filter((item) => item.opportunity_score_id !== scoreId)];
    });
  }

  return (
    <main className="research-shell">
      <section className="research-heading">
        <div>
          <p className="kicker">{workspace.name} / market desk</p>
          <h1>Products worth a closer look.</h1>
          <p>Ranked evidence for sourcing decisions—not estimated sales or guaranteed outcomes.</p>
        </div>
        <div className="desk-stamp">
          <span>{items.length.toString().padStart(2, "0")}</span>
          <p>publishable<br />signals</p>
          <small>{savedCount} tracked</small>
        </div>
      </section>

      <nav className="category-filter" aria-label="Filter shortlist by market">
        <button
          type="button"
          className={activeCategory === "all" ? "active" : ""}
          onClick={() => setActiveCategory("all")}
        >
          All markets <span>{items.length}</span>
        </button>
        <button
          type="button"
          className={activeCategory === "tracked" ? "active" : ""}
          onClick={() => setActiveCategory("tracked")}
        >
          Tracked <span>{trackedItems.length}</span>
        </button>
        {preferences.map((preference) => (
          <button
            type="button"
            key={preference.category_key}
            className={activeCategory === preference.category_key ? "active" : ""}
            onClick={() => setActiveCategory(preference.category_key)}
          >
            {preference.category_name}
            <span>{items.filter((item) => item.category_key === preference.category_key).length}</span>
          </button>
        ))}
      </nav>

      {loadState === "loading" ? (
        <section className="shortlist-loading" aria-live="polite">
          <span /><span /><span />
          <p>Reading the latest evidence…</p>
        </section>
      ) : null}
      {loadState === "error" ? (
        <section className="desk-error">
          <p className="kicker">Shortlist unavailable</p>
          <h2>The evidence desk could not be opened.</h2>
          <p>{loadError}</p>
          <button type="button" onClick={() => void refresh()}>Try again</button>
        </section>
      ) : null}
      {loadState === "ready" && items.length === 0 && trackedItems.length === 0 ? (
        <PreparingState preferences={preferences} />
      ) : null}
      {loadState === "ready" && (items.length > 0 || trackedItems.length > 0) ? (
        <section className="shortlist" aria-label="Opportunity shortlist">
          <div className="shortlist-labels" aria-hidden="true">
            <span>Rank / product</span><span>Market evidence</span><span>Score</span>
          </div>
          {visibleItems.map((opportunity, index) => (
            <article className="opportunity-card" key={opportunity.opportunity_score_id}>
              <button className="opportunity-open" type="button" onClick={() => setSelected(opportunity)}>
                <span className="opportunity-rank">{String(index + 1).padStart(2, "0")}</span>
                <span className="opportunity-copy">
                  <small>{opportunity.category_name}</small>
                  <strong>{opportunity.title}</strong>
                  <em>
                    {relativeFreshness(opportunity.latest_observed_at)} · {sentenceCase(opportunity.confidence_grade)} confidence
                    {opportunity.sourcing_status ? ` · ${sourcingStatusLabel(opportunity.sourcing_status)}` : ""}
                  </em>
                </span>
                <span className="opportunity-market">
                  <small>Observed price</small>
                  <strong>{formatMoney(opportunity.market_price_minor, opportunity.currency)}</strong>
                  <em>{opportunity.review_growth_delta === null ? "Review movement unavailable" : `+${opportunity.review_growth_delta} reviews / 14d`}</em>
                </span>
                <ScoreRing value={opportunity.weighted_score_bps} />
              </button>
              <button
                className={`quick-save ${opportunity.saved ? "saved" : ""}`}
                type="button"
                aria-label={opportunity.saved ? `${sourcingStatusLabel(opportunity.sourcing_status ?? "SAVED")}; open sourcing tracker` : "Open opportunity to save"}
                onClick={() => setSelected(opportunity)}
              >
                {opportunity.saved ? "★" : "☆"}
              </button>
            </article>
          ))}
          {visibleItems.length === 0 ? (
            <p className="filtered-empty">
              {activeCategory === "tracked"
                ? "No tracked opportunities yet. Open a recommendation and save it to start a sourcing trail."
                : "No publishable signals in this market yet. The other market tabs may have evidence ready."}
            </p>
          ) : null}
        </section>
      ) : null}

      {selected ? (
        <OpportunityDetail
          opportunity={selected}
          workspace={workspace}
          session={session}
          onClose={() => setSelected(undefined)}
          onSavedChange={updateSaved}
          feeAssumptionBps={feeAssumptionBps}
          onFeeAssumptionChange={changeFeeAssumption}
        />
      ) : null}
    </main>
  );
}
