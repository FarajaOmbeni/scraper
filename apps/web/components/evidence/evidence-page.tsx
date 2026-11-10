"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { PricingAssumptions } from "@/components/pricing-assumptions";
import { OpportunityDetail } from "@/components/research-desk";
import {
  Badge,
  ConfidenceBadge,
  MarketplaceBadge,
  Notice,
  ScoreRing,
  Skeleton,
  StatePanel,
  Tabs,
  cx,
  ui,
} from "@/components/ui";
import { fetchHistory, saveOpportunity } from "@/lib/data/research";
import {
  ceilingAtMargin,
  opportunityRef,
  rememberActiveOpportunity,
} from "@/lib/desk";
import { formatFeePercent } from "@/lib/fee-assumption";
import { marketplaceForUrl } from "@/lib/marketplaces";
import {
  formatMoney,
  formatScore,
  relativeFreshness,
  sourcingStatusLabel,
  type HistoryPoint,
  type Opportunity,
} from "@/lib/research";
import { useResearchData } from "@/lib/research-data";
import { useReadyWorkspace } from "@/lib/workspace";

import { CeilingTab } from "./ceiling-tab";
import styles from "./evidence.module.css";
import { HistoryTab, OverviewTab, WhyTab } from "./evidence-tabs";
import { QuoteTab, type QuoteDraft } from "./quote-tab";

export type EvidenceTab = "overview" | "why" | "history" | "ceiling" | "quote";

const TABS: ReadonlyArray<{ key: EvidenceTab; label: string }> = [
  { key: "overview", label: "Overview" },
  { key: "why", label: "Why it ranks" },
  { key: "history", label: "Price history" },
  { key: "ceiling", label: "Buying ceiling" },
  { key: "quote", label: "Supplier quote" },
];

function isTab(value: string | null): value is EvidenceTab {
  return TABS.some((tab) => tab.key === value);
}

const noopSubscribe = () => () => {};

/** Reads the shortlist order the desk last displayed, without touching storage during prerender. */
function useDeskOrderRaw(): string | null {
  return useSyncExternalStore(
    noopSubscribe,
    () => {
      try {
        return window.sessionStorage.getItem("sokoscope:desk-order");
      } catch {
        return null;
      }
    },
    () => null,
  );
}

export type HistoryState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; points: HistoryPoint[] };

function useHistory(tenantId: string, scoreId: string | null): HistoryState {
  const [result, setResult] = useState<{ id: string; state: HistoryState } | null>(null);
  useEffect(() => {
    if (!scoreId) return;
    let active = true;
    fetchHistory(tenantId, scoreId)
      .then((points) => {
        if (active) setResult({ id: scoreId, state: { status: "ready", points } });
      })
      .catch((caught: unknown) => {
        if (active) {
          setResult({
            id: scoreId,
            state: {
              status: "error",
              message: caught instanceof Error ? caught.message : "History could not be read.",
            },
          });
        }
      });
    return () => {
      active = false;
    };
  }, [tenantId, scoreId]);
  return result && result.id === scoreId ? result.state : { status: "loading" };
}

const EMPTY_QUOTE: QuoteDraft = { unit: "", freight: "", duty: "" };

export function EvidencePage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const scoreId = searchParams.get("id");
  const requestedTab = searchParams.get("tab");
  const tab: EvidenceTab = isTab(requestedTab) ? requestedTab : "overview";

  const workspaceContext = useReadyWorkspace();
  const { workspace, session, targetMarginBps, feeAssumptionBps } = workspaceContext;
  const research = useResearchData();
  const opportunity = scoreId ? research.find(scoreId) : undefined;
  const history = useHistory(workspace.id, opportunity ? scoreId : null);

  const [bridgeOpen, setBridgeOpen] = useState(false);
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveError, setSaveError] = useState<string>();
  const [quotes, setQuotes] = useState<Record<string, QuoteDraft>>({});
  const quote = (scoreId && quotes[scoreId]) || EMPTY_QUOTE;

  const orderRaw = useDeskOrderRaw();
  const order = useMemo(() => {
    try {
      const parsed = orderRaw ? (JSON.parse(orderRaw) as { ids?: unknown; search?: unknown }) : null;
      return {
        ids: Array.isArray(parsed?.ids) ? (parsed.ids.filter((id) => typeof id === "string") as string[]) : [],
        search: typeof parsed?.search === "string" ? parsed.search : "",
      };
    } catch {
      return { ids: [] as string[], search: "" };
    }
  }, [orderRaw]);
  const position = scoreId ? order.ids.indexOf(scoreId) : -1;
  const previousId = position > 0 ? order.ids[position - 1] : null;
  const nextId = position >= 0 && position < order.ids.length - 1 ? order.ids[position + 1] : null;
  const deskHref = `/desk/${order.search ? `?${order.search}` : ""}`;

  function hrefFor(id: string, nextTab: EvidenceTab = tab): string {
    const params = new URLSearchParams({ id });
    if (nextTab !== "overview") params.set("tab", nextTab);
    return `/opportunity/?${params.toString()}`;
  }

  function setTab(nextTab: EvidenceTab) {
    if (scoreId) router.replace(hrefFor(scoreId, nextTab), { scroll: false });
  }

  useEffect(() => {
    if (scoreId && opportunity) rememberActiveOpportunity(scoreId);
  }, [scoreId, opportunity]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.metaKey || event.ctrlKey || event.altKey || bridgeOpen) return;
      const target = event.target as HTMLElement | null;
      if (target && (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)) {
        return;
      }
      const params = new URLSearchParams(window.location.search);
      const currentTab = params.get("tab");
      const keepTab = isTab(currentTab) ? currentTab : "overview";
      const go = (id: string | null) => {
        if (!id) return;
        const next = new URLSearchParams({ id });
        if (keepTab !== "overview") next.set("tab", keepTab);
        router.push(`/opportunity/?${next.toString()}`, { scroll: false });
      };
      if (event.key === "j") go(nextId);
      if (event.key === "k") go(previousId);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [nextId, previousId, router, bridgeOpen]);

  if (!scoreId) {
    return (
      <StatePanel
        title="Choose a product to inspect"
        action={<Link className={cx(ui.button, ui.primary)} href="/desk/">Open the research desk</Link>}
      >
        The evidence file opens from a product on your research desk.
      </StatePanel>
    );
  }

  if (research.state.status === "loading") {
    return (
      <div className={styles.page} aria-live="polite" aria-label="Opening the evidence file">
        <Skeleton height={120} />
        <Skeleton height={40} />
        <Skeleton height={260} />
      </div>
    );
  }

  if (research.state.status === "error") {
    return (
      <StatePanel
        kind="error"
        title="The evidence file could not be opened."
        action={<button className={cx(ui.button, ui.primary)} type="button" onClick={research.reload}>Try again</button>}
      >
        {research.state.message}
      </StatePanel>
    );
  }

  if (!opportunity) {
    return (
      <StatePanel
        title="This recommendation isn't in your current shortlist"
        action={<Link className={cx(ui.button, ui.primary)} href="/desk/">Back to the research desk</Link>}
      >
        It may belong to a market you no longer follow, or a newer score has replaced it.
      </StatePanel>
    );
  }

  const current: Opportunity = opportunity;
  const marketplace = marketplaceForUrl(current.canonical_url);
  const ceiling = ceilingAtMargin(current, targetMarginBps, feeAssumptionBps);

  async function save() {
    setSaveBusy(true);
    setSaveError(undefined);
    try {
      const status = await saveOpportunity(workspace.id, session.user.id, current.opportunity_score_id);
      research.markSaved(current.opportunity_score_id, true, status);
    } catch (caught) {
      setSaveError(caught instanceof Error ? caught.message : "The product could not be saved.");
    } finally {
      setSaveBusy(false);
    }
  }

  const tabContent = (() => {
    switch (tab) {
      case "why":
        return <WhyTab opportunity={current} />;
      case "history":
        return <HistoryTab opportunity={current} history={history} />;
      case "ceiling":
        return <CeilingTab opportunity={current} />;
      case "quote":
        return (
          <QuoteTab
            opportunity={current}
            draft={quote}
            onDraftChange={(next) => setQuotes((all) => ({ ...all, [current.opportunity_score_id]: next }))}
          />
        );
      default:
        return (
          <OverviewTab
            opportunity={current}
            history={history}
            ceiling={ceiling}
            onTab={setTab}
          />
        );
    }
  })();

  return (
    <div className={styles.page}>
      <nav className={styles.breadcrumb} aria-label="Breadcrumb">
        <Link href={deskHref}>Research desk</Link>
        <span aria-hidden="true">›</span>
        <span>Evidence file</span>
        <span aria-hidden="true">›</span>
        <span aria-current="page">{opportunityRef(current.opportunity_score_id)}</span>
      </nav>

      <header className={styles.header}>
        <div className={styles.headerCopy}>
          <p className={styles.kicker}>
            <MarketplaceBadge marketplace={marketplace} />
            <span>{current.category_name}</span>
            <span>Recommendation {opportunityRef(current.opportunity_score_id)}</span>
          </p>
          <h1>{current.title}</h1>
          <div className={styles.headerBadges}>
            <ConfidenceBadge grade={current.confidence_grade} />
            <Badge plain>{relativeFreshness(current.latest_observed_at)}</Badge>
            {current.saved ? <Badge tone="info">{sourcingStatusLabel(current.sourcing_status ?? "SAVED")}</Badge> : null}
          </div>
          <p className={styles.snapshot}>Score snapshot {current.score_date} · compared with {current.category_sample_size} products in {current.category_name}</p>
        </div>
        <div className={styles.headerScore}>
          <ScoreRing valueBps={current.weighted_score_bps} large />
          <span>Opportunity score</span>
        </div>
      </header>

      <div className={styles.stepper}>
        <Link
          className={cx(ui.button, ui.small, ui.ghost)}
          href={previousId ? hrefFor(previousId) : "#"}
          aria-disabled={!previousId}
          tabIndex={previousId ? undefined : -1}
          onClick={(event) => { if (!previousId) event.preventDefault(); }}
        >
          ← Previous <kbd>k</kbd>
        </Link>
        <span>{position >= 0 ? `${position + 1} of ${order.ids.length} in your shortlist` : "Not in the current shortlist view"}</span>
        <Link
          className={cx(ui.button, ui.small, ui.ghost)}
          href={nextId ? hrefFor(nextId) : "#"}
          aria-disabled={!nextId}
          tabIndex={nextId ? undefined : -1}
          onClick={(event) => { if (!nextId) event.preventDefault(); }}
        >
          Next <kbd>j</kbd> →
        </Link>
      </div>

      <div className={styles.layout}>
        <div className={styles.mainColumn}>
          <Tabs label="Evidence sections" tabs={TABS} active={tab} onChange={setTab} idPrefix="evidence" />
          <section id="evidence-panel" role="tabpanel" aria-labelledby={`evidence-tab-${tab}`} className={styles.panel}>
            {tabContent}
          </section>
        </div>

        <aside className={styles.rail} aria-label="Next actions">
          <section className={styles.railCard}>
            <p className={styles.railKicker}>Next action</p>
            {current.saved ? (
              <>
                <strong>Tracked · {sourcingStatusLabel(current.sourcing_status ?? "SAVED")}</strong>
                <p>Quotes, notes and sourcing progress stay tied to this exact recommendation.</p>
                <button className={cx(ui.button, ui.primary)} type="button" onClick={() => setBridgeOpen(true)}>
                  Open sourcing & listing
                </button>
              </>
            ) : (
              <>
                <strong>Keep this recommendation</strong>
                <p>Saving starts a sourcing tracker that keeps this exact score, even after newer ones arrive.</p>
                <button className={cx(ui.button, ui.primary)} type="button" disabled={saveBusy} onClick={() => void save()}>
                  {saveBusy ? "Saving…" : "Save opportunity"}
                </button>
              </>
            )}
            {saveError ? <p className={styles.error} role="alert">{saveError}</p> : null}
            <a className={cx(ui.button)} href={current.canonical_url} target="_blank" rel="noreferrer">
              View on {marketplace.shortName} ↗
            </a>
          </section>

          <section className={styles.railCard}>
            <p className={styles.railKicker}>Your pricing assumptions</p>
            <PricingAssumptions idPrefix="rail" showFee={ceiling.basis === "estimated"} />
            <div className={styles.railFigure}>
              <span>Max landed cost at {formatScore(targetMarginBps)} margin</span>
              <strong>
                {ceiling.valueMinor === null
                  ? "Not available"
                  : ceiling.feasible === false
                    ? "Not feasible"
                    : formatMoney(ceiling.valueMinor, current.currency)}
              </strong>
              <small>
                {ceiling.basis === "estimated"
                  ? `Estimate · ${formatFeePercent(feeAssumptionBps)} fee assumption`
                  : "Verified marketplace fees"}
              </small>
            </div>
          </section>

          <section className={styles.railCard}>
            <p className={styles.railKicker}>Confidence</p>
            <ConfidenceBadge grade={current.confidence_grade} />
            <p>
              Combines how many days were observed, how complete each window is, which score components
              are available and how many comparable products exist. It is not a sales forecast.
            </p>
          </section>

          <p className={styles.keyboardHint}>
            Tip: press <kbd>j</kbd> / <kbd>k</kbd> to move through your shortlist.
          </p>
        </aside>
      </div>

      {current.warnings.length > 0 && tab === "overview" ? (
        <Notice tone="warning" title="Read before sourcing">
          {current.warnings.map((warning) => warning.message).filter(Boolean).join(" ")}
        </Notice>
      ) : null}

      {bridgeOpen ? (
        <OpportunityDetail
          opportunity={current}
          workspace={workspace}
          session={session}
          onClose={() => setBridgeOpen(false)}
          onSavedChange={research.markSaved}
          feeAssumptionBps={feeAssumptionBps}
          onFeeAssumptionChange={workspaceContext.setFeeAssumption}
        />
      ) : null}
    </div>
  );
}
