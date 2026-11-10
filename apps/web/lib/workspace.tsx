"use client";

import type { Session, SupabaseClient } from "@supabase/supabase-js";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { loadTargetMargin, storeTargetMargin } from "@/lib/desk";
import { loadFeeAssumption, storeFeeAssumption } from "@/lib/fee-assumption";
import { getSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase";

export type Workspace = {
  id: string;
  name: string;
  slug: string;
  role: "OWNER" | "MEMBER";
};

export type Preference = {
  category_key: string;
  category_name: string;
};

export type AccountData = {
  workspace: Workspace | null;
  preferences: Preference[];
};

export async function loadAccount(client: SupabaseClient): Promise<AccountData> {
  const membershipResult = await client
    .from("tenant_members")
    .select("tenant_id, role")
    .order("joined_at", { ascending: true })
    .limit(1)
    .maybeSingle();
  if (membershipResult.error) throw membershipResult.error;
  if (!membershipResult.data) return { workspace: null, preferences: [] };

  const member = membershipResult.data as { tenant_id: string; role: "OWNER" | "MEMBER" };
  const [tenantResult, preferenceResult] = await Promise.all([
    client.from("app_tenants").select("id, name, slug").eq("id", member.tenant_id).single(),
    client
      .from("tenant_category_preferences")
      .select("category_key, category_name")
      .eq("tenant_id", member.tenant_id)
      .order("created_at", { ascending: true }),
  ]);
  if (tenantResult.error) throw tenantResult.error;
  if (preferenceResult.error) throw preferenceResult.error;

  const tenant = tenantResult.data as { id: string; name: string; slug: string };
  return {
    workspace: { ...tenant, role: member.role },
    preferences: (preferenceResult.data ?? []) as Preference[],
  };
}

export type WorkspaceState =
  | { status: "loading" }
  | { status: "unconfigured" }
  | { status: "signed-out" }
  | { status: "needs-onboarding" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      session: Session;
      workspace: Workspace;
      preferences: Preference[];
    };

export type WorkspaceContextValue = {
  state: WorkspaceState;
  feeAssumptionBps: number;
  targetMarginBps: number;
  setFeeAssumption: (feeBps: number) => void;
  setTargetMargin: (marginBps: number) => void;
  setPreferences: (preferences: Preference[]) => void;
  signOut: () => Promise<void>;
};

/** Exported so demo mode can supply a fixed workspace without Supabase. */
export const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<WorkspaceState>(
    isSupabaseConfigured() ? { status: "loading" } : { status: "unconfigured" },
  );
  const [feeAssumptionBps, setFeeAssumptionBps] = useState(1_500);
  const [targetMarginBps, setTargetMarginBps] = useState(2_000);

  useEffect(() => {
    if (!isSupabaseConfigured()) return;
    const client = getSupabaseBrowserClient();
    let active = true;

    async function apply(session: Session | null) {
      if (!active) return;
      if (!session) {
        setState({ status: "signed-out" });
        return;
      }
      try {
        const account = await loadAccount(client);
        if (!active) return;
        if (!account.workspace || account.preferences.length === 0) {
          setState({ status: "needs-onboarding" });
          return;
        }
        setFeeAssumptionBps(loadFeeAssumption(account.workspace.id));
        setTargetMarginBps(loadTargetMargin(account.workspace.id));
        setState({
          status: "ready",
          session,
          workspace: account.workspace,
          preferences: account.preferences,
        });
      } catch (caught) {
        if (!active) return;
        setState({
          status: "error",
          message: caught instanceof Error ? caught.message : "Your workspace could not be read.",
        });
      }
    }

    void client.auth.getSession().then(({ data }) => apply(data.session));
    const { data: listener } = client.auth.onAuthStateChange((event, session) => {
      // Token refreshes do not change the account; avoid reloading the whole workspace.
      if (event === "TOKEN_REFRESHED") return;
      void apply(session);
    });
    return () => {
      active = false;
      listener.subscription.unsubscribe();
    };
  }, []);

  const workspaceId = state.status === "ready" ? state.workspace.id : null;

  const setFeeAssumption = useCallback(
    (feeBps: number) => {
      setFeeAssumptionBps(feeBps);
      if (workspaceId) storeFeeAssumption(workspaceId, feeBps);
    },
    [workspaceId],
  );

  const setTargetMargin = useCallback(
    (marginBps: number) => {
      setTargetMarginBps(marginBps);
      if (workspaceId) storeTargetMargin(workspaceId, marginBps);
    },
    [workspaceId],
  );

  const setPreferences = useCallback((preferences: Preference[]) => {
    setState((current) => (current.status === "ready" ? { ...current, preferences } : current));
  }, []);

  const signOut = useCallback(async () => {
    await getSupabaseBrowserClient().auth.signOut();
  }, []);

  const value = useMemo(
    () => ({
      state,
      feeAssumptionBps,
      targetMarginBps,
      setFeeAssumption,
      setTargetMargin,
      setPreferences,
      signOut,
    }),
    [state, feeAssumptionBps, targetMarginBps, setFeeAssumption, setTargetMargin, setPreferences, signOut],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspaceContext(): WorkspaceContextValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspaceContext must be used inside WorkspaceProvider.");
  return value;
}

/** For screens rendered only once the workspace is ready (inside the app guard). */
export function useReadyWorkspace() {
  const context = useWorkspaceContext();
  if (context.state.status !== "ready") {
    throw new Error("The workspace is not ready.");
  }
  return { ...context, ...context.state };
}
