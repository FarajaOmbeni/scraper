/**
 * Marketplace registry. SokoScope serves sellers on many marketplaces; Jumia Kenya is only the
 * first one with collected research data. Components take a descriptor rather than hard-coding a
 * marketplace name.
 */
export type MarketplaceDescriptor = {
  key: string;
  name: string;
  shortName: string;
  hosts: readonly string[];
  research: "available" | "coming-soon";
};

export const MARKETPLACES: readonly MarketplaceDescriptor[] = [
  {
    key: "jumia-ke",
    name: "Jumia Kenya",
    shortName: "Jumia",
    hosts: ["jumia.co.ke", "www.jumia.co.ke"],
    research: "available",
  },
  {
    key: "kilimall-ke",
    name: "Kilimall Kenya",
    shortName: "Kilimall",
    hosts: ["kilimall.co.ke", "www.kilimall.co.ke"],
    research: "coming-soon",
  },
  {
    key: "jiji-ke",
    name: "Jiji Kenya",
    shortName: "Jiji",
    hosts: ["jiji.co.ke", "www.jiji.co.ke"],
    research: "coming-soon",
  },
] as const;

const UNKNOWN: MarketplaceDescriptor = {
  key: "unknown",
  name: "Marketplace",
  shortName: "Marketplace",
  hosts: [],
  research: "coming-soon",
};

/** Resolves the marketplace a listing belongs to from its canonical URL. */
export function marketplaceForUrl(url: string | null | undefined): MarketplaceDescriptor {
  if (!url) return UNKNOWN;
  let host: string;
  try {
    host = new URL(url).hostname.toLowerCase();
  } catch {
    return UNKNOWN;
  }
  return MARKETPLACES.find((marketplace) => marketplace.hosts.includes(host)) ?? UNKNOWN;
}
