export const LISTING_DRAFT_SCHEMA_VERSION = "listing-draft-v1";
export const LISTING_TEMPLATE_VERSION = "deterministic-category-v1";

export const LISTING_DRAFT_JSON_SCHEMA = {
  $schema: "https://json-schema.org/draft/2020-12/schema",
  $id: "https://sokoscope.app/schemas/listing-draft-v1.json",
  title: "SokoScope deterministic listing draft",
  type: "object",
  additionalProperties: false,
  required: [
    "schemaVersion",
    "templateVersion",
    "categoryKey",
    "title",
    "brand",
    "model",
    "sellerSku",
    "condition",
    "description",
    "keyFeatures",
    "packageContents",
    "listingPriceMinor",
    "currency",
    "source",
  ],
  properties: {
    schemaVersion: { const: LISTING_DRAFT_SCHEMA_VERSION },
    templateVersion: { const: LISTING_TEMPLATE_VERSION },
    categoryKey: { type: "string", minLength: 1, maxLength: 255 },
    title: { type: "string", minLength: 5, maxLength: 255 },
    brand: { type: ["string", "null"], minLength: 1, maxLength: 80 },
    model: { type: ["string", "null"], minLength: 1, maxLength: 80 },
    sellerSku: { type: "string", pattern: "^[A-Za-z0-9._-]{3,64}$" },
    condition: { const: "new" },
    description: { type: "string", minLength: 20, maxLength: 2000 },
    keyFeatures: {
      type: "array",
      minItems: 3,
      maxItems: 3,
      items: {
        type: "object",
        additionalProperties: false,
        required: ["label", "value"],
        properties: {
          label: { type: "string", minLength: 1, maxLength: 80 },
          value: { type: "string", minLength: 2, maxLength: 240 },
        },
      },
    },
    packageContents: {
      type: "array",
      minItems: 1,
      maxItems: 10,
      items: { type: "string", minLength: 1, maxLength: 120 },
    },
    listingPriceMinor: { type: "integer", minimum: 1 },
    currency: { type: "string", pattern: "^[A-Z]{3}$" },
    source: {
      type: "object",
      additionalProperties: false,
      required: ["opportunityScoreId", "sourceListingId"],
      properties: {
        opportunityScoreId: { type: "string", format: "uuid" },
        sourceListingId: { type: "string", minLength: 1, maxLength: 255 },
      },
    },
  },
} as const;

export type ListingDraftFeature = {
  label: string;
  value: string;
};

export type ListingDraftContent = {
  schemaVersion: typeof LISTING_DRAFT_SCHEMA_VERSION;
  templateVersion: typeof LISTING_TEMPLATE_VERSION;
  categoryKey: string;
  title: string;
  brand: string | null;
  model: string | null;
  sellerSku: string;
  condition: "new";
  description: string;
  keyFeatures: ListingDraftFeature[];
  packageContents: string[];
  listingPriceMinor: number;
  currency: string;
  source: {
    opportunityScoreId: string;
    sourceListingId: string;
  };
};

export type ListingDraftInput = {
  categoryKey: string;
  productName: string;
  brand: string;
  model: string;
  sellerSku: string;
  featureValues: [string, string, string];
  packageContents: string[];
  listingPriceMinor: number;
  currency: string;
  opportunityScoreId: string;
  sourceListingId: string;
};

export type ListingCategoryTemplate = {
  name: string;
  featureLabels: [string, string, string];
  helper: string;
};

export const LISTING_CATEGORY_TEMPLATES: Record<string, ListingCategoryTemplate> = {
  "phones-tablets": {
    name: "Phones & tablets",
    featureLabels: ["Connectivity", "Storage / capacity", "Battery & package"],
    helper: "State compatibility, capacity and exactly what ships with the device.",
  },
  electronics: {
    name: "Electronics",
    featureLabels: ["Primary function", "Power & connectivity", "Compatibility"],
    helper: "Lead with the job it performs, then name its power and compatibility boundaries.",
  },
  "health-beauty": {
    name: "Health & beauty",
    featureLabels: ["Size / quantity", "Product detail", "Usage guidance"],
    helper: "Use factual pack information and directions; avoid medical or guaranteed claims.",
  },
  "home-office": {
    name: "Home & office",
    featureLabels: ["Material & dimensions", "Primary use", "Care / assembly"],
    helper: "Give buyers the measurements, intended use and practical setup information.",
  },
  "category-fashion-by-jumia": {
    name: "Fashion",
    featureLabels: ["Material", "Size & fit", "Care guidance"],
    helper: "Describe the fabric and fit precisely; never infer sizing from the image.",
  },
};

const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SKU_PATTERN = /^[A-Za-z0-9._-]{3,64}$/;
const TOP_LEVEL_KEYS = new Set(LISTING_DRAFT_JSON_SCHEMA.required);

function normalized(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

function nullableText(value: string): string | null {
  const result = normalized(value);
  return result || null;
}

function distinctTitle(parts: Array<string | null>): string {
  const included: string[] = [];
  for (const part of parts) {
    if (!part) continue;
    const normalizedPart = normalized(part);
    if (!normalizedPart) continue;
    if (included.some((value) => value.toLowerCase() === normalizedPart.toLowerCase())) continue;
    included.push(normalizedPart);
  }
  return included.join(" ").slice(0, 255).trim();
}

export function defaultSellerSku(sourceListingId: string): string {
  const safeIdentity = sourceListingId.replace(/[^A-Za-z0-9]/g, "").toUpperCase().slice(-20);
  return `SOKO-${safeIdentity || "ITEM"}`;
}

export function templateForCategory(categoryKey: string): ListingCategoryTemplate | null {
  return LISTING_CATEGORY_TEMPLATES[categoryKey] ?? null;
}

export function buildListingDraft(input: ListingDraftInput): ListingDraftContent {
  const template = templateForCategory(input.categoryKey);
  if (!template) throw new Error("This category does not have a reviewed listing template yet.");
  const brand = nullableText(input.brand);
  const model = nullableText(input.model);
  const title = distinctTitle([brand, input.productName, model]);
  const keyFeatures = template.featureLabels.map((label, index) => ({
    label,
    value: normalized(input.featureValues[index]),
  }));
  const packageContents = input.packageContents.map(normalized).filter(Boolean);
  const featureSentences = keyFeatures.map((feature) => `${feature.label}: ${feature.value}`);
  const description = [
    `${title}.`,
    `${featureSentences.join(". ")}.`,
    `Package contents: ${packageContents.join(", ")}.`,
  ].join(" ").slice(0, 2000);
  const draft: ListingDraftContent = {
    schemaVersion: LISTING_DRAFT_SCHEMA_VERSION,
    templateVersion: LISTING_TEMPLATE_VERSION,
    categoryKey: input.categoryKey,
    title,
    brand,
    model,
    sellerSku: normalized(input.sellerSku),
    condition: "new",
    description,
    keyFeatures,
    packageContents,
    listingPriceMinor: input.listingPriceMinor,
    currency: input.currency,
    source: {
      opportunityScoreId: input.opportunityScoreId,
      sourceListingId: input.sourceListingId,
    },
  };
  const validation = validateListingDraft(draft);
  if (!validation.valid) throw new Error(validation.errors[0] ?? "The listing draft is invalid.");
  return draft;
}

function hasExactKeys(value: Record<string, unknown>, keys: Set<string>): boolean {
  const actual = Object.keys(value);
  return actual.length === keys.size && actual.every((key) => keys.has(key));
}

function isText(value: unknown, minimum: number, maximum: number): value is string {
  return typeof value === "string" && value.trim().length >= minimum && value.length <= maximum;
}

export function validateListingDraft(value: unknown): { valid: boolean; errors: string[] } {
  const errors: string[] = [];
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { valid: false, errors: ["Draft output must be an object."] };
  }
  const draft = value as Record<string, unknown>;
  if (!hasExactKeys(draft, TOP_LEVEL_KEYS)) errors.push("Draft output has missing or unknown fields.");
  if (draft.schemaVersion !== LISTING_DRAFT_SCHEMA_VERSION) errors.push("Schema version is invalid.");
  if (draft.templateVersion !== LISTING_TEMPLATE_VERSION) errors.push("Template version is invalid.");
  if (!isText(draft.categoryKey, 1, 255) || !templateForCategory(draft.categoryKey)) {
    errors.push("Category template is invalid.");
  }
  if (!isText(draft.title, 5, 255)) errors.push("Title must contain 5–255 characters.");
  if (draft.brand !== null && !isText(draft.brand, 1, 80)) errors.push("Brand is invalid.");
  if (draft.model !== null && !isText(draft.model, 1, 80)) errors.push("Model is invalid.");
  if (typeof draft.sellerSku !== "string" || !SKU_PATTERN.test(draft.sellerSku)) {
    errors.push("Seller SKU must use 3–64 letters, numbers, dots, dashes or underscores.");
  }
  if (draft.condition !== "new") errors.push("Only new-condition drafts are supported.");
  if (!isText(draft.description, 20, 2000)) errors.push("Description must contain 20–2,000 characters.");
  if (!Array.isArray(draft.keyFeatures) || draft.keyFeatures.length !== 3) {
    errors.push("Exactly three category features are required.");
  } else {
    for (const feature of draft.keyFeatures) {
      if (!feature || typeof feature !== "object" || Array.isArray(feature)) {
        errors.push("Every feature must be a label/value object.");
        continue;
      }
      const candidate = feature as Record<string, unknown>;
      if (!hasExactKeys(candidate, new Set(["label", "value"]))) {
        errors.push("Feature output has missing or unknown fields.");
      }
      if (!isText(candidate.label, 1, 80) || !isText(candidate.value, 2, 240)) {
        errors.push("Feature labels or values are invalid.");
      }
    }
  }
  if (!Array.isArray(draft.packageContents) || draft.packageContents.length < 1 || draft.packageContents.length > 10) {
    errors.push("Package contents must contain 1–10 items.");
  } else if (!draft.packageContents.every((item) => isText(item, 1, 120))) {
    errors.push("Every package item must contain 1–120 characters.");
  }
  if (!Number.isSafeInteger(draft.listingPriceMinor) || Number(draft.listingPriceMinor) < 1) {
    errors.push("Listing price must be a positive integer in minor units.");
  }
  if (typeof draft.currency !== "string" || !/^[A-Z]{3}$/.test(draft.currency)) {
    errors.push("Currency must be a three-letter uppercase code.");
  }
  if (!draft.source || typeof draft.source !== "object" || Array.isArray(draft.source)) {
    errors.push("Recommendation source identity is required.");
  } else {
    const source = draft.source as Record<string, unknown>;
    if (!hasExactKeys(source, new Set(["opportunityScoreId", "sourceListingId"]))) {
      errors.push("Recommendation source has missing or unknown fields.");
    }
    if (typeof source.opportunityScoreId !== "string" || !UUID_PATTERN.test(source.opportunityScoreId)) {
      errors.push("Recommendation score identity is invalid.");
    }
    if (!isText(source.sourceListingId, 1, 255)) errors.push("Marketplace listing identity is invalid.");
  }
  return { valid: errors.length === 0, errors: [...new Set(errors)] };
}
