"use client";

import { useEffect, useState } from "react";

import { Badge, Notice, Skeleton, cx, ui } from "@/components/ui";
import { fetchVerifiedComparison } from "@/lib/data/research";
import { ceilingAtMargin } from "@/lib/desk";
import { estimateLandedCostScenarios, formatFeePercent } from "@/lib/fee-assumption";
import { formatMoney, formatScore, type LandedCostScenario, type Opportunity } from "@/lib/research";
import { useReadyWorkspace } from "@/lib/workspace";

import styles from "./evidence.module.css";

export type QuoteDraft = { unit: string; freight: string; duty: string };

const FIELDS: ReadonlyArray<{ key: keyof QuoteDraft; label: string; hint: string }> = [
  { key: "unit", label: "Unit cost from supplier", hint: "Price per item" },
  { key: "freight", label: "Freight per unit", hint: "Shipping to your store" },
  { key: "duty", label: "Duty & taxes per unit", hint: "Import charges" },
];

const MAX_MAJOR = 100_000_000;

function parseAmount(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 && parsed <= MAX_MAJOR ? parsed : NaN;
}

/** Total landed cost in minor units, null when nothing is entered, NaN when any field is invalid. */
export function landedCostMinor(draft: QuoteDraft): number | null {
  const values = [draft.unit, draft.freight, draft.duty].map(parseAmount);
  if (values.some((value) => Number.isNaN(value))) return NaN;
  if (values.every((value) => value === null)) return null;
  return Math.round(values.reduce<number>((sum, value) => sum + (value ?? 0), 0) * 100);
}

type ComparisonResult =
  | { key: string; status: "ready"; scenarios: LandedCostScenario[] }
  | { key: string; status: "error"; message: string };

function useVerifiedComparison(
  tenantId: string,
  scoreId: string,
  landedMinor: number | null,
  marginBps: number,
  enabled: boolean,
): { status: "idle" | "loading" } | ComparisonResult {
  const key = `${scoreId}:${landedMinor}:${marginBps}`;
  const [result, setResult] = useState<ComparisonResult | null>(null);
  const ready = enabled && landedMinor !== null && !Number.isNaN(landedMinor);
  useEffect(() => {
    if (!ready || landedMinor === null) return;
    let active = true;
    // Debounce typing so each keystroke does not become a database call.
    const timer = window.setTimeout(() => {
      fetchVerifiedComparison(tenantId, scoreId, landedMinor, marginBps)
        .then((scenarios) => {
          if (active) setResult({ key, status: "ready", scenarios });
        })
        .catch((caught: unknown) => {
          if (active) {
            setResult({
              key,
              status: "error",
              message: caught instanceof Error ? caught.message : "Comparisons are unavailable.",
            });
          }
        });
    }, 350);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [tenantId, scoreId, landedMinor, marginBps, ready, key]);
  if (!ready) return { status: "idle" };
  return result && result.key === key ? result : { status: "loading" };
}

function ScenarioCard({ scenario }: { scenario: LandedCostScenario }) {
  const anchor = scenario.scenario_key === "observed";
  return (
    <article className={cx(styles.scenario, anchor && styles.scenarioAnchor)}>
      <header>
        <span>{scenario.scenario_label}</span>
        {anchor ? <Badge tone="info" plain>Current anchor</Badge> : null}
        <strong>{formatMoney(scenario.listing_price_minor, scenario.currency)}</strong>
      </header>
      {scenario.fee_data_available ? (
        <>
          <dl>
            <div><dt>Marketplace fees</dt><dd>{formatMoney(scenario.marketplace_fee_minor, scenario.currency)}</dd></div>
            <div>
              <dt>Risk allowances</dt>
              <dd>{formatMoney((scenario.return_allowance_minor ?? 0) + (scenario.cancellation_allowance_minor ?? 0), scenario.currency)}</dd>
            </div>
            <div><dt>Your landed cost</dt><dd>{formatMoney(scenario.landed_cost_minor, scenario.currency)}</dd></div>
            <div className={styles.scenarioProfit}>
              <dt>Projected profit</dt>
              <dd>{formatMoney(scenario.profit_minor, scenario.currency)}</dd>
            </div>
            <div><dt>Projected margin</dt><dd>{formatScore(scenario.margin_bps)}</dd></div>
          </dl>
          <p className={scenario.meets_target ? styles.pass : styles.miss}>
            {scenario.meets_target ? "✓ Meets" : "✕ Misses"} the {formatScore(scenario.target_margin_bps)} target
          </p>
        </>
      ) : (
        <p className={styles.muted}>This price crosses a fee tier. The comparison is withheld until that tier is verified.</p>
      )}
    </article>
  );
}

export function QuoteTab({
  opportunity,
  draft,
  onDraftChange,
}: {
  opportunity: Opportunity;
  draft: QuoteDraft;
  onDraftChange: (draft: QuoteDraft) => void;
}) {
  const { workspace, targetMarginBps, feeAssumptionBps } = useReadyWorkspace();
  const verified = opportunity.maximum_landed_cost_minor !== null;
  const landed = landedCostMinor(draft);
  const invalid = landed !== null && Number.isNaN(landed);
  const ceiling = ceilingAtMargin(opportunity, targetMarginBps, feeAssumptionBps);
  const verifiedComparison = useVerifiedComparison(
    workspace.id,
    opportunity.opportunity_score_id,
    landed,
    targetMarginBps,
    verified,
  );

  const scenarios: LandedCostScenario[] | null =
    landed === null || invalid
      ? null
      : verified
        ? verifiedComparison.status === "ready"
          ? verifiedComparison.scenarios
          : null
        : estimateLandedCostScenarios(opportunity, landed, targetMarginBps, feeAssumptionBps);

  const headroom =
    landed !== null && !invalid && ceiling.valueMinor !== null ? ceiling.valueMinor - landed : null;

  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <div className={styles.cardHeading}>
          <h2 className={styles.cardTitle}>Supplier quote check</h2>
          {verified ? (
            <Badge tone="success">Verified marketplace fees</Badge>
          ) : (
            <Badge tone="warning">Estimated · {formatFeePercent(feeAssumptionBps)} fee assumption</Badge>
          )}
        </div>
        <p className={styles.muted}>
          Enter what one unit costs you to get into stock. We project profit at the 14-day low, the
          observed price and the 14-day high, using a {formatScore(targetMarginBps)} target margin.
        </p>
        <div className={styles.quoteFields}>
          {FIELDS.map((field) => (
            <div key={field.key}>
              <label className={ui.label} htmlFor={`quote-${field.key}`}>{field.label}</label>
              <div className={ui.affix}>
                <span>{opportunity.currency}</span>
                <input
                  id={`quote-${field.key}`}
                  className={ui.input}
                  type="number"
                  inputMode="decimal"
                  min="0"
                  step="1"
                  placeholder="0"
                  value={draft[field.key]}
                  aria-invalid={Number.isNaN(parseAmount(draft[field.key]))}
                  onChange={(event) => onDraftChange({ ...draft, [field.key]: event.target.value })}
                />
              </div>
              <small className={styles.hint}>{field.hint}</small>
            </div>
          ))}
        </div>

        {invalid ? (
          <Notice tone="error" title="Check the amounts">Each amount must be between 0 and 100,000,000.</Notice>
        ) : null}

        {landed !== null && !invalid ? (
          <div className={cx(styles.quoteSummary, headroom !== null && headroom < 0 && styles.quoteOver)} aria-live="polite">
            <div>
              <span>Your landed cost</span>
              <strong>{formatMoney(landed, opportunity.currency)}</strong>
            </div>
            <p>
              {headroom === null
                ? "No buying ceiling is available to compare against."
                : headroom >= 0
                  ? `${formatMoney(headroom, opportunity.currency)} below your buying ceiling of ${formatMoney(ceiling.valueMinor, opportunity.currency)}.`
                  : `${formatMoney(-headroom, opportunity.currency)} over your buying ceiling of ${formatMoney(ceiling.valueMinor, opportunity.currency)}.`}
            </p>
          </div>
        ) : null}
      </section>

      {landed === null ? (
        <Notice title="Profit appears once you enter a cost.">
          SokoScope never shows a profit figure without your landed cost.
        </Notice>
      ) : null}

      {verified && verifiedComparison.status === "loading" ? <Skeleton height={200} /> : null}
      {verified && verifiedComparison.status === "error" ? (
        <Notice tone="error" title="Comparisons are unavailable.">{verifiedComparison.message}</Notice>
      ) : null}

      {scenarios ? (
        <div className={styles.scenarios} aria-live="polite">
          {scenarios.map((scenario) => (
            <ScenarioCard key={scenario.scenario_key} scenario={scenario} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
