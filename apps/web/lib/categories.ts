export type ResearchCategory = {
  key: string;
  name: string;
  eyebrow: string;
  accent: string;
  signal: string;
};

export const RESEARCH_CATEGORIES: readonly ResearchCategory[] = [
  {
    key: "phones-tablets",
    name: "Phones & tablets",
    eyebrow: "Fast-moving",
    accent: "coral",
    signal: "Price shifts + review movement",
  },
  {
    key: "electronics",
    name: "Electronics",
    eyebrow: "High variety",
    accent: "cobalt",
    signal: "Competition + visible position",
  },
  {
    key: "health-beauty",
    name: "Health & beauty",
    eyebrow: "Repeat interest",
    accent: "sage",
    signal: "Review velocity + availability",
  },
  {
    key: "home-office",
    name: "Home & office",
    eyebrow: "Broad demand",
    accent: "ochre",
    signal: "Price range + stock transitions",
  },
  {
    key: "category-fashion-by-jumia",
    name: "Fashion",
    eyebrow: "Trend-led",
    accent: "plum",
    signal: "Freshness + category movement",
  },
] as const;

export function suggestedShopName(email: string | undefined): string {
  const accountName = email?.split("@")[0]?.replace(/[._-]+/g, " ").trim();
  if (!accountName) {
    return "My shop";
  }
  const title = accountName.replace(/\b\w/g, (character) => character.toUpperCase());
  return `${title} Shop`;
}

export function shopSlug(name: string): string {
  return name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
}
