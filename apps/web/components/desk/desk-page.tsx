"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import { MarketEditor } from "@/components/desk/market-editor";
import { PricingAssumptions } from "@/components/pricing-assumptions";
import {
  Badge,
  ConfidenceBadge,
  MarketplaceBadge,
  ScoreRing,
  Skeleton,
  StatePanel,
  cx,
  ui,
} from "@/components/ui";
import { SHORTLIST_LIMIT } from "@/lib/data/research";
import {
  DEFAULT_DESK_FILTERS,
  applyDeskFilters,
  countActiveFilters,
  deskFiltersToSearch,
  opportunityRef,
  parseDeskFilters,
  rememberDeskOrder,
  type DeskFilters,
  type DeskRow,
  type DeskSort,
} from "@/lib/desk";
import { formatFeePercent } from "@/lib/fee-assumption";
import { marketplaceForUrl } from "@/lib/marketplaces";
import {
  explanationText,
  formatMoney,
  formatScore,
  relativeFreshness,
  sourcingStatusLabel,
  type Opportunity,
} from "@/lib/research";
import { useResearchData } from "@/lib/research-data";
import { useReadyWorkspace } from "@/lib/workspace";

import styles from "./desk.module.css";

function evidenceHref(opportunity: Opportunity): string {
  return `/opportunity/?id=${encodeURIComponent(opportunity.opportunity_score_id)}`;
}

function topReason(opportunity: Opportunity): string | undefined {
  const first = opportunity.explanations[0];
  return first ? explanationText(first) : undefined;
}

function reviewMovement(opportunity: Opportunity): string {
  const delta = opportunity.review_growth_delta;
  if (delta === null) return "—";
  return delta > 0 ? `+${delta}` : String(delta);
}

function CeilingCell({ row }: { row: DeskRow }) {
  const { ceiling, opportunity } = row;
  if (ceiling.valueMinor === null) return <span className={styles.muted}>Not available</span>;
  if (ceiling.feasible === false) return <span className={styles.negative}>Not feasible</span>;
  return (
    <span className={styles.ceiling}>
      {formatMoney(ceiling.valueMinor, opportunity.currency)}
      {ceiling.basis === "estimated" ? <small>est.</small> : null}
    </span>
  );
}

const SORT_LABELS: Record<DeskSort, string> = {
  score: "Score",
  price: "Observed price",
  reviews: "Reviews / 14d",
  ceiling: "Max landed cost",
  fresh: "Freshness",
};

function SortHeader({
  sort,
  filters,
  onSort,
  align = "start",
}: {
  sort: DeskSort;
  filters: DeskFilters;
  onSort: (sort: DeskSort) => void;
  align?: "start" | "end";
}) {
  const active = filters.sort === sort;
  return (
    <th
      scope="col"
      aria-sort={active ? (filters.dir === "asc" ? "ascending" : "descending") : "none"}
      className={align === "end" ? styles.numeric : undefined}
    >
      <button className={styles.sortButton} type="button" onClick={() => onSort(sort)}>
        {SORT_LABELS[sort]}
        <span aria-hidden="true">{active ? (filters.dir === "asc" ? "↑" : "↓") : "↕"}</span>
      </button>
    </th>
  );
}

function DeskTable({
  rows,
  filters,
  onSort,
  onOpen,
}: {
  rows: DeskRow[];
  filters: DeskFilters;
  onSort: (sort: DeskSort) => void;
  onOpen: (opportunity: Opportunity) => void;
}) {
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col" className={styles.rankCol}>#</th>
            <th scope="col">Product</th>
            <SortHeader sort="score" filters={filters} onSort={onSort} />
            <th scope="col">Confidence</th>
            <SortHeader sort="price" filters={filters} onSort={onSort} align="end" />
            <th scope="col" className={styles.numeric}>14-day range</th>
            <SortHeader sort="reviews" filters={filters} onSort={onSort} align="end" />
            <SortHeader sort="ceiling" filters={filters} onSort={onSort} align="end" />
            <SortHeader sort="fresh" filters={filters} onSort={onSort} />
            <th scope="col"><span className={styles.srOnly}>Tracked</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => {
            const { opportunity } = row;
            const marketplace = marketplaceForUrl(opportunity.canonical_url);
            return (
              <tr key={opportunity.opportunity_score_id} onClick={() => onOpen(opportunity)} title={topReason(opportunity)}>
                <td className={styles.rankCol}>{String(index + 1).padStart(2, "0")}</td>
                <td className={styles.productCell}>
                  <Link
                    href={evidenceHref(opportunity)}
                    onClick={(event) => event.stopPropagation()}
                    className={styles.productLink}
                  >
                    {opportunity.title}
                  </Link>
                  <span className={styles.productMeta}>
                    <MarketplaceBadge marketplace={marketplace} />
                    <span>{opportunity.category_name}</span>
                    <span>{opportunityRef(opportunity.opportunity_score_id)}</span>
                  </span>
                </td>
                <td><ScoreRing valueBps={opportunity.weighted_score_bps} /></td>
                <td><ConfidenceBadge grade={opportunity.confidence_grade} compact /></td>
                <td className={styles.numeric}><strong>{formatMoney(opportunity.market_price_minor, opportunity.currency)}</strong></td>
                <td className={cx(styles.numeric, styles.muted)}>
                  {opportunity.price_min_minor === null || opportunity.price_max_minor === null
                    ? "—"
                    : `${formatMoney(opportunity.price_min_minor, opportunity.currency)} – ${formatMoney(opportunity.price_max_minor, opportunity.currency)}`}
                </td>
                <td className={styles.numeric}>{reviewMovement(opportunity)}</td>
                <td className={styles.numeric}><CeilingCell row={row} /></td>
                <td className={styles.muted}>{relativeFreshness(opportunity.latest_observed_at).replace("Observed ", "")}</td>
                <td>
                  {opportunity.saved ? (
                    <span className={styles.trackedMark} title={sourcingStatusLabel(opportunity.sourcing_status ?? "SAVED")}>
                      ★<span className={styles.srOnly}>{sourcingStatusLabel(opportunity.sourcing_status ?? "SAVED")}</span>
                    </span>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function DeskCards({ rows }: { rows: DeskRow[] }) {
  return (
    <ol className={styles.cards}>
      {rows.map((row, index) => {
        const { opportunity } = row;
        return (
          <li key={opportunity.opportunity_score_id}>
            <Link className={styles.card} href={evidenceHref(opportunity)}>
              <span className={styles.cardRank}>{String(index + 1).padStart(2, "0")}</span>
              <span className={styles.cardBody}>
                <span className={styles.productMeta}>
                  <MarketplaceBadge marketplace={marketplaceForUrl(opportunity.canonical_url)} />
                  <span>{opportunity.category_name}</span>
                </span>
                <strong>{opportunity.title}</strong>
                <span className={styles.cardBadges}>
                  <ConfidenceBadge grade={opportunity.confidence_grade} />
                  {opportunity.saved ? <Badge tone="info">{sourcingStatusLabel(opportunity.sourcing_status ?? "SAVED")}</Badge> : null}
                </span>
                <span className={styles.cardFacts}>
                  <span><small>Observed price</small>{formatMoney(opportunity.market_price_minor, opportunity.currency)}</span>
                  <span><small>Reviews / 14d</small>{reviewMovement(opportunity)}</span>
                  <span><small>Max landed cost</small><CeilingCell row={row} /></span>
                </span>
              </span>
              <ScoreRing valueBps={opportunity.weighted_score_bps} />
            </Link>
          </li>
        );
      })}
    </ol>
  );
}

function PreparingState({ marketNames }: { marketNames: string[] }) {
  return (
    <StatePanel icon="14" title="Good signals need a little history.">
      Collection is active for {marketNames.join(", ")}. Products appear here automatically once a
      complete 14-day evidence window exists. No action is needed.
    </StatePanel>
  );
}

function LoadingRows() {
  return (
    <div className={styles.loading} aria-live="polite" aria-label="Reading the latest evidence">
      {Array.from({ length: 6 }, (_, index) => (
        <Skeleton key={index} height={52} />
      ))}
    </div>
  );
}

export function DeskPage() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { preferences, targetMarginBps, feeAssumptionBps } = useReadyWorkspace();
  const { state, reload } = useResearchData();
  const [editingMarkets, setEditingMarkets] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  // Text inputs are uncontrolled so typing never waits on the URL; clearing remounts them.
  const [inputsKey, setInputsKey] = useState(0);

  const search = searchParams.toString();
  const filters = useMemo(() => parseDeskFilters(new URLSearchParams(search)), [search]);

  function setFilters(next: Partial<DeskFilters>) {
    router.replace(`${pathname}${deskFiltersToSearch({ ...filters, ...next })}`, { scroll: false });
  }

  function clearFilters() {
    router.replace(
      `${pathname}${deskFiltersToSearch({ ...DEFAULT_DESK_FILTERS, market: filters.market, sort: filters.sort, dir: filters.dir })}`,
      { scroll: false },
    );
    setInputsKey((value) => value + 1);
  }

  function onSort(sort: DeskSort) {
    if (filters.sort === sort) setFilters({ dir: filters.dir === "desc" ? "asc" : "desc" });
    else setFilters({ sort, dir: sort === "price" ? "asc" : "desc" });
  }

  const data = state.status === "ready" ? state.data : null;
  const source = filters.market === "tracked" ? data?.tracked : data?.opportunities;
  const rows = useMemo(
    () => (source ? applyDeskFilters(source, filters, targetMarginBps, feeAssumptionBps) : []),
    [source, filters, targetMarginBps, feeAssumptionBps],
  );

  useEffect(() => {
    if (data) rememberDeskOrder(rows.map((row) => row.opportunity.opportunity_score_id), search);
  }, [data, rows, search]);

  const counts = useMemo(() => {
    const map = new Map<string, number>();
    for (const item of data?.opportunities ?? []) {
      map.set(item.category_key, (map.get(item.category_key) ?? 0) + 1);
    }
    return map;
  }, [data]);

  const activeFilterCount = countActiveFilters(filters);
  const hasEstimates = rows.some((row) => row.ceiling.basis === "estimated");

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <p className={styles.kicker}>Research desk</p>
          <h1>Products worth a closer look.</h1>
          <p className={styles.lede}>
            Ranked by visible marketplace signals within each market. Signals are evidence of interest,
            not estimates of sales.
          </p>
        </div>
        <dl className={styles.summary}>
          <div><dt>Ready to inspect</dt><dd>{data ? data.opportunities.length : "—"}</dd></div>
          <div><dt>Tracked</dt><dd>{data ? data.tracked.length : "—"}</dd></div>
        </dl>
      </header>

      <section className={styles.controls} aria-label="Shortlist controls">
        <div className={styles.marketRow}>
          <nav className={styles.chips} aria-label="Filter by market">
            <button className={ui.chip} type="button" aria-pressed={filters.market === "all"} onClick={() => setFilters({ market: "all" })}>
              All markets <span>{data?.opportunities.length ?? 0}</span>
            </button>
            <button className={ui.chip} type="button" aria-pressed={filters.market === "tracked"} onClick={() => setFilters({ market: "tracked" })}>
              Tracked <span>{data?.tracked.length ?? 0}</span>
            </button>
            {preferences.map((preference) => (
              <button
                key={preference.category_key}
                className={ui.chip}
                type="button"
                aria-pressed={filters.market === preference.category_key}
                onClick={() => setFilters({ market: preference.category_key })}
              >
                {preference.category_name} <span>{counts.get(preference.category_key) ?? 0}</span>
              </button>
            ))}
          </nav>
          <div className={styles.popoverAnchor}>
            <button
              className={cx(ui.button, ui.small)}
              type="button"
              aria-expanded={editingMarkets}
              onClick={() => setEditingMarkets((value) => !value)}
            >
              Edit markets
            </button>
            {editingMarkets ? <MarketEditor onClose={() => setEditingMarkets(false)} /> : null}
          </div>
        </div>

        <div className={styles.toolbar}>
          <div className={styles.search}>
            <label className={styles.srOnly} htmlFor="desk-search">Search products</label>
            <input
              key={`search-${inputsKey}`}
              id="desk-search"
              className={ui.input}
              type="search"
              placeholder="Search product titles"
              defaultValue={filters.q}
              onChange={(event) => setFilters({ q: event.target.value })}
            />
          </div>
          <button
            className={cx(ui.button, ui.small)}
            type="button"
            aria-expanded={filtersOpen}
            aria-controls="desk-filters"
            onClick={() => setFiltersOpen((value) => !value)}
          >
            Filters{activeFilterCount ? ` · ${activeFilterCount}` : ""}
          </button>
          <PricingAssumptions idPrefix="desk" compact />
        </div>

        {filtersOpen ? (
          <div className={styles.filters} id="desk-filters">
            <div>
              <label className={ui.label} htmlFor="filter-min">Minimum score</label>
              <select
                id="filter-min"
                className={ui.input}
                value={filters.minScore}
                onChange={(event) => setFilters({ minScore: Number(event.target.value) })}
              >
                {[0, 50, 60, 70, 80, 90].map((value) => (
                  <option key={value} value={value}>{value === 0 ? "Any score" : `${value}+`}</option>
                ))}
              </select>
            </div>
            <div>
              <label className={ui.label} htmlFor="filter-confidence">Confidence</label>
              <select
                id="filter-confidence"
                className={ui.input}
                value={filters.confidence}
                onChange={(event) => setFilters({ confidence: event.target.value as DeskFilters["confidence"] })}
              >
                <option value="any">Any confidence</option>
                <option value="medium">Medium or high</option>
                <option value="high">High only</option>
              </select>
            </div>
            <div>
              <label className={ui.label} htmlFor="filter-pmin">Price from (KES)</label>
              <input
                key={`pmin-${inputsKey}`}
                id="filter-pmin"
                className={ui.input}
                type="number"
                inputMode="numeric"
                min="0"
                defaultValue={filters.priceMin ?? ""}
                onChange={(event) => setFilters({ priceMin: event.target.value === "" ? null : Math.max(0, Number(event.target.value)) })}
              />
            </div>
            <div>
              <label className={ui.label} htmlFor="filter-pmax">Price to (KES)</label>
              <input
                key={`pmax-${inputsKey}`}
                id="filter-pmax"
                className={ui.input}
                type="number"
                inputMode="numeric"
                min="0"
                defaultValue={filters.priceMax ?? ""}
                onChange={(event) => setFilters({ priceMax: event.target.value === "" ? null : Math.max(0, Number(event.target.value)) })}
              />
            </div>
            <label className={styles.toggle}>
              <input
                type="checkbox"
                checked={filters.moving}
                onChange={(event) => setFilters({ moving: event.target.checked })}
              />
              Only products gaining reviews
            </label>
            <button
              className={cx(ui.button, ui.ghost, ui.small)}
              type="button"
              disabled={activeFilterCount === 0}
              onClick={() => {
                clearFilters();
                setFiltersOpen(false);
              }}
            >
              Clear filters
            </button>
          </div>
        ) : null}
      </section>

      {state.status === "loading" ? <LoadingRows /> : null}
      {state.status === "error" ? (
        <StatePanel
          kind="error"
          title="The shortlist could not be opened."
          action={<button className={cx(ui.button, ui.primary)} type="button" onClick={reload}>Try again</button>}
        >
          {state.message}
        </StatePanel>
      ) : null}

      {data && data.opportunities.length === 0 && data.tracked.length === 0 ? (
        <PreparingState marketNames={preferences.map((item) => item.category_name)} />
      ) : null}

      {data && (data.opportunities.length > 0 || data.tracked.length > 0) ? (
        <section aria-label="Opportunity shortlist">
          <div className={styles.resultBar}>
            <span>
              {rows.length} {rows.length === 1 ? "product" : "products"}
              {filters.market === "tracked" ? " tracked" : ""} · sorted by {SORT_LABELS[filters.sort].toLowerCase()}
              {data.opportunities.length >= SHORTLIST_LIMIT ? ` · top ${SHORTLIST_LIMIT} by score` : ""}
            </span>
            {hasEstimates ? (
              <Badge tone="warning">
                Max landed cost estimated at {formatScore(targetMarginBps)} margin · {formatFeePercent(feeAssumptionBps)} fee
              </Badge>
            ) : null}
          </div>
          {rows.length === 0 ? (
            <StatePanel
              title={filters.market === "tracked" && activeFilterCount === 0 ? "Nothing tracked yet" : "No products match"}
              action={
                filters.market === "tracked" && activeFilterCount === 0 ? (
                  <button className={ui.button} type="button" onClick={() => setFilters({ market: "all" })}>Explore all markets</button>
                ) : (
                  <button
                    className={ui.button}
                    type="button"
                    onClick={clearFilters}
                  >
                    Clear filters
                  </button>
                )
              }
            >
              {filters.market === "tracked" && activeFilterCount === 0
                ? "Open a product and save it to keep its evidence, quote and sourcing status together."
                : "Loosen the filters or choose another market."}
            </StatePanel>
          ) : (
            <>
              <DeskTable
                rows={rows}
                filters={filters}
                onSort={onSort}
                onOpen={(opportunity) => router.push(evidenceHref(opportunity))}
              />
              <DeskCards rows={rows} />
            </>
          )}
        </section>
      ) : null}
    </div>
  );
}
