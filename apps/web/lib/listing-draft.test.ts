import { expect, it } from "vitest";

import {
  buildListingDraft,
  defaultSellerSku,
  LISTING_CATEGORY_TEMPLATES,
  LISTING_DRAFT_SCHEMA_VERSION,
  LISTING_TEMPLATE_VERSION,
  validateListingDraft,
  type ListingDraftInput,
} from "./listing-draft";

const input: ListingDraftInput = {
  categoryKey: "phones-tablets",
  productName: "Nova 10 Smartphone",
  brand: "Acme",
  model: "N10",
  sellerSku: "SOKO-NOVA10",
  featureValues: ["4G dual SIM", "128 GB", "5000 mAh; phone and USB cable"],
  packageContents: ["Phone", "USB cable"],
  listingPriceMinor: 2499000,
  currency: "KES",
  opportunityScoreId: "4f3bc0ab-79e7-4c52-a093-9dbe7285c24b",
  sourceListingId: "AC123MP",
};

it("builds a strict deterministic draft from a category template", () => {
  const draft = buildListingDraft(input);

  expect(draft.schemaVersion).toBe(LISTING_DRAFT_SCHEMA_VERSION);
  expect(draft.templateVersion).toBe(LISTING_TEMPLATE_VERSION);
  expect(draft.title).toBe("Acme Nova 10 Smartphone N10");
  expect(draft.keyFeatures.map((feature) => feature.label)).toEqual([
    "Connectivity",
    "Storage / capacity",
    "Battery & package",
  ]);
  expect(validateListingDraft(draft).valid).toBe(true);
});

it("defines a reviewed template for every research category", () => {
  expect(Object.keys(LISTING_CATEGORY_TEMPLATES).sort()).toEqual([
    "category-fashion-by-jumia",
    "electronics",
    "health-beauty",
    "home-office",
    "phones-tablets",
  ]);
});

it("rejects unknown fields under the strict schema", () => {
  const draft = { ...buildListingDraft(input), inventedClaim: "Best seller" };
  const result = validateListingDraft(draft);

  expect(result.valid).toBe(false);
  expect(result.errors.includes("Draft output has missing or unknown fields.")).toBeTruthy();
});

it("rejects incomplete features and invalid recommendation identity", () => {
  const draft = buildListingDraft(input);
  const result = validateListingDraft({
    ...draft,
    keyFeatures: draft.keyFeatures.slice(0, 2),
    source: { ...draft.source, opportunityScoreId: "not-a-uuid" },
  });

  expect(result.valid).toBe(false);
  expect(result.errors.includes("Exactly three category features are required.")).toBeTruthy();
  expect(result.errors.includes("Recommendation score identity is invalid.")).toBeTruthy();
});

it("creates a stable safe SKU from a marketplace identity", () => {
  expect(defaultSellerSku("jumia-ke / AB-123")).toBe("SOKO-JUMIAKEAB123");
});
