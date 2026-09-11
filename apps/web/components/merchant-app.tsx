"use client";

import type { Session, SupabaseClient, User } from "@supabase/supabase-js";
import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";

import {
  RESEARCH_CATEGORIES,
  shopSlug,
  suggestedShopName,
  type ResearchCategory,
} from "@/lib/categories";
import { getSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase";
import { ResearchDesk } from "@/components/research-desk";
import { DemoDesk } from "@/components/demo-desk";

type Workspace = {
  id: string;
  name: string;
  slug: string;
  role: "OWNER" | "MEMBER";
};

type Preference = {
  category_key: string;
  category_name: string;
};

type AccountData = {
  workspace: Workspace | null;
  preferences: Preference[];
};

type ScreenState =
  | "loading"
  | "signed-out"
  | "onboarding"
  | "ready"
  | "configuration"
  | "demo";

async function loadAccount(client: SupabaseClient): Promise<AccountData> {
  const membershipResult = await client
    .from("tenant_members")
    .select("tenant_id, role")
    .order("joined_at", { ascending: true })
    .limit(1)
    .maybeSingle();
  if (membershipResult.error) {
    throw membershipResult.error;
  }
  if (!membershipResult.data) {
    return { workspace: null, preferences: [] };
  }

  const member = membershipResult.data as { tenant_id: string; role: "OWNER" | "MEMBER" };
  const [tenantResult, preferenceResult] = await Promise.all([
    client.from("app_tenants").select("id, name, slug").eq("id", member.tenant_id).single(),
    client
      .from("tenant_category_preferences")
      .select("category_key, category_name")
      .eq("tenant_id", member.tenant_id)
      .order("created_at", { ascending: true }),
  ]);
  if (tenantResult.error) {
    throw tenantResult.error;
  }
  if (preferenceResult.error) {
    throw preferenceResult.error;
  }

  const tenant = tenantResult.data as { id: string; name: string; slug: string };
  return {
    workspace: { ...tenant, role: member.role },
    preferences: (preferenceResult.data ?? []) as Preference[],
  };
}

function Brand() {
  return (
    <Link className="brand" href="/" aria-label="SokoScope home">
      <span className="brand-mark" aria-hidden="true">
        S
      </span>
      <span>
        <strong>SokoScope</strong>
        <small>Seller intelligence</small>
      </span>
    </Link>
  );
}

function MarketPulse() {
  return (
    <div className="market-pulse" aria-label="Illustration of marketplace signals becoming clear">
      <div className="pulse-label">
        <span>MARKET SIGNAL / 07</span>
        <span>LIVE</span>
      </div>
      <div className="pulse-chart" aria-hidden="true">
        <i style={{ height: "28%" }} />
        <i style={{ height: "44%" }} />
        <i style={{ height: "37%" }} />
        <i style={{ height: "65%" }} />
        <i style={{ height: "54%" }} />
        <i style={{ height: "82%" }} />
        <i style={{ height: "76%" }} />
      </div>
      <div className="pulse-caption">
        <span>Observed movement</span>
        <strong>Evidence, not guesswork</strong>
      </div>
    </div>
  );
}

function AppHeader({
  user,
  onSignOut,
  badgeText = "Daily collection active",
}: {
  user?: User;
  onSignOut?: () => void;
  badgeText?: string;
}) {
  return (
    <header className="app-header">
      <Brand />
      {user && onSignOut ? (
        <button className="text-button" type="button" onClick={onSignOut}>
          Sign out
        </button>
      ) : (
        <span className="evidence-badge">
          <i aria-hidden="true" /> {badgeText}
        </span>
      )}
    </header>
  );
}

function SignInScreen() {
  const [email, setEmail] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "sent">("idle");
  const [error, setError] = useState<string>();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatus("sending");
    setError(undefined);
    const redirectTo = `${window.location.origin}/auth/callback/`;
    const { error: signInError } = await getSupabaseBrowserClient().auth.signInWithOtp({
      email,
      options: { emailRedirectTo: redirectTo, shouldCreateUser: true },
    });
    if (signInError) {
      setError(signInError.message);
      setStatus("idle");
      return;
    }
    setStatus("sent");
  }

  return (
    <main className="auth-layout">
      <section className="auth-story">
        <div className="story-copy reveal-one">
          <p className="kicker">Built for Kenyan marketplace sellers</p>
          <h1>
            Stock with a <em>clearer view.</em>
          </h1>
          <p className="lede">
            Follow real price, review, availability and category movement—then see exactly why an
            opportunity deserves a closer look.
          </p>
        </div>
        <div className="reveal-two">
          <MarketPulse />
        </div>
        <div className="proof-strip reveal-three">
          <div>
            <strong>5</strong>
            <span>reviewed markets</span>
          </div>
          <div>
            <strong>Daily</strong>
            <span>fresh observations</span>
          </div>
          <div>
            <strong>Traceable</strong>
            <span>every signal explained</span>
          </div>
        </div>
      </section>

      <section className="auth-panel" aria-labelledby="sign-in-title">
        <div className="auth-card reveal-two">
          <p className="step-label">Your research desk</p>
          <h2 id="sign-in-title">Start with your email</h2>
          <p className="auth-intro">
            We’ll send a secure sign-in link. No password to remember, and no marketplace password
            is ever requested.
          </p>

          {status === "sent" ? (
            <div className="sent-state" role="status">
              <span className="sent-icon" aria-hidden="true">
                ↗
              </span>
              <h3>Check your inbox</h3>
              <p>
                We sent a link to <strong>{email}</strong>. Open it on this device to continue.
              </p>
              <button className="text-button" type="button" onClick={() => setStatus("idle")}>
                Use a different email
              </button>
            </div>
          ) : (
            <form onSubmit={submit}>
              <label htmlFor="email">Work email</label>
              <input
                id="email"
                name="email"
                type="email"
                inputMode="email"
                autoComplete="email"
                placeholder="you@yourshop.co.ke"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
              {error ? <p className="form-error">{error}</p> : null}
              <button className="primary-button" type="submit" disabled={status === "sending"}>
                {status === "sending" ? "Sending secure link…" : "Continue with email"}
                <span aria-hidden="true">→</span>
              </button>
            </form>
          )}

          <p className="privacy-note">
            By continuing, you agree to use market signals as research—not guaranteed sales.
          </p>
        </div>
      </section>
    </main>
  );
}

function CategoryGlyph({ category }: { category: ResearchCategory }) {
  return (
    <span className={`category-glyph ${category.accent}`} aria-hidden="true">
      <i />
      <i />
      <i />
    </span>
  );
}

function OnboardingScreen({
  session,
  existingWorkspace,
  onComplete,
}: {
  session: Session;
  existingWorkspace: Workspace | null;
  onComplete: (workspace: Workspace, preferences: Preference[]) => void;
}) {
  const initialName = existingWorkspace?.name ?? suggestedShopName(session.user.email);
  const [shopName, setShopName] = useState(initialName);
  const [slug, setSlug] = useState(existingWorkspace?.slug ?? shopSlug(initialName));
  const [slugEdited, setSlugEdited] = useState(Boolean(existingWorkspace));
  const [selected, setSelected] = useState(
    () => new Set(RESEARCH_CATEGORIES.map((category) => category.key)),
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string>();

  function updateShopName(value: string) {
    setShopName(value);
    if (!slugEdited) {
      setSlug(shopSlug(value));
    }
  }

  function toggleCategory(key: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }

  async function save() {
    if (!shopName.trim() || !slug || selected.size === 0) {
      setError("Name your shop and keep at least one market selected.");
      return;
    }

    setSaving(true);
    setError(undefined);
    const client = getSupabaseBrowserClient();
    try {
      let workspace = existingWorkspace;
      if (!workspace) {
        const result = await client.rpc("create_personal_tenant", {
          tenant_name: shopName,
          tenant_slug: slug,
        });
        if (result.error) {
          throw result.error;
        }
        if (typeof result.data !== "string") {
          throw new Error("The workspace could not be created.");
        }
        workspace = { id: result.data, name: shopName.trim(), slug, role: "OWNER" };
      }

      const existingResult = await client
        .from("tenant_category_preferences")
        .select("category_key")
        .eq("tenant_id", workspace.id);
      if (existingResult.error) {
        throw existingResult.error;
      }
      const existingKeys = new Set(
        (existingResult.data ?? []).map((row: { category_key: string }) => row.category_key),
      );
      const preferences = RESEARCH_CATEGORIES.filter((category) => selected.has(category.key)).map(
        (category) => ({ category_key: category.key, category_name: category.name }),
      );
      const missing = preferences
        .filter((preference) => !existingKeys.has(preference.category_key))
        .map((preference) => ({
          ...preference,
          tenant_id: workspace.id,
          created_by: session.user.id,
        }));
      if (missing.length > 0) {
        const insertResult = await client.from("tenant_category_preferences").insert(missing);
        if (insertResult.error) {
          throw insertResult.error;
        }
      }
      onComplete(workspace, preferences);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Onboarding could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="onboarding-shell">
      <div className="onboarding-progress" aria-label="Onboarding, step 2 of 2">
        <div>
          <span>1</span>
          <p>
            <strong>Account secure</strong>
            <small>{session.user.email}</small>
          </p>
        </div>
        <i aria-hidden="true" />
        <div className="current">
          <span>2</span>
          <p>
            <strong>Shape your market</strong>
            <small>Final step</small>
          </p>
        </div>
      </div>

      <section className="onboarding-card">
        <div className="onboarding-title">
          <p className="kicker">Your view, tuned</p>
          <h1>Which aisles do you want to understand?</h1>
          <p>
            All five are selected to start. Adjust them now or refine your research desk later.
          </p>
        </div>

        {!existingWorkspace ? (
          <div className="shop-fields">
            <div>
              <label htmlFor="shop-name">Shop name</label>
              <input
                id="shop-name"
                value={shopName}
                maxLength={120}
                onChange={(event) => updateShopName(event.target.value)}
              />
            </div>
            <div>
              <label htmlFor="shop-slug">Workspace address</label>
              <div className="slug-field">
                <span>sokoscope/</span>
                <input
                  id="shop-slug"
                  value={slug}
                  maxLength={80}
                  pattern="[a-z0-9]+(-[a-z0-9]+)*"
                  onChange={(event) => {
                    setSlug(shopSlug(event.target.value));
                    setSlugEdited(true);
                  }}
                />
              </div>
            </div>
          </div>
        ) : null}

        <div className="selection-heading">
          <span>{selected.size} selected</span>
          <button
            className="text-button"
            type="button"
            onClick={() => setSelected(new Set(RESEARCH_CATEGORIES.map((category) => category.key)))}
          >
            Select all
          </button>
        </div>

        <div className="category-grid">
          {RESEARCH_CATEGORIES.map((category) => {
            const checked = selected.has(category.key);
            return (
              <button
                className={`category-card ${checked ? "selected" : ""}`}
                type="button"
                key={category.key}
                aria-pressed={checked}
                onClick={() => toggleCategory(category.key)}
              >
                <CategoryGlyph category={category} />
                <span className="category-copy">
                  <small>{category.eyebrow}</small>
                  <strong>{category.name}</strong>
                  <em>{category.signal}</em>
                </span>
                <span className="checkmark" aria-hidden="true">
                  {checked ? "✓" : "+"}
                </span>
              </button>
            );
          })}
        </div>
        {error ? <p className="form-error onboarding-error">{error}</p> : null}
      </section>

      <div className="onboarding-action">
        <div>
          <strong>Your desk is 50% ready</strong>
          <span>Daily evidence is already being collected.</span>
        </div>
        <button className="primary-button" type="button" disabled={saving} onClick={save}>
          {saving ? "Preparing your desk…" : "Open my research desk"}
          <span aria-hidden="true">→</span>
        </button>
      </div>
    </main>
  );
}

function LoadingScreen() {
  return (
    <main className="loading-shell" aria-live="polite">
      <Brand />
      <div className="loading-orbit" aria-hidden="true">
        <span />
      </div>
      <p>Opening your research desk…</p>
    </main>
  );
}

function ConfigurationScreen({ onPreview }: { onPreview: () => void }) {
  return (
    <main className="configuration-shell">
      <Brand />
      <section>
        <p className="kicker">Local setup</p>
        <h1>Connect the Supabase project to open the app.</h1>
        <p>
          Copy <code>.env.example</code> to <code>.env.local</code>, then add the public project URL
          and publishable key. The service-role key does not belong here.
        </p>
        <div className="configuration-actions">
          <button className="primary-button" type="button" onClick={onPreview}>
            Preview the product UI <span aria-hidden="true">→</span>
          </button>
          <small>Uses clearly labelled sample data and never writes to Supabase.</small>
        </div>
      </section>
    </main>
  );
}

export function MerchantApp() {
  const [screen, setScreen] = useState<ScreenState>(
    isSupabaseConfigured() ? "loading" : "configuration",
  );
  const [session, setSession] = useState<Session | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [preferences, setPreferences] = useState<Preference[]>([]);
  const [loadError, setLoadError] = useState<string>();

  useEffect(() => {
    if (!isSupabaseConfigured()) {
      return;
    }
    const client = getSupabaseBrowserClient();

    async function applySession(nextSession: Session | null) {
      setSession(nextSession);
      setLoadError(undefined);
      if (!nextSession) {
        setWorkspace(null);
        setPreferences([]);
        setScreen("signed-out");
        return;
      }
      setScreen("loading");
      try {
        const account = await loadAccount(client);
        setWorkspace(account.workspace);
        setPreferences(account.preferences);
        setScreen(account.workspace && account.preferences.length > 0 ? "ready" : "onboarding");
      } catch (caught) {
        setLoadError(caught instanceof Error ? caught.message : "Your workspace could not be read.");
        setScreen("onboarding");
      }
    }

    void client.auth.getSession().then(({ data }) => applySession(data.session));
    const { data: listener } = client.auth.onAuthStateChange((_event, nextSession) => {
      void applySession(nextSession);
    });
    return () => listener.subscription.unsubscribe();
  }, []);

  async function signOut() {
    await getSupabaseBrowserClient().auth.signOut();
  }

  return (
    <div className="site-shell">
      {screen !== "loading" && screen !== "configuration" ? (
        <AppHeader
          user={session?.user}
          onSignOut={session ? signOut : undefined}
          badgeText={screen === "demo" ? "Demo data · local only" : undefined}
        />
      ) : null}
      {loadError ? <div className="global-error">{loadError}</div> : null}
      {screen === "configuration" ? (
        <ConfigurationScreen onPreview={() => setScreen("demo")} />
      ) : null}
      {screen === "demo" ? <DemoDesk onExit={() => setScreen("configuration")} /> : null}
      {screen === "loading" ? <LoadingScreen /> : null}
      {screen === "signed-out" ? <SignInScreen /> : null}
      {screen === "onboarding" && session ? (
        <OnboardingScreen
          session={session}
          existingWorkspace={workspace}
          onComplete={(createdWorkspace, createdPreferences) => {
            setWorkspace(createdWorkspace);
            setPreferences(createdPreferences);
            setScreen("ready");
          }}
        />
      ) : null}
      {screen === "ready" && workspace ? (
        <ResearchDesk workspace={workspace} preferences={preferences} session={session!} />
      ) : null}
    </div>
  );
}
