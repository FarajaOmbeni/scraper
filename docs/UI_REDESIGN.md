# SokoScope UI redesign — design specification and implementation plan

Status: proposed · Owner: web · Scope: the entire `apps/web` application

This document turns the prototype in `ui/` (main checkout) into a production plan. It does three
things:

- states which parts of the prototype we adopt and which we change;
- defines the target front-end architecture; and
- breaks the work into reviewable phases with acceptance criteria.

The prototype is the visual reference. This document is the authority wherever the two differ.

**Platform scope.** SokoScope serves sellers on many online marketplaces. Jumia Kenya is only the
first source with collected data; Kilimall and Jiji follow once their robots/terms reviews are done
(`IMPLEMENTATION_PLAN.md`), and more can be added later. The UI must never assume Jumia:

- every observed figure is labelled with its source marketplace;
- fees, fee assumptions, listing rules and export formats are defined **per marketplace**; and
- Jumia is the first *adapter*, not a special case in components.

## 1. Source material

| File | Use |
|---|---|
| `SokoScope_Design_Specification.md` | Information architecture, tokens, components, state inventory |
| `SokoScope_Interactive_Prototype.html` | Interaction reference (standalone, sample data) |
| `SokoScope_Eight_Screens_Preview.png` | Mobile contact sheet for the eight screens |
| `SokoScope_Design_Review.pdf` | Annotated hi-fi screens, trust states, desktop layouts |

Phase 0 copies these files (except the 4 MB PDF) into `docs/design/` so that the specification
can link to them from version control.

## 2. Product rules the UI must enforce

These rules are not negotiable and override visual preferences.

1. **Never imply sales.** Review growth and category position are "signals", never units sold.
2. **Every score is explainable.** Show its components, weights (35/30/20/15), reasons and
   warnings, plus a confidence grade on every recommendation.
3. **Missing means missing.** Show `Not available` or `—` with the reason and what unlocks it.
   Never show a fabricated zero.
4. **No profit without a cost basis.** A buying ceiling or a profit figure appears only alongside
   its fee basis: verified fees or the seller's labelled fee assumption.
5. **The recommendation is the identity.** The recommendation reference and the identity chain
   (Recommendation → Sourcing → Images → Listing) stay visible throughout the listing workspace.
   A photo never determines identity.
6. **No marketplace passwords. No direct publishing** until Phase F of the implementation plan.
7. **Marketplace-aware, never marketplace-specific.** Components take a marketplace descriptor
   (name, currency, fee basis, rules version, export format). They never hard-code one platform's
   name or rules. A marketplace with no collected data shows "Research data coming soon" rather
   than borrowing another marketplace's figures.

## 3. Decisions and deviations from the prototype

| Topic | Prototype | Production decision | Why |
|---|---|---|---|
| Missing fee data | Calculator locked ("Verified fee schedule required") | **Estimated state.** The calculator runs on the seller's editable fee assumption for that product's marketplace (default 15%, `fee-assumption-v1`), with a persistent "Estimated · 15% Jumia fee assumption" badge. The lock remains only where no estimate is possible (no observed price). | Product owner decision; the calculation is already shipped in `lib/fee-assumption.ts` |
| Fee assumption storage | n/a | **Synced per workspace and marketplace** in a new `tenant_marketplace_settings` table (Phase 1). This replaces the current per-device local storage; an existing local value is migrated once on first load | Product owner decision: it must sync across devices |
| Platform scope | Jumia-only copy ("View on Jumia", "Jumia-ready package") | Marketplace-aware copy and data: "View on {marketplace}", a marketplace badge on every card, per-marketplace fees, rules and export adapters | SokoScope is multi-marketplace (see Platform scope) |
| Banned and restricted words | Illustrative word list | Versioned, per-marketplace rule packs plus a universal baseline (section 6.1) | Product owner asked for the best approach |
| Calculator states | verified / infeasible / locked | verified / **estimated** / infeasible / locked | As above |
| Recommendation reference | `SSK-001` (sequential fixture) | `SSK-` + first 6 hex characters of `opportunity_score_id`, upper-cased (e.g. `SSK-4F3BC0`) | Real IDs are UUIDs. This is stable, needs no backend change, and stays readable |
| Score number | Floor of a recomputed weighted average | Display the backend `weighted_score_bps`, floored to a whole number. Never recompute in the browser | One source of truth, and floor never overstates |
| Supplier quote | Unit cost + freight + duty fields | Adopt the three fields. Their sum becomes the working landed cost saved on the tracker | Better guidance; no schema change |
| Draft, Validation, Export | "Planned concept" screens with demo banners | Real features, delivered in Phases 4–6 with backend support. The demo banners appear only in demo mode | They are on the roadmap (Phase E) |
| Demo mode | Separate standalone app | A fixture **data source** that feeds the same production components | Removes the parallel `demo-desk.tsx` UI |
| Bottom nav: Evidence / Images / Listing | Implicit "current product" | Each is bound to the **active product**: the last-opened evidence file, kept in the URL and in `sessionStorage`. Images and Listing stay disabled, with a reason, until that product has a listing project | Makes the prototype's implied context explicit |
| Market editing | "Change them whenever you like" (no screen) | A small `/settings/` screen for marketplaces, product markets, fee assumptions and sign-out | The copy promises it |
| Onboarding | Workspace + product markets | Adds "Where do you sell?": multi-select marketplaces. Jumia is available; others are listed as "Research data coming soon" | Captures the seller's channels so later marketplaces light up without re-onboarding |
| Listing target | Implicitly Jumia | Each listing workspace has a **target marketplace**. It defaults to the recommendation's source, and the seller can choose another marketplace they sell on. Validation rules and the export format follow the target | A product researched on one marketplace may be sold on another |

## 4. Design system

### 4.1 Tokens (`app/tokens.css`)

Colour tokens follow the prototype exactly.

| Token | Value | Token | Value |
|---|---|---|---|
| `--ink` | `#142E2E` | `--gold` | `#E5A83A` |
| `--forest` | `#126B5A` | `--gold-soft` | `#FFF6E0` |
| `--forest-deep` | `#0E5146` | `--error` | `#A43F3B` |
| `--mint` | `#E8F5EE` | `--error-soft` | `#FFF0EC` |
| `--canvas` | `#F5F7F4` | `--sky` | `#EDF4FB` |
| `--surface` | `#FFFFFF` | `--sky-ink` | `#38678C` |
| `--border` | `#E0E8E2` | `--slate` | `#607471` |
| `--faint` | `#899996` | | |

Other tokens:

- Radius: `--radius-sm 10px`, `--radius-md 14px`, `--radius-lg 20px`.
- Shadow: `--shadow-card: 0 15px 36px rgba(24,50,45,.055)`.
- Spacing scale: 4, 8, 12, 16, 20, 24, 32, 48.
- Breakpoints: phone < 600px; tablet 600–859px; desktop ≥ 860px, where the sidebar replaces the
  bottom nav.
- Allocation-bar series colours (landed cost, fees, returns, cancellations, profit) are fixed
  tokens. Every value also appears in the text legend.

### 4.2 Typography

- **Inter** via `next/font/google`. It is downloaded and bundled at build time, so there's no
  runtime font request, and falls back to the system sans.
- Scale:
  - page title 27px on mobile, 40px on desktop, weight 790 (prototype);
  - section title 20–22px;
  - body 14px;
  - supporting text 13px;
  - labels 11–12px.
- All money and score figures use `font-variant-numeric: tabular-nums`.
- Money is shown as `KES 12,499` (no decimals). Times are shown in `Africa/Nairobi` with an "EAT"
  suffix.

### 4.3 Component inventory (`components/ui/`)

| Component | Notes |
|---|---|
| `Button` | primary / secondary / ghost / danger; loading state; min 42px target |
| `Card`, `Section` | optional kicker, title, aside badge |
| `Badge` / `StatusPill` | tone: neutral / success / warning / error / info. Always text, never colour alone |
| `ConfidenceBadge` | "High / Medium / Low confidence" plus an explanation tooltip |
| `ScoreRing` | number, `/100`, donut, `role="img"` with an aria-label |
| `Tabs` | scrollable on mobile, roving focus, URL-synced (`?tab=`) |
| `Stepper` | sourcing steps (clickable) and listing status (read-only) |
| `IdentityChain` | Recommendation → Sourcing → Images → Listing, with locked / linked / current / next states |
| `MoneyField`, `PercentField`, `TextField`, `TextArea` | with counters, inline validation and `aria-describedby` |
| `Notice` | info / warning / error / estimate. Used for the fee-assumption banner and demo banner |
| `LockedPanel` | icon, reason, what unlocks it. The "missing means missing" pattern |
| `EmptyState`, `Skeleton`, `ErrorState` | ErrorState has a retry action |
| `MetricTile` | label, figure, supporting line |
| `QualityCheckRow` | check name, PASS / WARNING / REJECT pill, sentence, metric |
| `ScenarioCard` | price case, fees, allowances, profit, margin, meets / misses target |
| `AllocationBar` | stacked bar plus legend list |
| `PriceHistoryChart` | inline SVG line plus an accessible table alternative (`<details>`) |
| `AppShell`, `Sidebar`, `BottomNav`, `TopBar` | the responsive frame |
| `Toast` | brief confirmation of saves |
| `MarketplaceBadge` | marketplace name and mark from a descriptor; shown on cards, evidence headers and listing targets |

### 4.4 Accessibility baseline

- Text contrast of at least 4.5:1, including on mint and gold surfaces.
- Visible focus rings and full keyboard operation.
- Tabs follow the WAI-ARIA pattern.
- Dialogs trap focus.
- `aria-live` regions announce calculator and upload progress.
- Pass/fail and meets/misses always carry text.
- The chart has a data-table alternative.

## 5. Front-end architecture

### 5.1 Routes

All routes are static because of `output: "export"` and Cloudflare Pages. Dynamic identity is
passed in the query string, read with `useSearchParams()` inside a `<Suspense>` boundary.

| Route | Screen | Access |
|---|---|---|
| `/` | Sign-in; redirects signed-in users to `/desk/` | public |
| `/auth/callback/` | Magic-link completion (exists) | public |
| `/onboarding/` | Workspace, marketplaces and product markets | session without a workspace |
| `/desk/?market=<key or tracked>` | Research desk | workspace |
| `/opportunity/?id=<scoreId>&tab=<tab>` | Evidence file (7 tabs) | workspace |
| `/listing/?project=<projectId>&tab=images or draft or validation or export` | Listing workspace | workspace |
| `/settings/` | Marketplaces, product markets, per-marketplace fee assumptions, sign-out | workspace |
| `/demo/...` | Same screens on the fixture data source | public |

A client-side `RequireWorkspace` guard handles redirects. The Cloudflare Pages `_redirects` file
needs no change, because every route is a real exported page.

### 5.2 State and data

- `SessionProvider`: the Supabase session and `onAuthStateChange`.
- `WorkspaceProvider`: the workspace, market preferences, the marketplaces the seller sells on,
  and the per-marketplace fee assumptions from `tenant_marketplace_settings`.
- `lib/marketplaces.ts`: a registry of marketplace descriptors. Each has a key, display name,
  currency, data availability, default fee assumption, rules pack and export adapter. Jumia is the
  first entry; Kilimall and Jiji are listed with `data: "coming-soon"`.
- A `DataSource` interface (`lib/data/source.ts`) with two implementations:
  - `supabaseSource`, wrapping the existing RPCs and table reads;
  - `demoSource`, built from typed fixtures.

  Its methods:
  - `listOpportunities`, `listTracked`, `getHistory`;
  - `buyingScenario`, `compareLandedCost`;
  - `getWorkflow`, `saveWorkflow`;
  - `startListingProject`, `getListingProject`;
  - image asset methods;
  - draft, revision, validation, approval and export methods (Phases 4–6).

  Components never call `supabase.rpc` directly.
- Each screen gets a small `useAsync`-style hook (load / ready / error / retry). No new
  data-fetching dependency.

### 5.3 Folder layout

```text
apps/web/
  app/
    tokens.css, base.css            # tokens + reset (replace globals.css / research.css)
    layout.tsx                      # Inter, providers, AppShell
    page.tsx                        # sign-in
    onboarding/page.tsx  desk/page.tsx  opportunity/page.tsx
    listing/page.tsx  settings/page.tsx  demo/...
  components/
    ui/          # primitives from 4.3 (CSS Modules)
    shell/       # AppShell, Sidebar, BottomNav, TopBar, RequireWorkspace
    auth/        # SignInCard, OnboardingForm
    desk/        # OpportunityCard, MarketFilter, PreparingState, DeskSummary
    evidence/    # EvidenceHeader + one file per tab, NextActionRail (desktop)
    listing/     # ListingHeader, ImagesTab, DraftTab, ValidationTab, ExportTab
  lib/
    data/        # source.ts, supabase-source.ts, demo-source.ts, fixtures.ts
    fee-assumption.ts, image-processing.ts, image-quality.ts, listing-draft.ts, research.ts
```

- Styling uses **CSS Modules plus global tokens**, with no new styling dependency.
- `research-desk.tsx` (about 1,800 lines), `merchant-app.tsx` and `demo-desk.tsx` are retired once
  their replacements ship. Their business logic moves out first, unchanged:
  - upload signing, fingerprinting and verification;
  - local processing;
  - quality gating;
  - sourcing updates.

## 6. Screen specifications

These cover content, data and states. For layout, follow the prototype screen of the same number.

### 01 Sign-in (`/`)

- **Content:** email field and "Send magic sign-in link"; value statement; trust fine print ("Market
  signals are research, not guaranteed sales"; "No marketplace password").
- **Data:** `auth.signInWithOtp` (exists).
- **States:** idle, sending, check-inbox (with "use a different email"), error.

### 02 Onboarding (`/onboarding/`)

- **Content:**
  - Card 01, workspace: shop name, editable `sokoscope/<slug>`.
  - Card 02, "Where do you sell?": marketplace multi-select, at least one required. Marketplaces
    without collected data show "Research data coming soon".
  - Card 03, product markets: the five markets, all selected, at least one required.
  - "Step 2 of 2" progress.
- **Data:** `create_personal_tenant` plus preference inserts (exists), and
  `tenant_marketplace_settings` rows (Phase 1).
- **States:** default, partial selection, minimum-one errors, saving, server error, and a
  "no-data marketplace only" note when every chosen marketplace is still awaiting research data.

### 03 Research desk (`/desk/`)

- **Content:**
  - heading;
  - summary tiles (Ready to inspect, Tracked);
  - dark "Research, not a sales counter" notice;
  - market filter chips with counts, plus a marketplace filter once a second marketplace has data;
  - ranked `OpportunityCard`s, each showing:
    - rank, marketplace badge, market and reference;
    - title;
    - confidence and freshness;
    - observed price and review movement;
    - score ring;
    - save/status.
- **Data:** `list_tenant_opportunities`, `list_tenant_saved_opportunities`.
- **States:** loading skeleton, error with retry, ready, empty market, empty tracked ("Nothing
  tracked yet"), and preparing (14-day evidence window).
- **Desktop:** sidebar lists Research desk / Evidence file / Listing workspace, plus "Your process"
  steps.

### 04 Evidence file (`/opportunity/`)

**Header:** breadcrumb; reference and market; title; confidence; observed-ago; score snapshot time
(EAT); score ring. Then seven URL-synced tabs:

1. **Overview**
   - Three decision figures:
     - observed price;
     - 14-day range;
     - maximum landed cost at 20%, marked *Estimated* when the fee assumption is in use.
   - Evidence-signal chips.
   - "View on {marketplace}", taken from the recommendation's `source`.
   - Next action.
2. **Why it ranks**
   - Four components with weight, bar, value or `—`, and a one-line meaning.
   - Confidence explanation, up to four reasons, and a warnings box.
3. **Price history**
   - Daily chart, with a "N observed days" label.
   - Tiles: reviews/14d, latest category position, availability, rating and review base.
   - Table alternative.
4. **Buying ceiling**
   - Margin presets 15/20/25/30 plus a custom value.
   - Result, allocation bar and legend, fee detail.
   - States:
     - **verified**;
     - **estimated**: inline fee-assumption field for this marketplace, with "Reset to 15%".
       Saving it updates the synced workspace setting;
     - **infeasible**: error notice;
     - **locked**.
5. **Supplier quote**
   - Unit cost, freight and duty fields, giving the landed cost.
   - Above/below-ceiling line.
   - Three `ScenarioCard`s (14-day low / observed anchor / 14-day high), swipeable on mobile.
   - Tier-withheld card state.
   - "Use as working cost" copies the total to the tracker.
6. **Sourcing**
   - Stepper: Saved → Evaluating → Supplier outreach → Purchased.
   - Dismissed / Return to saved.
   - Working landed cost, notes (1,000 characters), last-updated time.
   - Not-saved empty state with "Save and start tracker".
7. **Listing handoff**
   - Identity chain.
   - Locked-recommendation, sourcing and workspace tiles.
   - "Start listing workspace", disabled with the reason when the product is dismissed.

**Desktop:** a right-hand **Next action** rail (save / open tracker / start listing) and a
confidence summary.

**Data:** `get_tenant_opportunity_history`; `calculate_tenant_buying_scenario` /
`compare_tenant_landed_cost` (verified), or `lib/fee-assumption.ts` (estimated); the
`saved_opportunities` workflow; `start_tenant_listing_project`.

### 05 Listing workspace: Images (`/listing/?tab=images`)

- **Header (shared by all listing tabs):** reference and title; **target marketplace** selector
  (defaults to the recommendation's source; limited to marketplaces the seller sells on, and
  locked once a draft exists); status pill; identity chain; status stepper (Started → Imaging →
  Drafting → Ready → Exported); tab row.
- **Content:**
  - **01 Private originals:** dropzone, upload stages, retained list.
  - **02 Image bench:** progress → 1500×1500 preview, facts, `QualityCheckRow` × 6, and one of
    "Approve & retain", "Approve warning & retain" or "Blocked by quality checks".
  - **03 Listing-ready images.**
- **Data:** `/api/images` (sign / complete / read / signProcessed), `processListingImage`,
  `assessImageQuality`. All unchanged.
- **States:** every stage in `UploadStage` and the processing stages; PASS, WARNING, REJECT.

### 06 Listing draft (`/listing/?tab=draft`)

The template draft is the starting point; Phase 5 adds editing.

- **Content:**
  - category template prompts for the three required facts, plus package contents;
  - generated preview;
  - after generation, editable fields with counters and "Template / Edited" markers;
  - "Edit history & diff" panel (desktop right rail; collapsible on mobile).
- AI writing appears only as a disabled "coming later" control.

### 07 Validation (`/listing/?tab=validation`)

- **Content:**
  - "Run validation";
  - tiles: blocking errors, warnings, passed;
  - issue list grouped into "Fix before approval" and "Review", each issue linking to its field.
- **States:** not run, errors (approval blocked), warnings only, all passed.

### 08 Approve & export (`/listing/?tab=export`)

- **Content:**
  - summary tiles: reference, listing price, ready images, draft changes;
  - final diff;
  - explicit approval checkbox and approval timestamp;
  - "Download listing package";
  - direct publishing shown disabled ("coming later").
- **States:** locked (validation errors), awaiting approval, approved, exported.

### Settings (`/settings/`)

- Marketplaces the seller sells on, as in onboarding.
- Product markets (same chips as onboarding).
- One fee assumption per marketplace (`PercentField`, default 15%), synced across devices.
- Workspace name and slug (read-only), sign out.

### 6.1 Banned and restricted words: listing rule packs

There is no single authoritative list, and each marketplace's policy differs and changes. The rules
are therefore built as versioned data, not hard-coded logic.

**Two layers, evaluated together:**

1. **Universal baseline** (`rules/universal-v1`). Applies to every marketplace and is maintained by
   us. Checks:
   - contact details and off-platform selling: phone numbers, emails, URLs, social handles,
     "WhatsApp me";
   - unverifiable superlatives and guarantees: "best", "No. 1", "100% original", "guaranteed";
   - medical and health claims: "cures", "treats", "clinically proven" unless substantiated;
   - counterfeit signals: "replica", "copy", "AAA quality", "inspired by {brand}";
   - formatting abuse: all caps, repeated punctuation, emoji in titles, keyword stuffing
     (the same term more than 3 times);
   - pricing and promotion text inside content: "free shipping", "discount", "sale".
2. **Marketplace pack** (`rules/<marketplace>-v<n>`), e.g. `rules/jumia-ke-v1`. Holds:
   - that marketplace's prohibited and restricted item categories and terms;
   - title and description length limits;
   - required attributes per category;
   - image requirements.

   Each entry cites its source (policy URL and the date it was reviewed).

**Each rule carries:** `id`, `pattern` (word-boundary, case-insensitive, accent-folded),
`severity` (`error` blocks approval; `warning` needs acknowledgement), `field` scope, a plain
explanation and a suggested fix.

**Pack lifecycle:**
- Packs live in `apps/web/lib/listing-rules/*.json`.
- A test suite with true- and false-positive fixtures covers each pack. For example, "best"
  must not match "bestseller" if that is allowed, and "cure" must not match "secure".
- The same JSON is loaded by the PostgreSQL validator (stored in a `listing_rule_packs` table by
  migration), so browser and database agree.

**Safe defaults until a marketplace pack is reviewed:**
- Universal-baseline counterfeit and contact-detail rules are `error`.
- Everything else is `warning`.
- An unreviewed marketplace pack can only produce warnings.
- The UI names the pack version used ("Checked with jumia-ke-v1 + universal-v1"). It never claims
  a listing is "compliant", only that it passed these rules.

**Approval records** the pack versions and any acknowledged warnings, so a later rule change never
rewrites history.

**Maintenance:** each marketplace's policy pages are re-reviewed quarterly, and a pack update
ships as a new version.

## 7. Implementation plan

Each phase is one or more PRs. Every PR must:

- pass `make verify` (lint, types, tests and build);
- include screenshots at 390px and 1280px; and
- keep production behaviour intact for screens it does not touch.

### Phase 0: Foundations

1. **Sync the branch.** Base this work on `origin/main` plus this branch's commits. Local `main`
   was reset to `origin/main` on Nov 10; its previous state is on
   `backup/local-main-2026-11-10`.
2. **Copy design references** into `docs/design/`.
3. **Tokens and base styles.** Add `app/tokens.css` and `app/base.css`, and the Inter font in
   `layout.tsx`. The old CSS stays loaded until each screen migrates.
4. **Primitives.** Build the `components/ui/` set from 4.3, and a `/demo/kitchen-sink/` page that
   renders every primitive in every state. This page is the visual review artifact.
5. **Shell.** Add `AppShell`, `Sidebar`, `BottomNav` and `TopBar`, plus `SessionProvider`,
   `WorkspaceProvider` and `RequireWorkspace`.
6. **Data layer.** Add the `DataSource` interface, `supabaseSource` (moving the existing RPC calls
   verbatim) and `demoSource` with fixtures.

   The fixtures include:
   - the Samsung, Oraimo and Nivea cases from the prototype;
   - a no-fee product, to exercise the estimate state;
   - an infeasible-margin case.

   Unit-test `demoSource` and the money, score and reference formatters.

**Exit:** the kitchen-sink page renders all component states on mobile and desktop; the existing
app still works unchanged.

### Phase 1: Sign-in, onboarding, research desk, synced settings

**Backend (migration `20261110_0022_tenant_marketplace_settings`):**
- `tenant_marketplace_settings` table, keyed by tenant and marketplace, with `sells_here` and
  `fee_assumption_bps` (default 1500, range 0–9000). Tenant RLS read access.
- `set_tenant_marketplace_settings` RPC as the only write path. It derives identity from the JWT
  and checks membership.
- Add `source` (marketplace) to the `list_tenant_opportunities` and saved-list RPC outputs, using
  `CREATE OR REPLACE` with an unchanged signature.
- `WorkspaceProvider` reads and writes these settings. Any existing local-storage fee assumption is
  uploaded once, then cleared.

**UI:**
- Build `/`, `/onboarding/` and `/desk/` on the new shell, with every state in section 6.
- `MerchantApp`'s screen state machine is replaced by routes and guards.
- Point `/` at the new sign-in; keep `/auth/callback/` behaviour identical.

**Exit:**
- A fee assumption changed on one device appears on another after reload.
- Cards show their marketplace badge.
- A new user can sign in, onboard and see the desk or the preparing state.
- An existing user lands on `/desk/`.
- Demo mode shows the same screens.

### Phase 2: Evidence file

- Build `/opportunity/` with the header, seven tabs and desktop rail.
- Move `BuyingScenarioPanel` and `LandedCostComparison` logic into `evidence/BuyingCeilingTab` and
  `evidence/SupplierQuoteTab`.
- Keep both the verified RPC path and the fee-assumption path.
- Add the three-field quote, and "Use as working cost" wired to the tracker.

**Exit:**
- All calculator states are reachable: verified (demo), estimated, infeasible and locked.
- Tab state survives a reload through the URL.
- Saving, status changes and notes persist.
- "Start listing workspace" opens `/listing/`.

### Phase 3: Listing workspace and Images

- Build `/listing/`: the shared header (identity chain, status stepper, tabs) and the Images tab.
- Move the upload, processing and quality logic out of `research-desk.tsx` into
  `listing/useImageWorkflow.ts` without changing behaviour. The existing image-quality tests must
  still pass.
- Delete `research-desk.tsx`, `merchant-app.tsx` and `demo-desk.tsx`, and their CSS, once nothing
  imports them.

**Exit:**
- Upload, processing and retention work end-to-end against R2.
- REJECT blocks retention; WARNING requires explicit approval.
- The legacy components are removed.

### Phase 4: Listing draft UI on the salvaged backend

**Status:** the backend salvage is done on this branch (Nov 10).
- The migration is renumbered to `20261110_0021`, after `20260911_0020`, giving a single Alembic
  head.
- The always-failing image gate is fixed in both SQL and `isDraftReadyImage`.
- The test is converted to Vitest.
- Verified with an upgrade → downgrade → upgrade cycle on a throwaway Postgres 17. This also
  fixed the downgrade, which dropped the trigger function before its table, and passed the full
  pytest suite, including the Postgres integration test.

The remaining work is the UI rebuild (step 5) and a **target marketplace** column on
`listing_projects` (migration `0023`). Its templates become per-marketplace, with Jumia's five
category templates as the first set.

The main checkout held this uncommitted draft work:
- `components/listing-draft-panel.tsx`;
- `lib/listing-draft.ts` and its test;
- `docs/LISTING_DRAFTS.md`;
- migration `20260910_0020_listing_drafts.py`;
- uncommitted edits to `models.py`, `test_tenancy.py`, `lib/research.ts` and
  `research-desk.tsx`.

Steps:

1. **Bring the files over.** Copy them onto this branch; don't move them, so the main checkout is
   left untouched.
2. **Renumber the migration** to `20261110_0021_listing_drafts.py`, with
   `revision = "20261110_0021"` and `down_revision = "20260911_0020"`. Both 0020 migrations
   currently descend from 0019, which would create two Alembic heads.
3. **Fix the image gate.** The WIP checks `processing_metadata.quality.canRetain`, which
   `IMAGE_QUALITY_V1` never writes. Gate instead on a retained `PROCESSED` + `UPLOADED` asset
   whose `quality.status` is `PASS` or `WARNING`. A rejected derivative cannot be retained in the
   first place. Mirror the same condition in the RPC.
4. **Convert the test.** Change `listing-draft.test.mjs` (node:test) to Vitest
   (`listing-draft.test.ts`).
5. **Rebuild the UI.** Rebuild `ListingDraftPanel` as `listing/DraftTab` on the new primitives,
   showing the template prompts, the preview and the immutable initial draft.
6. **Verify the migration.** Run it against local Postgres
   (`make db-up && make migrate`) and extend `test_tenancy.py`, which already has WIP coverage on
   main, for draft RLS and idempotency.

**Exit:**
- Creating a draft moves the project to `DRAFTING`.
- Repeating the request with the same content is idempotent; different content is rejected.
- `alembic heads` shows a single head.

### Phase 5: Edits, diff, validation, approval (backend + UI)

**Backend (migration `0024`):**
- `listing_draft_revisions` table: append-only, tenant RLS, edited content, author and timestamp.
- RPCs: `save_tenant_listing_revision`, `run_tenant_listing_validation` and
  `approve_tenant_listing`. Approval records the approved revision, the approver and the time, and
  moves the project to `READY`.
- Validation rules are deterministic and versioned (`listing-rules-v1`):
  - required category attributes;
  - title and description length;
  - feature count;
  - price present and positive;
  - at least one listing-ready image;
  - banned and restricted terms from the universal and target-marketplace rule packs
    (section 6.1).

  The rules run in the browser for instant feedback and again in the database before approval.

**UI:**
- Editable fields with Template / Edited markers.
- Field-level diff against the generated draft.
- Validation tab with links that jump to the field.
- Approval checkbox and record on the Export tab.

**Exit:**
- Errors block approval; warnings don't.
- The approved revision and its diff are retained and readable.

### Phase 6: Export package

- Export adapters per target marketplace (`lib/export/<marketplace>.ts`). Jumia's Vendor Center
  format is first; a generic CSV/JSON package serves marketplaces without a confirmed template.
- Generate a ZIP in the browser containing:
  - the listing data as CSV and JSON;
  - the approved 1500×1500 images, fetched through `/api/images` `read`;
  - a README.
- Record the export (time, revision, hash) and move the project to `EXPORTED`.
- Direct publishing stays visibly disabled.

**Exit:**
- The package opens and matches the approved revision.
- Its column layout follows the target marketplace's confirmed template (open question 1).

### Phase 7: Settings, polish, release

- Build `/settings/`.
- Run an accessibility pass: keyboard, screen reader and contrast audit.
- Check performance: about 3G throttling on a mid-range Android profile; the shortlist should be
  interactive in under 3 seconds.
- Write empty and error copy for every screen.
- Update the README and `docs/RESEARCH_DASHBOARD.md`.
- Mark Phase E items in `IMPLEMENTATION_PLAN.md`.

**Exit:** everything in the state inventory (prototype section 5) is reachable in demo mode, and
the production smoke test passes.

### Suggested sequencing

Phases 0–3 are UI-only and can ship continuously; together they redesign every screen that exists
today. Phases 4–6 combine database and UI work, and each needs a migration review before merge.
Phase 7 can overlap Phase 6.

## 8. Verification per phase

- `make verify` (ruff, pyright, pytest, ESLint, Vitest, typecheck, static build).
- Visual checks with the in-app preview at 390×844 and 1280×800 for every new state, using demo
  mode for states that are hard to reach with live data.
- For phases with migrations: `make db-up && make migrate`, a Postgres integration test, and an
  `alembic heads` single-head check.
- Before deploying: run the production smoke test, which checks sign-in, desk, evidence file,
  calculator estimate, saving the tracker and image upload, against the Supabase project.

## 9. Risks and open questions

1. **Marketplace import formats.** Each export adapter must match that marketplace's current
   template; Jumia's Vendor Center template comes first. Who will obtain the official templates,
   and do they vary by category?
2. **Rule-pack review.** Section 6.1 starts with a universal baseline. Each marketplace pack needs
   a person to review that marketplace's published policy and sign it off before its rules can
   block approval.
3. **Active-product navigation.** Binding Evidence, Images and Listing to the last-opened product
   needs validating with a seller. An alternative is a "My listings" index.
4. **Second marketplace data.** Kilimall and Jiji show "Research data coming soon" until their
   robots/terms reviews and collectors exist (`IMPLEMENTATION_PLAN.md`, Phase B).
Resolved on Nov 10:
- Fee assumption syncs across devices (Phase 1).
- Banned-word handling (section 6.1).
- Draft migration ordering and image gate (Phase 4 status).
- Local `main` reset to `origin/main`. Its earlier commit and the uncommitted draft work are
  preserved on `backup/local-main-2026-11-10`.
