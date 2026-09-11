"use client";

import { useMemo, useState } from "react";

import { ImageQualityPanel } from "@/components/image-quality-panel";
import { assessImageQuality } from "@/lib/image-quality";
import { formatMoney, formatScore, sentenceCase, type Opportunity } from "@/lib/research";

const DEMO_IMAGE_QUALITY = assessImageQuality({
  width: 1500,
  height: 1500,
  laplacianVariance: 78,
  subjectCoverageBps: 5_810,
  sourceMinPaddingBps: 420,
  whiteBorderBps: 10_000,
  edgeDensityBps: 860,
});

const DEMO_OPPORTUNITIES: Opportunity[] = [
  {
    opportunity_score_id: "demo-power-bank",
    listing_id: "demo-listing-1",
    source_listing_id: "DEMO-001",
    title: "30,000 mAh fast-charge power bank",
    canonical_url: "https://www.jumia.co.ke/",
    score_date: "2026-09-11",
    category_key: "electronics",
    category_name: "Electronics",
    category_sample_size: 42,
    weighted_score_bps: 8400,
    demand_score_bps: 8800,
    margin_headroom_score_bps: 8100,
    competition_score_bps: 7300,
    freshness_score_bps: 9200,
    confidence_score_bps: 7900,
    confidence_grade: "HIGH",
    market_price_minor: 349_900,
    currency: "KES",
    maximum_landed_cost_minor: 217_400,
    target_margin_bps: 2000,
    price_min_minor: 329_900,
    price_max_minor: 379_900,
    price_change_bps: -526,
    review_growth_delta: 36,
    coverage_bps: 10_000,
    latest_observed_at: "2026-09-11T16:00:00Z",
    latest_review_count: 418,
    latest_rating: 4.4,
    latest_stock_status: "IN_STOCK",
    explanations: [
      { component: "demand", message: "Reviews increased on 11 of the last 14 observed days." },
      { component: "price", message: "The current price sits near the lower end of its 14-day range." },
      { component: "freshness", message: "A complete observation arrived in today’s collection window." },
    ],
    warnings: [{ code: "DEMO", message: "Sample evidence for interface review only." }],
    saved: true,
    sourcing_status: "EVALUATING",
  },
  {
    opportunity_score_id: "demo-cooker",
    listing_id: "demo-listing-2",
    source_listing_id: "DEMO-002",
    title: "Three-burner tabletop gas cooker",
    canonical_url: "https://www.jumia.co.ke/",
    score_date: "2026-09-11",
    category_key: "home-office",
    category_name: "Home & office",
    category_sample_size: 37,
    weighted_score_bps: 7900,
    demand_score_bps: 7200,
    margin_headroom_score_bps: 8600,
    competition_score_bps: 7500,
    freshness_score_bps: 8700,
    confidence_score_bps: 7600,
    confidence_grade: "MEDIUM",
    market_price_minor: 649_900,
    currency: "KES",
    maximum_landed_cost_minor: 399_800,
    target_margin_bps: 2000,
    price_min_minor: 619_900,
    price_max_minor: 699_900,
    price_change_bps: -429,
    review_growth_delta: 18,
    coverage_bps: 9_286,
    latest_observed_at: "2026-09-11T15:40:00Z",
    latest_review_count: 193,
    latest_rating: 4.2,
    latest_stock_status: "IN_STOCK",
    explanations: [
      { component: "margin", message: "The verified fee schedule leaves useful buying headroom." },
      { component: "competition", message: "Visible category competition is below its recent median." },
    ],
    warnings: [{ code: "DEMO", message: "Sample evidence for interface review only." }],
    saved: false,
    sourcing_status: null,
  },
  {
    opportunity_score_id: "demo-serum",
    listing_id: "demo-listing-3",
    source_listing_id: "DEMO-003",
    title: "Niacinamide face serum, 30 ml",
    canonical_url: "https://www.jumia.co.ke/",
    score_date: "2026-09-11",
    category_key: "health-beauty",
    category_name: "Health & beauty",
    category_sample_size: 51,
    weighted_score_bps: 7400,
    demand_score_bps: 8200,
    margin_headroom_score_bps: 6900,
    competition_score_bps: 6400,
    freshness_score_bps: 8300,
    confidence_score_bps: 7100,
    confidence_grade: "MEDIUM",
    market_price_minor: 129_900,
    currency: "KES",
    maximum_landed_cost_minor: 72_600,
    target_margin_bps: 2500,
    price_min_minor: 119_900,
    price_max_minor: 149_900,
    price_change_bps: 0,
    review_growth_delta: 27,
    coverage_bps: 8_571,
    latest_observed_at: "2026-09-11T15:10:00Z",
    latest_review_count: 264,
    latest_rating: 4.3,
    latest_stock_status: "IN_STOCK",
    explanations: [
      { component: "demand", message: "Review movement is strong relative to comparable beauty listings." },
      { component: "confidence", message: "Twelve complete daily observations support this early signal." },
    ],
    warnings: [{ code: "DEMO", message: "Sample evidence for interface review only." }],
    saved: false,
    sourcing_status: null,
  },
];

function DemoScoreRing({ value }: { value: number }) {
  const percent = Math.round(value / 100);
  return (
    <span className="score-ring" style={{ "--score": `${percent * 3.6}deg` } as React.CSSProperties}>
      <strong>{percent}</strong>
      <small>/ 100</small>
    </span>
  );
}

export function DemoDesk({ onExit }: { onExit: () => void }) {
  const [activeCategory, setActiveCategory] = useState("all");
  const [selected, setSelected] = useState<Opportunity>();
  const [tracked, setTracked] = useState(new Set(["demo-power-bank"]));
  const visible = useMemo(
    () => activeCategory === "all"
      ? DEMO_OPPORTUNITIES
      : activeCategory === "tracked"
        ? DEMO_OPPORTUNITIES.filter((item) => tracked.has(item.opportunity_score_id))
        : DEMO_OPPORTUNITIES.filter((item) => item.category_key === activeCategory),
    [activeCategory, tracked],
  );

  function toggleTracked(opportunity: Opportunity) {
    setTracked((current) => {
      const next = new Set(current);
      if (next.has(opportunity.opportunity_score_id)) next.delete(opportunity.opportunity_score_id);
      else next.add(opportunity.opportunity_score_id);
      return next;
    });
  }

  return (
    <main className="research-shell demo-desk">
      <section className="demo-notice" aria-label="Demo mode notice">
        <div><strong>Interface preview</strong><span>Sample data · nothing here is saved</span></div>
        <button type="button" onClick={onExit}>Connect real data</button>
      </section>

      <section className="research-heading">
        <div>
          <p className="kicker">Nairobi Demo Shop / market desk</p>
          <h1>Products worth a closer look.</h1>
          <p>Ranked evidence for sourcing decisions—not estimated sales or guaranteed outcomes.</p>
        </div>
        <div className="desk-stamp">
          <span>03</span>
          <p>publishable<br />signals</p>
          <small>{tracked.size} tracked</small>
        </div>
      </section>

      <nav className="category-filter" aria-label="Filter demo shortlist by market">
        {[
          ["all", "All markets", DEMO_OPPORTUNITIES.length],
          ["tracked", "Tracked", tracked.size],
          ["electronics", "Electronics", 1],
          ["home-office", "Home & office", 1],
          ["health-beauty", "Health & beauty", 1],
        ].map(([key, label, count]) => (
          <button
            type="button"
            key={String(key)}
            className={activeCategory === key ? "active" : ""}
            onClick={() => setActiveCategory(String(key))}
          >
            {label} <span>{count}</span>
          </button>
        ))}
      </nav>

      <section className="shortlist" aria-label="Sample opportunity shortlist">
        <div className="shortlist-labels" aria-hidden="true">
          <span>Rank / product</span><span>Market evidence</span><span>Score</span>
        </div>
        {visible.map((opportunity, index) => (
          <article className="opportunity-card" key={opportunity.opportunity_score_id}>
            <button className="opportunity-open" type="button" onClick={() => setSelected(opportunity)}>
              <span className="opportunity-rank">{String(index + 1).padStart(2, "0")}</span>
              <span className="opportunity-copy">
                <small>{opportunity.category_name}</small>
                <strong>{opportunity.title}</strong>
                <em>Observed today · {sentenceCase(opportunity.confidence_grade)} confidence</em>
              </span>
              <span className="opportunity-market">
                <small>Observed price</small>
                <strong>{formatMoney(opportunity.market_price_minor, opportunity.currency)}</strong>
                <em>+{opportunity.review_growth_delta} reviews / 14d</em>
              </span>
              <DemoScoreRing value={opportunity.weighted_score_bps} />
            </button>
            <button
              className={`quick-save ${tracked.has(opportunity.opportunity_score_id) ? "saved" : ""}`}
              type="button"
              aria-label="Open sample opportunity"
              onClick={() => setSelected(opportunity)}
            >
              {tracked.has(opportunity.opportunity_score_id) ? "★" : "☆"}
            </button>
          </article>
        ))}
        {visible.length === 0 ? (
          <p className="filtered-empty">No opportunities are tracked in this preview yet.</p>
        ) : null}
      </section>

      {selected ? (
        <div className="detail-scrim" role="presentation" onMouseDown={() => setSelected(undefined)}>
          <aside
            className="detail-sheet"
            role="dialog"
            aria-modal="true"
            aria-labelledby="demo-detail-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="detail-topline">
              <span>Sample evidence · {selected.category_name}</span>
              <button type="button" onClick={() => setSelected(undefined)}>Close ×</button>
            </div>
            <div className="detail-title-row">
              <div><p className="kicker">Evidence file / demo</p><h2 id="demo-detail-title">{selected.title}</h2></div>
              <DemoScoreRing value={selected.weighted_score_bps} />
            </div>
            <section className="price-ledger" aria-label="Sample price and buying-cost summary">
              <div><span>Observed market price</span><strong>{formatMoney(selected.market_price_minor, selected.currency)}</strong></div>
              <div><span>14-day range</span><strong>{formatMoney(selected.price_min_minor, selected.currency)} — {formatMoney(selected.price_max_minor, selected.currency)}</strong></div>
              <div className="acid-cell"><span>Maximum landed cost</span><strong>{formatMoney(selected.maximum_landed_cost_minor, selected.currency)}</strong><small>At {formatScore(selected.target_margin_bps)} target margin</small></div>
            </section>
            <section className="scenario-section">
              <div className="detail-section-heading"><div><p className="kicker">Buying decision</p><h3>Know the ceiling before you source.</h3></div><span>Verified-fee sample</span></div>
              <p className="scenario-intro">This view turns the observed selling price into a maximum landed buying cost after marketplace fees, risk allowances and your target margin.</p>
              <div className="demo-ceiling">
                <span>Keep unit cost, freight and duty below</span>
                <strong>{formatMoney(selected.maximum_landed_cost_minor, selected.currency)}</strong>
                <small>Sample calculation · editable margins are available with connected data</small>
              </div>
            </section>
            <section className="score-breakdown">
              <div className="detail-section-heading"><div><p className="kicker">Why it ranks</p><h3>Signal breakdown</h3></div><span>{sentenceCase(selected.confidence_grade)} confidence</span></div>
              <div className="component-grid">
                {[
                  ["Demand", selected.demand_score_bps],
                  ["Margin headroom", selected.margin_headroom_score_bps],
                  ["Competition", selected.competition_score_bps],
                  ["Freshness", selected.freshness_score_bps],
                ].map(([label, value]) => (
                  <div key={String(label)}><span>{label}</span><strong>{formatScore(value as number)}</strong><i style={{ width: `${Number(value) / 100}%` }} /></div>
                ))}
              </div>
              <ul className="explanation-list">
                {selected.explanations.map((explanation, index) => (
                  <li key={`${explanation.component}-${index}`}><span>{String(index + 1).padStart(2, "0")}</span><p>{explanation.message}</p></li>
                ))}
              </ul>
            </section>
            <section className="demo-image-gate">
              <div className="detail-section-heading">
                <div><p className="kicker">Next in the workflow</p><h3>Listing image gate</h3></div>
                <span>Runs on device</span>
              </div>
              <p className="scenario-intro">
                After you upload a product photo, the prepared 1500 × 1500 result is checked before
                you can retain it. This sample shows a passing result.
              </p>
              <ImageQualityPanel report={DEMO_IMAGE_QUALITY} />
            </section>
            <div className="warning-note"><strong>Preview data</strong><p>These numbers are illustrative. Connected workspaces only show source-backed, publishable recommendations.</p></div>
            <div className="detail-actions">
              <button type="button" onClick={() => toggleTracked(selected)}>
                {tracked.has(selected.opportunity_score_id) ? "Remove from demo tracker" : "Track this sample"}
              </button>
            </div>
          </aside>
        </div>
      ) : null}
    </main>
  );
}
