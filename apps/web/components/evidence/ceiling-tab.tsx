"use client";

import { useEffect, useState } from "react";

import { AllocationBar, Badge, Notice, Skeleton, cx, ui } from "@/components/ui";
import { fetchVerifiedScenario } from "@/lib/data/research";
import {
  DEFAULT_FEE_ASSUMPTION_BPS,
  estimateBuyingScenario,
  formatFeePercent,
} from "@/lib/fee-assumption";
import { feeLabel, formatMoney, formatScore, type BuyingScenario, type Opportunity } from "@/lib/research";
import { useReadyWorkspace } from "@/lib/workspace";

import styles from "./evidence.module.css";

type VerifiedResult =
  | { key: string; status: "ready"; scenario: BuyingScenario }
  | { key: string; status: "error"; message: string };

function useVerifiedScenario(
  tenantId: string,
  opportunity: Opportunity,
  marginBps: number,
  enabled: boolean,
): { status: "loading" } | VerifiedResult {
  const key = `${opportunity.opportunity_score_id}:${marginBps}`;
  const [result, setResult] = useState<VerifiedResult | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    fetchVerifiedScenario(tenantId, opportunity.opportunity_score_id, marginBps)
      .then((scenario) => {
        if (active) setResult({ key, status: "ready", scenario });
      })
      .catch((caught: unknown) => {
        if (active) {
          setResult({
            key,
            status: "error",
            message: caught instanceof Error ? caught.message : "The scenario could not be calculated.",
          });
        }
      });
    return () => {
      active = false;
    };
  }, [tenantId, opportunity.opportunity_score_id, marginBps, enabled, key]);
  return result && result.key === key ? result : { status: "loading" };
}

const PRESETS = [15, 20, 25, 30];

export function CeilingTab({ opportunity }: { opportunity: Opportunity }) {
  const { workspace, targetMarginBps, feeAssumptionBps, setTargetMargin, setFeeAssumption } =
    useReadyWorkspace();
  const verified = opportunity.maximum_landed_cost_minor !== null;
  const verifiedResult = useVerifiedScenario(workspace.id, opportunity, targetMarginBps, verified);

  const scenario: BuyingScenario | null = verified
    ? verifiedResult.status === "ready"
      ? verifiedResult.scenario
      : null
    : estimateBuyingScenario(opportunity, targetMarginBps, feeAssumptionBps);

  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <div className={styles.cardHeading}>
          <h2 className={styles.cardTitle}>Buying ceiling</h2>
          {verified ? (
            <Badge tone="success">Verified marketplace fees</Badge>
          ) : (
            <Badge tone="warning">Estimated · {formatFeePercent(feeAssumptionBps)} fee assumption</Badge>
          )}
        </div>
        <p className={styles.muted}>
          Starting from the observed price of {formatMoney(opportunity.market_price_minor, opportunity.currency)},
          choose the margin you want to keep after marketplace fees and risk allowances.
        </p>

        <div className={styles.presetRow} role="group" aria-label="Target margin">
          {PRESETS.map((percent) => (
            <button
              key={percent}
              className={ui.chip}
              type="button"
              aria-pressed={targetMarginBps === percent * 100}
              onClick={() => setTargetMargin(percent * 100)}
            >
              {percent}%
            </button>
          ))}
          {!PRESETS.includes(targetMarginBps / 100) ? (
            <Badge tone="info" plain>Custom {formatScore(targetMarginBps)}</Badge>
          ) : null}
        </div>

        {!verified ? (
          <Notice tone="estimate" title="No verified fee schedule for this product yet">
            The marketplace fee uses your {formatFeePercent(feeAssumptionBps)} assumption. Change it in the
            side panel to match the commission you actually pay.{" "}
            <button
              className={cx(ui.button, ui.small, ui.ghost)}
              type="button"
              disabled={feeAssumptionBps === DEFAULT_FEE_ASSUMPTION_BPS}
              onClick={() => setFeeAssumption(DEFAULT_FEE_ASSUMPTION_BPS)}
            >
              Reset to {formatFeePercent(DEFAULT_FEE_ASSUMPTION_BPS)}
            </button>
          </Notice>
        ) : null}

        {verified && verifiedResult.status === "loading" ? <Skeleton height={140} /> : null}
        {verified && verifiedResult.status === "error" ? (
          <Notice tone="error" title="The verified scenario could not be calculated.">
            {verifiedResult.message}
          </Notice>
        ) : null}

        {scenario ? (
          <div className={styles.ceilingResult} aria-live="polite">
            <div className={cx(styles.ceilingFigure, !scenario.feasible && styles.ceilingInfeasible)}>
              <span>Keep your total landed cost at or below</span>
              <strong>{formatMoney(scenario.maximum_landed_cost_minor, scenario.currency)}</strong>
              <p>
                {scenario.feasible
                  ? `Unit cost, freight and duty together. This keeps a ${formatScore(scenario.target_margin_bps)} margin at the observed price.`
                  : `A ${formatScore(scenario.target_margin_bps)} margin is not possible at this price, even with a free product. Lower the margin or look for a higher selling price.`}
              </p>
            </div>
            <AllocationBar
              label="How the observed selling price is divided"
              currency={scenario.currency}
              totalMinor={scenario.listing_price_minor}
              items={[
                { label: "Max landed cost", amountMinor: scenario.maximum_landed_cost_minor, color: "var(--ss-series-landed)" },
                { label: "Marketplace fees", amountMinor: scenario.marketplace_fee_minor, color: "var(--ss-series-fees)" },
                { label: "Return allowance · 5%", amountMinor: scenario.return_allowance_minor, color: "var(--ss-series-returns)" },
                { label: "Cancellation allowance · 2%", amountMinor: scenario.cancellation_allowance_minor, color: "var(--ss-series-cancellations)" },
                { label: `Target profit · ${formatScore(scenario.target_margin_bps)}`, amountMinor: scenario.required_profit_minor, color: "var(--ss-series-profit)" },
              ]}
            />
            <details className={styles.feeDetail}>
              <summary>Marketplace fee detail</summary>
              <ul>
                {scenario.applied_fees.map((fee) => (
                  <li key={fee.charge_type}>
                    <span>
                      {feeLabel(fee.charge_type)}
                      {fee.rate_bps === null ? "" : ` · ${formatFeePercent(fee.rate_bps)}`}
                    </span>
                    <strong>{formatMoney(fee.amount_minor, scenario.currency)}</strong>
                  </li>
                ))}
              </ul>
            </details>
            <p className={styles.footnote}>
              {verified
                ? `Based on ${scenario.fee_rule_ids.length} verified fee rules · ${scenario.algorithm_version}`
                : `Estimate using your ${formatFeePercent(feeAssumptionBps)} fee assumption, not a verified fee schedule · ${scenario.algorithm_version}`}
            </p>
          </div>
        ) : null}
      </section>
    </div>
  );
}
