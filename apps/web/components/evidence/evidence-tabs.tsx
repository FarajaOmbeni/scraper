"use client";

import { Badge, MetricTile, Notice, Skeleton, cx, ui } from "@/components/ui";
import { scorePoints, type CeilingEstimate } from "@/lib/desk";
import { formatFeePercent } from "@/lib/fee-assumption";
import {
  explanationText,
  formatMoney,
  formatScore,
  sentenceCase,
  type HistoryPoint,
  type Opportunity,
  type ScoreExplanation,
} from "@/lib/research";
import { useWorkspaceContext } from "@/lib/workspace";

import type { EvidenceTab, HistoryState } from "./evidence-page";
import styles from "./evidence.module.css";

function reviewMovementText(opportunity: Opportunity): string {
  const delta = opportunity.review_growth_delta;
  if (delta === null) return "Not available";
  return `${delta > 0 ? "+" : ""}${delta} reviews / 14 days`;
}

function stockText(status: string | null): string {
  if (!status) return "Unknown";
  const value = status.toLowerCase();
  if (value === "instock" || value === "in_stock") return "In stock";
  if (value === "outofstock" || value === "out_of_stock") return "Out of stock";
  return sentenceCase(status);
}

function latestPosition(history: HistoryState): number | null {
  if (history.status !== "ready") return null;
  for (let index = history.points.length - 1; index >= 0; index -= 1) {
    const position = history.points[index].category_position;
    if (position !== null) return position;
  }
  return null;
}

export function OverviewTab({
  opportunity,
  history,
  ceiling,
  onTab,
}: {
  opportunity: Opportunity;
  history: HistoryState;
  ceiling: CeilingEstimate;
  onTab: (tab: EvidenceTab) => void;
}) {
  const { targetMarginBps, feeAssumptionBps } = useWorkspaceContext();
  const position = latestPosition(history);
  const reasons = opportunity.explanations.slice(0, 3);
  return (
    <div className={styles.stack}>
      <div className={styles.tiles}>
        <MetricTile
          label="Observed price"
          value={formatMoney(opportunity.market_price_minor, opportunity.currency)}
          note="Latest sampled listing price"
        />
        <MetricTile
          label="14-day price range"
          value={
            opportunity.price_min_minor === null || opportunity.price_max_minor === null
              ? "Not available"
              : `${formatMoney(opportunity.price_min_minor, opportunity.currency)} – ${formatMoney(opportunity.price_max_minor, opportunity.currency)}`
          }
          note="Low to high over the last 14 days"
        />
        <MetricTile
          label={`Max landed cost · ${formatScore(targetMarginBps)} margin`}
          value={
            ceiling.valueMinor === null
              ? "Not available"
              : ceiling.feasible === false
                ? "Not feasible"
                : formatMoney(ceiling.valueMinor, opportunity.currency)
          }
          note={
            ceiling.basis === "estimated"
              ? `Estimate with your ${formatFeePercent(feeAssumptionBps)} fee assumption`
              : "After verified fees and risk allowances"
          }
          variant={ceiling.basis === "estimated" ? "estimate" : "accent"}
        />
      </div>

      <section className={styles.card}>
        <h2 className={styles.cardTitle}>Signals observed</h2>
        <ul className={styles.signalList}>
          <li><span>Review movement</span><strong>{reviewMovementText(opportunity)}</strong></li>
          <li>
            <span>Rating</span>
            <strong>
              {opportunity.latest_rating === null || !opportunity.latest_review_count
                ? "No ratings yet"
                : `${Number(opportunity.latest_rating).toFixed(1)} / 5 · ${opportunity.latest_review_count.toLocaleString("en-KE")} reviews`}
            </strong>
          </li>
          <li>
            <span>Visible category position</span>
            <strong>{history.status === "loading" ? "Reading…" : position === null ? "Not observed" : `#${position}`}</strong>
          </li>
          <li><span>Availability</span><strong>{stockText(opportunity.latest_stock_status)}</strong></li>
          <li>
            <span>Price change (14 days)</span>
            <strong>
              {opportunity.price_change_bps === null
                ? "Not available"
                : opportunity.price_change_bps === 0
                  ? "No change"
                  : `${opportunity.price_change_bps > 0 ? "+" : ""}${(opportunity.price_change_bps / 100).toFixed(1)}%`}
            </strong>
          </li>
        </ul>
        <p className={styles.footnote}>
          Category position is the visible page order, not a sales rank. Review counts are a lagging
          signal of interest, not units sold.
        </p>
      </section>

      {reasons.length > 0 ? (
        <section className={styles.card}>
          <h2 className={styles.cardTitle}>Decision at a glance</h2>
          <ul className={styles.reasonList}>
            {reasons.map((reason, index) => (
              <li key={`${reason.component ?? "reason"}-${index}`}>{explanationText(reason)}</li>
            ))}
          </ul>
          <button className={cx(ui.button, ui.small, ui.ghost)} type="button" onClick={() => onTab("why")}>
            See the full score breakdown →
          </button>
        </section>
      ) : null}

      <section className={styles.nextSteps}>
        <button className={cx(ui.button, ui.primary)} type="button" onClick={() => onTab("quote")}>
          Test a supplier quote
        </button>
        <button className={ui.button} type="button" onClick={() => onTab("ceiling")}>
          Adjust the buying ceiling
        </button>
      </section>
    </div>
  );
}

const COMPONENTS: ReadonlyArray<{
  key: "demand" | "margin_headroom" | "competition" | "freshness";
  label: string;
  weight: number;
  meaning: string;
  value: (opportunity: Opportunity) => number | null;
}> = [
  {
    key: "demand",
    label: "Demand",
    weight: 35,
    meaning: "Review growth and visible category-position movement, compared within the same market.",
    value: (item) => item.demand_score_bps,
  },
  {
    key: "margin_headroom",
    label: "Margin headroom",
    weight: 30,
    meaning: "Room left for a supplier cost after verified fees and risk allowances.",
    value: (item) => item.margin_headroom_score_bps,
  },
  {
    key: "competition",
    label: "Competition",
    weight: 20,
    meaning: "How competitive the price is within the market; lower prices score higher.",
    value: (item) => item.competition_score_bps,
  },
  {
    key: "freshness",
    label: "Freshness",
    weight: 15,
    meaning: "How recent the latest observation is.",
    value: (item) => item.freshness_score_bps,
  },
];

function explanationFor(opportunity: Opportunity, key: string): ScoreExplanation | undefined {
  return opportunity.explanations.find((item) => (item.component ?? "").toLowerCase().includes(key));
}

export function WhyTab({ opportunity }: { opportunity: Opportunity }) {
  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <div className={styles.cardHeading}>
          <h2 className={styles.cardTitle}>Why this ranks {scorePoints(opportunity.weighted_score_bps)} / 100</h2>
          <Badge plain>Compared with {opportunity.category_sample_size} products in {opportunity.category_name}</Badge>
        </div>
        <p className={styles.muted}>
          Four components are weighted into the score. A missing component is left out and the remaining
          weights are re-balanced; it is never counted as zero.
        </p>
        <ul className={styles.components}>
          {COMPONENTS.map((component) => {
            const value = component.value(opportunity);
            const explanation = explanationFor(opportunity, component.key);
            return (
              <li key={component.key}>
                <div className={styles.componentHead}>
                  <strong>{component.label}</strong>
                  <span>{component.weight}% weight</span>
                  <b>{value === null ? "—" : scorePoints(value)}</b>
                </div>
                <div className={styles.meter} aria-hidden="true">
                  <i style={{ width: `${value === null ? 0 : value / 100}%` }} />
                </div>
                <p>
                  {value === null
                    ? "Not available — left out of this score."
                    : explanation
                      ? explanationText(explanation)
                      : component.meaning}
                </p>
              </li>
            );
          })}
        </ul>
      </section>

      {opportunity.explanations.length > 0 ? (
        <section className={styles.card}>
          <h2 className={styles.cardTitle}>All reasons</h2>
          <ol className={styles.reasonList}>
            {opportunity.explanations.map((reason, index) => (
              <li key={`${reason.component ?? "reason"}-${index}`}>{explanationText(reason)}</li>
            ))}
          </ol>
        </section>
      ) : null}

      {opportunity.warnings.length > 0 ? (
        <Notice tone="warning" title="Warnings attached to this score">
          {opportunity.warnings.map((warning) => warning.message).filter(Boolean).join(" ")}
        </Notice>
      ) : null}
    </div>
  );
}

function PriceChart({ points, currency }: { points: HistoryPoint[]; currency: string }) {
  const width = 640;
  const height = 220;
  const padX = 12;
  const padY = 18;
  const prices = points.map((point) => point.price_minor);
  const min = Math.min(...prices);
  const max = Math.max(...prices);
  const span = Math.max(1, max - min);
  const x = (index: number) =>
    padX + (points.length === 1 ? (width - padX * 2) / 2 : (index / (points.length - 1)) * (width - padX * 2));
  const y = (price: number) => height - padY - ((price - min) / span) * (height - padY * 2);
  const path = points.map((point, index) => `${x(index)},${y(point.price_minor)}`).join(" ");
  const last = points.at(-1)!;
  return (
    <figure className={styles.chart}>
      <div className={styles.chartAxis}>
        <span>{formatMoney(max, currency)}</span>
        <span>{formatMoney(min, currency)}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" role="img" aria-label={`Daily observed price from ${points[0].observation_date} to ${last.observation_date}`}>
        <line x1={padX} x2={width - padX} y1={y(max)} y2={y(max)} className={styles.gridLine} />
        <line x1={padX} x2={width - padX} y1={y(min)} y2={y(min)} className={styles.gridLine} />
        <polyline points={path} className={styles.priceLine} />
        <circle cx={x(points.length - 1)} cy={y(last.price_minor)} r="4.5" className={styles.priceDot} />
      </svg>
      <figcaption className={styles.chartDates}>
        <span>{points[0].observation_date}</span>
        <span>Observed price ({currency})</span>
        <span>{last.observation_date}</span>
      </figcaption>
    </figure>
  );
}

export function HistoryTab({ opportunity, history }: { opportunity: Opportunity; history: HistoryState }) {
  if (history.status === "loading") {
    return (
      <div className={styles.stack} aria-live="polite" aria-label="Reading daily observations">
        <Skeleton height={240} />
        <Skeleton height={80} />
      </div>
    );
  }
  if (history.status === "error") {
    return <Notice tone="error" title="Price history could not be read.">{history.message}</Notice>;
  }
  const points = history.points;
  if (points.length === 0) {
    return <Notice title="No daily observations yet.">History appears after the next collection run.</Notice>;
  }
  const first = points[0];
  const last = points.at(-1)!;
  const reviewChange =
    first.review_count !== null && last.review_count !== null ? last.review_count - first.review_count : null;
  return (
    <div className={styles.stack}>
      <section className={styles.card}>
        <div className={styles.cardHeading}>
          <h2 className={styles.cardTitle}>{points.length} observed days, one price per day</h2>
          <Badge plain>Sampled listing prices, not confirmed sales</Badge>
        </div>
        <PriceChart points={points} currency={opportunity.currency} />
        <details className={styles.dataTable}>
          <summary>Daily prices as a table</summary>
          <table>
            <thead>
              <tr><th scope="col">Date</th><th scope="col">Price</th><th scope="col">Reviews</th><th scope="col">Position</th><th scope="col">Stock</th></tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.observed_at}>
                  <td>{point.observation_date}</td>
                  <td>{formatMoney(point.price_minor, point.currency)}</td>
                  <td>{point.review_count ?? "—"}</td>
                  <td>{point.category_position === null ? "—" : `#${point.category_position}`}</td>
                  <td>{stockText(point.stock_status)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </section>
      <div className={styles.tiles}>
        <MetricTile
          label={`Review change over ${points.length} days`}
          value={reviewChange === null ? "—" : `${reviewChange > 0 ? "+" : ""}${reviewChange}`}
        />
        <MetricTile
          label="Latest category position"
          value={last.category_position === null ? "Not observed" : `#${last.category_position}`}
        />
        <MetricTile label="Latest availability" value={stockText(last.stock_status)} />
      </div>
    </div>
  );
}
