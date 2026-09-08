"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { getSupabaseBrowserClient, isSupabaseConfigured } from "@/lib/supabase";

export default function AuthCallbackPage() {
  const configured = isSupabaseConfigured();
  const [message, setMessage] = useState(
    configured ? "Securing your session…" : "Supabase is not configured for this deployment.",
  );

  useEffect(() => {
    if (!configured) {
      return;
    }

    void Promise.resolve().then(async () => {
      const code = new URLSearchParams(window.location.search).get("code");
      if (!code) {
        setMessage("This sign-in link is incomplete. Request a fresh link and try again.");
        return;
      }
      const { error } = await getSupabaseBrowserClient().auth.exchangeCodeForSession(code);
      if (error) {
        setMessage(error.message);
        return;
      }
      window.location.replace("/");
    });
  }, [configured]);

  return (
    <main className="callback-shell">
      <div className="callback-card" aria-live="polite">
        <span className="brand-mark" aria-hidden="true">
          S
        </span>
        <p className="kicker">SokoScope</p>
        <h1>{message}</h1>
        <div className="loading-line" aria-hidden="true" />
        <Link href="/">Return to sign in</Link>
      </div>
    </main>
  );
}
