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

Step 1 copies these files (except the 4 MB PDF) into `docs/design/` so that the specification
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
   (Recommendation → Sourcing → Listing) stay visible throughout the listing workspace.
6. **No marketplace passwords. No direct publishing** until Phase F of `IMPLEMENTATION_PLAN.md`.
7. **Marketplace-aware, never marketplace-specific.** Components take a marketplace descriptor
   (name, currency, fee basis, rules version, export format). They never hard-code one platform's
   name or rules. A marketplace with no collected data shows "Research data coming soon" rather
   than borrowing another marketplace's figures.

## 3. Decisions and deviations from the prototype

| Topic | Prototype | Production decision | Why |
|---|---|---|---|
| Missing fee data | Calculator locked ("Verified fee schedule required") | **Estimated state.** The calculator runs on the seller's editable fee assumption for that product's marketplace (default 15%, `fee-assumption-v1`), with a persistent "Estimated · 15% Jumia fee assumption" badge. The lock remains only where no estimate is possible (no observed price). | Product owner decision; the calculation is already shipped in `lib/fee-assumption.ts` |
| Fee assumption storage | n/a | **Synced per workspace and marketplace** in a new `tenant_marketplace_settings` table (step 2). This replaces the current per-device local storage; an existing local value is migrated once on first load | Product owner decision: it must sync across devices |
| Platform scope | Jumia-only copy ("View on Jumia", "Jumia-ready package") | Marketplace-aware copy and data: "View on {marketplace}", a marketplace badge on every card, per-marketplace fees, rules and export adapters | SokoScope is multi-marketplace (see Platform scope) |
| Banned and restricted words | Illustrative word list | Versioned, per-marketplace rule packs plus a universal baseline (section 6.1) | Product owner asked for the best approach |
| Calculator states | verified / infeasible / locked | verified / **estimated** / infeasible / locked | As above |
| Recommendation reference | `SSK-001` (sequential fixture) | `SSK-` + first 6 hex characters of `opportunity_score_id`, upper-cased (e.g. `SSK-4F3BC0`) | Real IDs are UUIDs. This is stable, needs no backend change, and stays readable |
| Score number | Floor of a recomputed weighted average | Display the backend `weighted_score_bps`, floored to a whole number. Never recompute in the browser | One source of truth, and floor never overstates |
| Supplier quote | Unit cost + freight + duty fields | Adopt the three fields. Their sum becomes the working landed cost saved on the tracker | Better guidance; no schema change |
| Draft, Validation, Export | "Planned concept" screens with demo banners | Real features, delivered in steps 5–7 with backend support. The demo banners appear only in demo mode | They are on the roadmap (Phase E) |
| Demo mode | Separate standalone app | A fixture **data source** that feeds the same production components | Removes the parallel `demo-desk.tsx` UI |
| Bottom nav: Desk / Evidence / Images / Listing | Implicit "current product" | Three destinations: Desk, Evidence and Listing. Evidence and Listing are bound to the **active product**: the last-opened evidence file, kept in the URL and in `sessionStorage`. Listing stays disabled, with a reason, until that product has a listing project | Makes the prototype's implied context explicit; Images was removed |
| Images screen (prototype 05) | Upload, on-device processing, quality checks | **Removed.** Photo upload and processing were dropped on Nov 10 when the web app moved to Vercel | Product owner decision |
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
| `IdentityChain` | Recommendation → Sourcing → Listing, with locked / linked / current / next states |
| `MoneyField`, `PercentField`, `TextField`, `TextArea` | with counters, inline validation and `aria-describedby` |
| `Notice` | info / warning / error / estimate. Used for the fee-assumption banner and demo banner |
| `LockedPanel` | icon, reason, what unlocks it. The "missing means missing" pattern |
| `EmptyState`, `Skeleton`, `ErrorState` | ErrorState has a retry action |
| `MetricTile` | label, figure, supporting line |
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

All routes are static because of `output: "export"`, which Vercel serves as-is. Dynamic identity is
passed in the query string, read with `useSearchParams()` inside a `<Suspense>` boundary.

| Route | Screen | Access |
|---|---|---|
| `/` | Sign-in; redirects signed-in users to `/desk/` | public |
| `/auth/callback/` | Magic-link completion (exists) | public |
| `/onboarding/` | Workspace, marketplaces and product markets | session without a workspace |
| `/desk/?market=<key or tracked>` | Research desk | workspace |
| `/opportunity/?id=<scoreId>&tab=<tab>` | Evidence file (7 tabs) | workspace |
| `/listing/?project=<projectId>&tab=draft or validation or export` | Listing workspace | workspace |
| `/settings/` | Marketplaces, product markets, per-marketplace fee assumptions, sign-out | workspace |
| `/demo/...` | Same screens on the fixture data source | public |

A client-side `RequireWorkspace` guard handles redirects. No host rewrites are needed, because
every route is a real exported page.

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
  - draft, revision, validation, approval and export methods (steps 5–7).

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
    listing/     # ListingHeader, DraftTab, ValidationTab, ExportTab
  lib/
    data/        # source.ts, supabase-source.ts, demo-source.ts, fixtures.ts
    fee-assumption.ts, listing-draft.ts, research.ts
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
  `tenant_marketplace_settings` rows (step 2).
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

### 05 Listing workspace (`/listing/`)

- **Header (shared by all listing tabs):** reference and title; **target marketplace** selector
  (defaults to the recommendation's source; limited to marketplaces the seller sells on, and
  locked once a draft exists); status pill; identity chain; status stepper (Started → Drafting →
  Ready → Exported); tab row (Draft, Validation, Export).
- Photo upload and processing (the prototype's Images screen) were removed on Nov 10 and are not
  part of the workspace.

### 06 Listing draft (`/listing/?tab=draft`)

The template draft is the starting point; step 6 adds editing.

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
  - summary tiles: reference, listing price, draft changes;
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
   - required attributes per category.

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

## 7. Build order: usable from step 1

The build order follows the job the product owner needs first: **finding products to stock, on a
laptop**. Every step ships to the live site and leaves the app fully usable. Screens not yet
rebuilt keep working in their current form, so nothing is lost while the redesign proceeds.

**Every step must:**
- pass `make verify`;
- be checked at 1440×900 and 1280×800 first, with a 390×844 sanity check; and
- merge to `main`, which deploys on Vercel.

Steps that include a migration need a migration review. The hosted workflow applies migrations on
the next crawl, so merge them before the web change that depends on them.

| Step | You can do after it ships | Size | Database change |
|---|---|---|---|
| 0 | Use the 15% fee estimate on the live site today | ½ day | `0021` (drafts, already built) |
| **1** | **Find, filter and evaluate products to stock on a laptop** | 4–5 days | none |
| 2 | Track sourcing; fee assumption synced across devices | 2–3 days | `0022` |
| 3 | Redesigned sign-in and onboarding, marketplace selection, demo mode | 2 days | none |
| 4 | Open listings in the new workspace; old UI removed | 2 days | none |
| 5 | Create a listing draft for a chosen marketplace | 2 days | `0023` |
| 6 | Edit, validate and approve a listing | 4–5 days | `0024` + rule packs |
| 7 | Export a ready-to-upload package | 2–3 days | small |
| 8 | Polish, accessibility, performance | 2 days | none |

### Step 0: Ship what's already built (½ day)

- Open and merge the PR for `t3code/understand-codebase`. It contains:
  - the editable 15% fee assumption;
  - the Scrapy 2.20 type fix, without which CI fails;
  - listing drafts with the rollback fix and no photo requirement; and
  - this plan.
- After the next crawl applies `20261110_0021`, smoke-test the live site:
  - sign in;
  - open a product, confirm the estimated buying ceiling, change the fee and test a quote.

**Usable result:** every product on the live site now shows a buying ceiling (an estimate from
the editable fee).

### Step 1: The research desk and evidence file, built for finding products (4–5 days)

**Status (Nov 10): built.**
- `/desk/` and `/opportunity/` run on the new shell, tokens and primitives.
- Margin and fee assumptions are shared across both pages, stored per device until step 2 syncs
  them.
- The sourcing and listing bridge uses the existing detail sheet.
- Signed-in accounts that have finished onboarding now land on `/desk/`.

This is the most important screen. It is built laptop-first.

**Foundations (only what this step needs):**
- `app/tokens.css`; the Inter font; `AppShell` with a desktop sidebar and mobile bottom nav.
- `lib/data/` supabase source for the research RPCs.
- Primitives: Button, Card, Badge, ConfidenceBadge, ScoreRing, Tabs, MetricTile, Notice,
  LockedPanel, Skeleton/Empty/Error, MoneyField, PercentField, AllocationBar, ScenarioCard,
  PriceHistoryChart, MarketplaceBadge.

**`/desk/`, the shortlist:**
- **Laptop:** a dense, sortable comparison table. Columns:
  - rank;
  - product, with marketplace badge and market;
  - score;
  - confidence;
  - observed price;
  - 14-day range;
  - reviews per 14 days;
  - estimated maximum landed cost at your margin and fee;
  - freshness;
  - saved.

  Hovering a row shows its top reason. Clicking a row opens the evidence file.
- **Phone:** the prototype's cards.
- **Controls:**
  - market chips;
  - title search;
  - minimum score;
  - confidence filter;
  - price band;
  - "has review movement" toggle;
  - sort by score, price, review growth or maximum landed cost.

  All of them are kept in the URL, so a filtered view can be bookmarked.
- **Edit markets:** a popover that adds or removes `tenant_category_preferences` rows (RLS already
  allows insert and delete). Today the account follows only Phones & Fashion, while Home & Office
  holds the most products ready to show.
- **States:** loading, error with retry, preparing, empty market, empty tracked.

**`/opportunity/?id=…&tab=…`, the evidence file:**
- **Tabs:**
  - Overview;
  - Why it ranks;
  - Price history;
  - Buying ceiling (verified, estimated, infeasible and locked states);
  - Supplier quote (unit cost + freight + duty, three price scenarios).
- **Desktop right rail:**
  - Save;
  - your fee assumption;
  - confidence explanation;
  - "View on {marketplace}".
- Keyboard: `j`/`k` move to the previous/next product in the current filtered shortlist.

**Bridge to unfinished screens:**
- "Track sourcing" and "Listing" open the existing detail sheet from `research-desk.tsx` in a
  dialog, until steps 2 and 4 replace them.
- Sign-in and onboarding stay as they are. On a completed account, the app routes to `/desk/`
  instead of the old desk.

**Usable result:** on a laptop you can:
- see every scored product across your markets;
- narrow and sort them;
- open one, read why it ranks and look at its price trail;
- set your margin and fee; and
- test a supplier quote against three selling prices.

### Step 2: Sourcing tracker and synced settings (2–3 days)

**Backend:** migration `20261110_0022_tenant_marketplace_settings`.
- `tenant_marketplace_settings` table, keyed by tenant and marketplace:
  - `sells_here`;
  - `fee_assumption_bps`, default 1500, range 0–9000.
- Tenant RLS for reads; `set_tenant_marketplace_settings` RPC as the only write path. It derives
  identity from the JWT and checks membership.
- Add `source` (marketplace) to the opportunity list and saved-list RPC outputs, using
  `CREATE OR REPLACE` with an unchanged signature.

**UI:**
- **Sourcing tab:** stepper, dismiss/restore, working landed cost, notes. "Use as working cost"
  copies the supplier-quote total.
- **Tracked view** on the desk: a table of saved products with status, working cost, headroom
  against the ceiling, and last update.
- **`/settings/`:** markets, and the fee assumption per marketplace. A value already stored on the
  device is uploaded once, then cleared.
- The step-1 bridge dialog now covers only Listing.

**Usable result:**
- Your shortlist decisions, quotes and notes live in one place.
- Your fee setting follows you from laptop to phone.

### Step 3: Sign-in, onboarding and demo mode (2 days)

- Rebuild `/` and `/onboarding/`, adding "Where do you sell?" (Jumia live; others marked "coming
  soon").
- Routes and guards replace `MerchantApp`'s screen state machine.
- Add the fixture `demoSource`. Demo mode runs the real screens; delete `demo-desk.tsx`.

**Usable result:** a new seller can be onboarded without help, and the demo can be shown without an
account.

### Step 4: Listing workspace (2 days)

- Build `/listing/?project=…`: header, identity chain, status stepper and tabs. The existing draft
  panel moves in as the Draft tab, unchanged.
- Remove the bridge dialog, `research-desk.tsx`, `merchant-app.tsx` and the legacy CSS.

**Usable result:** listings open in their own workspace, and the old UI is gone.

### Step 5: Listing draft for a target marketplace (2 days)

- The backend already exists (`20261110_0021`): no photo requirement, single Alembic head,
  and an upgrade/downgrade/upgrade check on Postgres 17.
- Migration `0023` adds a **target marketplace** column to `listing_projects`. It defaults to the
  recommendation's source and is locked once a draft exists. Templates become per-marketplace,
  with Jumia's five category templates as the first set.
- Rebuild `ListingDraftPanel` as `listing/DraftTab`: template prompts, preview, immutable initial
  draft.

### Step 6: Edit, validate, approve (4–5 days)

**Backend (`0024`):**
- `listing_draft_revisions` (append-only, tenant RLS).
- RPCs: `save_tenant_listing_revision`, `run_tenant_listing_validation`,
  `approve_tenant_listing`.
- `listing_rule_packs`.

**Rules:** the section 6.1 universal baseline and a `jumia-ke-v1` pack. The browser and the
database run the same JSON. Unreviewed packs can only warn. The rules check:
- required attributes;
- lengths;
- feature count;
- price; and
- banned and restricted terms.

**UI:**
- Editable fields with Template / Edited markers.
- Field diff.
- Validation tab with jump-to-field.
- Approval record: approved revision, approver, time, rule-pack versions and acknowledged
  warnings. Approval moves the project to `READY`.

### Step 7: Export (2–3 days)

- Export adapters per target marketplace in `lib/export/`. Jumia Vendor Center comes first; a
  generic CSV/JSON package covers the rest.
- The browser builds a ZIP with the listing data (CSV and JSON) and a README. The seller adds
  their own product photos when uploading to the marketplace.
- Record the export (time, revision, hash) and move the project to `EXPORTED`. Direct publishing
  stays visibly disabled.

### Step 8: Polish and release (2 days)

- Accessibility audit: keyboard, screen reader, contrast.
- Throttled-network check; the shortlist should be interactive in under 3 seconds.
- Empty and error copy for every screen.
- Update the README, `RESEARCH_DASHBOARD.md` and the Phase E boxes in `IMPLEMENTATION_PLAN.md`.

## 8. Verification per step

- `make verify` (ruff, pyright, pytest, ESLint, Vitest, typecheck, static build).
- Visual checks with the in-app preview at 1440×900 and 1280×800 first (laptop is the primary
  device), then 390×844, for every new state. Use demo mode for states that are hard to reach with
  live data.
- For steps with migrations: `make db-up && make migrate`, a Postgres integration test, and an
  `alembic heads` single-head check.
- Before deploying: run the production smoke test, which checks sign-in, desk, evidence file,
  calculator estimate and saving the tracker, against the Supabase project.

## 9. Risks and open questions

1. **Marketplace import formats.** Each export adapter must match that marketplace's current
   template; Jumia's Vendor Center template comes first. Who will obtain the official templates,
   and do they vary by category?
2. **Rule-pack review.** Section 6.1 starts with a universal baseline. Each marketplace pack needs
   a person to review that marketplace's published policy and sign it off before its rules can
   block approval.
3. **Active-product navigation.** Binding Evidence and Listing to the last-opened product
   needs validating with a seller. An alternative is a "My listings" index.
4. **Second marketplace data.** Kilimall and Jiji show "Research data coming soon" until their
   robots/terms reviews and collectors exist (`IMPLEMENTATION_PLAN.md`, Phase B).
Resolved on Nov 10:
- Fee assumption syncs across devices (step 2).
- Banned-word handling (section 6.1).
- Draft migration ordering (step 5). Its image gate was removed with photo upload.
- Local `main` reset to `origin/main`. Its earlier commit and the uncommitted draft work are
  preserved on `backup/local-main-2026-11-10`.
