# Route A — the console's cost of carrying a tools panel

Task 1.3 of `openspec/changes/tools-dashboard/`. Two questions, read from the source:

1. If the tools panel lands inside `ui/`, what can it **reuse** from the payload and the
   rendering idiom, and what must it **invent** — and what does **Tailwind + shadcn (ReUI)**
   cost an app that deliberately has neither?
2. Is **maxGraph** a better diagram renderer here than the **XYFlow** the console uses today?

No recommendation here; the orchestrator writes it. Facts are cited, and anything not verified
this session is marked as such.

## 1. The console as it stands

`ui/` is Vite + React 19 + `@xyflow/react`, hand-rolled CSS, no component library.

| Fact | Value | Source |
|---|---|---|
| runtime deps | `@dagrejs/dagre ^3.1.3`, `@xyflow/react ^12.12.1`, `react`/`react-dom ^19.3.1` | `ui/package.json` |
| dev deps | `typescript ^7.0.2`, `vite ^8.3.8`, `@vitejs/plugin-react` | `ui/package.json` |
| CSS | one file, `ui/src/styles.css`, **1,356 lines**, a `:root` token set (`--bg`, `--panel*`, `--ink*`, `--contra/--silent/--degraded/--ok/--mirror`, type scale) | `ui/src/styles.css` |
| components | `App.tsx` (380 lines), `components/{Canvas,Detail,nodes,StatusStrip,Banner,Legend}.tsx`, `graph.ts`, `data.ts`, `format.ts`, `types.ts` | `ui/src/` |
| built bundle | JS **497,665 B** (155,406 B gzip), CSS **33,227 B** (6,327 B gzip) | `gzip` over `ui/dist/assets/` `[verified: local file, 2026-11-23]` |
| the design language | documented in one comment block: health is a *word first*, repeated by colour + outline; risk is a frame/band never a health hue; mirror is teal with the words "cache, not a copy" | `ui/src/styles.css:3-18` |
| no component lib | no `components.json`, no Tailwind, no `cn()` — confirmed by reading the tree | `ui/` `[verified: local, 2026-11-23]` |
| the diagram | XYFlow lays out **positioned nodes**; **edges and their labels are not XYFlow edges** — `graph.ts` computes SVG paths and chips, drawn in a `ViewportPortal` above the cards | `Canvas.tsx:52-93`, `graph.ts:91-162` |

The topology is one declaration-driven, deterministic drawing: dagre (`@dagrejs/dagre`) over the
payload's own order, then hand-computed edge geometry so "a diff means a change in the fleet"
(`graph.ts:50-53`). XYFlow supplies pan/zoom/fit and React-node cards; everything visual about the
edges is bespoke SVG.

## 2. What a tools panel can reuse from the existing payload

`console_data.py` is the projection (pure, injected inputs, `now` passed in). The payload has
`nodes`, `edges`, `freshness`, `statuses`. A tools panel sits on the **same rails** for free:

- **The serving and tiering.** `console_server.py` serves `/api/fleet`, `/api/nodes/{target}`,
  `export` bundles and the mock fallback; `data.ts` already treats live/bundle/mock as one shape.
  A new field on the payload rides all three tiers with no new plumbing. `[verified: local,
  console_server.py, data.ts, 2026-11-23]`
- **The freshness vocabulary.** Every source carries an age and a stale flag; the panel's "last
  capture age" (design D-3 row 1) already exists as `Backup.state/last_success/age` and
  `freshness.sources.snapshots`. `[verified: local, console_data.py:274-411, types.ts:22-40]`
- **The health ordering.** `contradicted > silent > degraded > ok` is computed once in
  `console_data.health()` and reused by the ring, the node card and the banner — the panel's
  "disagreements first" (D-3 row 2) inherits the same rank for free via `format.healthRank`.
  `[verified: local, console_data.py:210-267, components/nodes.tsx:20-24]`
- **The table/verdict idiom.** `Detail.tsx` already renders "Declared beside observed" tables with
  a `Verdict` (match/differs/unknown) — exactly the shape a per-tool row wants: declared tag vs
  running tag, permit vs listener, capture declared vs rendered. `[verified: local,
  components/Detail.tsx:31-33, 223-389]`
- **The card and strip patterns.** `MachineNode` (risk band + health word + a reason line +
  `node-facts`) and `StatusStrip`'s grid are ready templates for a compact per-tool row.
  `[verified: local, components/nodes.tsx:30-90, StatusStrip.tsx:146-162]`

## 3. What a tools panel would have to invent

A **tool is not a node**. `nodes()` emits one entry per `surface.TARGETS` (plus the two synthetic
`internet`/`repository` nodes); `home.example` is a single node and its four tool stacks are not
rows anywhere. `[verified: local, console_data.py:475-537, surface.py:133-145]`

Worse, the facts the panel needs are **in the snapshot but not in the projection** — and some are
not even collected:

| Needed by D-3 | In the snapshot? | In the console payload? |
|---|---|---|
| what a tool is | `stacks/<slug>/compose.yaml` (repo, via `deploy/tools.py`) | no |
| declared listeners | `surface.LAN_SERVICES` (declared permits) | **no** — `edges()` emits only internet/capture/mirror (`console_data.py:425-457`) |
| actually running containers | yes: snapshot `docker` = `[{name, ports}]` | **no** — `nodes()` drops it; `detail()` passes the raw snapshot but `types.ts` does not type it |
| capture declared vs rendered | yes: snapshot `rendered_scope.captures[]` | **no** — `drift.py` reads it, the console ignores it |
| disk / memory per stack | **nothing collects it** (design D-1) | no |
| image tag declared vs running | **not observed** — `docker_summary` reads `{{.Names}}|{{.Ports}}` only | no |
| lifecycle state (installed/operated/dormant) | the `DORMANT` file is a file, not a fact; prose in `runbooks/stacks.md` | no |

`[verified: local, observe.py:116-131, 192-217; snapshots/home.example.json (docker has 2 of 3
stacks — `books-rag` is dormant/stopped); surface.py:254-320, 607-637]`

So the panel invents: (a) a `tools()` projection in `console_data.py` that joins
`stacks/<slug>/`, `LAN_SERVICES`, `FLEET_CAPTURES`, the snapshot's `docker`/`rendered_scope`, its
own `DORMANT` notion, and the backup status; (b) an endpoint or a new payload key; (c) new types;
(d) the component and its ordering/empty/unobserved states. It reuses the prose above but **none
of the per-tool data is projected today** — the join is genuinely new code. And D-3 row 1's "image
tag declared versus running" is not merely unprojected, it is **unobserved** (task 1.5's gap is
wider than disk/memory).

## 4. The cost of adding Tailwind + shadcn (ReUI) to this app

Mechanically, per design D-4 the free tier is enough (Data Grid on TanStack Table, Stats,
Timeline) and install copies source in (`shadcn@latest add @reui/<name>`), so there is **no runtime
dependency** and the panel's primitives are the payoff. `[verified: reui.io via
docs/research/dashboard/README.md, 2026-11-20]`

But the app has **exactly one design language** and Tailwind + shadcn is a second one. Concretely:

- **Build config changes.** Tailwind's Vite plugin added to `vite.config.ts`; a Tailwind entry
  imported from `main.tsx`; a `components.json`; a `cn()` helper (`clsx` + `tailwind-merge`); and
  the `ui/` skill/naming convention shadcn expects. Roughly: `package.json` +6–10 deps,
  `vite.config.ts` +1 plugin, 3 new config/helper files. (Tailwind v4 ships `@tailwindcss/vite`;
  that is current as of the design docs but was **not re-fetched this session**.)
- **Two colour systems.** The console's tokens are semantic by *state* (`--contra`, `--silent`,
  `--degraded`, `--ok`, `--mirror`, `--panel`, `--ink`) and dark by default via `color-scheme`.
  shadcn's theme assumes its own token names (`--background`, `--foreground`, `--primary`) and a
  `.dark` class toggle. Every console token has to be re-expressed in shadcn's vocabulary (~20
  mappings), and the health/risk hues have **no shadcn equivalent** — they are this fleet's
  information design, and they stay hand-rolled regardless.
- **Preflight vs `styles.css`.** Tailwind's reset lands under 1,356 lines of hand-rolled CSS that
  assumes browser defaults (e.g. `button { font: inherit }` at `styles.css:76`, the XYFlow
  attribution overrides). They can coexist but interact, and the ordering/scoping has to be got
  right, which is exactly the class of bug a second language introduces.
- **Two ways to do everything.** A reader then has to know which idiom a given element is in; the
  console's one comment block (`styles.css:3-18`) no longer describes the whole UI.

**Concrete size, panel-in-existing-idiom (no new dependency, no config change):**

| File | Change | ~lines |
|---|---|---|
| `console_data.py` | `tools()` projection + a `tools` key in `payload()` | 60–90 |
| `console_server.py` | none if it rides on `/api/fleet` (or extend `nodes()`) | 0 |
| `ui/src/types.ts` | `Tool`/`ToolRow` interfaces | ~25 |
| `ui/src/components/ToolsPanel.tsx` | new, reusing `Section`/`Verdict`/table idiom | 120–180 |
| `ui/src/App.tsx` | render/route the panel | ~5 |
| `ui/src/styles.css` | table/row/band rules | 60–100 |

≈ **270–400 lines across 5 files, no new deps.**

**Concrete size, with Tailwind + shadcn + ReUI:** the same `console_data`/`types` work, plus
`package.json` (+6–10), `vite.config.ts` (+1 plugin), `components.json`, `src/lib/utils.ts`, a
Tailwind theme CSS block (~20 token mappings), copied `ui/table.tsx`/`badge.tsx`/`button.tsx`
(~150–250 generated lines), and the panel written against those (~120–200). The delta over the
hand-rolled route is a **second design language to maintain** on top of ~150–250 lines of vendored
shadcn source — and the panel would still need hand-rolled risk/health styling, because ReUI has
no equivalent for this fleet's information design.

## 5. maxGraph versus XYFlow, for rendering a diagram

The console draws with `@xyflow/react ^12.12.1` today (`ui/package.json`) and a bespoke SVG edge
layer (`graph.ts`, `Canvas.tsx`). maxGraph is the maintained successor to mxGraph, the library
behind draw.io. `[verified: maxGraph README, 2026-11-23]`

| Dimension | **maxGraph** (`@maxgraph/core`) | **XYFlow** (`@xyflow/react`, in use) |
|---|---|---|
| Licence | **Apache-2.0** `[verified: npm, maxGraph manual, 2026-11-23]` | **MIT** `[verified: npm, 2026-11-23]` |
| Latest version | **0.25.2**, 2026-11-20 `[verified: GitHub releases, 2026-11-23]` | npm latest **13.0.2** (2026-11-17); repo pins `^12.12.1` `[verified: npm, 2026-11-23]` |
| React integration | **None official.** Framework-agnostic SVG/HTML; imperative `new Graph(container)`; the integration-examples repo covers Farm, Lit, Parcel, Rollup, Rsbuild, SvelteKit, ViteJs — **no React** `[verified: maxgraph-integration-examples README, 2026-11-23]` | It **is** a React library: components, props (`onNodeClick`), React-node cards `[verified: repo, 2026-11-23]` |
| Bundle | whole package **613 kB min / 166 kB gzip** (0 deps) `[verified: DepScope, 2026-11-23]`; example apps 220 kB (`without-defaults`, no selection) → 426 kB (`ts-example`) `[verified: 0.25.2 release notes, 2026-11-23]` | **175.5 kB min / 56.1 kB gzip** (12.8.1, bundlephobia) `[verified: bundlephobia, 2026-11-23]`; 64.3 kB gzip whole-import measured for 12.11.3 `[reported: mrkeyoor.com, 2026-11-23]` |
| Layout engine | **Built in**: Hierarchical (Sugiyama stages), tree, circle, organic, swimlane `[verified: HierarchicalLayout API docs + README, 2026-11-23]` | **None**; a separate layout is required — the repo uses `@dagrejs/dagre` (MIT, claimed) `[verified: local graph.ts:1, package.json]` |
| Interactivity | imperative event dispatch loop: `graph.addListener(InternalEvent.CLICK, (s, evt) => evt.getProperty('cell'))`, `addMouseListener`, `CellOverlay`, tooltips `[verified: InternalEvent/Graph API docs, 2026-11-23]` | React props: `onNodeClick`, `onNodeMouseEnter`, hover via your own CSS `[verified: Canvas.tsx:46, nodes.tsx:37-41]` |
| Styling | per-cell **style objects** (100+ props), plus CSS/images shipped in the package; not CSS classes on DOM nodes `[verified: README, ts-example main.ts, 2026-11-23]` | whatever you already use on your React nodes — the console's `styles.css` + `className` idiom `[verified: local nodes.tsx]` |
| TypeScript | **Written in TS**, types bundled; needs TS ≥ 3.9 `[verified: README, 2026-11-23]` | TS, types bundled `[verified: npm, 2026-11-23]` |
| Vitality | active; ~1,154 stars, 88 open issues, monthly releases, **pre-1.0** (`0.x`) `[verified: GitHub/npm, 2026-11-23]` | active; ~39k stars, v13 line `[verified: GitHub/npm, 2026-11-23]` |

**The React-shim point, plainly.** maxGraph has no official React binding and its own release
notes say so: the 0.23.0 entry that fixed memory leaks instructs *"If you use maxGraph in UI
frameworks (React, Angular, etc.), make sure to call `graph.destroy()` when your component
unmounts."* `[verified: 0.23.0 release notes, 2026-11-23]`. Beside React 19 that means a wrapper
component owning a `useRef` container + a `useEffect` that constructs the graph, syncs the model
from props, and destroys on cleanup — and it has to survive React StrictMode's
mount/unmount/remount (the same double-effect hazard documented for other imperative canvas
libraries `[reported: g6 docs, jointjs, 2026-11-23]`). Plainly: maxGraph would be **imperative DOM
management beside React**, not React rendering.

Two consequences specific to this console:

- The current node cards are **JSX** (`nodes.tsx`) styled by `styles.css`. maxGraph renders shapes
  and HTML labels through its own stylesheet/images, so the risk band, the health word, the
  backup two-sides line and the keyboard/ARIA treatment would be re-expressed as maxGraph styles
  or HTML labels — a rewrite of `nodes.tsx`, not a drop-in.
- maxGraph already ships the **orthogonal/Manhattan/elbow edge routing** that `graph.ts:96-162`
  hand-rolls, and a hierarchical layout that replaces dagre. That is the strongest structural
  argument for it: it would absorb both `graph.ts` and dagre into one dependency.

## 6. VisuallyJs — a fourth diagram candidate, named by the owner

`visuallyjs.com` (by **JsPlumb Pty Ltd**), package `@visuallyjs/browser-ui-react`. Read
2026-11-23. This section extends the table above; it was added after the three routes were
judged.

**What it is.** A node-based-app / diagram / chart library with first-class framework bindings.
In React it offers `DiagramComponent` (pure SVG) **and** "Apps" that render each node/group as
a **React component** — the same shape the console uses with XYFlow's node cards today. It
ships built-in layouts (Force-Directed, Hierarchical, Balloon, Column, Row, Grid), a miniview,
a shape palette, undo/redo, edge-crossing marks, snaplines and value propagation over a graph
model. `[verified: visuallyjs.com/react/docs, /, /react/docs/quickstart, 2026-11-23]`

On the **technical** axis it is the closest of the three to what the console needs: React node
components *and* a built-in hierarchical layout *and* built-in edge routing — i.e. it would
absorb `graph.ts`, the `nodes.tsx` idiom and `@dagrejs/dagre` into one dependency, with the
**React binding that maxGraph does not have**.

**The decisive fact is the licence: it is not open source.** `@visuallyjs/browser-ui` on npm is
marked **`License: Commercial`** (v1.2.14, published 2026-11-13; ~275 weekly downloads; first
published 2026-05-12). It is "free to use for non-commercial usage", but the agreement defines
commercial to include *any* "use … within a business environment, including internal-only
tools … for an organization". The public npm package is a **watermarked** evaluation build;
licensees get the unwatermarked packages from a **private registry**
(`download.jsplumbtoolkit.com/repository/visuallyjs/`) with a per-seat token. Licences are per
developer seat (Self Hosting / Client Hosting / Enterprise), perpetual for the purchased
release but with a 12-month update subscription, and the non-commercial test is "at the sole
discretion of JsPlumb Pty Ltd". `[verified: npmjs.com/package/@visuallyjs/browser-ui;
visuallyjs.com/purchase, /license.md, /react/docs/npm-repository, 2026-11-23]`

**Consequence for this repository.** This fleet is a business environment — it runs a paying
customer's live site — and its dependency rule weighs *licence and cost* explicitly
(`AGENTS.md` § Reuse). Adopting VisuallyJs would mean a paid, per-seat licence, a watermarked
build from the public registry, a private registry and licensee credential in the build, and a
six-month-old 1.2.x product with ~275 weekly downloads. It is **technically the best fit and
commercially the worst** of the three: a trade for the owner to weigh, not a defect that rules
it out.

## 7. Flowinger — a React Flow-API-compatible swap, named by the owner

`flowinger` (npm), by Naveen Boddepalli; **MIT**. Read 2026-11-23. Extends the table above.

**What it is.** A dependency-free React node-graph renderer whose API is deliberately React
Flow's: "React Flow's names for components, hooks, props, class names, `data-testid`s and
types", with a migration guide — "moving from React Flow is changing an import". HTML nodes
over SVG edges; pan/zoom/drag/connect; SSR on React 18 and 19; React is the only peer
dependency. `[verified: github.com/Naveen-Boddepalli/flowinger README, 2026-11-23]`

**Size and extras.** ~20.9 kB gzip core, ~39 kB with every feature; the author reports a real
app's diagram chunk going **59.1 kB → 20.2 kB** gzipped after the swap. Undo/redo, clipboard,
snap guides, SVG/PNG export, smart edges and flowchart shapes ship **free** as separate entry
points (`flowinger/history`, `flowinger/export`, …) rather than behind a Pro tier.
`[verified: flowinger README and dev.to write-up, 2026-11-23]`

**What it does not do.** The same as the others: "Neither library lays a graph out for you" —
the console would still feed `x`/`y` from `@dagrejs/dagre`, or move to `elkjs`. It is also
explicitly **not a complete React Flow**, and says so.

**The risk is maturity, and it is stark.** The repository was **created 2026-09-20** — two
months old — with **0 stars, 0 forks, 0 watchers, 0 open issues**, one author, npm v2.0.0.
`[verified: GitHub API and npm, 2026-11-23]` For a fleet whose dependency rule weighs
maintenance and ecosystem fit, that is the whole question: a like-for-like swap on the API and
3× smaller, with no adoption and no track record.

**Consequence.** Flowinger is the **lowest-effort diagram experiment** (change an import) and
the **least-proven dependency** of the four. If bundle size or the Pro-paywall ever becomes the
reason to move, it is the one to try first in a throwaway spike — not to adopt on current
evidence.

## What could not be verified this session

- Tailwind v4's exact Vite-plugin/config shape and shadcn's current preflight/token internals —
  not fetched; the design docs treat ReUI as measured `[verified: reui.io, 2026-11-20]` but the
  Tailwind mechanics below the registry are standard practice, not re-checked here.
- `@dagrejs/dagre`'s licence (widely MIT; not fetched this session).
- maxGraph's exact **tree-shaken** size for *this* app's feature set — only whole-package and
  example-bundle figures exist; the real figure sits between them and needs a build to know.
- Whether maxGraph runs cleanly under React 19 **StrictMode** without a wrapper — no React
  example exists upstream, so this is untested territory, not a documented yes.

## Sources

- Local, read 2026-11-23: `ui/package.json`, `ui/vite.config.ts`, `ui/src/{App.tsx, graph.ts,
  data.ts, types.ts, styles.css}`, `ui/src/components/{Canvas,Detail,nodes,StatusStrip,Banner}.tsx`,
  `ui/dist/assets/` (sizes via `gzip`), `console_data.py`, `console_server.py`, `observe.py`,
  `surface.py`, `snapshots/home.example.json`, `openspec/changes/tools-dashboard/{tasks,design}.md`,
  `docs/research/dashboard/README.md`.
- maxGraph: `maxgraph.github.io/maxGraph/` (home, manual, `HierarchicalLayout` and `InternalEvent`
  API docs), `github.com/maxGraph/maxGraph` (README, releases to 0.25.2 / 0.23.0 leak note),
  `github.com/maxGraph/maxgraph-integration-examples` (framework list).
- npm registry: `@maxgraph/core` (0.25.x, Apache-2.0, 0 deps), `@xyflow/react` (MIT). Bundle:
  DepScope (`@maxgraph/core` 613 kB min / 166 kB gz), Bundlephobia (`@xyflow/react` 12.8.1
  175.5 kB min / 56.1 kB gz).
- `reui.io` as measured in `docs/research/dashboard/README.md` (2026-11-20).
