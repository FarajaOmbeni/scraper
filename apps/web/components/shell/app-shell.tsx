"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";

import { StatePanel, cx, ui } from "@/components/ui";
import { recallActiveOpportunity } from "@/lib/desk";
import type { ResearchData } from "@/lib/data/research";
import { ResearchDataProvider } from "@/lib/research-data";
import { useWorkspaceContext } from "@/lib/workspace";

import styles from "./shell.module.css";

function Brand() {
  return (
    <Link className={styles.brand} href="/desk/" aria-label="SokoScope research desk">
      <i aria-hidden="true">S</i>
      <span>
        <strong>SokoScope</strong>
        <small>Seller intelligence</small>
      </span>
    </Link>
  );
}

const noopSubscribe = () => () => {};

/** The last-opened evidence file, read without touching storage during prerender. */
function useActiveOpportunityHref(): string | null {
  const id = useSyncExternalStore(noopSubscribe, recallActiveOpportunity, () => null);
  return id ? `/opportunity/?id=${encodeURIComponent(id)}` : null;
}

/** Guards the signed-in app and renders its responsive frame. */
export function AppShell({
  children,
  staticResearch,
}: {
  children: ReactNode;
  /** Fixed shortlist for demo mode. */
  staticResearch?: ResearchData;
}) {
  const context = useWorkspaceContext();
  const { state } = context;
  const router = useRouter();
  const pathname = usePathname();
  const evidenceHref = useActiveOpportunityHref();

  const mustLeave =
    state.status === "signed-out"
    || state.status === "needs-onboarding"
    || state.status === "unconfigured";

  useEffect(() => {
    if (mustLeave) router.replace("/");
  }, [mustLeave, router]);

  if (state.status === "error") {
    return (
      <div className={cx(styles.app, styles.fullscreen)}>
        <StatePanel
          kind="error"
          title="Your workspace could not be opened."
          action={
            <button className={cx(ui.button, ui.primary)} type="button" onClick={() => window.location.reload()}>
              Try again
            </button>
          }
        >
          {state.message}
        </StatePanel>
      </div>
    );
  }

  if (state.status !== "ready") {
    return (
      <div className={cx(styles.app, styles.fullscreen)} aria-live="polite">
        <p>Opening your research desk…</p>
      </div>
    );
  }

  const onDesk = pathname.startsWith("/desk");
  const onEvidence = pathname.startsWith("/opportunity");
  const email = state.session.user.email ?? "";

  async function signOut() {
    await context.signOut();
    router.replace("/");
  }

  return (
    <div className={styles.app}>
      <aside className={styles.sidebar} aria-label="Workspace navigation">
        <Brand />
        <div>
          <p className={styles.navLabel}>Workspace</p>
          <nav className={styles.nav}>
            <Link className={styles.navItem} href="/desk/" aria-current={onDesk ? "page" : undefined}>
              <i aria-hidden="true">▦</i> Research desk
            </Link>
            <Link
              className={styles.navItem}
              href={evidenceHref ?? "/desk/"}
              aria-current={onEvidence ? "page" : undefined}
              aria-disabled={!evidenceHref && !onEvidence}
            >
              <i aria-hidden="true">↗</i> Evidence file
            </Link>
            <Link className={styles.navItem} href="/desk/?market=tracked">
              <i aria-hidden="true">★</i> Tracked
            </Link>
          </nav>
        </div>
        <div className={styles.sidebarNote}>
          <strong>Evidence, not sales.</strong>
          Scores rank visible marketplace signals. They never estimate units sold.
        </div>
        <div className={styles.account}>
          <div>
            <span className={styles.avatar} aria-hidden="true">
              {state.workspace.name.charAt(0).toUpperCase()}
            </span>
            <span>
              <strong>{state.workspace.name}</strong>
              <small>{email}</small>
            </span>
          </div>
          <button className={styles.signOut} type="button" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      </aside>

      <div className={styles.shellBody}>
        <header className={styles.topbar}>
          <span className={styles.mobileOnly}>
            <Brand />
          </span>
          <span className={styles.topbarContext}>
            <strong>{state.workspace.name}</strong> / research workspace
          </span>
          <button
            className={cx(ui.button, ui.small, styles.mobileOnly)}
            type="button"
            onClick={() => void signOut()}
          >
            Sign out
          </button>
        </header>
        <main className={styles.main}>
          <ResearchDataProvider
            tenantId={state.workspace.id}
            marketsKey={state.preferences.map((item) => item.category_key).sort().join(",")}
            staticData={staticResearch}
          >
            {children}
          </ResearchDataProvider>
        </main>
      </div>

      <nav className={styles.bottomNav} aria-label="Primary">
        <Link href="/desk/" aria-current={onDesk ? "page" : undefined}>
          <i aria-hidden="true">▦</i>Desk
        </Link>
        <Link
          href={evidenceHref ?? "/desk/"}
          aria-current={onEvidence ? "page" : undefined}
          aria-disabled={!evidenceHref && !onEvidence}
        >
          <i aria-hidden="true">↗</i>Evidence
        </Link>
        <Link href="/desk/?market=tracked">
          <i aria-hidden="true">★</i>Tracked
        </Link>
      </nav>
    </div>
  );
}
