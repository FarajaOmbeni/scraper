import type { CSSProperties, KeyboardEvent, ReactNode } from "react";

import { confidenceLevel, scorePoints } from "@/lib/desk";
import type { MarketplaceDescriptor } from "@/lib/marketplaces";
import { formatMoney } from "@/lib/research";

import styles from "./ui.module.css";

export { styles as ui };

export function cx(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(" ");
}

type Tone = "neutral" | "success" | "warning" | "error" | "info";

export function Badge({
  tone = "neutral",
  plain = false,
  children,
}: {
  tone?: Tone;
  plain?: boolean;
  children: ReactNode;
}) {
  return (
    <span
      className={cx(
        styles.badge,
        plain && styles.plain,
        tone === "success" && styles.success,
        tone === "warning" && styles.warning,
        tone === "error" && styles.error,
        tone === "info" && styles.info,
      )}
    >
      {children}
    </span>
  );
}

const CONFIDENCE_TONE = { high: "success", medium: "warning", low: "error", insufficient: "neutral" } as const;
const CONFIDENCE_LABEL = {
  high: "High confidence",
  medium: "Medium confidence",
  low: "Low confidence",
  insufficient: "Insufficient evidence",
} as const;

export function ConfidenceBadge({
  grade,
  compact = false,
}: {
  grade: string | null | undefined;
  compact?: boolean;
}) {
  const level = confidenceLevel(grade);
  const label = CONFIDENCE_LABEL[level];
  return (
    <Badge tone={CONFIDENCE_TONE[level]}>
      {compact ? (
        <span title={label}>
          {label.split(" ")[0]}
          <span style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}> confidence</span>
        </span>
      ) : (
        label
      )}
    </Badge>
  );
}

export function ScoreRing({ valueBps, large = false }: { valueBps: number; large?: boolean }) {
  const points = scorePoints(valueBps) ?? 0;
  return (
    <span
      className={cx(styles.score, large && styles.scoreLarge)}
      style={{ "--value": points } as CSSProperties}
      role="img"
      aria-label={`Opportunity score ${points} out of 100`}
    >
      <span aria-hidden="true">
        <b>{points}</b>
        {large ? <small>/ 100</small> : null}
      </span>
    </span>
  );
}

export function MarketplaceBadge({ marketplace }: { marketplace: MarketplaceDescriptor }) {
  return (
    <span className={styles.marketplace}>
      <i aria-hidden="true">{marketplace.shortName.charAt(0)}</i>
      {marketplace.shortName}
    </span>
  );
}

export function MetricTile({
  label,
  value,
  note,
  variant,
}: {
  label: string;
  value: ReactNode;
  note?: ReactNode;
  variant?: "accent" | "estimate";
}) {
  return (
    <div
      className={cx(
        styles.tile,
        variant === "accent" && styles.tileAccent,
        variant === "estimate" && styles.tileEstimate,
      )}
    >
      <span>{label}</span>
      <strong>{value}</strong>
      {note ? <small>{note}</small> : null}
    </div>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
}: {
  tone?: "info" | "warning" | "error" | "estimate";
  title?: ReactNode;
  children?: ReactNode;
}) {
  const icon = tone === "error" ? "!" : tone === "info" ? "i" : "≈";
  return (
    <div
      className={cx(
        styles.notice,
        tone === "warning" && styles.noticeWarning,
        tone === "error" && styles.noticeError,
        tone === "estimate" && styles.noticeEstimate,
      )}
      role={tone === "error" ? "alert" : undefined}
    >
      <i aria-hidden="true">{icon}</i>
      <div>
        {title ? <strong>{title}</strong> : null}
        {children ? <p>{children}</p> : null}
      </div>
    </div>
  );
}

export function StatePanel({
  kind = "empty",
  icon,
  title,
  children,
  action,
}: {
  kind?: "empty" | "error" | "locked";
  icon?: ReactNode;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <section
      className={cx(
        styles.state,
        kind === "error" && styles.stateError,
        kind === "locked" && styles.stateLocked,
      )}
      role={kind === "error" ? "alert" : undefined}
    >
      <i aria-hidden="true">{icon ?? (kind === "error" ? "!" : kind === "locked" ? "◔" : "○")}</i>
      <h2>{title}</h2>
      {children ? <p>{children}</p> : null}
      {action}
    </section>
  );
}

export function Skeleton({ height = 16, width = "100%" }: { height?: number; width?: number | string }) {
  return <span className={styles.skeleton} style={{ display: "block", height, width }} aria-hidden="true" />;
}

export function Tabs<T extends string>({
  label,
  tabs,
  active,
  onChange,
  idPrefix,
}: {
  label: string;
  tabs: ReadonlyArray<{ key: T; label: string }>;
  active: T;
  onChange: (key: T) => void;
  idPrefix: string;
}) {
  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const next = (index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length;
    onChange(tabs[next].key);
    document.getElementById(`${idPrefix}-tab-${tabs[next].key}`)?.focus();
  }
  return (
    <div className={styles.tabs} role="tablist" aria-label={label}>
      {tabs.map((tab, index) => (
        <button
          key={tab.key}
          id={`${idPrefix}-tab-${tab.key}`}
          className={styles.tab}
          type="button"
          role="tab"
          aria-selected={tab.key === active}
          aria-controls={`${idPrefix}-panel`}
          tabIndex={tab.key === active ? 0 : -1}
          onClick={() => onChange(tab.key)}
          onKeyDown={(event) => onKeyDown(event, index)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}

export type AllocationItem = { label: string; amountMinor: number; color: string };

export function AllocationBar({
  items,
  totalMinor,
  currency,
  label,
}: {
  items: readonly AllocationItem[];
  totalMinor: number;
  currency: string;
  label: string;
}) {
  return (
    <div className={styles.allocation}>
      <div className={styles.bar} role="img" aria-label={label}>
        {items.map((item) => (
          <i
            key={item.label}
            style={{
              width: `${Math.max(0, (item.amountMinor / Math.max(1, totalMinor)) * 100)}%`,
              background: item.color,
            }}
          />
        ))}
      </div>
      <dl className={styles.legend}>
        {items.map((item) => (
          <div key={item.label}>
            <i style={{ background: item.color }} aria-hidden="true" />
            <dt>{item.label}</dt>
            <dd>{formatMoney(item.amountMinor, currency)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
