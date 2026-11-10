"use client";

import { type FormEvent, useEffect, useMemo, useState } from "react";

import {
  buildListingDraft,
  defaultSellerSku,
  templateForCategory,
  type ListingDraftContent,
  type ListingDraftInput,
} from "@/lib/listing-draft";
import {
  formatMoney,
  type ListingDraftRecord,
  type ListingProject,
  type Opportunity,
} from "@/lib/research";
import { getSupabaseBrowserClient } from "@/lib/supabase";

type ListingDraftPanelProps = {
  listingProject: ListingProject;
  opportunity: Opportunity;
  hasQualityCheckedImage: boolean;
  onProjectDrafting: () => void;
};

type StoredDraftRow = Omit<ListingDraftRecord, "listing_draft_id"> & {
  id?: string;
  listing_draft_id?: string;
};

function normalizeDraft(row: StoredDraftRow): ListingDraftRecord {
  const id = row.listing_draft_id ?? row.id;
  if (!id) throw new Error("The saved listing draft has no identity.");
  return { ...row, listing_draft_id: id };
}

function DraftPreview({ content }: { content: ListingDraftContent }) {
  return (
    <article className="listing-draft-preview" aria-label="Deterministic listing draft preview">
      <header>
        <div>
          <span>Customer-facing preview</span>
          <h6>{content.title}</h6>
        </div>
        <b>{formatMoney(content.listingPriceMinor, content.currency)}</b>
      </header>
      <p>{content.description}</p>
      <ul>
        {content.keyFeatures.map((feature) => (
          <li key={feature.label}>
            <span aria-hidden="true">+</span>
            <div><strong>{feature.label}</strong><small>{feature.value}</small></div>
          </li>
        ))}
      </ul>
      <footer>
        <span>SKU <strong>{content.sellerSku}</strong></span>
        <span>In the box <strong>{content.packageContents.join(", ")}</strong></span>
      </footer>
    </article>
  );
}

export function ListingDraftPanel({
  listingProject,
  opportunity,
  hasQualityCheckedImage,
  onProjectDrafting,
}: ListingDraftPanelProps) {
  const template = templateForCategory(opportunity.category_key);
  const [loadState, setLoadState] = useState<"loading" | "ready" | "error">("loading");
  const [savedDraft, setSavedDraft] = useState<ListingDraftRecord>();
  const [productName, setProductName] = useState(opportunity.title.slice(0, 160));
  const [brand, setBrand] = useState("");
  const [model, setModel] = useState("");
  const [sellerSku, setSellerSku] = useState(defaultSellerSku(opportunity.source_listing_id));
  const [featureValues, setFeatureValues] = useState<[string, string, string]>(["", "", ""]);
  const [packageContents, setPackageContents] = useState("Product");
  const [priceMajor, setPriceMajor] = useState((opportunity.market_price_minor / 100).toFixed(0));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string>();

  useEffect(() => {
    let active = true;
    void getSupabaseBrowserClient()
      .from("listing_drafts")
      .select(
        "id,listing_project_id,opportunity_score_id,draft_number,schema_version,template_version,category_key,generated_content,created_at",
      )
      .eq("listing_project_id", listingProject.listing_project_id)
      .eq("draft_number", 1)
      .maybeSingle()
      .then((result) => {
        if (!active) return;
        if (result.error) {
          setMessage(result.error.message);
          setLoadState("error");
          return;
        }
        if (result.data) setSavedDraft(normalizeDraft(result.data as StoredDraftRow));
        setLoadState("ready");
      });
    return () => {
      active = false;
    };
  }, [listingProject.listing_project_id]);

  const draftInput = useMemo<ListingDraftInput>(() => ({
    categoryKey: opportunity.category_key,
    productName,
    brand,
    model,
    sellerSku,
    featureValues,
    packageContents: packageContents.split(/[\n,]/).map((item) => item.trim()).filter(Boolean),
    listingPriceMinor: Math.round(Number(priceMajor) * 100),
    currency: opportunity.currency,
    opportunityScoreId: opportunity.opportunity_score_id,
    sourceListingId: opportunity.source_listing_id,
  }), [
    brand,
    featureValues,
    model,
    opportunity,
    packageContents,
    priceMajor,
    productName,
    sellerSku,
  ]);

  const draftResult = useMemo(() => {
    try {
      return { content: buildListingDraft(draftInput), error: null };
    } catch (error) {
      return {
        content: null,
        error: error instanceof Error ? error.message : "Complete the required product facts.",
      };
    }
  }, [draftInput]);

  function updateFeature(index: number, value: string) {
    setFeatureValues((current) => {
      const next: [string, string, string] = [...current];
      next[index] = value;
      return next;
    });
  }

  async function generateDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draftResult.content || busy || !hasQualityCheckedImage) return;
    setBusy(true);
    setMessage(undefined);
    const result = await getSupabaseBrowserClient().rpc("create_tenant_listing_draft", {
      selected_listing_project_id: listingProject.listing_project_id,
      selected_content: draftResult.content,
    });
    if (result.error) {
      setMessage(result.error.message);
      setBusy(false);
      return;
    }
    const row = (result.data as StoredDraftRow[] | null)?.[0];
    if (!row) {
      setMessage("The listing draft was not returned.");
      setBusy(false);
      return;
    }
    setSavedDraft(normalizeDraft(row));
    setMessage("Initial draft locked to this recommendation and listing workspace.");
    setBusy(false);
    onProjectDrafting();
  }

  if (loadState === "loading") {
    return <div className="listing-draft-loading">Opening the listing composition desk…</div>;
  }

  if (loadState === "error") {
    return (
      <div className="listing-draft-blocked" role="alert">
        <strong>The listing composition desk could not be opened.</strong>
        <span>{message ?? "Check the listing-draft migration and try again."}</span>
      </div>
    );
  }

  if (!template) {
    return (
      <div className="listing-draft-blocked">
        <strong>No reviewed template for this category.</strong>
        <span>Return to research instead of generating an unverified generic listing.</span>
      </div>
    );
  }

  if (savedDraft) {
    return (
      <section className="listing-draft-panel saved" aria-labelledby={`draft-${savedDraft.listing_draft_id}`}>
        <div className="listing-draft-heading">
          <div>
            <p className="kicker">Listing composition</p>
            <h5 id={`draft-${savedDraft.listing_draft_id}`}>Initial draft generated.</h5>
          </div>
          <span>Draft 01 · immutable</span>
        </div>
        <div className="draft-provenance">
          <span>Schema <strong>{savedDraft.schema_version}</strong></span>
          <span>Template <strong>{savedDraft.template_version}</strong></span>
          <span>Recommendation <strong>{savedDraft.opportunity_score_id.slice(0, 8)}…</strong></span>
        </div>
        <DraftPreview content={savedDraft.generated_content} />
        <p className="draft-next-step">
          Next: run category, attribute, length and prohibited-content checks before editing or approval.
        </p>
        {message ? <p className="workflow-message" role="status">{message}</p> : null}
      </section>
    );
  }

  return (
    <section className="listing-draft-panel" aria-labelledby={`draft-${listingProject.listing_project_id}`}>
      <div className="listing-draft-heading">
        <div>
          <p className="kicker">Listing composition</p>
          <h5 id={`draft-${listingProject.listing_project_id}`}>Turn verified facts into a first draft.</h5>
        </div>
        <span>{template.name} · no AI</span>
      </div>
      {!hasQualityCheckedImage ? (
        <div className="draft-image-gate">
          <i aria-hidden="true">03</i>
          <div>
            <strong>Approve one quality-checked image first.</strong>
            <span>The listing desk unlocks after the image step retains a passing derivative.</span>
          </div>
        </div>
      ) : (
        <form className="listing-draft-workbench" onSubmit={(event) => void generateDraft(event)}>
          <div className="draft-instructions">
            <span>Reviewed category template</span>
            <strong>{template.helper}</strong>
            <small>
              Marketplace evidence suggests the starting title and price. Confirm every product fact
              yourself; the template does not invent missing attributes.
            </small>
          </div>
          <div className="draft-fields">
            <label className="draft-field wide">
              <span>Product name <b>{productName.length}/160</b></span>
              <input
                required
                maxLength={160}
                value={productName}
                onChange={(event) => setProductName(event.target.value)}
              />
            </label>
            <label className="draft-field">
              <span>Brand <b>Optional</b></span>
              <input maxLength={80} value={brand} onChange={(event) => setBrand(event.target.value)} />
            </label>
            <label className="draft-field">
              <span>Model <b>Optional</b></span>
              <input maxLength={80} value={model} onChange={(event) => setModel(event.target.value)} />
            </label>
            <label className="draft-field">
              <span>Seller SKU</span>
              <input
                required
                maxLength={64}
                pattern="[A-Za-z0-9._-]{3,64}"
                value={sellerSku}
                onChange={(event) => setSellerSku(event.target.value)}
              />
            </label>
            <label className="draft-field">
              <span>Listing price ({opportunity.currency})</span>
              <input
                required
                min="1"
                step="1"
                inputMode="numeric"
                type="number"
                value={priceMajor}
                onChange={(event) => setPriceMajor(event.target.value)}
              />
            </label>
          </div>
          <fieldset className="draft-feature-fields">
            <legend>Three buyer-facing facts</legend>
            {template.featureLabels.map((label, index) => (
              <label key={label}>
                <span><b>0{index + 1}</b>{label}</span>
                <textarea
                  required
                  maxLength={240}
                  rows={2}
                  value={featureValues[index]}
                  onChange={(event) => updateFeature(index, event.target.value)}
                  placeholder={`Enter verified ${label.toLowerCase()}`}
                />
              </label>
            ))}
          </fieldset>
          <label className="draft-field wide package-field">
            <span>Package contents <b>Separate with commas</b></span>
            <input
              required
              value={packageContents}
              onChange={(event) => setPackageContents(event.target.value)}
            />
          </label>
          <div className="draft-live-preview">
            {draftResult.content ? (
              <DraftPreview content={draftResult.content} />
            ) : (
              <div className="draft-preview-empty">
                <i aria-hidden="true">Aa</i>
                <strong>Your structured preview will appear here.</strong>
                <span>{draftResult.error}</span>
              </div>
            )}
          </div>
          <div className="draft-generate-actions">
            <span>
              <strong>Deterministic output</strong>
              <small>Schema v1 · category template v1 · recommendation identity retained</small>
            </span>
            <button type="submit" disabled={!draftResult.content || busy}>
              {busy ? "Generating…" : "Generate initial draft"}
            </button>
          </div>
          {message ? <p className="workflow-error" role="alert">{message}</p> : null}
        </form>
      )}
    </section>
  );
}
