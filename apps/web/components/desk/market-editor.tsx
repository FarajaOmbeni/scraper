"use client";

import { useState } from "react";

import { cx, ui } from "@/components/ui";
import { RESEARCH_CATEGORIES } from "@/lib/categories";
import { updateMarkets } from "@/lib/data/research";
import { useReadyWorkspace, type Preference } from "@/lib/workspace";

import styles from "./desk.module.css";

/** Popover that adds or removes the product markets this workspace follows. */
export function MarketEditor({ onClose }: { onClose: () => void }) {
  const { workspace, session, preferences, setPreferences } = useReadyWorkspace();
  const [selected, setSelected] = useState(
    () => new Set(preferences.map((item) => item.category_key)),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  function toggle(key: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  async function save() {
    const next: Preference[] = RESEARCH_CATEGORIES.filter((category) => selected.has(category.key)).map(
      (category) => ({ category_key: category.key, category_name: category.name }),
    );
    if (next.length === 0) {
      setError("Keep at least one market selected.");
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await updateMarkets(workspace.id, session.user.id, preferences, next);
      setPreferences(next);
      onClose();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Markets could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className={styles.popover}
      role="dialog"
      aria-modal="false"
      aria-labelledby="market-editor-title"
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
    >
      <div className={styles.popoverHeader}>
        <strong id="market-editor-title">Markets you follow</strong>
        <span>{selected.size} of {RESEARCH_CATEGORIES.length}</span>
      </div>
      <ul className={styles.marketList}>
        {RESEARCH_CATEGORIES.map((category) => (
          <li key={category.key}>
            <label className={styles.marketOption}>
              <input
                type="checkbox"
                checked={selected.has(category.key)}
                onChange={() => toggle(category.key)}
              />
              <span>
                <strong>{category.name}</strong>
                <small>{category.signal}</small>
              </span>
            </label>
          </li>
        ))}
      </ul>
      {error ? <p className={styles.formError} role="alert">{error}</p> : null}
      <div className={styles.popoverActions}>
        <button className={cx(ui.button, ui.ghost)} type="button" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button className={cx(ui.button, ui.primary)} type="button" onClick={() => void save()} disabled={busy}>
          {busy ? "Saving…" : "Save markets"}
        </button>
      </div>
    </div>
  );
}
