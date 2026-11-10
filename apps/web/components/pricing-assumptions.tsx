"use client";

import { useState } from "react";

import { cx, ui } from "@/components/ui";
import { MAX_TARGET_MARGIN_BPS } from "@/lib/desk";
import {
  DEFAULT_FEE_ASSUMPTION_BPS,
  MAX_FEE_ASSUMPTION_BPS,
  formatFeePercent,
  parseFeePercent,
} from "@/lib/fee-assumption";
import { useWorkspaceContext } from "@/lib/workspace";

import styles from "./pricing-assumptions.module.css";

function percentDraft(bps: number): string {
  return String(Number((bps / 100).toFixed(2)));
}

/** Seller-wide target margin and fee assumption. Shared by the desk and the evidence file. */
export function PricingAssumptions({
  idPrefix,
  showFee = true,
  compact = false,
}: {
  idPrefix: string;
  showFee?: boolean;
  compact?: boolean;
}) {
  const { targetMarginBps, feeAssumptionBps, setTargetMargin, setFeeAssumption } =
    useWorkspaceContext();
  // Each draft remembers the value it was typed against. When another control changes the shared
  // value (for example a margin preset), the field shows the new value instead of a stale draft.
  const [marginState, setMarginState] = useState({ text: percentDraft(targetMarginBps), bps: targetMarginBps });
  const [feeState, setFeeState] = useState({ text: percentDraft(feeAssumptionBps), bps: feeAssumptionBps });
  const marginDraft = marginState.bps === targetMarginBps ? marginState.text : percentDraft(targetMarginBps);
  const feeDraft = feeState.bps === feeAssumptionBps ? feeState.text : percentDraft(feeAssumptionBps);

  const marginBps = Math.round(Number(marginDraft) * 100);
  const marginValid =
    marginDraft.trim() !== "" && Number.isInteger(marginBps) && marginBps > 0
    && marginBps <= MAX_TARGET_MARGIN_BPS;
  const feeValid = parseFeePercent(feeDraft) !== null;

  return (
    <div className={cx(styles.group, compact && styles.compact)}>
      <div className={styles.field}>
        <label className={ui.label} htmlFor={`${idPrefix}-margin`}>
          Target margin
        </label>
        <div className={ui.affix}>
          <input
            id={`${idPrefix}-margin`}
            className={ui.input}
            type="number"
            inputMode="decimal"
            min="1"
            max={MAX_TARGET_MARGIN_BPS / 100}
            step="1"
            value={marginDraft}
            aria-invalid={!marginValid}
            onChange={(event) => {
              const text = event.target.value;
              const next = Math.round(Number(text) * 100);
              if (text.trim() !== "" && next > 0 && next <= MAX_TARGET_MARGIN_BPS) {
                setMarginState({ text, bps: next });
                setTargetMargin(next);
              } else {
                setMarginState({ text, bps: targetMarginBps });
              }
            }}
          />
          <span>%</span>
        </div>
      </div>
      {showFee ? (
        <div className={styles.field}>
          <label className={ui.label} htmlFor={`${idPrefix}-fee`}>
            Fee assumption
          </label>
          <div className={ui.affix}>
            <input
              id={`${idPrefix}-fee`}
              className={ui.input}
              type="number"
              inputMode="decimal"
              min="0"
              max={MAX_FEE_ASSUMPTION_BPS / 100}
              step="0.5"
              value={feeDraft}
              aria-invalid={!feeValid}
              aria-describedby={`${idPrefix}-fee-help`}
              onChange={(event) => {
                const text = event.target.value;
                const parsed = parseFeePercent(text);
                if (parsed !== null) {
                  setFeeState({ text, bps: parsed });
                  setFeeAssumption(parsed);
                } else {
                  setFeeState({ text, bps: feeAssumptionBps });
                }
              }}
            />
            <span>%</span>
          </div>
        </div>
      ) : null}
      {showFee ? (
        <p className={styles.help} id={`${idPrefix}-fee-help`}>
          {feeValid
            ? `Fee used only where verified marketplace fees are missing.${
                feeAssumptionBps !== DEFAULT_FEE_ASSUMPTION_BPS
                  ? ""
                  : ` Default ${formatFeePercent(DEFAULT_FEE_ASSUMPTION_BPS)}.`
              }`
            : `Enter 0–${MAX_FEE_ASSUMPTION_BPS / 100}%. Still using ${formatFeePercent(feeAssumptionBps)}.`}
        </p>
      ) : null}
    </div>
  );
}
