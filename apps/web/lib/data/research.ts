import { getSupabaseBrowserClient } from "@/lib/supabase";
import type {
  BuyingScenario,
  HistoryPoint,
  LandedCostScenario,
  Opportunity,
  SourcingStatus,
} from "@/lib/research";
import type { Preference } from "@/lib/workspace";

/** The research RPCs cap a single page at 100 rows. */
export const SHORTLIST_LIMIT = 100;

export type ResearchData = {
  opportunities: Opportunity[];
  tracked: Opportunity[];
};

export async function fetchResearchData(tenantId: string): Promise<ResearchData> {
  const client = getSupabaseBrowserClient();
  const [opportunityResult, savedResult] = await Promise.all([
    client.rpc("list_tenant_opportunities", {
      selected_tenant_id: tenantId,
      result_limit: SHORTLIST_LIMIT,
    }),
    client.rpc("list_tenant_saved_opportunities", {
      selected_tenant_id: tenantId,
      result_limit: SHORTLIST_LIMIT,
    }),
  ]);
  if (opportunityResult.error) {
    throw new Error(`Opportunity shortlist: ${opportunityResult.error.message}`);
  }
  if (savedResult.error) {
    throw new Error(`Tracked opportunities: ${savedResult.error.message}`);
  }
  const tracked = (savedResult.data ?? []) as Opportunity[];
  const savedStatuses = new Map(
    tracked.map((item) => [item.opportunity_score_id, item.sourcing_status as SourcingStatus]),
  );
  return {
    opportunities: ((opportunityResult.data ?? []) as Opportunity[]).map((item) => ({
      ...item,
      saved: savedStatuses.has(item.opportunity_score_id),
      sourcing_status: savedStatuses.get(item.opportunity_score_id) ?? null,
    })),
    tracked: tracked.map((item) => ({ ...item, saved: true })),
  };
}

export async function fetchHistory(tenantId: string, scoreId: string): Promise<HistoryPoint[]> {
  const result = await getSupabaseBrowserClient().rpc("get_tenant_opportunity_history", {
    selected_tenant_id: tenantId,
    selected_score_id: scoreId,
  });
  if (result.error) throw new Error(result.error.message);
  return (result.data ?? []) as HistoryPoint[];
}

export async function fetchVerifiedScenario(
  tenantId: string,
  scoreId: string,
  targetMarginBps: number,
): Promise<BuyingScenario> {
  const result = await getSupabaseBrowserClient().rpc("calculate_tenant_buying_scenario", {
    selected_tenant_id: tenantId,
    selected_score_id: scoreId,
    selected_target_margin_bps: targetMarginBps,
  });
  if (result.error || !result.data?.[0]) {
    throw new Error(result.error?.message ?? "The pricing scenario is unavailable.");
  }
  return result.data[0] as BuyingScenario;
}

export async function fetchVerifiedComparison(
  tenantId: string,
  scoreId: string,
  landedCostMinor: number,
  targetMarginBps: number,
): Promise<LandedCostScenario[]> {
  const result = await getSupabaseBrowserClient().rpc("compare_tenant_landed_cost", {
    selected_tenant_id: tenantId,
    selected_score_id: scoreId,
    selected_landed_cost_minor: landedCostMinor,
    selected_target_margin_bps: targetMarginBps,
  });
  if (result.error || !result.data?.length) {
    throw new Error(result.error?.message ?? "Price comparisons are unavailable.");
  }
  return result.data as LandedCostScenario[];
}

/** Starts tracking a recommendation. Returns the saved row's status. */
export async function saveOpportunity(
  tenantId: string,
  userId: string,
  scoreId: string,
): Promise<SourcingStatus> {
  const result = await getSupabaseBrowserClient()
    .from("saved_opportunities")
    .insert({
      tenant_id: tenantId,
      opportunity_score_id: scoreId,
      created_by: userId,
      status: "SAVED",
    })
    .select("status")
    .single();
  if (result.error) throw new Error(result.error.message);
  return (result.data as { status: SourcingStatus }).status;
}

/** Replaces the workspace's market selection. At least one market must remain. */
export async function updateMarkets(
  tenantId: string,
  userId: string,
  current: readonly Preference[],
  next: readonly Preference[],
): Promise<void> {
  if (next.length === 0) throw new Error("Keep at least one market selected.");
  const client = getSupabaseBrowserClient();
  const currentKeys = new Set(current.map((item) => item.category_key));
  const nextKeys = new Set(next.map((item) => item.category_key));
  const toAdd = next.filter((item) => !currentKeys.has(item.category_key));
  const toRemove = current.filter((item) => !nextKeys.has(item.category_key));
  if (toAdd.length > 0) {
    const result = await client.from("tenant_category_preferences").insert(
      toAdd.map((item) => ({ ...item, tenant_id: tenantId, created_by: userId })),
    );
    if (result.error) throw new Error(result.error.message);
  }
  if (toRemove.length > 0) {
    const result = await client
      .from("tenant_category_preferences")
      .delete()
      .eq("tenant_id", tenantId)
      .in(
        "category_key",
        toRemove.map((item) => item.category_key),
      );
    if (result.error) throw new Error(result.error.message);
  }
}
