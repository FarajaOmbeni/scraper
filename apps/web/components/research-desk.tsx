"use client";

import type { Session, SupabaseClient } from "@supabase/supabase-js";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import { RESEARCH_CATEGORIES } from "@/lib/categories";
import {
  explanationText,
  feeLabel,
  formatMoney,
  formatScore,
  relativeFreshness,
  sentenceCase,
  type BuyingScenario,
  type HistoryPoint,
  type LandedCostScenario,
  type Opportunity,
} from "@/lib/research";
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

async function loadOpportunities(client: SupabaseClient, tenantId: string) {
  const result = await client.rpc("list_tenant_opportunities", {
    selected_tenant_id: tenantId,
    result_limit: 60,
  });
  if (result.error) {
    throw result.error;
  }
  return (result.data ?? []) as Opportunity[];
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
}: {
  opportunity: Opportunity;
  tenantId: string;
  buyingScenario: BuyingScenario;
}) {
  const [landedCost, setLandedCost] = useState("");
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
        <small>Nothing is saved yet</small>
      </div>
      <p>
        Include unit cost, freight and duty. We will project profit at the 14-day low, observed
        price and 14-day high using the verified deductions attached to this recommendation.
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
            onChange={(event) => setLandedCost(event.target.value)}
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
}: {
  opportunity: Opportunity;
  tenantId: string;
}) {
  const startingMargin = Math.round(opportunity.target_margin_bps / 100);
  const scenarioAvailable = opportunity.maximum_landed_cost_minor !== null;
  const [targetMargin, setTargetMargin] = useState(String(startingMargin));
  const [scenario, setScenario] = useState<BuyingScenario>();
  const [scenarioState, setScenarioState] = useState<
    "loading" | "ready" | "unavailable" | "error"
  >(scenarioAvailable ? "loading" : "unavailable");
  const [scenarioError, setScenarioError] = useState<string>();

  useEffect(() => {
    if (!scenarioAvailable) return;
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
        setScenario(result.data[0] as BuyingScenario);
        setScenarioState("ready");
      });
    return () => {
      active = false;
    };
  }, [opportunity.opportunity_score_id, opportunity.target_margin_bps, scenarioAvailable, tenantId]);

  async function calculate(percent: number) {
    if (!Number.isInteger(percent) || percent < 0 || percent >= 100) {
      setScenarioError("Enter a whole-number margin between 0 and 99 percent.");
      setScenarioState("error");
      return;
    }
    setTargetMargin(String(percent));
    setScenarioError(undefined);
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
    setScenario(result.data[0] as BuyingScenario);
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
        <span>Observed price anchored</span>
      </div>
      <p className="scenario-intro">
        Start from {formatMoney(opportunity.market_price_minor, opportunity.currency)}, then choose
        the profit buffer you want to protect. The fee and risk deductions stay tied to this exact
        recommendation.
      </p>

      {scenarioAvailable ? (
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
                      {fee.rate_bps === null ? "" : ` · ${formatScore(fee.rate_bps)}`}
                    </span>
                    <strong>{formatMoney(fee.amount_minor, scenario.currency)}</strong>
                  </div>
                ))}
              </details>
              <LandedCostComparison
                key={scenario.target_margin_bps}
                opportunity={opportunity}
                tenantId={tenantId}
                buyingScenario={scenario}
              />
              <small className="scenario-version">
                Based on {scenario.fee_rule_ids.length} verified fee rules · {scenario.algorithm_version}
              </small>
            </div>
          ) : null}
        </>
      ) : (
        <div className="scenario-unavailable">
          <span aria-hidden="true">○</span>
          <div>
            <strong>Verified fee schedule required</strong>
            <p>
              This recommendation has no reviewed fee rules attached, so SokoScope will not guess
              a buying ceiling. The calculator unlocks automatically after an operator imports the
              verified schedule and the next score is generated.
            </p>
          </div>
        </div>
      )}
    </section>
  );
}

function OpportunityDetail({
  opportunity,
  workspace,
  session,
  onClose,
  onSavedChange,
}: {
  opportunity: Opportunity;
  workspace: Workspace;
  session: Session;
  onClose: () => void;
  onSavedChange: (scoreId: string, saved: boolean) => void;
}) {
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const [historyState, setHistoryState] = useState<LoadState>("loading");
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
    setSaveBusy(true);
    setActionError(undefined);
    const client = getSupabaseBrowserClient();
    const result = opportunity.saved
      ? await client
          .from("saved_opportunities")
          .delete()
          .eq("tenant_id", workspace.id)
          .eq("opportunity_score_id", opportunity.opportunity_score_id)
      : await client.from("saved_opportunities").insert({
          tenant_id: workspace.id,
          opportunity_score_id: opportunity.opportunity_score_id,
          created_by: session.user.id,
          status: "SAVED",
        });
    if (result.error) {
      setActionError(result.error.message);
    } else {
      onSavedChange(opportunity.opportunity_score_id, !opportunity.saved);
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
            <span>Maximum landed cost</span>
            <strong>
              {formatMoney(opportunity.maximum_landed_cost_minor, opportunity.currency)}
            </strong>
            <small>At {formatScore(opportunity.target_margin_bps)} target margin</small>
          </div>
        </section>

        <BuyingScenarioPanel opportunity={opportunity} tenantId={workspace.id} />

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
          <button type="button" disabled={saveBusy} onClick={toggleSaved}>
            {saveBusy ? "Updating…" : opportunity.saved ? "Saved ✓" : "Save opportunity"}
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
  const [loadState, setLoadState] = useState<LoadState>("loading");
  const [loadError, setLoadError] = useState<string>();
  const [activeCategory, setActiveCategory] = useState("all");
  const [selected, setSelected] = useState<Opportunity>();

  const refresh = useCallback(async () => {
    setLoadState("loading");
    setLoadError(undefined);
    try {
      setItems(await loadOpportunities(getSupabaseBrowserClient(), workspace.id));
      setLoadState("ready");
    } catch (caught) {
      setLoadError(caught instanceof Error ? caught.message : "The shortlist could not be read.");
      setLoadState("error");
    }
  }, [workspace.id]);

  useEffect(() => {
    let active = true;
    void loadOpportunities(getSupabaseBrowserClient(), workspace.id)
      .then((opportunities) => {
        if (!active) return;
        setItems(opportunities);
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
    () =>
      activeCategory === "all"
        ? items
        : items.filter((item) => item.category_key === activeCategory),
    [activeCategory, items],
  );
  const savedCount = items.filter((item) => item.saved).length;

  function updateSaved(scoreId: string, saved: boolean) {
    setItems((current) =>
      current.map((item) =>
        item.opportunity_score_id === scoreId ? { ...item, saved } : item,
      ),
    );
    setSelected((current) =>
      current?.opportunity_score_id === scoreId ? { ...current, saved } : current,
    );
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
          <small>{savedCount} saved</small>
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
      {loadState === "ready" && items.length === 0 ? (
        <PreparingState preferences={preferences} />
      ) : null}
      {loadState === "ready" && items.length > 0 ? (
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
                  <em>{relativeFreshness(opportunity.latest_observed_at)} · {sentenceCase(opportunity.confidence_grade)} confidence</em>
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
                aria-label={opportunity.saved ? "Opportunity saved" : "Open opportunity to save"}
                onClick={() => setSelected(opportunity)}
              >
                {opportunity.saved ? "★" : "☆"}
              </button>
            </article>
          ))}
          {visibleItems.length === 0 ? (
            <p className="filtered-empty">No publishable signals in this market yet. The other market tabs may have evidence ready.</p>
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
        />
      ) : null}
    </main>
  );
}
