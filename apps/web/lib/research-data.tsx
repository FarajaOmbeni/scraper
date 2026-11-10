"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { fetchResearchData, type ResearchData } from "@/lib/data/research";
import type { Opportunity, SourcingStatus } from "@/lib/research";

type ResearchState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: ResearchData };

type ResearchContextValue = {
  state: ResearchState;
  reload: () => void;
  /** Mirrors a save, unsave or status change made anywhere in the app. */
  markSaved: (scoreId: string, saved: boolean, status: SourcingStatus | null) => void;
  find: (scoreId: string) => Opportunity | undefined;
};

const ResearchContext = createContext<ResearchContextValue | null>(null);

export function ResearchDataProvider({
  tenantId,
  marketsKey,
  staticData,
  children,
}: {
  tenantId: string;
  /** Changes whenever the selected markets change, which changes the RPC result. */
  marketsKey: string;
  /** Fixed data for demo mode; no request is made when present. */
  staticData?: ResearchData;
  children: ReactNode;
}) {
  const [state, setState] = useState<ResearchState>(
    staticData ? { status: "ready", data: staticData } : { status: "loading" },
  );
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (staticData) return;
    let active = true;
    fetchResearchData(tenantId)
      .then((data) => {
        if (active) setState({ status: "ready", data });
      })
      .catch((caught: unknown) => {
        if (active) {
          setState({
            status: "error",
            message: caught instanceof Error ? caught.message : "The shortlist could not be read.",
          });
        }
      });
    return () => {
      active = false;
    };
  }, [tenantId, marketsKey, version, staticData]);

  const reload = useCallback(() => {
    setState({ status: "loading" });
    setVersion((value) => value + 1);
  }, []);

  const markSaved = useCallback(
    (scoreId: string, saved: boolean, status: SourcingStatus | null) => {
      setState((current) => {
        if (current.status !== "ready") return current;
        const update = (item: Opportunity) =>
          item.opportunity_score_id === scoreId ? { ...item, saved, sourcing_status: status } : item;
        const opportunities = current.data.opportunities.map(update);
        let tracked = current.data.tracked.map(update);
        if (!saved) {
          tracked = tracked.filter((item) => item.opportunity_score_id !== scoreId);
        } else if (!tracked.some((item) => item.opportunity_score_id === scoreId)) {
          const source = opportunities.find((item) => item.opportunity_score_id === scoreId);
          if (source) tracked = [source, ...tracked];
        }
        return { status: "ready", data: { opportunities, tracked } };
      });
    },
    [],
  );

  const find = useCallback(
    (scoreId: string) => {
      if (state.status !== "ready") return undefined;
      return (
        state.data.opportunities.find((item) => item.opportunity_score_id === scoreId)
        ?? state.data.tracked.find((item) => item.opportunity_score_id === scoreId)
      );
    },
    [state],
  );

  const value = useMemo(() => ({ state, reload, markSaved, find }), [state, reload, markSaved, find]);
  return <ResearchContext.Provider value={value}>{children}</ResearchContext.Provider>;
}

export function useResearchData(): ResearchContextValue {
  const value = useContext(ResearchContext);
  if (!value) throw new Error("useResearchData must be used inside ResearchDataProvider.");
  return value;
}
